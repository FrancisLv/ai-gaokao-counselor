package service

import (
	"context"
	"errors"
	"math"
	"net"
	"slices"
	"testing"
	"time"

	kerrors "github.com/go-kratos/kratos/v2/errors"
	kgrpc "github.com/go-kratos/kratos/v2/transport/grpc"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/test/bufconn"
	"google.golang.org/protobuf/proto"

	algov1 "github.com/choucisan/ai-gaokao-counselor/api/algo/v1"
	"github.com/choucisan/ai-gaokao-counselor/conf"
	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

const probabilityAlgorithmV2 = "weighted-hit-v2"
const probabilityParameterProbe = "weighted-hit-v2-probe-rush-1pct"

// historyProbabilityRankRepo 固定 450 分对应百分位 0.5，隔离概率断言与一分一段插值。
type historyProbabilityRankRepo struct{}

func (historyProbabilityRankRepo) LoadScoreRankMap(
	context.Context,
	string,
	string,
	string,
	int,
) ([]biz.ScoreRankEntry, int, error) {
	return []biz.ScoreRankEntry{
		{
			Score: 450, ScoreRangeLow: 450, ScoreRangeHigh: 450,
			CumulativeCount: 500, RankRangeLow: 500, RankRangeHigh: 500,
		},
		{
			Score: 400, ScoreRangeLow: 400, ScoreRangeHigh: 400,
			CumulativeCount: 1000, RankRangeLow: 1000, RankRangeHigh: 1000,
		},
	}, 405, nil
}

type historyProbabilityAdmissionRepo struct {
	candidates []biz.Candidate
	history    map[biz.GroupKey][]biz.AdmissionRecord
}

func (r *historyProbabilityAdmissionRepo) LoadCandidates(
	context.Context,
	string,
	string,
	string,
	string,
	int,
) ([]biz.Candidate, error) {
	return r.candidates, nil
}

func (r *historyProbabilityAdmissionRepo) BatchGroupHistory(
	context.Context,
	string,
	string,
	string,
	string,
	int,
	int,
) (map[biz.GroupKey][]biz.AdmissionRecord, error) {
	return r.history, nil
}

func (r *historyProbabilityAdmissionRepo) BatchMajorHistory(
	context.Context,
	string,
	string,
	string,
	string,
	int,
	int,
) (map[biz.MajorKey][]biz.MajorAdmissionRecord, error) {
	return map[biz.MajorKey][]biz.MajorAdmissionRecord{}, nil
}

func (r *historyProbabilityAdmissionRepo) BatchGroupPlan(
	context.Context,
	string,
	string,
	string,
	int,
	int,
) (map[biz.GroupKey]biz.PlanChange, error) {
	return nil, nil
}

func newHistoryProbabilityService(
	admission *historyProbabilityAdmissionRepo,
	algoConfig *conf.Algo,
) *Service {
	rank := biz.NewRankUsecase(historyProbabilityRankRepo{})
	recommend := biz.NewRecommendUsecase(
		admission,
		rank,
		&conf.Bootstrap{Algo: algoConfig},
	)
	optimize := biz.NewOptimizeUsecase(&conf.Bootstrap{Algo: algoConfig})
	return NewAlgo(rank, recommend, optimize, nil)
}

func historyProbabilityRequest() *algov1.EstimateProbRequest {
	return &algov1.EstimateProbRequest{
		ReleaseId: "rel-history-probability",
		Province:  "湖南",
		Year:      "2025",
		Category:  "物理类",
		Batch:     "本科批",
		Score:     450,
		Subjects:  []string{"物理", "化学", "生物"},
	}
}

func historyCandidates(reply *algov1.EstimateProbReply) []*algov1.CandidateWithProb {
	all := append([]*algov1.CandidateWithProb(nil), reply.GetRushCandidates()...)
	all = append(all, reply.GetStableCandidates()...)
	all = append(all, reply.GetSafeCandidates()...)
	return all
}

func probabilityCandidate(
	code string,
	category string,
	probability float64,
	algorithmVersion string,
	safeGuardEligible bool,
) *algov1.CandidateWithProb {
	var gate *algov1.StrategyTierGate
	if algorithmVersion == probabilityAlgorithmV2 {
		gate = &algov1.StrategyTierGate{
			SafeTierEligible:  safeGuardEligible,
			SafeGuardEligible: safeGuardEligible,
		}
		if !safeGuardEligible {
			gate.BlockingReasons = []string{"INSUFFICIENT_HISTORY_YEARS"}
		}
	}
	return &algov1.CandidateWithProb{
		Candidate: &algov1.Candidate{
			UniversityCode: code,
			MajorGroup:     "(101)",
			SubjectReq:     []string{"首选物理，再选不限"},
		},
		Prob: &algov1.ProbEstimate{
			Probability:                 probability,
			Method:                      "weighted_hit",
			DataYears:                   2,
			Category:                    category,
			ProbabilityAlgorithmVersion: algorithmVersion,
			ProbabilityParameterVersion: "weighted-hit-v2-defaults",
			EstimationConfidence:        "中",
			StrategyTierGate:            gate,
		},
	}
}

func closeTo(got, want float64) bool {
	return math.Abs(got-want) < 1e-9
}

func TestService_EstimateProb_V2SingleYearUncappedButSafeBlocked(t *testing.T) {
	key := biz.GroupKey{UniversityCode: "U1", MajorGroup: "(203)"}
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{{
			UniversityCode: "U1",
			MajorGroup:     "(203)",
			SubjectReq:     []string{"首选物理，再选不限"},
		}},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			key: {{
				Year:              2024,
				GroupMinRank:      550,
				TotalCount:        1000,
				MappingMethod:     "EXACT_CODE",
				MappingConfidence: 1,
			}},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{})

	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2
	reply, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb(v2): %v", err)
	}
	if len(reply.GetSafeCandidates()) != 0 || len(reply.GetStableCandidates()) != 1 {
		t.Fatalf(
			"单年低可信度候选不能进入保档: rush=%d stable=%d safe=%d",
			len(reply.GetRushCandidates()),
			len(reply.GetStableCandidates()),
			len(reply.GetSafeCandidates()),
		)
	}

	candidate := reply.GetStableCandidates()[0]
	prob := candidate.GetProb()
	if !closeTo(prob.GetProbability(), 0.99) {
		t.Fatalf("历史估计概率 = %v, want 0.99（不再受单年 75%% 封顶）", prob.GetProbability())
	}
	if prob.GetMethod() != "weighted_hit" || prob.GetDataYears() != 1 || prob.GetCategory() != "稳" {
		t.Fatalf("兼容概率字段错误: %+v", prob)
	}
	if prob.GetProbabilityAlgorithmVersion() != probabilityAlgorithmV2 {
		t.Fatalf("algorithm_version = %q, want %q", prob.GetProbabilityAlgorithmVersion(), probabilityAlgorithmV2)
	}
	if prob.GetProbabilityParameterVersion() == "" {
		t.Fatal("缺少参数版本身份")
	}
	if prob.GetEstimationConfidence() != "低" {
		t.Fatalf("estimation_confidence = %q, want 低", prob.GetEstimationConfidence())
	}
	if !slices.Contains(prob.GetDataQualityRisks(), "MISSING_HISTORY_YEARS") {
		t.Fatalf("data_quality_risks = %v, want MISSING_HISTORY_YEARS", prob.GetDataQualityRisks())
	}

	basis := prob.GetProbabilityBasis()
	if basis == nil || !closeTo(basis.GetRawProbability(), 1) {
		t.Fatalf("probability_basis = %+v, want raw_probability=1", basis)
	}
	if !slices.Equal(basis.GetValidYears(), []int32{2024}) ||
		!slices.Equal(basis.GetMissingYears(), []int32{2022, 2023}) {
		t.Fatalf(
			"valid/missing years = %v/%v, want [2024]/[2022 2023]",
			basis.GetValidYears(),
			basis.GetMissingYears(),
		)
	}
	if basis.GetWindowYears() != 3 ||
		basis.GetReportYear() != 2025 ||
		basis.GetHighConfidenceYears() != 3 ||
		!closeTo(basis.GetCriticalMargin(), 0.002) ||
		!closeTo(basis.GetHitStrengthBandWidth(), 0.02) {
		t.Fatalf("probability_basis 配置身份不完整: %+v", basis)
	}
	if len(basis.GetYears()) != 1 {
		t.Fatalf("逐年证据数 = %d, want 1", len(basis.GetYears()))
	}
	year := basis.GetYears()[0]
	if year.GetYear() != 2024 ||
		!closeTo(year.GetDifference(), 0.05) ||
		!closeTo(year.GetHitStrength(), 1) ||
		!closeTo(year.GetTimeWeight(), 1) {
		t.Fatalf("逐年命中证据错误: %+v", year)
	}

	gate := prob.GetStrategyTierGate()
	if gate == nil ||
		gate.GetSafeTierEligible() ||
		gate.GetSafeGuardEligible() ||
		!slices.Contains(gate.GetBlockingReasons(), "INSUFFICIENT_HISTORY_YEARS") {
		t.Fatalf("策略分档门禁错误: %+v", gate)
	}
	if reply.GetBasis().GetProbabilityAlgorithmVersion() != probabilityAlgorithmV2 {
		t.Fatalf("AuditBasis 算法版本 = %q", reply.GetBasis().GetProbabilityAlgorithmVersion())
	}

	legacyReply, err := svc.EstimateProb(context.Background(), historyProbabilityRequest())
	if err != nil {
		t.Fatalf("EstimateProb(legacy): %v", err)
	}
	legacy := historyCandidates(legacyReply)
	if len(legacy) != 1 || !closeTo(legacy[0].GetProb().GetProbability(), 0.75) {
		t.Fatalf("旧默认算法行为回归: %+v", legacy)
	}
	if legacy[0].GetProb().GetProbabilityAlgorithmVersion() != "" {
		t.Fatalf("旧默认路径不应被改写成新算法: %+v", legacy[0].GetProb())
	}
}

