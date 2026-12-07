package gateway

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"sort"
	"strings"
	"time"
)

const (
	ruleReviewLaneInformational = "INFORMATIONAL"
	ruleReviewLaneAudit         = "AUDIT"
	ruleReviewLaneAuto          = "AUTO"
	ruleReviewLaneException     = "EXCEPTION"
	ruleReviewLaneSample        = "SAMPLE"

	ruleReviewStatusPrepared = "PREPARED"
	ruleReviewTaskPending    = "PENDING"
	ruleReviewQualityDefault = 0.05
	ruleReviewSampleMinimum  = 20
	ruleReviewTaskBatchSize  = 50

	auditFindingOwnerRuleReviewer   = "RULE_REVIEWER"
	auditFindingOwnerDataGovernance = "DATA_GOVERNANCE"
	auditRiskRuleReview             = "OMISSION_AUDIT_RULE_REVIEW"
	auditRiskDataGovernance         = "OMISSION_AUDIT_DATA_GOVERNANCE"
)

type RuleReviewPlanInput struct {
	BatchID              string
	ReleaseID            string
	SourceSnapshotSHA256 string
	ReviewPolicyVersion  string
	Candidates           []AdminCandidate
}

type RuleReviewPlan struct {
	PlanID                       string
	BatchID                      string
	ReleaseID                    string
	SourceSnapshotSHA256         string
	ReviewPolicyVersion          string
	PlanSHA256                   string
	Revision                     int64
	Status                       string
	CandidateCount               int
	InformationalCount           int
	AutoCount                    int
	AutoEligibleCount            int
	ExceptionCount               int
	AuditFindingCount            int
	AuditUnresolvedCount         int
	SampleCount                  int
	AutoReviewEnabled            bool
	AutoReviewShadowEnabled      bool
	OmissionAuditStatus          string
	PatternFamilyCount           int
	BindingExceptionClusterCount int
	BindingExceptionClusters     []BindingExceptionCluster
	ScopeVerifications           []RuleScopeVerification
	ScopeVerificationCount       int
	ScopeVerificationPending     int
	ScopeVerificationBlocked     int
	Tasks                        []RuleReviewTask
	Readiness                    RuleReleaseReadiness
}

type RuleReviewTask struct {
	TaskID          string
	Lane            string
	RiskReason      string
	RuleType        string
	TaskKey         string
	Status          string
	DecisionReason  string
	ReviewedBy      string
	ReviewedAt      *time.Time
	Sequence        int
	PatternFamilyID string
	Members         []AdminCandidate
}

type RuleCoverageSignoff struct {
	RuleType string
	Scope    string
	Notes    string
}

type RuleReleaseReadiness struct {
	Ready           bool
	Status          string
	BlockingReasons []string
}

type RuleReviewDecision struct {
	TaskID             string
	ExpectedPlanSHA256 string
	Decision           string
	Reason             string
}

type RuleAuditDisposition struct {
	CandidateID        string
	ExpectedPlanSHA256 string
	Disposition        string
	Reason             string
	CoveredCandidateID string
	IdempotencyKey     string
}

type ruleReviewCandidateFingerprint struct {
	CandidateID            string `json:"candidate_id,omitempty"`
	SemanticIdentitySHA256 string `json:"semantic_identity_sha256,omitempty"`
	SourceSHA256           string `json:"source_sha256"`
	ClauseClassification   string `json:"clause_classification"`
	CompileStatus          string `json:"compile_status"`
	CompileReason          string `json:"compile_reason"`
	RequiresManualReview   bool   `json:"requires_manual_review"`
	RuleTemplateID         string `json:"rule_template_id"`
	AuditFindingIndex      int    `json:"audit_finding_index"`
	AuditFindingKind       string `json:"audit_finding_kind"`
	AuditFindingQuote      string `json:"audit_finding_quote"`
	PatternFamilyID        string `json:"pattern_family_id"`
}

type ruleReviewPlanFingerprint struct {
	PlanVersion          string                           `json:"plan_version"`
	BatchID              string                           `json:"batch_id"`
	ReleaseID            string                           `json:"release_id"`
	SourceSnapshotSHA256 string                           `json:"source_snapshot_sha256"`
	ReviewPolicyVersion  string                           `json:"review_policy_version"`
	Candidates           []ruleReviewCandidateFingerprint `json:"candidates"`
}

