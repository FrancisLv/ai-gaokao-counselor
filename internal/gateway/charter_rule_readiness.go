package gateway

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"sort"
	"strings"
)

const (
	charterRuleReviewStageCompletion = "REVIEW_COMPLETION"
	charterRuleReviewStageApproval   = "RULE_SET_APPROVAL"

	charterRuleBlockerSeverity = "BLOCKER"
)

type CharterRuleExtractionReadiness struct {
	ContractVersion   string                     `json:"contract_version"`
	Legacy            bool                       `json:"legacy"`
	RevisionID        string                     `json:"revision_id"`
	CanCompleteReview bool                       `json:"can_complete_review"`
	CanApproveRuleSet bool                       `json:"can_approve_rule_set"`
	ReviewSnapshot    string                     `json:"review_snapshot"`
	Coverage          *CharterRuleReviewCoverage `json:"coverage"`
	Blockers          []CharterRuleReviewBlocker `json:"blockers"`
}

type charterRuleReadinessFacts struct {
	ContractVersion           string
	RevisionID                string
	CurrentRevision           bool
	Units                     []CharterRuleReviewSourceUnit
	Advisories                []CharterEligibilityAdvisory
	GlobalHealthPrerequisites []CharterGlobalHealthPrerequisite
	Coverage                  *CharterRuleReviewCoverage
	Jobs                      []RuleReextractionJob
	ParseQuality              CharterParseQuality
	EvidenceBlockers          []CharterRuleReviewBlocker
	ReviewStatus              string
	ReviewAttestation         *charterReviewAttestation
	Candidates                []CharterRuleReviewCandidate
	SourceSnapshotSHA256      string
	EvidenceSetSHA256         string
	SelectedProvinces         []string
	AvailableProvinces        []string
	ApprovalRequested         bool
	ExtractionVersion         string
	PromptKey                 string
	PromptVersion             string
	SchemaKey                 string
	SchemaVersion             string
	OpenResolutionCases       int
	PublicationSuspended      bool
}

type charterReviewAttestation struct {
	AttestationID        string
	RevisionID           string
	SourceSnapshotSHA256 string
	UnitSnapshotSHA256   string
	CoverageLedgerSHA256 string
	EvidenceSetSHA256    string
	ReviewSnapshotSHA256 string
}