func TestService_EstimateProb_V2HitStrengthIsDistanceAwareAndMonotonic(t *testing.T) {
	type scenario struct {
		code           string
		rank           int
		wantDiff       float64
		wantStrength   float64
		wantProb       float64
		wantIsCritical bool
	}
	scenarios := []scenario{
		{"FAR_BEHIND", 4700, -0.030, 0.00, 0.01, false},
		{"BEHIND", 4890, -0.011, 0.25, 0.25, false},
		{"BEHIND_EDGE", 4980, -0.002, 0.50, 0.50, true},
		{"CRITICAL", 5000, 0.000, 0.50, 0.50, true},
		{"AHEAD_EDGE", 5020, 0.002, 0.50, 0.50, true},
		{"AHEAD", 5110, 0.011, 0.75, 0.75, false},
		{"FAR_AHEAD", 5300, 0.030, 1.00, 0.99, false},
	}
	admission := &historyProbabilityAdmissionRepo{
		history: make(map[biz.GroupKey][]biz.AdmissionRecord, len(scenarios)),
	}
	for _, item := range scenarios {
		admission.candidates = append(admission.candidates, biz.Candidate{
			UniversityCode: item.code,
			MajorGroup:     "(101)",
			SubjectReq:     []string{"首选物理，再选不限"},
		})
		admission.history[biz.GroupKey{UniversityCode: item.code, MajorGroup: "(101)"}] = []biz.AdmissionRecord{
			{Year: 2024, GroupMinRank: item.rank, TotalCount: 10000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			{Year: 2023, GroupMinRank: item.rank, TotalCount: 10000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			{Year: 2022, GroupMinRank: item.rank, TotalCount: 10000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
		}
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{
		RushThreshold:               0.01,
		ProbabilityParameterVersion: probabilityParameterProbe,
	})
	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2
	request.ProbabilityParameterVersion = probabilityParameterProbe

	reply, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb(v2): %v", err)
	}
	byCode := make(map[string]*algov1.ProbEstimate, len(scenarios))
	for _, candidate := range historyCandidates(reply) {
		byCode[candidate.GetCandidate().GetUniversityCode()] = candidate.GetProb()
	}
	if len(byCode) != len(scenarios) {
		t.Fatalf("返回候选数 = %d, want %d", len(byCode), len(scenarios))
	}

	previousStrength := -1.0
	previousProbability := -1.0
	for _, item := range scenarios {
		prob := byCode[item.code]
		if prob == nil {
			t.Fatalf("缺少候选 %s", item.code)
		}
		if !closeTo(prob.GetProbability(), item.wantProb) {
			t.Errorf("%s probability = %v, want %v", item.code, prob.GetProbability(), item.wantProb)
		}
		basis := prob.GetProbabilityBasis()
		if basis == nil || len(basis.GetYears()) != 3 {
			t.Fatalf("%s probability_basis = %+v", item.code, basis)
		}
		for _, year := range basis.GetYears() {
			if !closeTo(year.GetDifference(), item.wantDiff) {
				t.Errorf("%s difference = %v, want %v", item.code, year.GetDifference(), item.wantDiff)
			}
			if !closeTo(year.GetHitStrength(), item.wantStrength) {
				t.Errorf("%s hit_strength = %v, want %v", item.code, year.GetHitStrength(), item.wantStrength)
			}
		}
		if prob.GetEstimationConfidence() != "高" {
			t.Errorf("%s estimation_confidence = %q, want 高", item.code, prob.GetEstimationConfidence())
		}
		if basis.GetYears()[0].GetCritical() != item.wantIsCritical {
			t.Errorf(
				"%s critical = %v, want %v",
				item.code,
				basis.GetYears()[0].GetCritical(),
				item.wantIsCritical,
			)
		}
		if prob.GetProbability() < previousProbability ||
			basis.GetYears()[0].GetHitStrength() < previousStrength {
			t.Errorf(
				"%s 命中强度或概率出现反向: strength=%v prev=%v probability=%v prev=%v",
				item.code,
				basis.GetYears()[0].GetHitStrength(),
				previousStrength,
				prob.GetProbability(),
				previousProbability,
			)
		}
		previousStrength = basis.GetYears()[0].GetHitStrength()
		previousProbability = prob.GetProbability()
	}
}

func TestService_EstimateProb_V2ConfidenceMissingYearsAndMappingGate(t *testing.T) {
	mappingQuality := map[string]float64{
		"TWO_YEARS_MISSING_ONE": 1.0,
		"LOW_MAPPING":           0.59,
		"THREE_YEARS":           1.0,
	}
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{
			{UniversityCode: "NO_HISTORY", MajorGroup: "(101)", SubjectReq: []string{"首选物理，再选不限"}},
			{UniversityCode: "TWO_YEARS_MISSING_ONE", MajorGroup: "(101)", SubjectReq: []string{"首选物理，再选不限"}},
			{UniversityCode: "LOW_MAPPING", MajorGroup: "(101)", SubjectReq: []string{"首选物理，再选不限"}},
			{UniversityCode: "THREE_YEARS", MajorGroup: "(101)", SubjectReq: []string{"首选物理，再选不限"}},
		},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			{UniversityCode: "TWO_YEARS_MISSING_ONE", MajorGroup: "(101)"}: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: mappingQuality["TWO_YEARS_MISSING_ONE"]},
				{Year: 2022, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: mappingQuality["TWO_YEARS_MISSING_ONE"]},
			},
			{UniversityCode: "LOW_MAPPING", MajorGroup: "(101)"}: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "MAJOR_NAME_JACCARD", MappingConfidence: mappingQuality["LOW_MAPPING"]},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "MAJOR_NAME_JACCARD", MappingConfidence: mappingQuality["LOW_MAPPING"]},
			},
			{UniversityCode: "THREE_YEARS", MajorGroup: "(101)"}: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: mappingQuality["THREE_YEARS"]},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: mappingQuality["THREE_YEARS"]},
				{Year: 2022, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: mappingQuality["THREE_YEARS"]},
			},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{
		RushThreshold:               0.01,
		ProbabilityParameterVersion: probabilityParameterProbe,
	})
	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2
	request.ProbabilityParameterVersion = probabilityParameterProbe

	reply, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb(v2): %v", err)
	}
	all := historyCandidates(reply)
	if len(all) != 4 {
		t.Fatalf("返回候选数 = %d, want 4", len(all))
	}
	byCode := make(map[string]*algov1.CandidateWithProb, len(all))
	for _, candidate := range all {
		byCode[candidate.GetCandidate().GetUniversityCode()] = candidate
	}

	noHistory := byCode["NO_HISTORY"].GetProb()
	if noHistory.GetProbability() != 0.01 ||
		noHistory.GetDataYears() != 0 ||
		noHistory.GetEstimationConfidence() != "不可估计" ||
		noHistory.GetCategory() != "冲" ||
		!slices.Equal(noHistory.GetProbabilityBasis().GetMissingYears(), []int32{2022, 2023, 2024}) ||
		!slices.Contains(noHistory.GetDataQualityRisks(), "MISSING_HISTORY_YEARS") ||
		noHistory.GetStrategyTierGate().GetSafeTierEligible() {
		t.Fatalf("0 年历史估计错误: %+v", noHistory)
	}

	twoYears := byCode["TWO_YEARS_MISSING_ONE"]
	if !closeTo(twoYears.GetProb().GetProbability(), 0.99) ||
		twoYears.GetProb().GetCategory() != "保" ||
		twoYears.GetProb().GetEstimationConfidence() != "中" ||
		!slices.Equal(twoYears.GetProb().GetProbabilityBasis().GetMissingYears(), []int32{2023}) ||
		!slices.Contains(twoYears.GetProb().GetDataQualityRisks(), "MISSING_HISTORY_YEARS") ||
		!twoYears.GetProb().GetStrategyTierGate().GetSafeTierEligible() ||
		!twoYears.GetProb().GetStrategyTierGate().GetSafeGuardEligible() {
		t.Fatalf("两年且映射质量达标候选应在保档: %+v", twoYears.GetProb())
	}

	lowMapping := byCode["LOW_MAPPING"]
	if !closeTo(lowMapping.GetProb().GetProbability(), 0.99) ||
		lowMapping.GetProb().GetCategory() != "稳" ||
		lowMapping.GetProb().GetEstimationConfidence() != "中" ||
		!slices.Contains(lowMapping.GetProb().GetDataQualityRisks(), "LOW_MAPPING_CONFIDENCE") ||
		lowMapping.GetProb().GetStrategyTierGate().GetSafeTierEligible() ||
		!slices.Equal(
			lowMapping.GetProb().GetStrategyTierGate().GetBlockingReasons(),
			[]string{"LOW_MAPPING_CONFIDENCE"},
		) {
		t.Fatalf("低映射质量候选不能进入保档: %+v", lowMapping.GetProb())
	}

	threeYears := byCode["THREE_YEARS"].GetProb()
	if threeYears.GetCategory() != "保" ||
		threeYears.GetEstimationConfidence() != "高" ||
		len(threeYears.GetProbabilityBasis().GetMissingYears()) != 0 ||
		len(threeYears.GetDataQualityRisks()) != 0 ||
		!threeYears.GetStrategyTierGate().GetSafeGuardEligible() {
		t.Fatalf("三年可信候选应有资格进入保档/稳拿保底: %+v", threeYears)
	}
}