type ruleReviewRuleMeta struct {
	RuleKey               string          `json:"rule_key"`
	RuleType              string          `json:"rule_type"`
	Scope                 json.RawMessage `json:"scope"`
	RequiredProfileFields json.RawMessage `json:"required_profile_fields"`
	Expression            json.RawMessage `json:"expression"`
}

func buildRuleReviewPlan(input RuleReviewPlanInput) (RuleReviewPlan, error) {
	if strings.TrimSpace(input.BatchID) == "" ||
		strings.TrimSpace(input.ReleaseID) == "" ||
		strings.TrimSpace(input.SourceSnapshotSHA256) == "" ||
		strings.TrimSpace(input.ReviewPolicyVersion) == "" {
		return RuleReviewPlan{}, fmt.Errorf("INVALID_REVIEW_PLAN_INPUT")
	}
	candidates := append([]AdminCandidate(nil), input.Candidates...)
	candidates = semanticRepresentativeCandidates(candidates)
	sort.Slice(candidates, func(i, j int) bool {
		return ruleReviewCandidateStableKey(candidates[i]) <
			ruleReviewCandidateStableKey(candidates[j])
	})
	planSHA, err := ruleReviewPlanSHA(input, candidates)
	if err != nil {
		return RuleReviewPlan{}, err
	}
	plan := RuleReviewPlan{
		PlanID:               "review_" + planSHA[:16],
		BatchID:              input.BatchID,
		ReleaseID:            input.ReleaseID,
		SourceSnapshotSHA256: input.SourceSnapshotSHA256,
		ReviewPolicyVersion:  input.ReviewPolicyVersion,
		PlanSHA256:           planSHA,
		Revision:             1,
		Status:               ruleReviewStatusPrepared,
		CandidateCount:       len(candidates),
		AutoReviewEnabled:    autoReviewPolicyEnabled(input.ReviewPolicyVersion),
		AutoReviewShadowEnabled: autoReviewShadowEnabled(
			input.ReviewPolicyVersion,
		),
	}
	if plan.AutoReviewShadowEnabled {
		plan.AutoEligibleCount = countShadowAutoEligibleCandidates(candidates)
	}
	plan.BindingExceptionClusterCount = countBindingExceptionClusters(candidates)

	groups := map[string]*RuleReviewTask{}
	auditGroups := map[string]*RuleReviewTask{}
	informational := []AdminCandidate{}
	for _, candidate := range candidates {
		if candidate.RequiresManualReview &&
			strings.TrimSpace(candidate.NormalizedRuleJSON) == "" {
			plan.AuditFindingCount++
			findingKind, sourceQuote := auditFindingIdentity(candidate)
			taskKey := auditFindingTaskKey(
				candidate.ChunkID,
				findingKind,
				sourceQuote,
				candidate.CandidateID,
			)
			task, ok := auditGroups[taskKey]
			if !ok {
				riskReason := auditRiskRuleReview
				if auditFindingOwner(findingKind) == auditFindingOwnerDataGovernance {
					riskReason = auditRiskDataGovernance
				}
				task = &RuleReviewTask{
					Lane:       ruleReviewLaneAudit,
					RiskReason: riskReason,
					TaskKey:    taskKey,
					Status:     ruleReviewTaskPending,
				}
				auditGroups[taskKey] = task
			}
			task.Members = append(task.Members, candidate)
			continue
		}
		if candidate.RequiresManualReview {
			plan.ExceptionCount++
			plan.Tasks = append(plan.Tasks, newRuleReviewTask(
				plan.PlanSHA256,
				ruleReviewLaneException,
				candidate.CandidateID,
				"MANUAL_REVIEW_REQUIRED",
				"",
				[]AdminCandidate{candidate},
			))
			continue
		}
		if candidate.ClauseClassification != "HARD_REQUIREMENT" {
			plan.InformationalCount++
			informational = append(informational, candidate)
			continue
		}
		plan.ExceptionCount++
		if candidate.CompileStatus == "INVALID" {
			plan.Tasks = append(plan.Tasks, newRuleReviewTask(
				plan.PlanSHA256,
				ruleReviewLaneException,
				candidate.CandidateID,
				"COMPILE_"+candidate.CompileStatus,
				"",
				[]AdminCandidate{candidate},
			))
			continue
		}
		meta, reason, err := parseRuleReviewRule(candidate.NormalizedRuleJSON)
		if err != nil {
			plan.Tasks = append(plan.Tasks, newRuleReviewTask(
				plan.PlanSHA256,
				ruleReviewLaneException,
				candidate.CandidateID,
				reason,
				"",
				[]AdminCandidate{candidate},
			))
			continue
		}
		patternFamilyID := rulePatternFamilyID(meta)
		groupKey := ruleReviewGroupKey(candidate, meta, patternFamilyID)
		task, ok := groups[groupKey]
		if !ok {
			riskReason := "AUTO_REVIEW_DISABLED"
			if candidate.CompileStatus != "VALID" {
				riskReason = "COMPILE_" + candidate.CompileStatus
			}
			task = &RuleReviewTask{
				Lane:            ruleReviewLaneException,
				RiskReason:      riskReason,
				RuleType:        meta.RuleType,
				TaskKey:         groupKey,
				Status:          ruleReviewTaskPending,
				PatternFamilyID: patternFamilyID,
			}
			groups[groupKey] = task
		} else if candidate.CompileStatus != "VALID" &&
			task.RiskReason == "AUTO_REVIEW_DISABLED" {
			task.RiskReason = "COMPILE_" + candidate.CompileStatus
		}
		task.Members = append(task.Members, candidate)
	}
	for _, task := range groups {
		task.TaskID = ruleReviewTaskID(plan.PlanSHA256, task.TaskKey)
		sort.Slice(task.Members, func(i, j int) bool {
			return task.Members[i].CandidateID < task.Members[j].CandidateID
		})
		plan.Tasks = append(plan.Tasks, *task)
	}
	for _, task := range auditGroups {
		task.TaskID = ruleReviewTaskID(plan.PlanSHA256, task.TaskKey)
		sort.Slice(task.Members, func(i, j int) bool {
			return task.Members[i].CandidateID < task.Members[j].CandidateID
		})
		plan.Tasks = append(plan.Tasks, *task)
	}
	plan.Tasks = append(
		plan.Tasks,
		buildRuleReviewSampleTasks(plan.PlanSHA256, informational)...,
	)
	familyIDs := map[string]bool{}
	for _, task := range plan.Tasks {
		if task.Lane == ruleReviewLaneSample {
			plan.SampleCount += len(task.Members)
		}
		if task.PatternFamilyID != "" {
			familyIDs[task.PatternFamilyID] = true
		}
	}
	plan.PatternFamilyCount = len(familyIDs)
	sort.Slice(plan.Tasks, func(i, j int) bool {
		left := ruleReviewLaneRank(plan.Tasks[i].Lane)
		right := ruleReviewLaneRank(plan.Tasks[j].Lane)
		if left != right {
			return left < right
		}
		return plan.Tasks[i].TaskID < plan.Tasks[j].TaskID
	})
	for index := range plan.Tasks {
		plan.Tasks[index].Sequence = index
	}
	return plan, nil
}