func evaluateCharterRuleReadiness(
	facts charterRuleReadinessFacts,
) CharterRuleExtractionReadiness {
	readiness := CharterRuleExtractionReadiness{
		ContractVersion: facts.ContractVersion,
		Legacy:          facts.ContractVersion != "SOURCE_UNIT_COVERAGE_V1",
		RevisionID:      facts.RevisionID,
		Coverage:        facts.Coverage,
		Blockers:        []CharterRuleReviewBlocker{},
	}
	if readiness.Legacy {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"EXTRACTION_LEGACY_READ_ONLY",
				"历史抽取批次只读，只能追溯，不能完成新版审核或批准规则集。",
				charterRuleReviewStageCompletion,
				"",
				"",
			),
		)
	}
	if !readiness.Legacy {
		if !facts.CurrentRevision {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"EVIDENCE_REVIEW_STALE",
					"章程已有新的当前修订版，旧审核证据只能追溯。",
					charterRuleReviewStageCompletion,
					"",
					"",
				),
			)
		}
		if len(facts.Units) == 0 {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"COVERAGE_UNIT_SET_EMPTY",
					"新抽取批次没有规则来源单元，不能证明抽取完整。",
					charterRuleReviewStageCompletion,
					"",
					"",
				),
			)
		}
		if facts.Coverage == nil {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"COVERAGE_LEDGER_MISSING",
					"新抽取批次缺少来源单元覆盖账本。",
					charterRuleReviewStageCompletion,
					"",
					"",
				),
			)
		}
	}
	parseQualitySnapshot := charterParseQualitySnapshotHash(
		facts.ParseQuality,
	)
	if facts.Coverage != nil {
		readiness.ReviewSnapshot = charterReviewSnapshotHashWithQuality(
			facts.RevisionID,
			facts.Coverage.SourceSnapshotSHA256,
			facts.Coverage.UnitSnapshotSHA256,
			facts.Coverage.LedgerSHA256,
			facts.EvidenceSetSHA256,
			parseQualitySnapshot,
		)
		if !readiness.Legacy &&
			facts.Coverage.SourceSnapshotSHA256 !=
				facts.SourceSnapshotSHA256 {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"RULE_SET_SOURCE_SNAPSHOT_MISMATCH",
					"覆盖账本与抽取批次的来源快照不一致。",
					charterRuleReviewStageCompletion,
					"",
					"",
				),
			)
		}
	}
	for _, unit := range facts.Units {
		if unit.Disposition == "" {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"COVERAGE_UNRESOLVED_UNITS",
					"仍有规则来源单元未处置，不能完成抽取审核。",
					charterRuleReviewStageCompletion,
					"",
					unit.UnitID,
				),
			)
			if unit.HardCue {
				readiness.Blockers = append(
					readiness.Blockers,
					charterReadinessBlocker(
						"COVERAGE_HARD_CUE_UNRESOLVED",
						"硬提示来源单元尚未闭合，不能完成抽取审核。",
						charterRuleReviewStageCompletion,
						"",
						unit.UnitID,
					),
				)
			}
			continue
		}
		switch unit.Disposition {
		case "UNSUPPORTED":
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"COVERAGE_UNSUPPORTED_UNITS",
					"来源单元仍处于无法结构化的人工异常状态。",
					charterRuleReviewStageCompletion,
					"",
					unit.UnitID,
				),
			)
		case "NO_RULE_EXPLAINED":
			if unit.DispositionRationale == "" {
				readiness.Blockers = append(
					readiness.Blockers,
					charterReadinessBlocker(
						"COVERAGE_NO_RULE_RATIONALE_MISSING",
						"“无需规则”判定缺少具名理由。",
						charterRuleReviewStageCompletion,
						"",
						unit.UnitID,
					),
				)
			}
		}
	}
	globalHealthByUnit := map[string]int{}
	for _, prerequisite := range facts.GlobalHealthPrerequisites {
		unitIDs := prerequisite.SourceUnitIDs
		if len(unitIDs) == 0 && prerequisite.SourceUnitID != "" {
			unitIDs = []string{prerequisite.SourceUnitID}
		}
		for _, unitID := range unitIDs {
			globalHealthByUnit[unitID]++
		}
		stage := charterRuleReviewStageCompletion
		switch prerequisite.ReviewStatus {
		case "PENDING_REVIEW":
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"GLOBAL_HEALTH_PREREQUISITE_REVIEW_REQUIRED",
					"全局健康前置条款尚未唯一匹配已审核共享政策，需要人工复核。",
					stage,
					"",
					prerequisite.SourceUnitID,
				),
			)
		case "REJECTED":
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"GLOBAL_HEALTH_PREREQUISITE_REJECTED",
					"全局健康前置条款已被审核拒绝，不能据此批准规则集。",
					stage,
					"",
					prerequisite.SourceUnitID,
				),
			)
		case "VERIFIED", "APPROVED_SCHOOL_SPECIFIC":
			if prerequisite.DependencyStatus == "STALE" ||
				(prerequisite.RevisionStatus != "" &&
					prerequisite.RevisionStatus != "ACTIVE") {
				readiness.Blockers = append(
					readiness.Blockers,
					charterReadinessBlocker(
						"GLOBAL_HEALTH_PREREQUISITE_POLICY_STALE",
						"全局健康前置条款引用的共享政策修订版已不是当前激活版本，需要重新核验。",
						charterRuleReviewStageApproval,
						"",
						prerequisite.SourceUnitID,
					),
				)
			}
		}
	}
	for _, unit := range facts.Units {
		if unit.Disposition == "GLOBAL_HEALTH_PREREQUISITE" &&
			globalHealthByUnit[unit.UnitID] == 0 {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"GLOBAL_HEALTH_PREREQUISITE_MISSING",
					"来源单元被判定为全局健康前置条款，但没有形成可审计条款对象。",
					charterRuleReviewStageCompletion,
					"",
					unit.UnitID,
				),
			)
		}
	}
	advisoriesByUnit := map[string]int{}
	for _, advisory := range facts.Advisories {
		advisoriesByUnit[advisory.SourceUnitID]++
		if advisory.PolicyReferenceErrorCode ==
			sharedPolicyRevisionStaleCode &&
			advisory.ReviewStatus != "IGNORED" &&
			advisory.ReviewStatus != "REJECTED" {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"ADVISORY_POLICY_REFERENCE_STALE",
					advisory.PolicyReferenceError,
					charterRuleReviewStageApproval,
					"",
					advisory.SourceUnitID,
				),
			)
		}
		if advisory.ReviewStatus == "PENDING" {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"ADVISORY_REVIEW_PENDING",
					"资格风险提醒尚未完成审核，不能完成抽取审核。",
					charterRuleReviewStageCompletion,
					"",
					advisory.SourceUnitID,
				),
			)
			if advisory.PolicyReferenceError != "" &&
				advisory.PolicyReferenceErrorCode !=
					sharedPolicyRevisionStaleCode {
				readiness.Blockers = append(
					readiness.Blockers,
					charterReadinessBlocker(
						"ADVISORY_POLICY_REFERENCE_UNRESOLVED",
						advisory.PolicyReferenceError,
						charterRuleReviewStageCompletion,
						"",
						advisory.SourceUnitID,
					),
				)
			}
		}
	}
	for _, unit := range facts.Units {
		if unit.Disposition == "ADVISORY" &&
			advisoriesByUnit[unit.UnitID] == 0 {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"ADVISORY_EXTRACTION_MISSING",
					"来源单元被判定为提醒，但没有形成可审核的资格风险提醒。",
					charterRuleReviewStageCompletion,
					"",
					unit.UnitID,
				),
			)
		}
	}
	if facts.Coverage != nil &&
		charterCoverageAccountingMismatch(facts.Units, *facts.Coverage) {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"COVERAGE_ACCOUNTING_MISMATCH",
				"覆盖汇总与来源单元明细不一致，不能信任当前覆盖统计。",
				charterRuleReviewStageCompletion,
				"",
				"",
			),
		)
	}
	unresolvedJobs, unresolvedJobUnits :=
		unresolvedCharterReextractionJobs(facts.Jobs)
	if unresolvedJobs {
		sourceUnitID := ""
		if len(unresolvedJobUnits) > 0 {
			sourceUnitID = unresolvedJobUnits[0]
		}
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"REEXTRACTION_JOB_INCOMPLETE",
				"仍有失败或未完成的重新抽取任务。",
				charterRuleReviewStageCompletion,
				"",
				sourceUnitID,
			),
		)
	}
	if facts.ParseQuality.BlockingForCompletion {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"PARSE_QUALITY_BLOCKING",
				"解析质量存在完成审核阻断，请先处理诊断或重新解析。",
				charterRuleReviewStageCompletion,
				"",
				"",
			),
		)
	}
	for _, blocker := range facts.EvidenceBlockers {
		blocker.Stage = charterRuleReviewStageCompletion
		blocker.Severity = charterRuleBlockerSeverity
		readiness.Blockers = append(readiness.Blockers, blocker)
	}
	if facts.OpenResolutionCases > 0 {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"ADVISORY_RESOLUTION_INCOMPLETE",
				"仍有资格提醒处置事项未完成或尚未复核。",
				charterRuleReviewStageCompletion,
				"",
				"",
			),
		)
	}
	if facts.PublicationSuspended {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"CHARTER_PUBLICATION_SUSPENDED",
				"该章程已由审核员暂停发布，恢复前不能批准规则集。",
				charterRuleReviewStageApproval,
				"",
				"",
			),
		)
	}
	if facts.ReviewStatus != "COMPLETED" {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"EXTRACTION_REVIEW_NOT_COMPLETED",
				"抽取审核尚未完成具名签署，不能批准章程规则集。",
				charterRuleReviewStageApproval,
				"",
				"",
			),
		)
	} else if facts.ReviewAttestation == nil {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"EVIDENCE_REVIEW_NOT_ATTESTED",
				"抽取审核尚未形成当前证据快照的具名签署。",
				charterRuleReviewStageApproval,
				"",
				"",
			),
		)
	} else if facts.Coverage != nil &&
		(facts.ReviewAttestation.RevisionID != facts.RevisionID ||
			facts.ReviewAttestation.SourceSnapshotSHA256 !=
				facts.Coverage.SourceSnapshotSHA256 ||
			facts.ReviewAttestation.UnitSnapshotSHA256 !=
				facts.Coverage.UnitSnapshotSHA256 ||
			facts.ReviewAttestation.CoverageLedgerSHA256 !=
				facts.Coverage.LedgerSHA256 ||
			facts.ReviewAttestation.EvidenceSetSHA256 !=
				facts.EvidenceSetSHA256 ||
			facts.ReviewAttestation.ReviewSnapshotSHA256 !=
				readiness.ReviewSnapshot) {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"EVIDENCE_REVIEW_STALE",
				"来源、来源单元、覆盖账本、证据集或解析质量已变化，审核快照失效。",
				charterRuleReviewStageApproval,
				"",
				"",
			),
		)
	}
	if facts.ApprovalRequested {
		if len(facts.SelectedProvinces) == 0 {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"RULE_SET_PROVINCES_REQUIRED",
					"批准章程规则集前必须显式选择省份范围。",
					charterRuleReviewStageApproval,
					"",
					"",
				),
			)
		}
		available := make(map[string]bool, len(facts.AvailableProvinces))
		for _, province := range facts.AvailableProvinces {
			available[province] = true
		}
		if len(available) > 0 {
			for _, province := range facts.SelectedProvinces {
				if available[province] {
					continue
				}
				readiness.Blockers = append(
					readiness.Blockers,
					charterReadinessBlocker(
						"RULE_SET_PROVINCE_UNAVAILABLE",
						"所选省份不在当前学校当年招生计划中。",
						charterRuleReviewStageApproval,
						"",
						"",
					),
				)
			}
		}
	}
	hardRuleCount := 0
	for _, candidate := range facts.Candidates {
		if candidate.ClauseClassification != "HARD_REQUIREMENT" ||
			candidate.ReviewStatus == "REJECTED" ||
			!candidate.SemanticRepresentative {
			continue
		}
		hardRuleCount++
		if candidate.CompileStatus != "PENDING" &&
			candidate.CompileStatus != "VALID" {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"RULE_NOT_COMPILABLE",
					"待批准硬规则尚未通过确定性编译。",
					charterRuleReviewStageApproval,
					candidate.CandidateID,
					"",
				),
			)
		}
		if candidate.RequiresManualReview {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"RULE_MANUAL_REVIEW_REQUIRED",
					"待批准硬规则仍标记为需要人工处理。",
					charterRuleReviewStageApproval,
					candidate.CandidateID,
					"",
				),
			)
		}
		if strings.TrimSpace(candidate.RuleTemplateID) == "" {
			readiness.Blockers = append(
				readiness.Blockers,
				charterReadinessBlocker(
					"RULE_NOT_COMPILABLE",
					"待批准硬规则缺少确定性规则模板。",
					charterRuleReviewStageApproval,
					candidate.CandidateID,
					"",
				),
			)
		}
	}
	if hardRuleCount == 0 {
		readiness.Blockers = append(
			readiness.Blockers,
			charterReadinessBlocker(
				"NO_APPROVABLE_HARD_RULES",
				"当前章程没有可批准的有效硬规则。",
				charterRuleReviewStageApproval,
				"",
				"",
			),
		)
	}
	readiness.Blockers = dedupeCharterReviewBlockers(readiness.Blockers)
	readiness.CanCompleteReview = !hasCharterReviewBlockerAtStage(
		readiness.Blockers,
		charterRuleReviewStageCompletion,
	)
	readiness.CanApproveRuleSet = readiness.CanCompleteReview &&
		!hasCharterReviewBlockerAtStage(
			readiness.Blockers,
			charterRuleReviewStageApproval,
		)
	return readiness
}

