package biz

import (
	"math"
	"sort"
	"strings"
	"unicode"
)

// 本文件是 §3.2 录取概率估计的 biz 纯函数层：不碰 SQL、不 import pb、不 import Kratos errors。
// historyMap/planMap 由 data 层（AdmissionRepo）查好后注入，本层只做确定性算术。
// 可复现纪律（DH1/DH3）：单线程、按 candidates 输入序 append、只按 key 查 map（禁 map 迭代产序）。

const (
	// methodWeightedHit 概率计算方法标注（ProbEstimate.Method，满足可审计原则）。
	methodWeightedHit                      = "weighted_hit"
	ProbabilityAlgorithmVersionV1          = "weighted-hit-v1"
	ProbabilityAlgorithmVersionV2          = "weighted-hit-v2"
	ProbabilityParameterVersionV2Default   = "weighted-hit-v2-defaults"
	EstimationConfidenceUnavailable        = "不可估计"
	EstimationConfidenceLow                = "低"
	EstimationConfidenceMedium             = "中"
	EstimationConfidenceHigh               = "高"
	DataQualityRiskMissingHistoryYears     = "MISSING_HISTORY_YEARS"
	DataQualityRiskLowMappingConfidence    = "LOW_MAPPING_CONFIDENCE"
	DataQualityRiskPlanNoteAnomaly         = "PLAN_NOTE_ANOMALY"
	TierGateReasonInsufficientHistoryYears = "INSUFFICIENT_HISTORY_YEARS"
	TierGateReasonLowMappingConfidence     = "LOW_MAPPING_CONFIDENCE"
	criticalMargin                         = 0.002 // 0.2 个百分点
	criticalCredit                         = 0.5
	defaultCriticalMargin                  = criticalMargin
	defaultHitStrengthBandWidth            = 0.02
	defaultMinMappingConfidence            = 0.6
	defaultMinSafeGuardYears               = 2
	defaultHighConfidenceYears             = 3
	percentileTolerance                    = 1e-12
	minProbability                         = 0.01
	maxProbability                         = 0.99
	oneYearCap                             = 0.75
	twoYearCap                             = 0.95
	minPlanFactor                          = 0.5
	maxPlanFactor                          = 1.5
)

// DeriveSchoolTier 从 university 三个布尔派生学校层次标签（§3.2 Step1 方案 B：biz 纯函数，可单测）。
// 优先级 985 > 211 > 双一流 > 普通，与 utility tier 打分（1.0/0.8/0.6/0.4）排序一致。
// 现实中 985⊂211 且多在双一流名单内，布尔有重叠，优先级 switch 保证唯一确定标签。
// 导出供 data 层行→Candidate 映射时调用（SQL 只选三布尔、不用 CASE，使优先级规则显式在代码中）。
func DeriveSchoolTier(is985, is211, isDualClass bool) string {
	switch {
	case is985:
		return "985"
	case is211:
		return "211"
	case isDualClass:
		return "双一流"
	default:
		return "普通"
	}
}

// calculateProbability 计算单个候选的录取概率（加权命中率法，§3.2 Step2）。
// 用户与历史百分位相差不超过 0.2 个百分点时视为临界，记一半命中权重。
// history 须按年份降序（index 越小越近、权重 decay^i 越高），由 data 层 ORDER BY year DESC 保证。
func calculateProbability(userPercentile float64, history []AdmissionRecord, config RecommendConfig) float64 {
	if len(history) == 0 {
		return 0.01 // 无历史数据，返回最低概率
	}

	// 加权命中率：Σ(命中年份权重) / Σ(所有年份权重)。保留 Pow 与累加次序，不分配临时权重 slice。
	var sumWeight, sumHit float64
	for i, h := range history {
		weight := math.Pow(config.DecayFactor, float64(i))
		sumWeight += weight
		switch difference := h.MinPercentile - userPercentile; {
		case difference >= criticalMargin:
			sumHit += weight
		case difference > -criticalMargin:
			sumHit += weight * criticalCredit
		}
	}

	prob := sumHit / sumWeight
	// 历史越少，极端概率的可信度越低；单年/两年不能直接给出 99%。
	switch len(history) {
	case 1:
		// 单年强命中仍可进入稳档，但用 75% 上限表达样本不确定性。
		prob = math.Min(prob, oneYearCap)
	case 2:
		prob = math.Min(prob, twoYearCap)
	}
	// 限制到 [1%, 99%]：最低 1% 避免绝望、最高 99% 避免过度承诺
	return math.Max(minProbability, math.Min(maxProbability, prob))
}