func autoReviewPolicyEnabled(policyVersion string) bool {
	normalized := strings.ToLower(strings.TrimSpace(policyVersion))
	return normalized != "" &&
		!strings.Contains(normalized, "disabled") &&
		!strings.Contains(normalized, "shadow")
}

func autoReviewShadowEnabled(policyVersion string) bool {
	normalized := strings.ToLower(strings.TrimSpace(policyVersion))
	return normalized != "" &&
		!strings.Contains(normalized, "disabled") &&
		strings.Contains(normalized, "shadow")
}

func ruleReviewPlanSHA(
	input RuleReviewPlanInput,
	candidates []AdminCandidate,
) (string, error) {
	fingerprint := ruleReviewPlanFingerprint{
		PlanVersion:          "rule-review-plan-v8",
		BatchID:              input.BatchID,
		ReleaseID:            input.ReleaseID,
		SourceSnapshotSHA256: input.SourceSnapshotSHA256,
		ReviewPolicyVersion:  input.ReviewPolicyVersion,
		Candidates:           make([]ruleReviewCandidateFingerprint, 0, len(candidates)),
	}
	for _, candidate := range candidates {
		patternFamilyID := ""
		if meta, _, err := parseRuleReviewRule(candidate.NormalizedRuleJSON); err == nil {
			patternFamilyID = rulePatternFamilyID(meta)
		}
		fingerprint.Candidates = append(
			fingerprint.Candidates,
			ruleReviewCandidateFingerprint{
				CandidateID:            candidateFingerprintID(candidate),
				SemanticIdentitySHA256: candidate.SemanticIdentitySHA256,
				SourceSHA256:           candidateFingerprintSourceSHA(candidate),
				ClauseClassification:   candidate.ClauseClassification,
				CompileStatus:          candidate.CompileStatus,
				CompileReason:          candidate.CompileReason,
				RequiresManualReview:   candidate.RequiresManualReview,
				RuleTemplateID:         candidate.RuleTemplateID,
				AuditFindingIndex:      candidate.AuditFindingIndex,
				AuditFindingKind:       candidate.AuditFindingKind,
				AuditFindingQuote:      candidate.AuditFindingQuote,
				PatternFamilyID:        patternFamilyID,
			},
		)
	}
	encoded, err := json.Marshal(fingerprint)
	if err != nil {
		return "", err
	}
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:]), nil
}