// Jobs are supplied in chronological order. A later successful job for the
// same source unit supersedes an earlier failed or interrupted attempt.
func unresolvedCharterReextractionJobs(
	jobs []RuleReextractionJob,
) (bool, []string) {
	latestByUnit := make(map[string]bool)
	unscopedUnresolved := false
	for _, job := range jobs {
		incomplete := job.Status != "SUCCEEDED"
		if len(job.RequestedUnitIDs) == 0 {
			unscopedUnresolved = incomplete
			continue
		}
		for _, rawUnitID := range job.RequestedUnitIDs {
			unitID := strings.TrimSpace(rawUnitID)
			if unitID == "" {
				continue
			}
			latestByUnit[unitID] = incomplete
		}
	}
	unresolvedUnits := make([]string, 0, len(latestByUnit))
	for unitID, incomplete := range latestByUnit {
		if incomplete {
			unresolvedUnits = append(unresolvedUnits, unitID)
		}
	}
	sort.Strings(unresolvedUnits)
	return unscopedUnresolved || len(unresolvedUnits) > 0,
		unresolvedUnits
}

type canonicalReviewSnapshotWithQuality struct {
	RevisionID                 string `json:"revision_id"`
	SourceSnapshotSHA256       string `json:"source_snapshot_sha256"`
	UnitSnapshotSHA256         string `json:"unit_snapshot_sha256"`
	CoverageLedgerSHA256       string `json:"coverage_ledger_sha256"`
	EvidenceSetSHA256          string `json:"evidence_set_sha256"`
	ParseQualitySnapshotSHA256 string `json:"parse_quality_snapshot_sha256"`
}