type probabilityV2Parameters struct {
	criticalMargin       float64
	bandWidth            float64
	minMappingConfidence float64
	minSafeGuardYears    int
	highConfidenceYears  int
	decayFactor          float64
}

func probabilityV2Params(config RecommendConfig) probabilityV2Parameters {
	return probabilityV2Parameters{
		criticalMargin:       f64OrDefault(config.CriticalMargin, defaultCriticalMargin),
		bandWidth:            f64OrDefault(config.HitStrengthBandWidth, defaultHitStrengthBandWidth),
		minMappingConfidence: f64OrDefault(config.MinMappingConfidence, defaultMinMappingConfidence),
		minSafeGuardYears:    intOrDefault(config.MinSafeGuardYears, defaultMinSafeGuardYears),
		highConfidenceYears:  intOrDefault(config.HighConfidenceYears, defaultHighConfidenceYears),
		decayFactor:          f64OrDefault(config.DecayFactor, 0.7),
	}
}

func supportedProbabilityAlgorithmVersion(version string) bool {
	return version == "" ||
		version == ProbabilityAlgorithmVersionV1 ||
		version == ProbabilityAlgorithmVersionV2
}

func legacyProbabilityAlgorithmVersion(version string) bool {
	return version == "" || version == ProbabilityAlgorithmVersionV1
}

func f64OrDefault(value, fallback float64) float64 {
	if value == 0 {
		return fallback
	}
	return value
}

func intOrDefault(value, fallback int) int {
	if value == 0 {
		return fallback
	}
	return value
}

// hitStrengthV2 将历史线相对用户百分位的领先幅度映射为连续命中强度。
// d = 历史百分位 - 用户百分位；d >= 带宽为 1，d <= -带宽为 0，临界区间为 0.5。
func hitStrengthV2(difference float64, params probabilityV2Parameters) float64 {
	switch {
	case difference >= params.bandWidth-percentileTolerance:
		return 1
	case difference > params.criticalMargin+percentileTolerance:
		return criticalCredit +
			(difference-params.criticalMargin)/
				(params.bandWidth-params.criticalMargin)*criticalCredit
	case difference >= -params.criticalMargin-percentileTolerance:
		return criticalCredit
	case difference > -params.bandWidth+percentileTolerance:
		return (difference + params.bandWidth) /
			(params.bandWidth - params.criticalMargin) * criticalCredit
	default:
		return 0
	}
}

func estimationConfidence(dataYears int, params probabilityV2Parameters) string {
	switch {
	case dataYears <= 0:
		return EstimationConfidenceUnavailable
	case dataYears == 1:
		return EstimationConfidenceLow
	case dataYears < params.highConfidenceYears:
		return EstimationConfidenceMedium
	default:
		return EstimationConfidenceHigh
	}
}

func missingHistoryYears(reportYear, windowYears int, validYears []int) []int {
	if reportYear <= 0 || windowYears <= 0 {
		return nil
	}
	valid := make(map[int]struct{}, len(validYears))
	for _, year := range validYears {
		valid[year] = struct{}{}
	}
	missing := make([]int, 0, windowYears)
	for year := reportYear - windowYears; year <= reportYear-1; year++ {
		if _, ok := valid[year]; !ok {
			missing = append(missing, year)
		}
	}
	return missing
}