func TestService_OptimizeWishlist_V2GateExcludesBlockedCandidatesFromSafeGuard(t *testing.T) {
	optimize := biz.NewOptimizeUsecase(&conf.Bootstrap{Algo: &conf.Algo{
		MaxWishlistSize:    10,
		MinSafeCount:       2,
		SafeGuardThreshold: 0.9,
		TargetRatio:        &conf.Algo_Ratio{Rush: 0.3, Stable: 0.4, Safe: 0.3},
	}})
	svc := NewAlgo(nil, nil, optimize, nil)
	reply, err := svc.OptimizeWishlist(context.Background(), &algov1.OptimizeWishlistRequest{
		Candidates: []*algov1.CandidateWithProb{
			probabilityCandidate("BLOCKED", "保", 0.99, probabilityAlgorithmV2, false),
			probabilityCandidate("ELIGIBLE", "保", 0.95, probabilityAlgorithmV2, true),
			probabilityCandidate("RUSH", "冲", 0.30, "", true),
		},
	})
	if err != nil {
		t.Fatalf("OptimizeWishlist: %v", err)
	}
	report := reply.GetWishlist().GetReport()
	if report.GetSafeCount() != 1 || report.GetSafeGuardOk() {
		t.Fatalf("稳拿保底计数 = %d ok=%v, want 1/false", report.GetSafeCount(), report.GetSafeGuardOk())
	}
}