func charterReviewSnapshotHashWithQuality(
	revisionID string,
	sourceSnapshotSHA256 string,
	unitSnapshotSHA256 string,
	coverageLedgerSHA256 string,
	evidenceSetSHA256 string,
	parseQualitySnapshotSHA256 string,
) string {
	encoded, _ := json.Marshal(canonicalReviewSnapshotWithQuality{
		RevisionID:                 revisionID,
		SourceSnapshotSHA256:       sourceSnapshotSHA256,
		UnitSnapshotSHA256:         unitSnapshotSHA256,
		CoverageLedgerSHA256:       coverageLedgerSHA256,
		EvidenceSetSHA256:          evidenceSetSHA256,
		ParseQualitySnapshotSHA256: parseQualitySnapshotSHA256,
	})
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:])
}

func charterParseQualitySnapshotHash(quality CharterParseQuality) string {
	encoded, _ := json.Marshal(quality)
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:])
}

type canonicalApprovalSnapshot struct {
	RevisionID         string                    `json:"revision_id"`
	ExtractionContract string                    `json:"extraction_contract_version"`
	ExtractionVersion  string                    `json:"extraction_version"`
	PromptKey          string                    `json:"prompt_key"`
	PromptVersion      string                    `json:"prompt_version"`
	SchemaKey          string                    `json:"schema_key"`
	SchemaVersion      string                    `json:"schema_version"`
	UnitizationVersion string                    `json:"unitization_version"`
	HardCueVersion     string                    `json:"hard_cue_inventory_version"`
	Coverage           CharterRuleReviewCoverage `json:"coverage"`
	EvidenceSetSHA256  string                    `json:"evidence_set_sha256"`
	ParseQualitySHA256 string                    `json:"parse_quality_snapshot_sha256"`
	ScopeDependencies  []string                  `json:"scope_dependency_sha256"`
	RulesSHA256        string                    `json:"rules_sha256"`
	AdvisoriesSHA256   string                    `json:"advisories_sha256"`
	SelectedProvinces  []string                  `json:"selected_provinces"`
}