func semanticRepresentativeCandidates(
	candidates []AdminCandidate,
) []AdminCandidate {
	result := make([]AdminCandidate, 0, len(candidates))
	for _, candidate := range candidates {
		if candidate.SemanticRuleID != "" &&
			candidate.SemanticRepresentativeID != "" &&
			candidate.SemanticRepresentativeID != candidate.CandidateID {
			continue
		}
		result = append(result, candidate)
	}
	return result
}

func ruleReviewCandidateStableKey(candidate AdminCandidate) string {
	if candidate.SemanticIdentitySHA256 != "" {
		return candidate.SemanticIdentitySHA256 + "\x00" +
			candidate.SemanticRuleID
	}
	return candidate.CandidateID
}

func candidateFingerprintID(candidate AdminCandidate) string {
	if candidate.SemanticIdentitySHA256 != "" {
		return ""
	}
	return candidate.CandidateID
}

func candidateFingerprintSourceSHA(candidate AdminCandidate) string {
	if candidate.SemanticIdentitySHA256 != "" {
		return ""
	}
	return candidate.SourceSHA256
}

func parseRuleReviewRule(raw string) (ruleReviewRuleMeta, string, error) {
	var meta ruleReviewRuleMeta
	if strings.TrimSpace(raw) == "" {
		return meta, "NORMALIZED_RULE_MISSING", fmt.Errorf("NORMALIZED_RULE_MISSING")
	}
	if err := json.Unmarshal([]byte(raw), &meta); err != nil {
		return meta, "NORMALIZED_RULE_INVALID", err
	}
	if strings.TrimSpace(meta.RuleKey) == "" ||
		strings.TrimSpace(meta.RuleType) == "" ||
		len(meta.Expression) == 0 {
		return meta, "NORMALIZED_RULE_INCOMPLETE", fmt.Errorf("NORMALIZED_RULE_INCOMPLETE")
	}
	return meta, "", nil
}

func ruleReviewGroupKey(
	candidate AdminCandidate,
	meta ruleReviewRuleMeta,
	patternFamilyID string,
) string {
	if templateID := strings.TrimSpace(candidate.RuleTemplateID); templateID != "" {
		return "template:" + templateID
	}
	if meta.RuleType == "SUBJECT_REQUIREMENT" {
		return "family:" + patternFamilyID
	}
	sum := sha256.Sum256([]byte(strings.Join([]string{
		meta.RuleType,
		meta.RuleKey,
		compactJSON(meta.RequiredProfileFields),
		compactJSON(meta.Expression),
	}, "\x00")))
	return hex.EncodeToString(sum[:])
}

func rulePatternFamilyID(meta ruleReviewRuleMeta) string {
	sum := sha256.Sum256([]byte(strings.Join([]string{
		strings.TrimSpace(meta.RuleType),
		compactJSON(meta.RequiredProfileFields),
		compactJSON(meta.Expression),
	}, "\x00")))
	return "pattern_" + hex.EncodeToString(sum[:])[:24]
}