func TestService_OptimizeWishlist_V2SafePoolSkipsSingleYearAndLowMapping(t *testing.T) {
	optimize := biz.NewOptimizeUsecase(&conf.Bootstrap{Algo: &conf.Algo{
		MaxWishlistSize:    2,
		MinSafeCount:       1,
		SafeGuardThreshold: 0.9,
		TargetRatio:        &conf.Algo_Ratio{Rush: 0.4, Stable: 0.4, Safe: 0.2},
	}})
	svc := NewAlgo(nil, nil, optimize, nil)
	reply, err := svc.OptimizeWishlist(context.Background(), &algov1.OptimizeWishlistRequest{
		Candidates: []*algov1.CandidateWithProb{
			probabilityCandidate("RUSH", "冲", 0.30, "", true),
			probabilityCandidate("STABLE", "稳", 0.60, "", true),
			probabilityCandidate("BLOCKED", "保", 0.99, probabilityAlgorithmV2, false),
			probabilityCandidate("ELIGIBLE", "保", 0.95, probabilityAlgorithmV2, true),
		},
	})
	if err != nil {
		t.Fatalf("OptimizeWishlist: %v", err)
	}
	wishlist := reply.GetWishlist()
	if wishlist.GetReport().GetSafeCount() != 1 || !wishlist.GetReport().GetSafeGuardOk() {
		t.Fatalf("补齐后稳拿保底 = %+v, want SafeCount=1 ok=true", wishlist.GetReport())
	}
	var blockedFound, eligibleFound bool
	for _, candidate := range wishlist.GetCandidates() {
		switch candidate.GetCwp().GetCandidate().GetUniversityCode() {
		case "BLOCKED":
			blockedFound = true
		case "ELIGIBLE":
			eligibleFound = true
		}
	}
	if blockedFound || !eligibleFound {
		t.Fatalf("稳拿池错误: blocked=%v eligible=%v candidates=%v", blockedFound, eligibleFound, wishlist.GetCandidates())
	}
}