func charterApprovalSnapshotHash(
	facts charterRuleReadinessFacts,
	scopeDependencies []string,
	rulesSHA256 string,
	advisoriesSHA256 string,
	selectedProvinces []string,
) string {
	coverage := CharterRuleReviewCoverage{}
	if facts.Coverage != nil {
		coverage = *facts.Coverage
	}
	dependencies := append([]string(nil), scopeDependencies...)
	sort.Strings(dependencies)
	encoded, _ := json.Marshal(canonicalApprovalSnapshot{
		RevisionID:         facts.RevisionID,
		ExtractionContract: facts.ContractVersion,
		ExtractionVersion:  facts.ExtractionVersion,
		PromptKey:          facts.PromptKey,
		PromptVersion:      facts.PromptVersion,
		SchemaKey:          facts.SchemaKey,
		SchemaVersion:      facts.SchemaVersion,
		UnitizationVersion: coverage.UnitizationVersion,
		HardCueVersion:     coverage.HardCueInventoryVersion,
		Coverage:           coverage,
		EvidenceSetSHA256:  facts.EvidenceSetSHA256,
		ParseQualitySHA256: charterParseQualitySnapshotHash(
			facts.ParseQuality,
		),
		ScopeDependencies: dependencies,
		RulesSHA256:       rulesSHA256,
		AdvisoriesSHA256:  advisoriesSHA256,
		SelectedProvinces: normalizedRuleSetProvinces(selectedProvinces),
	})
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:])
}