func auditFindingIdentity(candidate AdminCandidate) (string, string) {
	kind := strings.ToUpper(strings.TrimSpace(candidate.AuditFindingKind))
	quote := strings.TrimSpace(candidate.AuditFindingQuote)
	if kind != "" && quote != "" {
		return kind, quote
	}
	reason := strings.TrimSpace(candidate.CompileReason)
	const prefix = "OMISSION_AUDIT_"
	if !strings.HasPrefix(reason, prefix) {
		return "", ""
	}
	rest := strings.TrimPrefix(reason, prefix)
	kindEnd := strings.Index(rest, ":")
	if kindEnd <= 0 {
		return "", ""
	}
	kind = rest[:kindEnd]
	quoteMarker := " | 原文："
	if quoteStart := strings.Index(rest, quoteMarker); quoteStart >= 0 {
		quote = strings.TrimSpace(rest[quoteStart+len(quoteMarker):])
	}
	return kind, quote
}

func auditFindingOwner(kind string) string {
	switch strings.ToUpper(strings.TrimSpace(kind)) {
	case "UNSUPPORTED_FACT", "AMBIGUOUS_MAPPING":
		return auditFindingOwnerDataGovernance
	default:
		return auditFindingOwnerRuleReviewer
	}
}

func auditFindingTaskKey(chunkID, kind, sourceQuote, candidateID string) string {
	normalizedChunk := strings.TrimSpace(chunkID)
	normalizedKind := strings.ToUpper(strings.TrimSpace(kind))
	normalizedQuote := strings.Join(strings.Fields(sourceQuote), " ")
	owner := auditFindingOwner(normalizedKind)
	identity := normalizedChunk + "\x00" + normalizedKind + "\x00" + normalizedQuote
	if normalizedQuote == "" {
		identity += "\x00" + strings.TrimSpace(candidateID)
	}
	return "omission-audit:" + strings.ToLower(owner) + ":" +
		ruleReviewHash(identity)[:16]
}

func countShadowAutoEligibleCandidates(candidates []AdminCandidate) int {
	count := 0
	for _, candidate := range candidates {
		meta, _, err := parseRuleReviewRule(candidate.NormalizedRuleJSON)
		if err != nil {
			continue
		}
		if shadowAutoEligible(candidate, meta) {
			count++
		}
	}
	return count
}

func countBindingExceptionClusters(candidates []AdminCandidate) int {
	clusters := map[string]bool{}
	for _, candidate := range candidates {
		if strings.TrimSpace(candidate.MappingSummaryJSON) == "" ||
			candidate.MappingSummaryJSON == "{}" {
			continue
		}
		var summary struct {
			ExceptionClusters []struct {
				ClusterID string `json:"cluster_id"`
			} `json:"exception_clusters"`
		}
		if json.Unmarshal([]byte(candidate.MappingSummaryJSON), &summary) != nil {
			continue
		}
		for _, cluster := range summary.ExceptionClusters {
			if clusterID := strings.TrimSpace(cluster.ClusterID); clusterID != "" {
				clusters[clusterID] = true
			}
		}
	}
	return len(clusters)
}

func shadowAutoEligible(candidate AdminCandidate, meta ruleReviewRuleMeta) bool {
	if candidate.ClauseClassification != "HARD_REQUIREMENT" ||
		candidate.CompileStatus != "VALID" ||
		candidate.RequiresManualReview ||
		candidate.AuditFindingIndex >= 0 ||
		meta.RuleType != "SUBJECT_REQUIREMENT" ||
		len(candidate.SourceSHA256) != 64 {
		return false
	}
	var scope map[string]any
	if json.Unmarshal(meta.Scope, &scope) != nil {
		return false
	}
	for _, key := range []string{
		"province",
		"application_year",
		"category",
		"batch",
		"university_id",
	} {
		if _, ok := scope[key]; !ok {
			return false
		}
	}
	return true
}

func compactJSON(value json.RawMessage) string {
	var decoded any
	if err := json.Unmarshal(value, &decoded); err != nil {
		return string(value)
	}
	encoded, err := json.Marshal(decoded)
	if err != nil {
		return string(value)
	}
	return string(encoded)
}