func evaluateProbabilityV2(
	userPercentile float64,
	history []AdmissionRecord,
	majors []MajorDetail,
	config RecommendConfig,
) (
	probability float64,
	basis *ProbabilityBasis,
	confidence string,
	risks []string,
	gate *StrategyTierGate,
) {
	params := probabilityV2Params(config)
	basis = &ProbabilityBasis{
		WindowYears:          config.WindowYears,
		DecayFactor:          params.decayFactor,
		CriticalMargin:       params.criticalMargin,
		HitStrengthBandWidth: params.bandWidth,
		RushThreshold:        config.RushThreshold,
		StableThreshold:      config.StableThreshold,
		SafeThreshold:        config.SafeThreshold,
		MinSafeGuardYears:    params.minSafeGuardYears,
		MinMappingConfidence: params.minMappingConfidence,
		HighConfidenceYears:  params.highConfidenceYears,
		ReportYear:           config.ReportYear,
	}
	if len(history) == 0 {
		confidence = EstimationConfidenceUnavailable
		missingYears := missingHistoryYears(
			config.ReportYear,
			config.WindowYears,
			nil,
		)
		if len(missingYears) > 0 {
			risks = append(risks, DataQualityRiskMissingHistoryYears)
		}
		if planNoteAnomaly(majors) {
			risks = append(risks, DataQualityRiskPlanNoteAnomaly)
		}
		basis.MissingYears = missingYears
		gate = &StrategyTierGate{
			BlockingReasons: []string{TierGateReasonInsufficientHistoryYears},
		}
		return minProbability, basis, confidence, risks, gate
	}

	evidence := make([]ProbabilityYearBasis, 0, len(history))
	validYears := make([]int, 0, len(history))
	lowMappingConfidence := false
	var sumWeight, sumWeightedStrength float64
	for i, record := range history {
		weight := math.Pow(params.decayFactor, float64(i))
		difference := record.MinPercentile - userPercentile
		strength := hitStrengthV2(difference, params)
		critical := difference >= -params.criticalMargin-percentileTolerance &&
			difference <= params.criticalMargin+percentileTolerance
		sumWeight += weight
		sumWeightedStrength += weight * strength
		validYears = append(validYears, record.Year)
		if record.MappingConfidence < params.minMappingConfidence {
			lowMappingConfidence = true
		}
		evidence = append(evidence, ProbabilityYearBasis{
			Year:              record.Year,
			HistoryPercentile: record.MinPercentile,
			Difference:        difference,
			HitStrength:       strength,
			TimeWeight:        weight,
			Critical:          critical,
			MappingMethod:     record.MappingMethod,
			MappingConfidence: record.MappingConfidence,
		})
	}
	rawProbability := 0.0
	if sumWeight > 0 {
		rawProbability = sumWeightedStrength / sumWeight
	}
	probability = math.Max(minProbability, math.Min(maxProbability, rawProbability))
	sort.Ints(validYears)
	missingYears := missingHistoryYears(config.ReportYear, config.WindowYears, validYears)
	if len(missingYears) > 0 {
		risks = append(risks, DataQualityRiskMissingHistoryYears)
	}
	if lowMappingConfidence {
		risks = append(risks, DataQualityRiskLowMappingConfidence)
	}
	if planNoteAnomaly(majors) {
		risks = append(risks, DataQualityRiskPlanNoteAnomaly)
	}
	confidence = estimationConfidence(len(history), params)
	var blockingReasons []string
	if len(history) < params.minSafeGuardYears {
		blockingReasons = append(blockingReasons, TierGateReasonInsufficientHistoryYears)
	}
	if lowMappingConfidence {
		blockingReasons = append(blockingReasons, TierGateReasonLowMappingConfidence)
	}
	safeEligible := len(blockingReasons) == 0
	gate = &StrategyTierGate{
		SafeTierEligible:  safeEligible,
		SafeGuardEligible: safeEligible,
		BlockingReasons:   blockingReasons,
	}
	basis.RawProbability = rawProbability
	basis.Years = evidence
	basis.ValidYears = validYears
	basis.MissingYears = missingYears
	return probability, basis, confidence, risks, gate
}

func emptyHistoryProbEstimate(
	userPercentile float64,
	majors []MajorDetail,
	config RecommendConfig,
) ProbEstimate {
	probability, basis, confidence, risks, gate := evaluateProbabilityV2(
		userPercentile,
		nil,
		majors,
		config,
	)
	return ProbEstimate{
		Probability:                 probability,
		Method:                      methodWeightedHit,
		DataYears:                   0,
		ProbabilityAlgorithmVersion: ProbabilityAlgorithmVersionV2,
		ProbabilityParameterVersion: strOr(
			config.ProbabilityParameterVersion,
			ProbabilityParameterVersionV2Default,
		),
		ProbabilityBasis:     basis,
		EstimationConfidence: confidence,
		DataQualityRisks:     risks,
		StrategyTierGate:     gate,
	}
}