func TestService_SummarizeWishlistDraft_V2GateExcludesBlockedCandidatesFromSafeGuard(t *testing.T) {
	svc := NewAlgo(nil, nil, biz.NewOptimizeUsecase(&conf.Bootstrap{}), nil)
	reply, err := svc.SummarizeWishlistDraft(
		context.Background(),
		&algov1.SummarizeWishlistDraftRequest{
			ReleaseId: "rel-history-probability",
			Groups: []*algov1.DraftGroupRiskInput{
				{
					UniversityCode:              "BLOCKED",
					MajorGroup:                  "(101)",
					Probability:                 0.99,
					Category:                    "保",
					ProbabilityAlgorithmVersion: probabilityAlgorithmV2,
					StrategyTierGate: &algov1.StrategyTierGate{
						SafeTierEligible:  false,
						SafeGuardEligible: false,
						BlockingReasons:   []string{"INSUFFICIENT_HISTORY_YEARS"},
					},
				},
				{
					UniversityCode:              "ELIGIBLE",
					MajorGroup:                  "(101)",
					Probability:                 0.95,
					Category:                    "保",
					ProbabilityAlgorithmVersion: probabilityAlgorithmV2,
					StrategyTierGate: &algov1.StrategyTierGate{
						SafeTierEligible:  true,
						SafeGuardEligible: true,
					},
				},
				{
					UniversityCode:              "V2_GATE_MISSING",
					MajorGroup:                  "(101)",
					Probability:                 0.98,
					Category:                    "保",
					ProbabilityAlgorithmVersion: probabilityAlgorithmV2,
				},
				{
					UniversityCode: "LEGACY",
					MajorGroup:     "(101)",
					Probability:    0.99,
					Category:       "保",
				},
			},
		},
	)
	if err != nil {
		t.Fatalf("SummarizeWishlistDraft: %v", err)
	}
	summary := reply.GetSummary()
	if summary.GetSafeTierCount() != 4 ||
		summary.GetSafeGuardCount() != 2 ||
		summary.GetSafeGuardOk() {
		t.Fatalf(
			"草稿风险摘要错误: safe_tier=%d safe_guard=%d ok=%v, want 4/2/false",
			summary.GetSafeTierCount(),
			summary.GetSafeGuardCount(),
			summary.GetSafeGuardOk(),
		)
	}
}