func buildRuleReviewSampleTasks(
	planSHA string,
	informational []AdminCandidate,
) []RuleReviewTask {
	if len(informational) == 0 {
		return nil
	}
	target := int(float64(len(informational)) * ruleReviewQualityDefault)
	if target < ruleReviewSampleMinimum {
		target = ruleReviewSampleMinimum
	}
	if target > len(informational) {
		target = len(informational)
	}
	ranked := append([]AdminCandidate(nil), informational...)
	sort.Slice(ranked, func(i, j int) bool {
		left := ruleReviewHash(planSHA + "\x00" + ranked[i].CandidateID)
		right := ruleReviewHash(planSHA + "\x00" + ranked[j].CandidateID)
		if left != right {
			return left < right
		}
		return ranked[i].CandidateID < ranked[j].CandidateID
	})
	selected := ranked[:target]
	sort.Slice(selected, func(i, j int) bool {
		return selected[i].CandidateID < selected[j].CandidateID
	})
	tasks := []RuleReviewTask{}
	for start := 0; start < len(selected); start += ruleReviewTaskBatchSize {
		end := start + ruleReviewTaskBatchSize
		if end > len(selected) {
			end = len(selected)
		}
		members := selected[start:end]
		key := fmt.Sprintf("informational-sample:%04d", start/ruleReviewTaskBatchSize)
		tasks = append(tasks, newRuleReviewTask(
			planSHA,
			ruleReviewLaneSample,
			key,
			"QUALITY_SAMPLE",
			"",
			members,
		))
	}
	return tasks
}

func newRuleReviewTask(
	planSHA string,
	lane string,
	key string,
	riskReason string,
	ruleType string,
	members []AdminCandidate,
) RuleReviewTask {
	return RuleReviewTask{
		TaskID:     ruleReviewTaskID(planSHA, lane+"\x00"+key),
		Lane:       lane,
		RiskReason: riskReason,
		RuleType:   ruleType,
		TaskKey:    key,
		Status:     ruleReviewTaskPending,
		Members:    append([]AdminCandidate(nil), members...),
	}
}

func ruleReviewTaskID(planSHA string, key string) string {
	return "task_" + ruleReviewHash(planSHA + "\x00" + key)[:16]
}