func attachPlanChange(
	candidate *Candidate,
	key GroupKey,
	planMap map[GroupKey]PlanChange,
) {
	plan, ok := planMap[key]
	if !ok {
		return
	}
	candidate.PlanCount = plan.PlanCount
	candidate.PlanCountKnown = true
	if plan.PrevPlanCount > 0 {
		candidate.PreviousPlanCount = plan.PrevPlanCount
		candidate.PreviousPlanCountKnown = true
	}
}

// batchEstimateProb 对一批候选逐组算概率（biz 纯函数，§3.2 Step2）。
// historyMap/planMap 由 data 层批量查好注入（避免 N+1）；旧算法跳过无历史候选，
// 新算法保留不可估计记录并由分档阈值自然过滤。
func batchEstimateProb(candidates []Candidate, userPercentile float64,
	historyMap map[GroupKey][]AdmissionRecord, planMap map[GroupKey]PlanChange,
	config RecommendConfig) []CandidateWithProb {

	results := make([]CandidateWithProb, 0, len(candidates))
	for _, cand := range candidates {
		key := GroupKey{UniversityCode: cand.UniversityCode, MajorGroup: cand.MajorGroup}
		hist, ok := historyMap[key]
		if !ok || len(hist) == 0 {
			if config.ProbabilityAlgorithmVersion != ProbabilityAlgorithmVersionV2 {
				continue // 旧算法保持无历史跳过
			}
			attachPlanChange(&cand, key, planMap)
			results = append(results, CandidateWithProb{
				Candidate:    cand,
				ProbEstimate: emptyHistoryProbEstimate(userPercentile, cand.Majors, config),
			})
			continue
		}
		// 拷贝一份，避免下面的百分位回填 / 计划修正污染 historyMap 里的共享 slice
		history := make([]AdmissionRecord, 0, len(hist))
		for _, h := range hist {
			if h.TotalCount > 0 && h.GroupMinRank > 0 && h.GroupMinRank <= h.TotalCount {
				history = append(history, h)
			}
		}
		if len(history) == 0 {
			if config.ProbabilityAlgorithmVersion != ProbabilityAlgorithmVersionV2 {
				continue
			}
			attachPlanChange(&cand, key, planMap)
			results = append(results, CandidateWithProb{
				Candidate:    cand,
				ProbEstimate: emptyHistoryProbEstimate(userPercentile, cand.Majors, config),
			})
			continue
		}

		// 组投档线位次 → 百分位（复用 RankToPercentile，与用户百分位同口径、同分母才能直接比较）
		for i := range history {
			history[i].MinPercentile = RankToPercentile(history[i].GroupMinRank, history[i].TotalCount)
		}

		// 审计保存原始 rank/totalCount 百分位，不混入下面的计划修正；独立拷贝避免共享污染。
		cand.HistoryData = append([]AdmissionRecord(nil), history...)

		// 计划数只作为报告风险提示；不修改历史百分位和概率数值。
		attachPlanChange(&cand, key, planMap)

		estimate := ProbEstimate{
			Probability: calculateProbability(userPercentile, history, config),
			Method:      methodWeightedHit,
			DataYears:   len(history),
		}
		if config.ProbabilityAlgorithmVersion == ProbabilityAlgorithmVersionV2 {
			probability, basis, confidence, risks, gate := evaluateProbabilityV2(
				userPercentile,
				history,
				cand.Majors,
				config,
			)
			estimate.Probability = probability
			estimate.ProbabilityAlgorithmVersion = ProbabilityAlgorithmVersionV2
			estimate.ProbabilityParameterVersion = strOr(
				config.ProbabilityParameterVersion,
				ProbabilityParameterVersionV2Default,
			)
			estimate.ProbabilityBasis = basis
			estimate.EstimationConfidence = confidence
			estimate.DataQualityRisks = risks
			estimate.StrategyTierGate = gate
		}
		results = append(results, CandidateWithProb{
			Candidate:    cand, // 内嵌候选全部字段（UniversityName/MajorGroup/Majors 等）
			ProbEstimate: estimate,
		})
	}
	return results
}

func planNoteAnomaly(majors []MajorDetail) bool {
	for _, major := range majors {
		if majorNoteIsAnomalous(major.MajorNote) {
			return true
		}
	}
	return false
}