func TestService_EstimateProb_V2ConfigIdentityDeterminismAndInvalidVersion(t *testing.T) {
	key := biz.GroupKey{UniversityCode: "U1", MajorGroup: "(203)"}
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{{
			UniversityCode: "U1",
			MajorGroup:     "(203)",
			SubjectReq:     []string{"首选物理，再选不限"},
		}},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			key: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{
		ProbabilityAlgorithmVersion: "weighted-hit-v1",
		ProbabilityParameterVersion: "weighted-hit-v2-calibrated-20261225",
	})
	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2

	first, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb(first): %v", err)
	}
	second, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb(second): %v", err)
	}
	if !proto.Equal(first, second) {
		t.Fatal("相同 v2 输入未返回完全一致结果")
	}
	all := historyCandidates(first)
	if len(all) != 1 {
		t.Fatalf("候选数 = %d, want 1", len(all))
	}
	if got := all[0].GetProb().GetProbabilityParameterVersion(); got != "weighted-hit-v2-calibrated-20261225" {
		t.Fatalf("parameter_version = %q, want 配置身份", got)
	}
	if got := first.GetBasis().GetProbabilityParameterVersion(); got != "weighted-hit-v2-calibrated-20261225" {
		t.Fatalf("AuditBasis.parameter_version = %q, want 配置身份", got)
	}

	explicitV1 := historyProbabilityRequest()
	explicitV1.ProbabilityAlgorithmVersion = "weighted-hit-v1"
	legacy, err := svc.EstimateProb(context.Background(), explicitV1)
	if err != nil {
		t.Fatalf("EstimateProb(explicit v1): %v", err)
	}
	legacyCandidates := historyCandidates(legacy)
	if len(legacyCandidates) != 1 ||
		!closeTo(legacyCandidates[0].GetProb().GetProbability(), 0.95) ||
		legacyCandidates[0].GetProb().GetProbabilityAlgorithmVersion() != "" ||
		legacyCandidates[0].GetProb().GetProbabilityParameterVersion() != "" ||
		legacy.GetBasis().GetProbabilityParameterVersion() != "" {
		t.Fatalf("显式旧算法路径错误: %+v", legacyCandidates)
	}

	invalid := historyProbabilityRequest()
	invalid.ProbabilityAlgorithmVersion = "weighted-hit-v999"
	if _, err := svc.EstimateProb(context.Background(), invalid); kerrors.Reason(err) != "INVALID_QUERY" {
		t.Fatalf("未知算法版本 reason = %q, want INVALID_QUERY", kerrors.Reason(err))
	}
}

func TestService_EstimateProb_V2CanBeDefaultedByVersionedConfig(t *testing.T) {
	key := biz.GroupKey{UniversityCode: "U1", MajorGroup: "(203)"}
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{{
			UniversityCode: "U1",
			MajorGroup:     "(203)",
			SubjectReq:     []string{"首选物理，再选不限"},
		}},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			key: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{
		ProbabilityAlgorithmVersion: probabilityAlgorithmV2,
		ProbabilityParameterVersion: "weighted-hit-v2-pilot",
	})
	reply, err := svc.EstimateProb(context.Background(), historyProbabilityRequest())
	if err != nil {
		t.Fatalf("EstimateProb(config v2): %v", err)
	}
	candidates := historyCandidates(reply)
	if len(candidates) != 1 {
		t.Fatalf("候选数 = %d, want 1", len(candidates))
	}
	prob := candidates[0].GetProb()
	if prob.GetProbabilityAlgorithmVersion() != probabilityAlgorithmV2 ||
		prob.GetProbabilityParameterVersion() != "weighted-hit-v2-pilot" ||
		!closeTo(prob.GetProbability(), 0.99) {
		t.Fatalf("配置默认 v2 未生效: %+v", prob)
	}
	if reply.GetBasis().GetProbabilityAlgorithmVersion() != probabilityAlgorithmV2 ||
		reply.GetBasis().GetProbabilityParameterVersion() != "weighted-hit-v2-pilot" {
		t.Fatalf("AuditBasis 未记录配置版本: %+v", reply.GetBasis())
	}
}