func ruleReviewHash(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func ruleReviewLaneRank(lane string) int {
	switch lane {
	case ruleReviewLaneException:
		return 0
	case ruleReviewLaneAudit:
		return 1
	case ruleReviewLaneAuto:
		return 2
	case ruleReviewLaneSample:
		return 3
	case ruleReviewLaneInformational:
		return 4
	default:
		return 4
	}
}

func evaluateRuleRelease(
	plan RuleReviewPlan,
	signoffs []RuleCoverageSignoff,
) RuleReleaseReadiness {
	blocking := []string{}
	pending := false
	sampleFailed := false
	scopePending := false
	scopeRejected := false
	scopeBlocked := false
	scopeMissing := false
	requiredRuleTypes := map[string]bool{}
	for _, task := range plan.Tasks {
		if task.Lane != ruleReviewLaneAudit &&
			task.Status == ruleReviewTaskPending {
			pending = true
		}
		if task.Lane == ruleReviewLaneSample && task.Status == "REJECTED" {
			sampleFailed = true
		}
		if task.RuleType != "" &&
			(task.Lane == ruleReviewLaneException || task.Lane == ruleReviewLaneAuto) {
			requiredRuleTypes[task.RuleType] = true
		}
		if task.Lane == ruleReviewLaneException ||
			task.Lane == ruleReviewLaneAuto {
			for _, member := range task.Members {
				if member.ScopeVerification == nil {
					scopeMissing = true
				}
			}
		}
	}
	for _, verification := range plan.ScopeVerifications {
		if verification.MachineStatus == ruleScopeStatusBlocked {
			scopeBlocked = true
		}
		if verification.Signoff == nil {
			scopePending = true
			continue
		}
		if verification.Signoff.Conclusion == "REJECTED" {
			scopeRejected = true
		}
	}
	if pending {
		blocking = append(blocking, "REVIEW_TASKS_PENDING")
	}
	if sampleFailed {
		blocking = append(blocking, "QUALITY_SAMPLE_FAILED")
	}
	if scopeMissing {
		blocking = append(blocking, "SCOPE_VERIFICATION_MISSING")
	}
	if scopeBlocked {
		blocking = append(blocking, "SCOPE_VERIFICATION_BLOCKED")
	}
	if scopePending {
		blocking = append(blocking, "SCOPE_VERIFICATION_PENDING")
	}
	if scopeRejected {
		blocking = append(blocking, "SCOPE_VERIFICATION_REJECTED")
	}
	if plan.OmissionAuditStatus != "" &&
		plan.OmissionAuditStatus != "COMPLETE" {
		blocking = append(blocking, "OMISSION_AUDIT_INCOMPLETE")
	}
	covered := map[string]bool{}
	for _, signoff := range signoffs {
		if strings.TrimSpace(signoff.RuleType) != "" &&
			strings.TrimSpace(signoff.Scope) != "" &&
			strings.TrimSpace(signoff.Notes) != "" {
			covered[signoff.RuleType] = true
		}
	}
	for ruleType := range requiredRuleTypes {
		if !covered[ruleType] {
			blocking = append(blocking, "COVERAGE_NOT_ATTESTED")
			break
		}
	}
	sort.Strings(blocking)
	if len(blocking) > 0 {
		return RuleReleaseReadiness{
			Ready:           false,
			Status:          "BLOCKED",
			BlockingReasons: blocking,
		}
	}
	return RuleReleaseReadiness{
		Ready:           true,
		Status:          "READY_TO_PUBLISH",
		BlockingReasons: []string{},
	}
}

func ruleOmissionAuditStatus(
	totalAudits int,
	unresolvedFindings int,
	emptyBlockingAudits int,
) string {
	switch {
	case totalAudits == 0:
		return "MISSING"
	case unresolvedFindings > 0:
		return "INCOMPLETE"
	case emptyBlockingAudits > 0:
		return "UNKNOWN"
	default:
		return "COMPLETE"
	}
}

func validateRuleAuditDisposition(disposition RuleAuditDisposition) error {
	if strings.TrimSpace(disposition.CandidateID) == "" ||
		strings.TrimSpace(disposition.Reason) == "" {
		return ErrAdminConflict
	}
	switch strings.ToUpper(strings.TrimSpace(disposition.Disposition)) {
	case "NO_RULE_REQUIRED", "DATA_HANDLED":
		if strings.TrimSpace(disposition.CoveredCandidateID) != "" {
			return ErrAdminConflict
		}
	case "COVERED_BY_RULE":
		if strings.TrimSpace(disposition.CoveredCandidateID) == "" {
			return ErrAdminConflict
		}
	default:
		return ErrAdminConflict
	}
	return nil
}

func validateRuleAuditDispositionForOwner(owner, disposition string) error {
	normalizedDisposition := strings.ToUpper(strings.TrimSpace(disposition))
	switch strings.ToUpper(strings.TrimSpace(owner)) {
	case auditFindingOwnerRuleReviewer:
		if normalizedDisposition == "NO_RULE_REQUIRED" ||
			normalizedDisposition == "COVERED_BY_RULE" {
			return nil
		}
	case auditFindingOwnerDataGovernance:
		if normalizedDisposition == "DATA_HANDLED" {
			return nil
		}
	}
	return ErrAdminConflict
}

// A named reviewer approving a rule also signs scope groups that already passed
// deterministic pre-review. Scope groups requiring manual review, a stale
// signature, or an explicit rejection remain independent gates.
func scopeSignoffNeededForRuleApproval(
	machineStatus string,
	existingConclusion string,
	existingDependencySHA256 string,
	dependencySHA256 string,
) (bool, error) {
	switch strings.ToUpper(strings.TrimSpace(existingConclusion)) {
	case "VERIFIED":
		if existingDependencySHA256 == dependencySHA256 {
			return false, nil
		}
		return false, ErrAdminConflict
	case "":
	default:
		return false, ErrAdminConflict
	}
	if strings.ToUpper(strings.TrimSpace(machineStatus)) != ruleScopeStatusPassed {
		return false, ErrAdminConflict
	}
	return true, nil
}