func majorNoteIsAnomalous(raw string) bool {
	note := strings.TrimSpace(raw)
	if note == "" {
		return false
	}
	for _, character := range note {
		if character == '\uFFFD' ||
			(unicode.IsControl(character) && !unicode.IsSpace(character)) {
			return true
		}
	}
	if strings.Count(note, "（")+strings.Count(note, "(") !=
		strings.Count(note, "）")+strings.Count(note, ")") {
		return true
	}
	if strings.Count(note, "【") != strings.Count(note, "】") {
		return true
	}
	for _, emptyPair := range []string{"（）", "()", "【】"} {
		if strings.Contains(note, emptyPair) {
			return true
		}
	}
	for _, marker := range []string{"包含专业", "包括专业", "含专业"} {
		index := strings.Index(note, marker)
		if index < 0 {
			continue
		}
		remainder := strings.TrimSpace(
			strings.TrimLeft(
				note[index+len(marker):],
				"：:，,、 ",
			),
		)
		if remainder == "" {
			return true
		}
	}
	trimmed := strings.TrimRight(note, " \t\r\n")
	return strings.HasSuffix(trimmed, "、") ||
		strings.HasSuffix(trimmed, "，") ||
		strings.HasSuffix(trimmed, ",")
}

// categorize 按概率阈值分冲/稳/保（biz 纯函数，§3.2 Step3）。
// < RushThreshold 淘汰（FilteredCount++）；[Rush,Stable) 冲；[Stable,Safe) 稳；≥Safe 保。
// H3/Q33：回填 *Total（EstimateProbReply.rush/stable/safe_total 来源）。MVP PerCategoryLimit=0 不截断，
// 故 *Total == len(*Candidates)（截断逻辑为可选安全阀，MVP 不启用，与 §3.2 categorize 权威代码一致）。
func categorize(candidates []CandidateWithProb, config RecommendConfig) RecommendResult {
	result := RecommendResult{TotalCandidates: len(candidates)}

	for _, c := range candidates {
		switch {
		case c.Probability < config.RushThreshold:
			result.FilteredCount++ // 概率 < 冲阈值，不推荐（淘汰）
		case c.Probability < config.StableThreshold:
			c.Category = CategoryRush
			result.RushCandidates = append(result.RushCandidates, c)
		case c.Probability < config.SafeThreshold || !safeTierEligible(c):
			c.Category = CategoryStable
			result.StableCandidates = append(result.StableCandidates, c)
		default:
			c.Category = CategorySafe
			result.SafeCandidates = append(result.SafeCandidates, c)
		}
	}

	result.RushTotal = len(result.RushCandidates)
	result.StableTotal = len(result.StableCandidates)
	result.SafeTotal = len(result.SafeCandidates)
	return result
}

func safeTierEligible(candidate CandidateWithProb) bool {
	if candidate.ProbabilityAlgorithmVersion != ProbabilityAlgorithmVersionV2 {
		return true
	}
	return candidate.StrategyTierGate != nil &&
		candidate.StrategyTierGate.SafeTierEligible
}

// RecommendCandidates 概率计算 + 分档（prob 层主入口，biz 纯函数，§3.2）。
// = batchEstimateProb（逐组算概率）+ categorize（按阈值分冲/稳/保）的组合封装。
// 编排（rank→LoadCandidates→CheckConstraints→调 Repo 取 historyMap/planMap）在
// RecommendUsecase.EstimateProb 内部完成（§4.2②）；本函数只吃注入数据，保持无 IO 不变量。
func RecommendCandidates(candidates []Candidate, userPercentile float64,
	historyMap map[GroupKey][]AdmissionRecord, planMap map[GroupKey]PlanChange,
	config RecommendConfig) RecommendResult {

	result, _ := recommendCandidatesDetailed(
		candidates,
		userPercentile,
		historyMap,
		planMap,
		config,
	)
	return result
}

func recommendCandidatesDetailed(
	candidates []Candidate,
	userPercentile float64,
	historyMap map[GroupKey][]AdmissionRecord,
	planMap map[GroupKey]PlanChange,
	config RecommendConfig,
) (RecommendResult, []CandidateWithProb) {
	withProb := batchEstimateProb(candidates, userPercentile, historyMap, planMap, config)
	return categorize(withProb, config), withProb
}