func TestService_EstimateProb_V2UsesExplicitParameterVersion(t *testing.T) {
	key := biz.GroupKey{UniversityCode: "U1", MajorGroup: "(203)"}
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{{
			UniversityCode: "U1",
			MajorGroup:     "(203)",
			SubjectReq:     []string{"首选物理，再选不限"},
		}},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			key: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{
		ProbabilityAlgorithmVersion: "weighted-hit-v1",
		ProbabilityParameterVersion: "server-default-v2",
	})
	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2
	request.ProbabilityParameterVersion = "weighted-hit-v2-release-r1"

	_, err := svc.EstimateProb(context.Background(), request)
	if err == nil {
		t.Fatal("mismatched parameter version must fail closed")
	}
	if got := kerrors.Reason(err); got != "INVALID_QUERY" {
		t.Fatalf("mismatched parameter reason = %q, want INVALID_QUERY", got)
	}

	request.ProbabilityParameterVersion = "server-default-v2"
	reply, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb(v2 matching parameter): %v", err)
	}
	candidates := historyCandidates(reply)
	if len(candidates) != 1 {
		t.Fatalf("候选数 = %d, want 1", len(candidates))
	}
	if got := candidates[0].GetProb().GetProbabilityParameterVersion(); got != "server-default-v2" {
		t.Fatalf("parameter_version = %q, want configured identity", got)
	}
	if got := reply.GetBasis().GetProbabilityParameterVersion(); got != "server-default-v2" {
		t.Fatalf("AuditBasis.parameter_version = %q, want configured identity", got)
	}

	legacyRequest := historyProbabilityRequest()
	legacyRequest.ProbabilityAlgorithmVersion = "weighted-hit-v1"
	legacyRequest.ProbabilityParameterVersion = "ignored-for-v1"
	if _, err := svc.EstimateProb(context.Background(), legacyRequest); err == nil {
		t.Fatal("v1 must reject a non-empty parameter version")
	}
}

func TestService_EstimateProb_V2ReportsMalformedPlanNoteRisk(t *testing.T) {
	key := biz.GroupKey{UniversityCode: "U1", MajorGroup: "(203)"}
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{{
			UniversityCode: "U1",
			MajorGroup:     "(203)",
			SubjectReq:     []string{"首选物理，再选不限"},
			Majors: []biz.MajorDetail{{
				MajorCode: "080901",
				MajorName: "计算机科学与技术",
				MajorNote: "（卓越班",
			}},
		}},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			key: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{})
	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2
	request.ProbabilityParameterVersion = "weighted-hit-v2-defaults"

	reply, err := svc.EstimateProb(context.Background(), request)
	if err != nil {
		t.Fatalf("EstimateProb: %v", err)
	}
	candidates := historyCandidates(reply)
	if len(candidates) != 1 {
		t.Fatalf("候选数 = %d, want 1", len(candidates))
	}
	risks := candidates[0].GetProb().GetDataQualityRisks()
	found := false
	for _, risk := range risks {
		if risk == "PLAN_NOTE_ANOMALY" {
			found = true
			break
		}
	}
	if !found {
		t.Fatalf("data_quality_risks = %v, want PLAN_NOTE_ANOMALY", risks)
	}
}

func newHistoryProbabilityBufconnClient(
	t *testing.T,
	svc *Service,
) algov1.AlgoClient {
	t.Helper()
	lis := bufconn.Listen(1024 * 1024)
	server := kgrpc.NewServer(kgrpc.Timeout(30 * time.Second))
	algov1.RegisterAlgoServer(server, svc)
	done := make(chan error, 1)
	go func() { done <- server.Serve(lis) }()
	t.Cleanup(func() {
		server.Server.Stop()
		if err := server.Stop(context.Background()); err != nil {
			t.Errorf("停止 bufconn 服务: %v", err)
		}
		_ = lis.Close()
		select {
		case err := <-done:
			if err != nil && !errors.Is(err, grpc.ErrServerStopped) {
				t.Errorf("bufconn Serve: %v", err)
			}
		case <-time.After(5 * time.Second):
			t.Error("bufconn Serve 未按时退出")
		}
	})

	conn, err := grpc.NewClient(
		"passthrough:///history-probability-bufnet",
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithContextDialer(func(ctx context.Context, _ string) (net.Conn, error) {
			return lis.DialContext(ctx)
		}),
	)
	if err != nil {
		t.Fatalf("创建 bufconn 客户端: %v", err)
	}
	t.Cleanup(func() {
		if err := conn.Close(); err != nil {
			t.Errorf("关闭 bufconn 客户端: %v", err)
		}
	})
	return algov1.NewAlgoClient(conn)
}