func charterScopeDependencySHA256(raw json.RawMessage) string {
	var scope struct {
		DependencySHA256 string `json:"dependency_sha256"`
	}
	if json.Unmarshal(raw, &scope) != nil {
		return ""
	}
	return strings.TrimSpace(scope.DependencySHA256)
}

func charterScopeDependencies(
	facts charterRuleReadinessFacts,
) []string {
	dependencies := []string{}
	for _, candidate := range facts.Candidates {
		if candidate.ClauseClassification != "HARD_REQUIREMENT" ||
			candidate.ReviewStatus == "REJECTED" ||
			!candidate.SemanticRepresentative {
			continue
		}
		if dependency := charterScopeDependencySHA256(
			candidate.ScopeCompilation,
		); dependency != "" {
			dependencies = append(dependencies, dependency)
		}
	}
	sort.Strings(dependencies)
	return dependencies
}

func charterCoverageAccountingMismatch(
	units []CharterRuleReviewSourceUnit,
	coverage CharterRuleReviewCoverage,
) bool {
	counts := map[string]int{}
	disposedUnits := 0
	hardCueUnits := 0
	unresolvedZeroCandidateUnits := 0
	for _, unit := range units {
		if unit.HardCue {
			hardCueUnits++
		}
		if unit.Disposition == "" {
			if len(unit.CandidateIDs) == 0 {
				unresolvedZeroCandidateUnits++
			}
			continue
		}
		counts[unit.Disposition]++
		disposedUnits++
	}
	totalUnits := len(units)
	return coverage.TotalUnits != totalUnits ||
		coverage.HardCueUnits != hardCueUnits ||
		coverage.DisposedUnits != disposedUnits ||
		coverage.UnresolvedUnits != totalUnits-disposedUnits ||
		coverage.UnresolvedZeroCandidateUnits !=
			unresolvedZeroCandidateUnits ||
		coverage.RuleUnits != counts["RULE"] ||
		coverage.AdvisoryUnits != counts["ADVISORY"] ||
		coverage.NotRelevantUnits != counts["NOT_RELEVANT"] ||
		coverage.OutOfV1ScopeUnits != counts["OUT_OF_V1_SCOPE"] ||
		coverage.UnsupportedUnits != counts["UNSUPPORTED"] ||
		coverage.NoRuleExplainedUnits != counts["NO_RULE_EXPLAINED"] ||
		coverage.ManualExclusionUnits != counts["MANUAL_EXCLUSION"] ||
		coverage.GlobalHealthPrerequisiteUnits !=
			counts["GLOBAL_HEALTH_PREREQUISITE"]
}

func charterReadinessBlocker(
	code string,
	message string,
	stage string,
	candidateID string,
	sourceUnitID string,
) CharterRuleReviewBlocker {
	blocker := charterRuleReviewBlocker(
		code,
		message,
		candidateID,
		sourceUnitID,
	)
	blocker.Stage = stage
	blocker.Severity = charterRuleBlockerSeverity
	return blocker
}

func hasCharterReviewBlockerAtStage(
	blockers []CharterRuleReviewBlocker,
	stage string,
) bool {
	for _, blocker := range blockers {
		if blocker.Stage == stage &&
			blocker.Severity == charterRuleBlockerSeverity {
			return true
		}
	}
	return false
}