func TestService_PublicRPC_V2EvidenceAndGatesRoundTrip(t *testing.T) {
	admission := &historyProbabilityAdmissionRepo{
		candidates: []biz.Candidate{
			{UniversityCode: "SINGLE_YEAR", MajorGroup: "(101)", SubjectReq: []string{"首选物理，再选不限"}},
			{UniversityCode: "THREE_YEARS", MajorGroup: "(101)", SubjectReq: []string{"首选物理，再选不限"}},
		},
		history: map[biz.GroupKey][]biz.AdmissionRecord{
			{UniversityCode: "SINGLE_YEAR", MajorGroup: "(101)"}: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			},
			{UniversityCode: "THREE_YEARS", MajorGroup: "(101)"}: {
				{Year: 2024, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
				{Year: 2023, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
				{Year: 2022, GroupMinRank: 550, TotalCount: 1000, MappingMethod: "EXACT_CODE", MappingConfidence: 1},
			},
		},
	}
	svc := newHistoryProbabilityService(admission, &conf.Algo{})
	client := newHistoryProbabilityBufconnClient(t, svc)
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	request := historyProbabilityRequest()
	request.ProbabilityAlgorithmVersion = probabilityAlgorithmV2
	estimate, err := client.EstimateProb(ctx, request)
	if err != nil {
		t.Fatalf("公共 RPC EstimateProb: %v", err)
	}
	candidates := historyCandidates(estimate)
	if len(candidates) != 2 {
		t.Fatalf("EstimateProb 候选数 = %d, want 2", len(candidates))
	}
	checked, err := client.CheckConstraints(ctx, &algov1.CheckConstraintsRequest{
		Candidates: candidates,
		Subjects:   request.GetSubjects(),
		Category:   request.GetCategory(),
	})
	if err != nil {
		t.Fatalf("公共 RPC CheckConstraints: %v", err)
	}
	if len(checked.GetKept()) != len(candidates) {
		t.Fatalf("CheckConstraints 丢失候选: kept=%d want=%d", len(checked.GetKept()), len(candidates))
	}
	for i := range candidates {
		if !proto.Equal(checked.GetKept()[i], candidates[i]) {
			t.Fatalf("CheckConstraints 未保留 v2 概率依据与版本字段: %v", checked.GetKept()[i].GetProb())
		}
	}

	optimized, err := client.OptimizeWishlist(ctx, &algov1.OptimizeWishlistRequest{
		Candidates: candidates,
		Profile:    &algov1.UserProfile{RiskAppetite: "balanced"},
	})
	if err != nil {
		t.Fatalf("公共 RPC OptimizeWishlist: %v", err)
	}
	if optimized.GetWishlist().GetReport().GetSafeCount() != 1 {
		t.Fatalf(
			"公共 RPC 优化器把受阻候选计入稳拿保底: %+v",
			optimized.GetWishlist().GetReport(),
		)
	}

	draftGroups := make([]*algov1.DraftGroupRiskInput, 0, len(candidates))
	for _, candidate := range candidates {
		prob := candidate.GetProb()
		draftGroups = append(draftGroups, &algov1.DraftGroupRiskInput{
			UniversityCode:              candidate.GetCandidate().GetUniversityCode(),
			MajorGroup:                  candidate.GetCandidate().GetMajorGroup(),
			Probability:                 prob.GetProbability(),
			Category:                    prob.GetCategory(),
			ProbabilityAlgorithmVersion: prob.GetProbabilityAlgorithmVersion(),
			StrategyTierGate:            prob.GetStrategyTierGate(),
		})
	}
	summary, err := client.SummarizeWishlistDraft(ctx, &algov1.SummarizeWishlistDraftRequest{
		ReleaseId: request.GetReleaseId(),
		Groups:    draftGroups,
	})
	if err != nil {
		t.Fatalf("公共 RPC SummarizeWishlistDraft: %v", err)
	}
	if summary.GetSummary().GetStableCount() != 1 ||
		summary.GetSummary().GetSafeTierCount() != 1 ||
		summary.GetSummary().GetSafeGuardCount() != 1 {
		t.Fatalf("公共 RPC 草稿摘要门禁错误: %+v", summary.GetSummary())
	}
}

func TestService_UnknownProbabilityVersionFailsClosedInOptimizeAndDraft(t *testing.T) {
	svc := newHistoryProbabilityService(
		&historyProbabilityAdmissionRepo{},
		&conf.Algo{},
	)
	candidate := probabilityCandidate("UNKNOWN", "保", 0.99, "weighted-hit-v999", false)
	if _, err := svc.OptimizeWishlist(
		context.Background(),
		&algov1.OptimizeWishlistRequest{Candidates: []*algov1.CandidateWithProb{candidate}},
	); kerrors.Reason(err) != "INVALID_CANDIDATE" {
		t.Fatalf("OptimizeWishlist 未知版本 reason = %q, want INVALID_CANDIDATE", kerrors.Reason(err))
	}

	if _, err := svc.SummarizeWishlistDraft(
		context.Background(),
		&algov1.SummarizeWishlistDraftRequest{
			ReleaseId: "rel-history-probability",
			Groups: []*algov1.DraftGroupRiskInput{{
				UniversityCode:              "UNKNOWN",
				MajorGroup:                  "(101)",
				Probability:                 0.99,
				Category:                    "保",
				ProbabilityAlgorithmVersion: "weighted-hit-v999",
			}},
		},
	); kerrors.Reason(err) != "INVALID_CANDIDATE" {
		t.Fatalf("SummarizeWishlistDraft 未知版本 reason = %q, want INVALID_CANDIDATE", kerrors.Reason(err))
	}
}
