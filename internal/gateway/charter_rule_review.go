package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const (
	ruleFeedbackWrongRule       = "WRONG_RULE"
	ruleFeedbackMissingRule     = "MISSING_RULE"
	ruleFeedbackMissingAdvisory = "MISSING_ADVISORY"

	ruleFeedbackTargetLegacy        = "LEGACY_CLAUSE_V1"
	ruleFeedbackTargetSourceUnit    = "SOURCE_UNIT_FEEDBACK_V1"
	ruleReextractionLegacy          = "LEGACY_CLAUSE_V1"
	ruleReextractionSourceUnit      = "SOURCE_UNIT_REEXTRACT_V1"
	sourceUnitExtractionVersion     = "source-unit-v3"
	sourceUnitReextractPromptKey    = "m8_rule_reextract_units"
	sourceUnitReextractPromptVer    = "v11"
	sourceUnitExtractionSchemaKey   = "m8_rule_extract_units_v7"
	sourceUnitExtractionSchemaVer   = "v1"
	sourceUnitFeedbackEvidenceLimit = 64

	deterministicUnscopedHealthDispositionSource = "DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT"
)

type RuleFeedbackReasonOption struct {
	Kind        string `json:"kind"`
	Code        string `json:"code"`
	Label       string `json:"label"`
	Description string `json:"description"`
}

type CharterRuleReviewDocument struct {
	DocID                string `json:"doc_id"`
	Title                string `json:"title"`
	UniversityName       string `json:"university_name"`
	ApplicationYear      int    `json:"application_year"`
	CandidateCount       int    `json:"candidate_count"`
	ParseQualityStatus   string `json:"parse_quality_status"`
	ParseQualityWarnings int    `json:"parse_quality_warning_count"`
	ParseQualityBlockers int    `json:"parse_quality_blocker_count"`
	ArtifactVersion      string `json:"artifact_version"`
}

type CharterParseQualityCounts struct {
	Blocker int `json:"blocker"`
	Warning int `json:"warning"`
	Info    int `json:"info"`
}

type CharterParseQuality struct {
	ArtifactID            string                    `json:"artifact_id"`
	ArtifactSHA256        string                    `json:"artifact_sha256"`
	SchemaVersion         string                    `json:"schema_version"`
	ParserName            string                    `json:"parser_name"`
	ParserVersion         string                    `json:"parser_version"`
	QualityPolicyVersion  string                    `json:"quality_policy_version"`
	Status                string                    `json:"status"`
	BlockingForExtraction bool                      `json:"blocking_for_extraction"`
	BlockingForCompletion bool                      `json:"blocking_for_completion"`
	Counts                CharterParseQualityCounts `json:"counts"`
	Diagnostics           []CharterParseDiagnostic  `json:"diagnostics"`
}

type CharterRuleReviewBatch struct {
	BatchID                   string `json:"batch_id"`
	ReleaseID                 string `json:"release_id"`
	Status                    string `json:"status"`
	CandidateCount            int    `json:"candidate_count"`
	ExtractionContractVersion string `json:"extraction_contract_version"`
}

type CharterRuleReviewEvidence struct {
	EvidenceID       string `json:"evidence_id"`
	SourceUnitID     string `json:"source_unit_id"`
	Quote            string `json:"quote"`
	Start            int    `json:"start"`
	End              int    `json:"end"`
	QuoteSHA256      string `json:"quote_sha256"`
	SourceUnitSHA256 string `json:"source_unit_sha256"`
	Role             string `json:"role"`
}

type CharterEligibilityAdvisory struct {
	AdvisoryID               string                              `json:"advisory_id"`
	AdvisoryKey              string                              `json:"advisory_key"`
	DocID                    string                              `json:"doc_id"`
	SourceUnitID             string                              `json:"source_unit_id"`
	Kind                     string                              `json:"kind"`
	ConditionText            string                              `json:"condition_text"`
	Message                  string                              `json:"message"`
	Severity                 string                              `json:"severity"`
	ScopeBasis               string                              `json:"scope_basis"`
	MajorNames               []string                            `json:"major_names"`
	AudienceField            string                              `json:"audience_field"`
	AudienceValues           []string                            `json:"audience_values"`
	ReviewStatus             string                              `json:"review_status"`
	ReviewedBy               string                              `json:"reviewed_by"`
	ReviewedAt               string                              `json:"reviewed_at"`
	ReviewNote               string                              `json:"review_note"`
	ContentSHA256            string                              `json:"content_sha256"`
	Evidence                 []CharterRuleReviewEvidence         `json:"evidence"`
	PolicyReferences         []CharterEligibilityPolicyReference `json:"policy_references"`
	PolicyReferenceErrorCode string                              `json:"policy_reference_error_code"`
	PolicyReferenceError     string                              `json:"policy_reference_error"`
}

type CharterEligibilityPolicyReference struct {
	PolicyReferenceID string   `json:"policy_reference_id"`
	PolicyIdentityID  string   `json:"policy_identity_id"`
	PolicyTitle       string   `json:"policy_title"`
	DocumentNumber    string   `json:"document_number"`
	Issuers           []string `json:"issuers"`
	RevisionID        string   `json:"revision_id"`
	RevisionLabel     string   `json:"revision_label"`
	RevisionStatus    string   `json:"revision_status"`
	ClauseID          string   `json:"clause_id"`
	ClausePath        string   `json:"clause_path"`
	ClauseHeading     string   `json:"clause_heading"`
	ClauseText        string   `json:"clause_text"`
	OfficialURL       string   `json:"official_url"`
	UserFacingURL     string   `json:"user_facing_url"`
	BackupURL         string   `json:"backup_url"`
	MatchMethod       string   `json:"match_method"`
	ReviewStatus      string   `json:"review_status"`
	ReviewedBy        string   `json:"reviewed_by"`
	ReviewedAt        string   `json:"reviewed_at"`
	RevisionSHA256    string   `json:"revision_sha256"`
	ClauseSHA256      string   `json:"clause_sha256"`
}

type CharterGlobalHealthPrerequisite struct {
	PrerequisiteID    string                      `json:"prerequisite_id"`
	PrerequisiteKey   string                      `json:"prerequisite_key"`
	DocID             string                      `json:"doc_id"`
	SourceUnitID      string                      `json:"source_unit_id"`
	SourceUnitIDs     []string                    `json:"source_unit_ids"`
	SourceText        string                      `json:"source_text"`
	SourceTextSHA256  string                      `json:"source_text_sha256"`
	PolicyIdentityID  string                      `json:"policy_identity_id"`
	PolicyTitle       string                      `json:"policy_title"`
	DocumentNumber    string                      `json:"document_number"`
	Issuers           []string                    `json:"issuers"`
	PolicyRevisionID  string                      `json:"policy_revision_id"`
	RevisionLabel     string                      `json:"revision_label"`
	RevisionStatus    string                      `json:"revision_status"`
	PolicyClauseID    string                      `json:"policy_clause_id"`
	ClausePath        string                      `json:"clause_path"`
	ClauseHeading     string                      `json:"clause_heading"`
	ClauseText        string                      `json:"clause_text"`
	OfficialURL       string                      `json:"official_url"`
	UserFacingURL     string                      `json:"user_facing_url"`
	BackupURL         string                      `json:"backup_url"`
	RevisionSHA256    string                      `json:"revision_sha256"`
	ClauseSHA256      string                      `json:"clause_sha256"`
	MatchMethod       string                      `json:"match_method"`
	MatchErrorCode    string                      `json:"match_error_code"`
	MatchErrorMessage string                      `json:"match_error_message"`
	ScopeKind         string                      `json:"scope_kind"`
	ReviewStatus      string                      `json:"review_status"`
	ReviewRationale   string                      `json:"review_rationale"`
	ReviewedBy        string                      `json:"reviewed_by"`
	ReviewedAt        string                      `json:"reviewed_at"`
	DependencyStatus  string                      `json:"dependency_status"`
	Evidence          []CharterRuleReviewEvidence `json:"evidence"`
}

type CharterGlobalHealthPrerequisiteReviewInput struct {
	BatchID        string
	DocID          string
	PrerequisiteID string
	Decision       string
	Rationale      string
	IdempotencyKey string
}

type CharterGlobalHealthPrerequisiteReviewResult struct {
	PrerequisiteID  string `json:"prerequisite_id"`
	ReviewStatus    string `json:"review_status"`
	ScopeKind       string `json:"scope_kind"`
	ReviewedBy      string `json:"reviewed_by"`
	ReviewedAt      string `json:"reviewed_at"`
	ReviewRationale string `json:"review_rationale"`
}

type CharterEligibilityAdvisoryReviewInput struct {
	BatchID        string
	DocID          string
	AdvisoryID     string
	Decision       string
	ReviewNote     string
	IdempotencyKey string
}

type CharterRuleReviewCandidate struct {
	CandidateID             string                      `json:"candidate_id"`
	DocID                   string                      `json:"doc_id"`
	SourceSection           string                      `json:"source_section"`
	SourceText              string                      `json:"source_text"`
	ClauseClassification    string                      `json:"clause_classification"`
	NormalizedRuleJSON      string                      `json:"normalized_rule_json"`
	RuleTemplateSemantic    json.RawMessage             `json:"rule_template_semantic"`
	ScopeCompilation        json.RawMessage             `json:"scope_compilation"`
	ScopeConfirmation       json.RawMessage             `json:"scope_confirmation"`
	CompileStatus           string                      `json:"compile_status"`
	CompileReason           string                      `json:"compile_reason"`
	RequiresManualReview    bool                        `json:"requires_manual_review"`
	RuleTemplateID          string                      `json:"rule_template_id"`
	ReviewStatus            string                      `json:"review_status"`
	ReviewedBy              string                      `json:"reviewed_by"`
	ReviewedAt              string                      `json:"reviewed_at"`
	CreatedAt               string                      `json:"created_at"`
	Evidence                []CharterRuleReviewEvidence `json:"evidence"`
	PrimaryEvidence         []CharterRuleReviewEvidence `json:"primary_evidence"`
	EvidenceSetSHA256       string                      `json:"evidence_set_sha256"`
	SemanticRuleID          string                      `json:"semantic_rule_id"`
	SemanticIdentitySHA256  string                      `json:"semantic_identity_sha256"`
	SemanticIdentityVersion string                      `json:"semantic_identity_version"`
	MergedCandidateIDs      []string                    `json:"merged_candidate_ids"`
	MergedCandidateCount    int                         `json:"merged_candidate_count"`
	MergedEvidenceCount     int                         `json:"merged_evidence_count"`
	SourcePriority          int                         `json:"source_priority"`
	SemanticRepresentative  bool                        `json:"semantic_representative"`
}

type CharterRuleReviewBlocker struct {
	Code         string `json:"code"`
	Message      string `json:"message"`
	Stage        string `json:"stage"`
	Severity     string `json:"severity"`
	CandidateID  string `json:"candidate_id"`
	SourceUnitID string `json:"source_unit_id"`
}

type persistedCharterRuleEvidence struct {
	CandidateID      string
	EvidenceID       string
	SourceUnitID     string
	Quote            string
	Start            int
	End              int
	QuoteSHA256      string
	SourceUnitSHA256 string
	Role             string
	Ordinal          int
}

type charterRuleEvidenceAssessment struct {
	EvidenceByCandidate map[string][]CharterRuleReviewEvidence
	EvidenceSetSHA256   string
	Blockers            []CharterRuleReviewBlocker
}

type CharterRulePrefilterTrace struct {
	PrefilterMode             string  `json:"prefilter_mode"`
	PrefilterPolicyVersion    string  `json:"prefilter_policy_version"`
	PrefilterVersion          string  `json:"prefilter_version"`
	PrefilterAttestationID    string  `json:"prefilter_attestation_id"`
	PrefilterProposedRoute    string  `json:"prefilter_proposed_route"`
	PrefilterEffectiveRoute   string  `json:"prefilter_effective_route"`
	PrefilterConfidence       float64 `json:"prefilter_confidence"`
	PrefilterReasonCode       string  `json:"prefilter_reason_code"`
	PrefilterSafeSkipEligible bool    `json:"prefilter_safe_skip_eligible"`
	PrefilterEffectiveReason  string  `json:"prefilter_effective_reason"`
}

type CharterRuleReviewSourceUnit struct {
	DocID                string                 `json:"doc_id"`
	UnitID               string                 `json:"unit_id"`
	ClauseGroupID        string                 `json:"clause_group_id"`
	SourceSection        string                 `json:"source_section"`
	Start                int                    `json:"start"`
	End                  int                    `json:"end"`
	Text                 string                 `json:"text"`
	TextSHA256           string                 `json:"text_sha256"`
	UnitType             string                 `json:"unit_type"`
	UnitRole             string                 `json:"unit_role"`
	HardCue              bool                   `json:"hard_cue"`
	HardCueKinds         []string               `json:"hard_cue_kinds"`
	Disposition          string                 `json:"disposition"`
	DispositionSource    string                 `json:"disposition_source"`
	DispositionRationale string                 `json:"disposition_rationale"`
	DecidedBy            string                 `json:"decided_by"`
	FailureCode          string                 `json:"failure_code"`
	FailureMessage       string                 `json:"failure_message"`
	AttemptCount         int                    `json:"attempt_count"`
	SplitDepth           int                    `json:"split_depth"`
	ExceptionReasonCode  string                 `json:"exception_reason_code"`
	AffectedMajorNames   []string               `json:"affected_major_names"`
	AffectedOffers       []manualExclusionOffer `json:"affected_offers"`
	StructureBlockID     string                 `json:"structure_block_id"`
	ParseStructureSHA256 string                 `json:"parse_structure_sha256"`
	QualityPolicyVersion string                 `json:"quality_policy_version"`
	CandidateIDs         []string               `json:"candidate_ids"`
	CharterRulePrefilterTrace
}

type CharterRuleReviewCoverage struct {
	ExtractionContractVersion     string `json:"extraction_contract_version"`
	UnitizationVersion            string `json:"unitization_version"`
	HardCueInventoryVersion       string `json:"hard_cue_inventory_version"`
	SourceSnapshotSHA256          string `json:"source_snapshot_sha256"`
	UnitSnapshotSHA256            string `json:"unit_snapshot_sha256"`
	LedgerSHA256                  string `json:"ledger_sha256"`
	TotalUnits                    int    `json:"total_units"`
	HardCueUnits                  int    `json:"hard_cue_units"`
	DisposedUnits                 int    `json:"disposed_units"`
	UnresolvedUnits               int    `json:"unresolved_units"`
	UnresolvedZeroCandidateUnits  int    `json:"unresolved_zero_candidate_units"`
	RuleUnits                     int    `json:"rule_units"`
	AdvisoryUnits                 int    `json:"advisory_units"`
	NotRelevantUnits              int    `json:"not_relevant_units"`
	OutOfV1ScopeUnits             int    `json:"out_of_v1_scope_units"`
	UnsupportedUnits              int    `json:"unsupported_units"`
	NoRuleExplainedUnits          int    `json:"no_rule_explained_units"`
	ManualExclusionUnits          int    `json:"manual_exclusion_units"`
	GlobalHealthPrerequisiteUnits int    `json:"global_health_prerequisite_units"`
	CandidateCount                int    `json:"candidate_count"`
}

type CharterRuleReviewFeedback struct {
	FeedbackID            string   `json:"feedback_id"`
	DocID                 string   `json:"doc_id"`
	CandidateID           string   `json:"candidate_id"`
	FeedbackKind          string   `json:"feedback_kind"`
	ReasonCode            string   `json:"reason_code"`
	ReasonLabel           string   `json:"reason_label"`
	ReviewNote            string   `json:"review_note"`
	ClauseID              string   `json:"clause_id"`
	ClauseSection         string   `json:"clause_section"`
	ClauseStart           int      `json:"clause_start"`
	ClauseEnd             int      `json:"clause_end"`
	ClauseText            string   `json:"clause_text"`
	ClauseSHA256          string   `json:"clause_sha256"`
	SemanticRuleID        string   `json:"semantic_rule_id"`
	SourceUnitIDs         []string `json:"source_unit_ids"`
	ClauseGroupID         string   `json:"clause_group_id"`
	EvidenceIDs           []string `json:"evidence_ids"`
	TargetContractVersion string   `json:"target_contract_version"`
	ReviewedBy            string   `json:"reviewed_by"`
	CreatedAt             string   `json:"created_at"`
	ReextractionJobID     string   `json:"reextraction_job_id"`
	ReextractionStatus    string   `json:"reextraction_status"`
}

type RuleReextractionJob struct {
	JobID                       string   `json:"job_id"`
	FeedbackID                  string   `json:"feedback_id"`
	SkillVersionID              string   `json:"skill_version_id"`
	SkillContentSHA256          string   `json:"skill_content_sha256"`
	Status                      string   `json:"status"`
	AttemptCount                int      `json:"attempt_count"`
	RequestedUnitIDs            []string `json:"requested_unit_ids"`
	SourceSnapshotSHA256        string   `json:"source_snapshot_sha256"`
	UnitSnapshotSHA256          string   `json:"unit_snapshot_sha256"`
	ExtractionVersion           string   `json:"extraction_version"`
	PromptKey                   string   `json:"prompt_key"`
	PromptVersion               string   `json:"prompt_version"`
	SchemaKey                   string   `json:"schema_key"`
	SchemaVersion               string   `json:"schema_version"`
	ReextractionContractVersion string   `json:"reextraction_contract_version"`
	ResultCandidateIDs          []string `json:"result_candidate_ids"`
	ErrorMessage                string   `json:"error_message"`
	CreatedAt                   string   `json:"created_at"`
	StartedAt                   string   `json:"started_at"`
	CompletedAt                 string   `json:"completed_at"`
}

type RuleExtractionSkill struct {
	SkillVersionID  string `json:"skill_version_id"`
	ParentVersionID string `json:"parent_version_id"`
	Status          string `json:"status"`
	Content         string `json:"content"`
	ContentSHA256   string `json:"content_sha256"`
	CreatedBy       string `json:"created_by"`
	CreatedAt       string `json:"created_at"`
	PublishedBy     string `json:"published_by"`
	PublishedAt     string `json:"published_at"`
}

type RuleExtractionExperience struct {
	ExperienceID         string `json:"experience_id"`
	FeedbackID           string `json:"feedback_id"`
	SkillDraftVersionID  string `json:"skill_draft_version_id"`
	SourceSkillVersionID string `json:"source_skill_version_id"`
	PrincipleText        string `json:"principle_text"`
	OutcomeJSON          string `json:"outcome_json"`
	CreatedBy            string `json:"created_by"`
	CreatedAt            string `json:"created_at"`
}

type CharterRuleReview struct {
	Batch                     CharterRuleReviewBatch            `json:"batch"`
	Documents                 []CharterRuleReviewDocument       `json:"documents"`
	SelectedDocument          CharterRuleReviewDocument         `json:"selected_document"`
	RevisionID                string                            `json:"revision_id"`
	FullText                  string                            `json:"full_text"`
	ParseQuality              CharterParseQuality               `json:"parse_quality"`
	Candidates                []CharterRuleReviewCandidate      `json:"candidates"`
	Advisories                []CharterEligibilityAdvisory      `json:"advisories"`
	GlobalHealthPrerequisites []CharterGlobalHealthPrerequisite `json:"global_health_prerequisites"`
	SourceUnits               []CharterRuleReviewSourceUnit     `json:"source_units"`
	ClauseContexts            []CharterClauseContext            `json:"clause_contexts"`
	Coverage                  *CharterRuleReviewCoverage        `json:"coverage"`
	PrefilterEfficiency       *CharterRulePrefilterEfficiency   `json:"prefilter_efficiency,omitempty"`
	Feedbacks                 []CharterRuleReviewFeedback       `json:"feedbacks"`
	Jobs                      []RuleReextractionJob             `json:"jobs"`
	Experiences               []RuleExtractionExperience        `json:"experiences"`
	PublishedSkill            *RuleExtractionSkill              `json:"published_skill"`
	LatestDraftSkill          *RuleExtractionSkill              `json:"latest_draft_skill"`
	DocumentReviewStatus      string                            `json:"document_review_status"`
	ReviewCompletedBy         string                            `json:"review_completed_by"`
	ReviewCompletedAt         string                            `json:"review_completed_at"`
	FeedbackReasonOptions     []RuleFeedbackReasonOption        `json:"feedback_reason_options"`
	Readiness                 CharterRuleExtractionReadiness    `json:"readiness"`
	ReviewValidity            string                            `json:"review_validity"`
	ReviewBlockers            []CharterRuleReviewBlocker        `json:"review_blockers"`
	ResolutionCases           []CharterAdvisoryResolutionCase   `json:"resolution_cases"`
	PublicationSuspension     *CharterPublicationSuspension     `json:"publication_suspension"`
}

type RuleExtractionFeedbackInput struct {
	BatchID               string
	DocID                 string
	CandidateID           string
	FeedbackKind          string
	ReasonCode            string
	ReviewNote            string
	ClauseID              string
	ClauseSection         string
	ClauseStart           int
	ClauseEnd             int
	ClauseText            string
	ClauseSHA256          string
	SemanticRuleID        string
	SourceUnitIDs         []string
	ClauseGroupID         string
	EvidenceIDs           []string
	TargetContractVersion string
	IdempotencyKey        string
}

type sourceUnitFeedback struct {
	UnitIDs            []string
	Ordinals           []int
	ClauseID           string
	ClauseSection      string
	ClauseStart        int
	ClauseEnd          int
	ClauseText         string
	ClauseSHA256       string
	Evidence           []sourceUnitFeedbackEvidence
	UnitSnapshotSHA256 string
}

type sourceUnitFeedbackEvidence struct {
	CandidateID  string
	EvidenceID   string
	SourceUnitID string
}

type sourceUnitFeedbackUnit struct {
	UnitID        string
	DocID         string
	ClauseGroupID string
	Ordinal       int
	SourceSection string
	Start         int
	End           int
	Text          string
}

var ruleFeedbackReasonOptions = []RuleFeedbackReasonOption{
	{ruleFeedbackWrongRule, "NOT_A_RULE", "这不是报考资格规则", "原文只是介绍、建议或一般说明，不能形成资格规则。"},
	{ruleFeedbackWrongRule, "ADVISORY", "这只是建议或提醒", "例如“建议慎重报考”，不应产生 FAIL。"},
	{ruleFeedbackWrongRule, "NOT_RELEVANT", "与报考录取无关", "例如培养、就业、转专业等非报考资格内容。"},
	{ruleFeedbackWrongRule, "DUPLICATE", "规则重复", "该规则已由同一原文或已有规则覆盖。"},
	{ruleFeedbackWrongRule, "WRONG_SCOPE", "适用范围错了", "规则适用于错误的专业、科类、批次或学校范围。"},
	{ruleFeedbackWrongRule, "WRONG_FIELD", "使用的考生信息不正确", "规则字段、取值或比较方式与原文不一致。"},
	{ruleFeedbackWrongRule, "OTHER", "其他误抽原因", "请在下方的审核说明中写清楚原因。"},
	{ruleFeedbackMissingRule, "MISSING_HARD_REQUIREMENT", "漏掉了硬性资格要求", "原文明确存在不得录取、限报或退档条件。"},
	{ruleFeedbackMissingRule, "MISSING_SCOPE", "漏掉了专业适用范围", "规则存在，但专业或招生计划范围没有完整抽取。"},
	{ruleFeedbackMissingRule, "MISSING_PROFILE_FIELD", "漏掉了需要的考生信息", "资格条件对应的受控考生字段没有进入规则表达。"},
	{ruleFeedbackMissingRule, "OTHER", "其他漏抽原因", "请在下方的审核说明中写清楚原因。"},
	{ruleFeedbackMissingAdvisory, "ADVISORY_NOT_EXTRACTED", "漏掉了资格风险提醒", "原文只是建议、慎重或提醒类表述，应保留为资格风险提醒。"},
	{ruleFeedbackMissingAdvisory, "ADVISORY_SCOPE_INCOMPLETE", "提醒的专业范围不完整", "提醒存在，但适用专业或条件没有完整抽取。"},
}

func assessCharterRuleEvidence(
	units []CharterRuleReviewSourceUnit,
	candidates []CharterRuleReviewCandidate,
	evidence []persistedCharterRuleEvidence,
) charterRuleEvidenceAssessment {
	unitByID := make(map[string]CharterRuleReviewSourceUnit, len(units))
	for _, unit := range units {
		unitByID[unit.UnitID] = unit
	}
	candidateByID := make(
		map[string]CharterRuleReviewCandidate,
		len(candidates),
	)
	for _, candidate := range candidates {
		candidateByID[candidate.CandidateID] = candidate
	}

	sortedEvidence := append(
		[]persistedCharterRuleEvidence(nil),
		evidence...,
	)
	sort.Slice(sortedEvidence, func(i, j int) bool {
		if sortedEvidence[i].CandidateID != sortedEvidence[j].CandidateID {
			return sortedEvidence[i].CandidateID < sortedEvidence[j].CandidateID
		}
		if sortedEvidence[i].Ordinal != sortedEvidence[j].Ordinal {
			return sortedEvidence[i].Ordinal < sortedEvidence[j].Ordinal
		}
		if sortedEvidence[i].SourceUnitID != sortedEvidence[j].SourceUnitID {
			return sortedEvidence[i].SourceUnitID < sortedEvidence[j].SourceUnitID
		}
		return sortedEvidence[i].Start < sortedEvidence[j].Start
	})

	assessment := charterRuleEvidenceAssessment{
		EvidenceByCandidate: map[string][]CharterRuleReviewEvidence{},
		Blockers:            []CharterRuleReviewBlocker{},
	}
	globalCanonical := make([]canonicalCharterEvidence, 0, len(sortedEvidence))
	for _, item := range sortedEvidence {
		candidate, candidateOK := candidateByID[item.CandidateID]
		unit, unitOK := unitByID[item.SourceUnitID]
		if !candidateOK {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_CANDIDATE_UNKNOWN",
					"证据关联的规则候选不存在或不属于当前审核文档。",
					item.CandidateID,
					item.SourceUnitID,
				),
			)
			continue
		}
		if !unitOK || (unit.DocID != "" && candidate.DocID != "" &&
			unit.DocID != candidate.DocID) {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_SOURCE_UNIT_MISMATCH",
					"证据来源单元不存在，或与规则候选不属于同一份章程。",
					item.CandidateID,
					item.SourceUnitID,
				),
			)
			continue
		}
		quote := item.Quote
		unitRunes := []rune(unit.Text)
		start, end := item.Start, item.End
		if quote == "" ||
			start < 0 || end <= start || end > len(unitRunes) ||
			string(unitRunes[start:end]) != quote {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_QUOTE_MISMATCH",
					"证据偏移与来源单元中的精确原文不一致。",
					item.CandidateID,
					item.SourceUnitID,
				),
			)
			continue
		}
		if item.QuoteSHA256 != sha256Hex(quote) ||
			item.SourceUnitSHA256 != unit.TextSHA256 {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_HASH_MISMATCH",
					"证据原文或来源单元哈希不一致。",
					item.CandidateID,
					item.SourceUnitID,
				),
			)
			continue
		}
		if !validCharterEvidenceRole(item.Role) {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_ROLE_INVALID",
					"证据角色不在允许的受控枚举中。",
					item.CandidateID,
					item.SourceUnitID,
				),
			)
			continue
		}
		apiEvidence := CharterRuleReviewEvidence{
			EvidenceID:       item.EvidenceID,
			SourceUnitID:     item.SourceUnitID,
			Quote:            item.Quote,
			Start:            item.Start,
			End:              item.End,
			QuoteSHA256:      item.QuoteSHA256,
			SourceUnitSHA256: item.SourceUnitSHA256,
			Role:             item.Role,
		}
		assessment.EvidenceByCandidate[item.CandidateID] = append(
			assessment.EvidenceByCandidate[item.CandidateID],
			apiEvidence,
		)
		globalCanonical = append(
			globalCanonical,
			canonicalCharterEvidence{
				CandidateID:      item.CandidateID,
				SourceUnitID:     item.SourceUnitID,
				Start:            item.Start,
				End:              item.End,
				QuoteSHA256:      item.QuoteSHA256,
				EvidenceRole:     item.Role,
				SourceUnitSHA256: item.SourceUnitSHA256,
			},
		)
	}
	for candidateID, items := range assessment.EvidenceByCandidate {
		if len(items) == 0 {
			continue
		}
		sort.Slice(items, func(i, j int) bool {
			if items[i].SourceUnitID != items[j].SourceUnitID {
				return items[i].SourceUnitID < items[j].SourceUnitID
			}
			if items[i].Start != items[j].Start {
				return items[i].Start < items[j].Start
			}
			return items[i].End < items[j].End
		})
		canonical := make([]canonicalCharterEvidence, 0, len(items))
		for _, item := range items {
			canonical = append(canonical, canonicalCharterEvidence{
				CandidateID:      candidateID,
				SourceUnitID:     item.SourceUnitID,
				Start:            item.Start,
				End:              item.End,
				QuoteSHA256:      item.QuoteSHA256,
				EvidenceRole:     item.Role,
				SourceUnitSHA256: item.SourceUnitSHA256,
			})
		}
		assessment.EvidenceByCandidate[candidateID] = items
	}
	assessment.EvidenceSetSHA256 = charterEvidenceHash(globalCanonical)

	for _, candidate := range candidates {
		if candidate.ClauseClassification != "HARD_REQUIREMENT" ||
			candidate.ReviewStatus == "REJECTED" {
			continue
		}
		items := assessment.EvidenceByCandidate[candidate.CandidateID]
		if len(items) == 0 {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_MISSING",
					"有效硬规则没有可定位的原文证据。",
					candidate.CandidateID,
					"",
				),
			)
			continue
		}
		hasCondition := false
		for _, item := range items {
			if item.Role == "CONDITION" || item.Role == "SUPPORT" {
				hasCondition = true
				break
			}
		}
		if !hasCondition {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_CONDITION_MISSING",
					"有效硬规则缺少 CONDITION 或 SUPPORT 原文证据。",
					candidate.CandidateID,
					"",
				),
			)
		}
		if candidateNeedsMajorScopeEvidence(candidate.NormalizedRuleJSON) &&
			!hasCharterEvidenceRole(items, "MAJOR_SCOPE") {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_MAJOR_SCOPE_MISSING",
					"规则声明了专业范围，但缺少 MAJOR_SCOPE 原文证据。",
					candidate.CandidateID,
					"",
				),
			)
		}
		if candidateNeedsApplicabilityEvidence(
			candidate.NormalizedRuleJSON,
		) && !hasCharterEvidenceRole(items, "APPLICABILITY") {
			assessment.Blockers = append(
				assessment.Blockers,
				charterRuleReviewBlocker(
					"EVIDENCE_APPLICABILITY_MISSING",
					"规则声明了省份适用范围，但缺少 APPLICABILITY 原文证据。",
					candidate.CandidateID,
					"",
				),
			)
		}
	}
	assessment.Blockers = dedupeCharterReviewBlockers(assessment.Blockers)
	return assessment
}

type canonicalCharterEvidence struct {
	CandidateID      string `json:"candidate_id"`
	SourceUnitID     string `json:"source_unit_id"`
	Start            int    `json:"start"`
	End              int    `json:"end"`
	QuoteSHA256      string `json:"quote_sha256"`
	EvidenceRole     string `json:"role"`
	SourceUnitSHA256 string `json:"source_unit_sha256"`
}

func charterEvidenceHash(items []canonicalCharterEvidence) string {
	sorted := append([]canonicalCharterEvidence(nil), items...)
	sort.Slice(sorted, func(i, j int) bool {
		if sorted[i].CandidateID != sorted[j].CandidateID {
			return sorted[i].CandidateID < sorted[j].CandidateID
		}
		if sorted[i].SourceUnitID != sorted[j].SourceUnitID {
			return sorted[i].SourceUnitID < sorted[j].SourceUnitID
		}
		if sorted[i].Start != sorted[j].Start {
			return sorted[i].Start < sorted[j].Start
		}
		if sorted[i].End != sorted[j].End {
			return sorted[i].End < sorted[j].End
		}
		if sorted[i].EvidenceRole != sorted[j].EvidenceRole {
			return sorted[i].EvidenceRole < sorted[j].EvidenceRole
		}
		return sorted[i].QuoteSHA256 < sorted[j].QuoteSHA256
	})
	encoded, _ := json.Marshal(sorted)
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:])
}

func charterRuleReviewBlocker(
	code string,
	message string,
	candidateID string,
	sourceUnitID string,
) CharterRuleReviewBlocker {
	return CharterRuleReviewBlocker{
		Code:         code,
		Message:      message,
		CandidateID:  candidateID,
		SourceUnitID: sourceUnitID,
	}
}

func validCharterEvidenceRole(role string) bool {
	switch role {
	case "CONDITION", "MAJOR_SCOPE", "APPLICABILITY", "EXCEPTION", "SUPPORT":
		return true
	default:
		return false
	}
}

func candidateNeedsApplicabilityEvidence(
	normalizedRuleJSON string,
) bool {
	var rule map[string]any
	if err := json.Unmarshal([]byte(normalizedRuleJSON), &rule); err != nil {
		return false
	}
	provinces, _ := rule["applicable_provinces"].([]any)
	return len(provinces) > 0
}

func candidateNeedsMajorScopeEvidence(normalizedRuleJSON string) bool {
	var rule map[string]any
	if err := json.Unmarshal([]byte(normalizedRuleJSON), &rule); err != nil {
		return false
	}
	scopeBasis, _ := rule["scope_basis"].(string)
	scopeBasis = strings.TrimSpace(scopeBasis)
	majorNames, _ := rule["major_names"].([]any)
	return (scopeBasis != "" && scopeBasis != "UNKNOWN") ||
		len(majorNames) > 0
}

func hasCharterEvidenceRole(
	items []CharterRuleReviewEvidence,
	role string,
) bool {
	for _, item := range items {
		if item.Role == role {
			return true
		}
	}
	return false
}

func dedupeCharterReviewBlockers(
	blockers []CharterRuleReviewBlocker,
) []CharterRuleReviewBlocker {
	seen := map[string]bool{}
	result := make([]CharterRuleReviewBlocker, 0, len(blockers))
	for _, blocker := range blockers {
		key := blocker.Code + "\x00" + blocker.CandidateID + "\x00" +
			blocker.SourceUnitID
		if seen[key] {
			continue
		}
		seen[key] = true
		result = append(result, blocker)
	}
	sort.Slice(result, func(i, j int) bool {
		if result[i].CandidateID != result[j].CandidateID {
			return result[i].CandidateID < result[j].CandidateID
		}
		if result[i].SourceUnitID != result[j].SourceUnitID {
			return result[i].SourceUnitID < result[j].SourceUnitID
		}
		return result[i].Code < result[j].Code
	})
	return result
}

func hasCharterReviewBlocker(
	blockers []CharterRuleReviewBlocker,
	code string,
) bool {
	for _, blocker := range blockers {
		if blocker.Code == code {
			return true
		}
	}
	return false
}

type canonicalReviewSnapshot struct {
	RevisionID           string `json:"revision_id"`
	SourceSnapshotSHA256 string `json:"source_snapshot_sha256"`
	UnitSnapshotSHA256   string `json:"unit_snapshot_sha256"`
	CoverageLedgerSHA256 string `json:"coverage_ledger_sha256"`
	EvidenceSetSHA256    string `json:"evidence_set_sha256"`
}

func charterReviewSnapshotHash(
	revisionID string,
	sourceSnapshotSHA256 string,
	unitSnapshotSHA256 string,
	coverageLedgerSHA256 string,
	evidenceSetSHA256 string,
) string {
	encoded, _ := json.Marshal(canonicalReviewSnapshot{
		RevisionID:           revisionID,
		SourceSnapshotSHA256: sourceSnapshotSHA256,
		UnitSnapshotSHA256:   unitSnapshotSHA256,
		CoverageLedgerSHA256: coverageLedgerSHA256,
		EvidenceSetSHA256:    evidenceSetSHA256,
	})
	sum := sha256.Sum256(encoded)
	return hex.EncodeToString(sum[:])
}

func (p *PostgresAdmin) loadCharterRuleReviewEvidence(
	ctx context.Context,
	batchID string,
	docID string,
) ([]persistedCharterRuleEvidence, error) {
	return loadCharterRuleReviewEvidence(ctx, p.pool, batchID, docID)
}

func loadCharterRuleReviewEvidence(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID string,
	docID string,
) ([]persistedCharterRuleEvidence, error) {
	rows, err := querier.Query(ctx, `
		SELECT evidence.candidate_id::text, evidence.evidence_id,
		       evidence.source_unit_id, evidence.quote,
		       evidence.start_offset, evidence.end_offset,
		       evidence.quote_sha256, evidence.source_unit_sha256,
		       evidence.evidence_role, evidence.ordinal
		FROM rule_evidence evidence
		JOIN rule_extraction_candidate candidate
		  ON candidate.batch_id = evidence.batch_id
		 AND candidate.candidate_id = evidence.candidate_id
		JOIN rule_source_unit unit
		  ON unit.batch_id = evidence.batch_id
		 AND unit.unit_id = evidence.source_unit_id
		WHERE evidence.batch_id = $1::uuid
		  AND (candidate.doc_id = $2 OR unit.doc_id = $2)
		ORDER BY evidence.candidate_id, evidence.ordinal`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []persistedCharterRuleEvidence{}
	for rows.Next() {
		var item persistedCharterRuleEvidence
		if err := rows.Scan(
			&item.CandidateID,
			&item.EvidenceID,
			&item.SourceUnitID,
			&item.Quote,
			&item.Start,
			&item.End,
			&item.QuoteSHA256,
			&item.SourceUnitSHA256,
			&item.Role,
			&item.Ordinal,
		); err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) loadCharterReviewValidity(
	ctx context.Context,
	batch AdminBatch,
	docID string,
	revisionID string,
	coverage *CharterRuleReviewCoverage,
	assessment charterRuleEvidenceAssessment,
) (string, []CharterRuleReviewBlocker, error) {
	if batch.ExtractionContractVersion != "SOURCE_UNIT_COVERAGE_V1" {
		return "LEGACY", []CharterRuleReviewBlocker{}, nil
	}
	blockers := append(
		[]CharterRuleReviewBlocker(nil),
		assessment.Blockers...,
	)
	if coverage == nil {
		return "STALE", dedupeCharterReviewBlockers(append(
			blockers,
			charterRuleReviewBlocker(
				"EVIDENCE_COVERAGE_MISSING",
				"新抽取批次缺少来源单元覆盖快照，不能完成证据审核。",
				"",
				"",
			),
		)), nil
	}
	var currentRevisionID string
	if err := p.pool.QueryRow(ctx, `
		SELECT COALESCE(identity.current_revision_id::text, '')
		FROM charter_revision revision
		JOIN charter_identity identity
		  ON identity.charter_id = revision.charter_id
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
	).Scan(&currentRevisionID); err != nil {
		return "", nil, err
	}
	if currentRevisionID != revisionID {
		blockers = append(blockers, charterRuleReviewBlocker(
			"EVIDENCE_REVIEW_STALE",
			"章程已有新的当前修订版，旧审核证据只能追溯。",
			"",
			"",
		))
	}
	snapshotHash := charterReviewSnapshotHash(
		revisionID,
		coverage.SourceSnapshotSHA256,
		coverage.UnitSnapshotSHA256,
		coverage.LedgerSHA256,
		assessment.EvidenceSetSHA256,
	)
	var attestedRevisionID, sourceSnapshot, unitSnapshot, ledger, evidenceHash string
	err := p.pool.QueryRow(ctx, `
		SELECT revision_id::text, source_snapshot_sha256,
		       unit_snapshot_sha256, coverage_ledger_sha256,
		       evidence_set_sha256
		FROM rule_extraction_review_attestation
		WHERE batch_id = $1::uuid AND doc_id = $2
		ORDER BY attested_at DESC, attestation_id DESC
		LIMIT 1`,
		batch.BatchID,
		docID,
	).Scan(
		&attestedRevisionID,
		&sourceSnapshot,
		&unitSnapshot,
		&ledger,
		&evidenceHash,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		blockers = append(blockers, charterRuleReviewBlocker(
			"EVIDENCE_REVIEW_NOT_ATTESTED",
			"抽取审核尚未形成当前证据快照的具名签署。",
			"",
			"",
		))
	} else if err != nil {
		return "", nil, err
	} else if attestedRevisionID != revisionID ||
		sourceSnapshot != coverage.SourceSnapshotSHA256 ||
		unitSnapshot != coverage.UnitSnapshotSHA256 ||
		ledger != coverage.LedgerSHA256 ||
		evidenceHash != assessment.EvidenceSetSHA256 ||
		charterReviewSnapshotHash(
			attestedRevisionID,
			sourceSnapshot,
			unitSnapshot,
			ledger,
			evidenceHash,
		) != snapshotHash {
		blockers = append(blockers, charterRuleReviewBlocker(
			"EVIDENCE_REVIEW_STALE",
			"来源、来源单元、覆盖账本或证据集已变化，审核快照失效。",
			"",
			"",
		))
	}
	blockers = dedupeCharterReviewBlockers(blockers)
	if len(blockers) > 0 {
		return "STALE", blockers, nil
	}
	return "VALID", blockers, nil
}

func (p *PostgresAdmin) charterReviewRevisionIsCurrent(
	ctx context.Context,
	revisionID string,
) bool {
	var currentRevisionID string
	if err := p.pool.QueryRow(ctx, `
		SELECT COALESCE(identity.current_revision_id::text, '')
		FROM charter_revision revision
		JOIN charter_identity identity
		  ON identity.charter_id = revision.charter_id
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
	).Scan(&currentRevisionID); err != nil {
		return false
	}
	return currentRevisionID == revisionID
}

func reviewHasFinalEvidenceBlocker(
	blockers []CharterRuleReviewBlocker,
) bool {
	for _, blocker := range blockers {
		switch blocker.Code {
		case "EVIDENCE_REVIEW_NOT_ATTESTED", "EVIDENCE_REVIEW_STALE":
			continue
		default:
			return true
		}
	}
	return false
}

func charterEvidenceAllowsApproval(
	contractVersion string,
	reviewValidity string,
) bool {
	if contractVersion != "SOURCE_UNIT_COVERAGE_V1" {
		return false
	}
	return reviewValidity == "VALID"
}

func charterReviewCandidateEvidenceHash(
	candidates []CharterRuleReviewCandidate,
) string {
	items := []canonicalCharterEvidence{}
	for _, candidate := range candidates {
		for _, evidence := range candidate.Evidence {
			items = append(items, canonicalCharterEvidence{
				CandidateID:      candidate.CandidateID,
				SourceUnitID:     evidence.SourceUnitID,
				Start:            evidence.Start,
				End:              evidence.End,
				QuoteSHA256:      evidence.QuoteSHA256,
				EvidenceRole:     evidence.Role,
				SourceUnitSHA256: evidence.SourceUnitSHA256,
			})
		}
	}
	return charterEvidenceHash(items)
}

func loadCharterEligibilityAdvisories(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID string,
	docID string,
) ([]CharterEligibilityAdvisory, error) {
	rows, err := querier.Query(ctx, `
		SELECT advisory_id::text, advisory_key, doc_id, source_unit_id,
		       kind, condition_text, message, severity, scope_basis,
		       major_names, COALESCE(audience_field, ''),
		       audience_values, review_status,
		       COALESCE(reviewed_by, ''),
		       COALESCE(to_char(reviewed_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'), ''),
		       review_note, content_sha256
		FROM eligibility_advisory
		WHERE batch_id = $1::uuid AND doc_id = $2
		ORDER BY created_at, advisory_id`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	advisories := []CharterEligibilityAdvisory{}
	byID := map[string]int{}
	for rows.Next() {
		var advisory CharterEligibilityAdvisory
		if err := rows.Scan(
			&advisory.AdvisoryID,
			&advisory.AdvisoryKey,
			&advisory.DocID,
			&advisory.SourceUnitID,
			&advisory.Kind,
			&advisory.ConditionText,
			&advisory.Message,
			&advisory.Severity,
			&advisory.ScopeBasis,
			&advisory.MajorNames,
			&advisory.AudienceField,
			&advisory.AudienceValues,
			&advisory.ReviewStatus,
			&advisory.ReviewedBy,
			&advisory.ReviewedAt,
			&advisory.ReviewNote,
			&advisory.ContentSHA256,
		); err != nil {
			rows.Close()
			return nil, err
		}
		advisory.Evidence = []CharterRuleReviewEvidence{}
		advisory.PolicyReferences = []CharterEligibilityPolicyReference{}
		byID[advisory.AdvisoryID] = len(advisories)
		advisories = append(advisories, advisory)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, err
	}
	rows.Close()
	evidenceRows, err := querier.Query(ctx, `
		SELECT advisory_id::text, source_unit_id, quote,
		       start_offset, end_offset, quote_sha256,
		       source_unit_sha256, evidence_role, ordinal
		FROM eligibility_advisory_evidence
		WHERE batch_id = $1::uuid
		ORDER BY advisory_id, ordinal`,
		batchID,
	)
	if err != nil {
		return nil, err
	}
	for evidenceRows.Next() {
		var advisoryID string
		var evidence CharterRuleReviewEvidence
		var ordinal int
		if err := evidenceRows.Scan(
			&advisoryID,
			&evidence.SourceUnitID,
			&evidence.Quote,
			&evidence.Start,
			&evidence.End,
			&evidence.QuoteSHA256,
			&evidence.SourceUnitSHA256,
			&evidence.Role,
			&ordinal,
		); err != nil {
			evidenceRows.Close()
			return nil, err
		}
		index, ok := byID[advisoryID]
		if !ok {
			continue
		}
		evidence.EvidenceID = fmt.Sprintf(
			"advisory-evidence:%s:%d",
			advisoryID,
			ordinal,
		)
		advisories[index].Evidence = append(
			advisories[index].Evidence,
			evidence,
		)
	}
	if err := evidenceRows.Err(); err != nil {
		evidenceRows.Close()
		return nil, err
	}
	evidenceRows.Close()
	referenceRows, err := querier.Query(ctx, `
		SELECT reference.advisory_id::text,
		       reference.policy_reference_id::text,
		       reference.policy_identity_id,
		       document.canonical_title,
		       document.document_number,
		       document.issuers,
		       revision.id,
		       COALESCE(revision.revision_label, ''),
		       revision.review_status,
		       clause.policy_clause_id,
		       clause.clause_path,
		       clause.heading,
		       clause.text,
		       COALESCE(revision.official_url, ''),
		       COALESCE(revision.user_facing_url, ''),
		       COALESCE(revision.backup_url, ''),
		       reference.match_method,
		       reference.review_status,
		       COALESCE(reference.reviewed_by, ''),
		       COALESCE(
		           to_char(reference.reviewed_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'),
		           ''
		       ),
		       reference.revision_sha256::text,
		       reference.clause_sha256::text
		FROM eligibility_advisory_policy_reference reference
		JOIN shared_policy_document document
		  ON document.policy_identity_id = reference.policy_identity_id
		JOIN policy_doc revision
		  ON revision.id = reference.policy_revision_id
		JOIN shared_policy_clause clause
		  ON clause.policy_clause_id = reference.policy_clause_id
		WHERE reference.advisory_id IN (
		    SELECT advisory_id
		    FROM eligibility_advisory
		    WHERE batch_id = $1::uuid AND doc_id = $2
		)
		ORDER BY reference.advisory_id, reference.policy_reference_id`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, err
	}
	for referenceRows.Next() {
		var advisoryID string
		var reference CharterEligibilityPolicyReference
		if err := referenceRows.Scan(
			&advisoryID,
			&reference.PolicyReferenceID,
			&reference.PolicyIdentityID,
			&reference.PolicyTitle,
			&reference.DocumentNumber,
			&reference.Issuers,
			&reference.RevisionID,
			&reference.RevisionLabel,
			&reference.RevisionStatus,
			&reference.ClauseID,
			&reference.ClausePath,
			&reference.ClauseHeading,
			&reference.ClauseText,
			&reference.OfficialURL,
			&reference.UserFacingURL,
			&reference.BackupURL,
			&reference.MatchMethod,
			&reference.ReviewStatus,
			&reference.ReviewedBy,
			&reference.ReviewedAt,
			&reference.RevisionSHA256,
			&reference.ClauseSHA256,
		); err != nil {
			referenceRows.Close()
			return nil, err
		}
		index, ok := byID[advisoryID]
		if !ok {
			continue
		}
		advisories[index].PolicyReferences = append(
			advisories[index].PolicyReferences,
			reference,
		)
	}
	if err := referenceRows.Err(); err != nil {
		referenceRows.Close()
		return nil, err
	}
	referenceRows.Close()
	catalog, err := loadActiveSharedPolicyCatalog(ctx, querier)
	if err != nil {
		return nil, err
	}
	for index := range advisories {
		advisory := &advisories[index]
		if hasApprovedPolicyReference(advisory.PolicyReferences) {
			if hasStaleApprovedPolicyReference(
				advisory.PolicyReferences,
			) {
				advisory.PolicyReferenceErrorCode =
					sharedPolicyRevisionStaleCode
				advisory.PolicyReferenceError =
					"共享政策文件已更新，当前提醒的政策依据需要重新审核。"
			}
			continue
		}
		textParts := []string{advisory.ConditionText}
		for _, evidence := range advisory.Evidence {
			textParts = append(textParts, evidence.Quote)
		}
		match := matchSharedPolicyReference(
			strings.Join(textParts, "\n"),
			catalog,
		)
		if len(match.References) > 0 {
			advisory.PolicyReferences = append(
				advisory.PolicyReferences,
				match.References...,
			)
			continue
		}
		if advisory.ScopeBasis == "POLICY_SCOPED" {
			advisory.PolicyReferenceErrorCode =
				sharedPolicyReferenceRequiredCode
			if match.ErrorCode != "" {
				advisory.PolicyReferenceErrorCode = match.ErrorCode
			}
			advisory.PolicyReferenceError =
				"该提醒的专业范围来自官方政策，必须绑定已收录的政策条款。"
			continue
		}
		advisory.PolicyReferenceErrorCode = match.ErrorCode
		advisory.PolicyReferenceError = match.ErrorText
	}
	return advisories, nil
}

func hasApprovedPolicyReference(
	references []CharterEligibilityPolicyReference,
) bool {
	for _, reference := range references {
		if reference.ReviewStatus == "APPROVED" {
			return true
		}
	}
	return false
}

func hasStaleApprovedPolicyReference(
	references []CharterEligibilityPolicyReference,
) bool {
	for _, reference := range references {
		if reference.ReviewStatus == "APPROVED" &&
			reference.RevisionStatus != "ACTIVE" {
			return true
		}
	}
	return false
}

func (p *PostgresAdmin) GetCharterRuleReview(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) (CharterRuleReview, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"RULE_REVIEWER",
		"DATA_GOVERNANCE",
	); err != nil {
		return CharterRuleReview{}, err
	}
	batch, candidates, err := p.GetBatch(ctx, strings.TrimSpace(batchID))
	if err != nil {
		return CharterRuleReview{}, err
	}
	documents, err := p.loadCharterRuleReviewDocuments(
		ctx,
		batchID,
		candidates,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	if len(documents) == 0 {
		return CharterRuleReview{}, ErrAdminNotFound
	}
	selected := documents[0]
	for _, document := range documents {
		if document.DocID == strings.TrimSpace(docID) {
			selected = document
			break
		}
	}
	revisionID, fullText, err := p.loadCharterRuleReviewText(
		ctx,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	parseQuality, err := p.loadCharterParseQuality(ctx, revisionID)
	if err != nil {
		return CharterRuleReview{}, err
	}
	documentCandidates := []CharterRuleReviewCandidate{}
	for _, candidate := range candidates {
		if candidate.DocID == selected.DocID {
			reviewedAt := ""
			if candidate.ReviewedAt != nil {
				reviewedAt = candidate.ReviewedAt.Format(time.RFC3339Nano)
			}
			documentCandidates = append(
				documentCandidates,
				CharterRuleReviewCandidate{
					CandidateID:             candidate.CandidateID,
					DocID:                   candidate.DocID,
					SourceSection:           candidate.SourceSection,
					SourceText:              candidate.SourceText,
					ClauseClassification:    candidate.ClauseClassification,
					NormalizedRuleJSON:      candidate.NormalizedRuleJSON,
					ScopeCompilation:        rawJSON(candidate.ScopeCompilationJSON),
					ScopeConfirmation:       rawJSON(candidate.ScopeConfirmationJSON),
					CompileStatus:           candidate.CompileStatus,
					CompileReason:           candidate.CompileReason,
					RequiresManualReview:    candidate.RequiresManualReview,
					RuleTemplateID:          candidate.RuleTemplateID,
					ReviewStatus:            candidate.ReviewStatus,
					ReviewedBy:              candidate.ReviewedBy,
					ReviewedAt:              reviewedAt,
					CreatedAt:               candidate.CreatedAt.Format(time.RFC3339Nano),
					Evidence:                []CharterRuleReviewEvidence{},
					SemanticRuleID:          candidate.SemanticRuleID,
					SemanticIdentitySHA256:  candidate.SemanticIdentitySHA256,
					SemanticIdentityVersion: candidate.SemanticIdentityVersion,
					MergedCandidateIDs: append(
						[]string(nil),
						candidate.SemanticMemberIDs...,
					),
					MergedCandidateCount: candidate.MergedCandidateCount,
					MergedEvidenceCount:  candidate.MergedEvidenceCount,
					SourcePriority:       candidate.SourcePriority,
					SemanticRepresentative: candidate.SemanticRuleID == "" ||
						candidate.SemanticRepresentativeID == "" ||
						candidate.SemanticRepresentativeID ==
							candidate.CandidateID,
				},
			)
		}
	}
	templateSemantics, err := p.loadCharterRuleReviewTemplates(
		ctx,
		documentCandidates,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	for index := range documentCandidates {
		documentCandidates[index].RuleTemplateSemantic =
			templateSemantics[documentCandidates[index].RuleTemplateID]
	}
	selectedCandidates := semanticRepresentativeReviewCandidates(
		documentCandidates,
	)
	sourceUnits, coverage, err := p.loadCharterRuleReviewSourceUnits(
		ctx,
		batchID,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	clauseContexts, err := buildCharterClauseContexts(
		revisionID,
		fullText,
		sourceUnits,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	advisories, err := loadCharterEligibilityAdvisories(
		ctx,
		p.pool,
		batchID,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	globalHealthPrerequisites, err :=
		loadCharterGlobalHealthPrerequisites(
			ctx,
			p.pool,
			batchID,
			selected.DocID,
		)
	if err != nil {
		return CharterRuleReview{}, err
	}
	resolutionCases, err := loadCharterAdvisoryResolutionCases(
		ctx,
		p.pool,
		batchID,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	publicationSuspension, err := loadCharterPublicationSuspension(
		ctx,
		p.pool,
		batchID,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	persistedEvidence, err := p.loadCharterRuleReviewEvidence(
		ctx,
		batchID,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	assessment := assessCharterRuleEvidence(
		sourceUnits,
		documentCandidates,
		persistedEvidence,
	)
	prefilterEfficiency, err := p.loadCharterRulePrefilterEfficiency(
		ctx,
		batch.BatchID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	unitStarts := make(map[string]int, len(sourceUnits))
	for _, unit := range sourceUnits {
		unitStarts[unit.UnitID] = unit.Start
	}
	populateCharterRuleReviewCandidateEvidence(
		selectedCandidates,
		assessment.EvidenceByCandidate,
		unitStarts,
	)
	reviewValidity, reviewBlockers, err := p.loadCharterReviewValidity(
		ctx,
		batch,
		selected.DocID,
		revisionID,
		coverage,
		assessment,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	feedbacks, jobs, err := p.loadCharterRuleReviewFeedback(
		ctx,
		batchID,
		selected.DocID,
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	experiences, err := p.loadRuleExtractionExperiences(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	publishedSkill, latestDraft, err := p.loadRuleExtractionSkills(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	reviewStatus := "IN_REVIEW"
	completedBy, completedAt := "", ""
	err = p.pool.QueryRow(ctx, `
		SELECT status, COALESCE(completed_by, ''),
		       COALESCE(to_char(completed_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'), '')
		FROM rule_extraction_document_review
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		selected.DocID,
	).Scan(&reviewStatus, &completedBy, &completedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		reviewStatus, completedBy, completedAt = "IN_REVIEW", "", ""
	} else if err != nil {
		return CharterRuleReview{}, err
	}
	readinessFacts, err := p.loadCharterRuleReadiness(
		ctx,
		batchID,
		selected.DocID,
		charterRuleReadinessOptions{},
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	readiness := evaluateCharterRuleReadiness(readinessFacts)
	reviewBlockers = readiness.Blockers
	if readiness.Legacy {
		reviewValidity = "LEGACY"
	} else if hasCharterReviewBlocker(
		reviewBlockers,
		"EVIDENCE_REVIEW_NOT_ATTESTED",
	) || hasCharterReviewBlocker(
		reviewBlockers,
		"EVIDENCE_REVIEW_STALE",
	) {
		reviewValidity = "STALE"
	} else {
		reviewValidity = "VALID"
	}
	return CharterRuleReview{
		Batch: CharterRuleReviewBatch{
			BatchID:                   batch.BatchID,
			ReleaseID:                 batch.ReleaseID,
			Status:                    batch.Status,
			CandidateCount:            batch.CandidateCount,
			ExtractionContractVersion: batch.ExtractionContractVersion,
		},
		Documents:                 documents,
		SelectedDocument:          selected,
		RevisionID:                revisionID,
		FullText:                  fullText,
		ParseQuality:              parseQuality,
		Candidates:                selectedCandidates,
		Advisories:                advisories,
		GlobalHealthPrerequisites: globalHealthPrerequisites,
		SourceUnits:               sourceUnits,
		ClauseContexts:            clauseContexts,
		Coverage:                  coverage,
		PrefilterEfficiency:       prefilterEfficiency,
		Feedbacks:                 feedbacks,
		Jobs:                      jobs,
		Experiences:               experiences,
		PublishedSkill:            publishedSkill,
		LatestDraftSkill:          latestDraft,
		DocumentReviewStatus:      reviewStatus,
		ReviewCompletedBy:         completedBy,
		ReviewCompletedAt:         completedAt,
		FeedbackReasonOptions:     append([]RuleFeedbackReasonOption(nil), ruleFeedbackReasonOptions...),
		Readiness:                 readiness,
		ReviewValidity:            reviewValidity,
		ReviewBlockers:            reviewBlockers,
		ResolutionCases:           resolutionCases,
		PublicationSuspension:     publicationSuspension,
	}, nil
}

func (p *PostgresAdmin) loadCharterRuleReviewTemplates(
	ctx context.Context,
	candidates []CharterRuleReviewCandidate,
) (map[string]json.RawMessage, error) {
	templateIDs := []string{}
	seen := map[string]bool{}
	for _, candidate := range candidates {
		if candidate.RuleTemplateID == "" || seen[candidate.RuleTemplateID] {
			continue
		}
		seen[candidate.RuleTemplateID] = true
		templateIDs = append(templateIDs, candidate.RuleTemplateID)
	}
	result := map[string]json.RawMessage{}
	if len(templateIDs) == 0 {
		return result, nil
	}
	rows, err := p.pool.Query(ctx, `
		SELECT template.template_id,
		       jsonb_build_object(
		           'template_id', template.template_id,
		           'university_id', template.university_id,
		           'application_year', template.application_year,
		           'source_revision_id',
		               COALESCE(template.source_revision_id::text, ''),
		           'source_chunk_id', template.source_chunk_id,
		           'source_sha256', template.source_sha256::text,
		           'rule_key', template.rule_key,
		           'rule_type', template.rule_type,
		           'expression', template.expression,
		           'required_profile_fields',
		               template.required_profile_fields,
		           'reason_code', template.reason_code,
		           'scope_basis', template.source_scope_basis,
		           'source_scope_basis', template.source_scope_basis,
		           'major_names', to_jsonb(template.source_major_names),
		           'source_major_names', to_jsonb(template.source_major_names),
		           'special_plan_names',
		               to_jsonb(template.special_plan_names),
		           'v1_scope_exclusions',
		               template.v1_scope_exclusions,
		           'academic_unit_names',
		               to_jsonb(template.academic_unit_names),
		           'major_selectors', to_jsonb(template.major_selectors),
		           'excluded_major_selectors',
		               to_jsonb(template.excluded_major_selectors),
		           'all_majors_explicit', template.all_majors_explicit,
		           'source_scope_evidence',
		               template.source_scope_evidence,
		           'applicability_mode', template.applicability_mode,
		           'applicable_provinces',
		               to_jsonb(template.applicable_provinces),
		           'excluded_provinces',
		               to_jsonb(template.excluded_provinces)
		       )::text
		FROM rule_template template
		WHERE template.template_id = ANY($1::text[])`,
		templateIDs,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var templateID string
		var payload []byte
		if err := rows.Scan(&templateID, &payload); err != nil {
			return nil, err
		}
		result[templateID] = json.RawMessage(payload)
	}
	return result, rows.Err()
}

func semanticRepresentativeReviewCandidates(
	candidates []CharterRuleReviewCandidate,
) []CharterRuleReviewCandidate {
	byID := make(map[string]CharterRuleReviewCandidate, len(candidates))
	for _, candidate := range candidates {
		byID[candidate.CandidateID] = candidate
	}
	result := make([]CharterRuleReviewCandidate, 0, len(candidates))
	for _, candidate := range candidates {
		if !candidate.SemanticRepresentative {
			continue
		}
		candidate.ScopeCompilation = aggregateSemanticScopeCompilation(
			candidate,
			byID,
		)
		result = append(result, candidate)
	}
	return result
}

type semanticScopeCompilation struct {
	ScopeBasis          string            `json:"scope_basis"`
	SourceMajorNames    []string          `json:"source_major_names"`
	CompiledScopeStatus string            `json:"compiled_scope_status"`
	CompiledOffers      []json.RawMessage `json:"compiled_offers"`
	Matches             []json.RawMessage `json:"matches"`
	MissingMajorNames   []string          `json:"missing_major_names"`
	AmbiguousMajorNames []string          `json:"ambiguous_major_names"`
	Diagnostics         []json.RawMessage `json:"diagnostics"`
	AdapterVersion      string            `json:"adapter_version"`
	AdapterSHA256       string            `json:"adapter_sha256"`
	PlanSnapshotSHA256  string            `json:"plan_snapshot_sha256"`
	DependencySHA256    string            `json:"dependency_sha256"`
}

func aggregateSemanticScopeCompilation(
	representative CharterRuleReviewCandidate,
	candidates map[string]CharterRuleReviewCandidate,
) json.RawMessage {
	memberIDs := representative.MergedCandidateIDs
	if len(memberIDs) == 0 {
		memberIDs = []string{representative.CandidateID}
	}
	statuses := []string{}
	compilations := []semanticScopeCompilation{}
	for _, memberID := range memberIDs {
		member, ok := candidates[memberID]
		if !ok || len(member.ScopeCompilation) == 0 {
			continue
		}
		var compilation semanticScopeCompilation
		if err := json.Unmarshal(
			member.ScopeCompilation,
			&compilation,
		); err != nil {
			continue
		}
		statuses = append(statuses, compilation.CompiledScopeStatus)
		compilations = append(compilations, compilation)
	}
	if len(compilations) == 0 {
		return representative.ScopeCompilation
	}
	merged := semanticScopeCompilation{
		CompiledScopeStatus: aggregateScopeStatus(statuses),
	}
	majorNames := map[string]bool{}
	missingNames := map[string]bool{}
	ambiguousNames := map[string]bool{}
	offers := map[string]json.RawMessage{}
	matches := map[string]json.RawMessage{}
	diagnostics := map[string]json.RawMessage{}
	scopeBasis := ""
	for _, compilation := range compilations {
		if scopeBasis == "" {
			scopeBasis = compilation.ScopeBasis
		} else if scopeBasis != compilation.ScopeBasis {
			merged.CompiledScopeStatus = "NEEDS_REVIEW"
		}
		for _, name := range compilation.SourceMajorNames {
			majorNames[strings.TrimSpace(name)] = true
		}
		for _, name := range compilation.MissingMajorNames {
			missingNames[strings.TrimSpace(name)] = true
		}
		for _, name := range compilation.AmbiguousMajorNames {
			ambiguousNames[strings.TrimSpace(name)] = true
		}
		addRawJSONObjects(offers, compilation.CompiledOffers)
		addRawJSONObjects(matches, compilation.Matches)
		addRawJSONObjects(diagnostics, compilation.Diagnostics)
		if merged.AdapterVersion == "" {
			merged.AdapterVersion = compilation.AdapterVersion
			merged.AdapterSHA256 = compilation.AdapterSHA256
			merged.PlanSnapshotSHA256 = compilation.PlanSnapshotSHA256
			merged.DependencySHA256 = compilation.DependencySHA256
		}
	}
	merged.ScopeBasis = scopeBasis
	merged.SourceMajorNames = sortedNonEmptyStrings(majorNames)
	merged.MissingMajorNames = sortedNonEmptyStrings(missingNames)
	merged.AmbiguousMajorNames = sortedNonEmptyStrings(ambiguousNames)
	merged.CompiledOffers = sortedRawJSONObjects(offers)
	merged.Matches = sortedRawJSONObjects(matches)
	merged.Diagnostics = sortedRawJSONObjects(diagnostics)
	payload, err := json.Marshal(merged)
	if err != nil {
		return representative.ScopeCompilation
	}
	return json.RawMessage(payload)
}

func aggregateScopeStatus(statuses []string) string {
	if len(statuses) == 0 {
		return ""
	}
	seen := map[string]bool{}
	for _, status := range statuses {
		seen[status] = true
	}
	for _, status := range []string{"INVALID", "AMBIGUOUS", "NEEDS_REVIEW"} {
		if seen[status] {
			return status
		}
	}
	if seen["PARTIAL"] {
		return "PARTIAL"
	}
	if len(seen) == 1 && seen["NOT_APPLICABLE"] {
		return "NOT_APPLICABLE"
	}
	return "COMPILED"
}

func addRawJSONObjects(
	target map[string]json.RawMessage,
	values []json.RawMessage,
) {
	for _, value := range values {
		target[string(value)] = value
	}
}

func sortedRawJSONObjects(
	values map[string]json.RawMessage,
) []json.RawMessage {
	keys := make([]string, 0, len(values))
	for key := range values {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	result := make([]json.RawMessage, 0, len(keys))
	for _, key := range keys {
		result = append(result, values[key])
	}
	return result
}

func sortedNonEmptyStrings(values map[string]bool) []string {
	result := make([]string, 0, len(values))
	for value := range values {
		if value != "" {
			result = append(result, value)
		}
	}
	sort.Strings(result)
	return result
}

func aggregateSemanticCandidateEvidence(
	memberIDs []string,
	evidenceByCandidate map[string][]CharterRuleReviewEvidence,
	unitStarts map[string]int,
) []CharterRuleReviewEvidence {
	seen := map[string]bool{}
	result := []CharterRuleReviewEvidence{}
	for _, memberID := range memberIDs {
		for _, evidence := range evidenceByCandidate[memberID] {
			key := strings.Join([]string{
				evidence.SourceUnitID,
				fmt.Sprint(evidence.Start),
				fmt.Sprint(evidence.End),
				evidence.Role,
				evidence.QuoteSHA256,
				evidence.SourceUnitSHA256,
			}, "\x00")
			if seen[key] {
				continue
			}
			seen[key] = true
			result = append(result, evidence)
		}
	}
	sort.Slice(result, func(i, j int) bool {
		leftUnit := unitStarts[result[i].SourceUnitID]
		rightUnit := unitStarts[result[j].SourceUnitID]
		if leftUnit != rightUnit {
			return leftUnit < rightUnit
		}
		if result[i].Start != result[j].Start {
			return result[i].Start < result[j].Start
		}
		if result[i].End != result[j].End {
			return result[i].End < result[j].End
		}
		return result[i].Role < result[j].Role
	})
	return result
}

func populateCharterRuleReviewCandidateEvidence(
	candidates []CharterRuleReviewCandidate,
	evidenceByCandidate map[string][]CharterRuleReviewEvidence,
	unitStarts map[string]int,
) {
	for index := range candidates {
		candidate := &candidates[index]
		primary := aggregateSemanticCandidateEvidence(
			[]string{candidate.CandidateID},
			evidenceByCandidate,
			unitStarts,
		)
		candidate.PrimaryEvidence = append(
			[]CharterRuleReviewEvidence(nil),
			primary...,
		)
		memberIDs := candidate.MergedCandidateIDs
		if len(memberIDs) == 0 {
			memberIDs = []string{candidate.CandidateID}
		}
		items := aggregateSemanticCandidateEvidence(
			memberIDs,
			evidenceByCandidate,
			unitStarts,
		)
		candidate.Evidence = items

		canonical := make([]canonicalCharterEvidence, 0, len(items))
		for _, item := range items {
			canonical = append(canonical, canonicalCharterEvidence{
				CandidateID:      candidate.CandidateID,
				SourceUnitID:     item.SourceUnitID,
				Start:            item.Start,
				End:              item.End,
				QuoteSHA256:      item.QuoteSHA256,
				EvidenceRole:     item.Role,
				SourceUnitSHA256: item.SourceUnitSHA256,
			})
		}
		candidate.EvidenceSetSHA256 = charterEvidenceHash(canonical)
		if len(items) > 0 {
			candidate.MergedEvidenceCount = len(items)
		}
	}
}

func rawJSON(value string) json.RawMessage {
	if strings.TrimSpace(value) == "" {
		return json.RawMessage("null")
	}
	return json.RawMessage(value)
}

func normalizedFeedbackStrings(values []string) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, value := range values {
		value = strings.TrimSpace(value)
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	return result
}

func loadSourceUnitFeedback(
	ctx context.Context,
	tx pgx.Tx,
	accountID string,
	input RuleExtractionFeedbackInput,
) (sourceUnitFeedback, error) {
	result := sourceUnitFeedback{}
	if input.ClauseID != "" || input.ClauseSection != "" ||
		input.ClauseStart != 0 || input.ClauseEnd != 0 ||
		input.ClauseText != "" || input.ClauseSHA256 != "" {
		return result, ErrAdminConflict
	}
	var unitSnapshot string
	if err := tx.QueryRow(ctx, `
		SELECT unit_snapshot_sha256
		FROM rule_extraction_coverage
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		input.BatchID,
		input.DocID,
	).Scan(&unitSnapshot); errors.Is(err, pgx.ErrNoRows) {
		return result, ErrAdminConflict
	} else if err != nil {
		return result, err
	}
	result.UnitSnapshotSHA256 = unitSnapshot

	units := []sourceUnitFeedbackUnit{}
	if input.FeedbackKind == ruleFeedbackWrongRule {
		if input.CandidateID == "" || input.SemanticRuleID == "" ||
			len(input.EvidenceIDs) == 0 ||
			input.ClauseGroupID != "" {
			return result, ErrAdminConflict
		}
		var representativeID, docID, status string
		if err := tx.QueryRow(ctx, `
			SELECT representative_candidate_id::text, doc_id, status
			FROM rule_extraction_semantic_rule
			WHERE batch_id = $1::uuid
			  AND semantic_rule_id = $2
			FOR UPDATE`,
			input.BatchID,
			input.SemanticRuleID,
		).Scan(
			&representativeID,
			&docID,
			&status,
		); errors.Is(err, pgx.ErrNoRows) {
			return result, ErrAdminConflict
		} else if err != nil {
			return result, err
		}
		if docID != input.DocID ||
			representativeID != input.CandidateID ||
			status != "CURRENT" {
			return result, ErrAdminConflict
		}

		var memberCount, approvedCount int
		if err := tx.QueryRow(ctx, `
			SELECT COUNT(*)::int,
			       COUNT(*) FILTER (
			           WHERE candidate.review_status IN (
			               'APPROVED', 'AUTO_APPROVED'
			           )
			       )::int
			FROM rule_extraction_semantic_member member
			JOIN rule_extraction_candidate candidate
			  ON candidate.batch_id = member.batch_id
			 AND candidate.candidate_id = member.candidate_id
			WHERE member.batch_id = $1::uuid
			  AND member.semantic_rule_id = $2
			  AND member.active`,
			input.BatchID,
			input.SemanticRuleID,
		).Scan(&memberCount, &approvedCount); err != nil {
			return result, err
		}
		if memberCount == 0 || approvedCount != 0 {
			return result, ErrAdminConflict
		}

		evidenceIDs := normalizedFeedbackStrings(input.EvidenceIDs)
		if len(evidenceIDs) == 0 ||
			len(evidenceIDs) > sourceUnitFeedbackEvidenceLimit {
			return result, ErrAdminConflict
		}
		rows, err := tx.Query(ctx, `
			SELECT evidence.candidate_id::text, evidence.evidence_id,
			       evidence.source_unit_id
			FROM rule_evidence evidence
			JOIN rule_extraction_semantic_member member
			  ON member.batch_id = evidence.batch_id
			 AND member.candidate_id = evidence.candidate_id
			WHERE evidence.batch_id = $1::uuid
			  AND member.semantic_rule_id = $2
			  AND member.active
			  AND evidence.evidence_id = ANY($3::text[])
			ORDER BY member.ordinal, evidence.ordinal`,
			input.BatchID,
			input.SemanticRuleID,
			evidenceIDs,
		)
		if err != nil {
			return result, err
		}
		seenEvidence := map[string]bool{}
		for rows.Next() {
			var item sourceUnitFeedbackEvidence
			if err := rows.Scan(
				&item.CandidateID,
				&item.EvidenceID,
				&item.SourceUnitID,
			); err != nil {
				rows.Close()
				return result, err
			}
			seenEvidence[item.EvidenceID] = true
			result.Evidence = append(result.Evidence, item)
		}
		if err := rows.Err(); err != nil {
			rows.Close()
			return result, err
		}
		rows.Close()
		if len(result.Evidence) != len(evidenceIDs) {
			return result, ErrAdminConflict
		}

		requested := map[string]bool{}
		for _, unitID := range input.SourceUnitIDs {
			unitID = strings.TrimSpace(unitID)
			if unitID != "" {
				requested[unitID] = true
			}
		}
		for _, evidence := range result.Evidence {
			requested[evidence.SourceUnitID] = true
		}
		groupUnitRows, err := tx.Query(ctx, `
			SELECT DISTINCT evidence.source_unit_id
			FROM rule_evidence evidence
			JOIN rule_extraction_semantic_member member
			  ON member.batch_id = evidence.batch_id
			 AND member.candidate_id = evidence.candidate_id
			WHERE member.batch_id = $1::uuid
			  AND member.semantic_rule_id = $2
			  AND member.active`,
			input.BatchID,
			input.SemanticRuleID,
		)
		if err != nil {
			return result, err
		}
		for groupUnitRows.Next() {
			var unitID string
			if err := groupUnitRows.Scan(&unitID); err != nil {
				groupUnitRows.Close()
				return result, err
			}
			requested[unitID] = true
		}
		if err := groupUnitRows.Err(); err != nil {
			groupUnitRows.Close()
			return result, err
		}
		groupUnitRows.Close()
		unitIDs := make([]string, 0, len(requested))
		for unitID := range requested {
			unitIDs = append(unitIDs, unitID)
		}
		units, err = loadSourceUnitFeedbackUnits(
			ctx,
			tx,
			input.BatchID,
			input.DocID,
			unitIDs,
		)
		if err != nil || len(units) != len(requested) {
			return result, ErrAdminConflict
		}
		if _, err := tx.Exec(ctx, `
			UPDATE rule_extraction_candidate candidate
			SET review_status = 'REJECTED',
			    reviewed_by = $3,
			    reviewed_at = clock_timestamp()
			FROM rule_extraction_semantic_member member
			WHERE candidate.batch_id = $1::uuid
			  AND member.batch_id = candidate.batch_id
			  AND member.candidate_id = candidate.candidate_id
			  AND member.semantic_rule_id = $2
			  AND member.active`,
			input.BatchID,
			input.SemanticRuleID,
			accountID,
		); err != nil {
			return result, err
		}
	} else {
		if input.CandidateID != "" || input.SemanticRuleID != "" ||
			len(input.EvidenceIDs) != 0 {
			return result, ErrAdminConflict
		}
		switch input.FeedbackKind {
		case ruleFeedbackMissingAdvisory:
			unitIDs := normalizedFeedbackStrings(input.SourceUnitIDs)
			if strings.TrimSpace(input.ClauseGroupID) != "" ||
				len(unitIDs) != 1 {
				return result, ErrAdminConflict
			}
			var err error
			units, err = loadSourceUnitFeedbackUnits(
				ctx,
				tx,
				input.BatchID,
				input.DocID,
				unitIDs,
			)
			if err != nil || len(units) != len(unitIDs) {
				return result, ErrAdminConflict
			}
			var disposition, dispositionSource string
			err = tx.QueryRow(ctx, `
				SELECT COALESCE(disposition.disposition, ''),
				       COALESCE(
				           disposition.disposition_source,
				           ''
				       )
				FROM rule_source_unit unit
				LEFT JOIN rule_source_unit_disposition disposition
				  ON disposition.batch_id = unit.batch_id
				 AND disposition.unit_id = unit.unit_id
				WHERE unit.batch_id = $1::uuid
				  AND unit.doc_id = $2
				  AND unit.unit_id = $3
				FOR UPDATE OF unit`,
				input.BatchID,
				input.DocID,
				unitIDs[0],
			).Scan(&disposition, &dispositionSource)
			if errors.Is(err, pgx.ErrNoRows) {
				return result, ErrAdminConflict
			} else if err != nil {
				return result, err
			}
			if !canReextractMissingAdvisory(
				disposition,
				dispositionSource,
			) {
				return result, ErrAdminConflict
			}
		case ruleFeedbackMissingRule:
			if (len(input.SourceUnitIDs) > 0) ==
				(strings.TrimSpace(input.ClauseGroupID) != "") {
				return result, ErrAdminConflict
			}
			if input.ClauseGroupID != "" {
				rows, err := tx.Query(ctx, `
					SELECT unit_id, doc_id, clause_group_id, ordinal,
					       source_section, start_offset, end_offset,
					       text_content
					FROM rule_source_unit
					WHERE batch_id = $1::uuid
					  AND doc_id = $2
					  AND clause_group_id = $3
					ORDER BY ordinal`,
					input.BatchID,
					input.DocID,
					input.ClauseGroupID,
				)
				if err != nil {
					return result, err
				}
				for rows.Next() {
					var unit sourceUnitFeedbackUnit
					if err := rows.Scan(
						&unit.UnitID,
						&unit.DocID,
						&unit.ClauseGroupID,
						&unit.Ordinal,
						&unit.SourceSection,
						&unit.Start,
						&unit.End,
						&unit.Text,
					); err != nil {
						rows.Close()
						return result, err
					}
					units = append(units, unit)
				}
				if err := rows.Err(); err != nil {
					rows.Close()
					return result, err
				}
				rows.Close()
			} else {
				unitIDs := normalizedFeedbackStrings(
					input.SourceUnitIDs,
				)
				if len(unitIDs) == 0 {
					return result, ErrAdminConflict
				}
				var err error
				units, err = loadSourceUnitFeedbackUnits(
					ctx,
					tx,
					input.BatchID,
					input.DocID,
					unitIDs,
				)
				if err != nil || len(units) != len(unitIDs) {
					return result, ErrAdminConflict
				}
			}
		default:
			return result, ErrAdminConflict
		}
	}
	if len(units) == 0 {
		return result, ErrAdminConflict
	}
	sort.Slice(units, func(i, j int) bool {
		return units[i].Ordinal < units[j].Ordinal
	})
	texts := make([]string, 0, len(units))
	for _, unit := range units {
		result.UnitIDs = append(result.UnitIDs, unit.UnitID)
		result.Ordinals = append(result.Ordinals, unit.Ordinal)
		texts = append(texts, unit.Text)
	}
	result.ClauseID = units[0].UnitID
	result.ClauseSection = units[0].SourceSection
	result.ClauseStart = units[0].Start
	result.ClauseEnd = units[len(units)-1].End
	result.ClauseText = strings.Join(texts, "\n")
	result.ClauseSHA256 = sha256Hex(result.ClauseText)
	return result, nil
}

func canReextractMissingAdvisory(
	disposition string,
	dispositionSource string,
) bool {
	return disposition == "UNSUPPORTED" &&
		dispositionSource !=
			deterministicUnscopedHealthDispositionSource
}

func loadSourceUnitFeedbackUnits(
	ctx context.Context,
	tx pgx.Tx,
	batchID string,
	docID string,
	unitIDs []string,
) ([]sourceUnitFeedbackUnit, error) {
	rows, err := tx.Query(ctx, `
		SELECT unit_id, doc_id, clause_group_id, ordinal,
		       source_section, start_offset, end_offset, text_content
		FROM rule_source_unit
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND unit_id = ANY($3::text[])
		ORDER BY ordinal`,
		batchID,
		docID,
		unitIDs,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	units := []sourceUnitFeedbackUnit{}
	for rows.Next() {
		var unit sourceUnitFeedbackUnit
		if err := rows.Scan(
			&unit.UnitID,
			&unit.DocID,
			&unit.ClauseGroupID,
			&unit.Ordinal,
			&unit.SourceSection,
			&unit.Start,
			&unit.End,
			&unit.Text,
		); err != nil {
			return nil, err
		}
		units = append(units, unit)
	}
	return units, rows.Err()
}

func staleCharterReviewOutputs(
	ctx context.Context,
	tx pgx.Tx,
	batchID string,
	docID string,
) error {
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_document_review (batch_id, doc_id, status)
		VALUES ($1::uuid, $2, 'IN_REVIEW')
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			status = 'IN_REVIEW',
			completed_by = NULL,
			completed_at = NULL,
			updated_at = clock_timestamp()`,
		batchID,
		docID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_review_plan
		SET status = 'STALE',
		    revision = revision + 1,
		    updated_at = clock_timestamp()
		WHERE batch_id = $1::uuid AND status <> 'STALE'`,
		batchID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_rule_set
		SET status = 'STALE',
		    updated_at = clock_timestamp()
		WHERE batch_id = $1::uuid
		  AND doc_id = $2
		  AND status <> 'STALE'`,
		batchID,
		docID,
	); err != nil {
		return err
	}
	return nil
}

func (p *PostgresAdmin) SubmitRuleExtractionFeedback(
	ctx context.Context,
	accountID string,
	input RuleExtractionFeedbackInput,
) (CharterRuleReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleReview{}, err
	}
	input.DocID = strings.TrimSpace(input.DocID)
	input.CandidateID = strings.TrimSpace(input.CandidateID)
	input.FeedbackKind = strings.ToUpper(strings.TrimSpace(input.FeedbackKind))
	input.ReasonCode = strings.ToUpper(strings.TrimSpace(input.ReasonCode))
	input.ReviewNote = strings.TrimSpace(input.ReviewNote)
	input.ClauseID = strings.TrimSpace(input.ClauseID)
	input.ClauseSection = strings.TrimSpace(input.ClauseSection)
	input.ClauseText = strings.TrimSpace(input.ClauseText)
	input.ClauseSHA256 = strings.ToLower(strings.TrimSpace(input.ClauseSHA256))
	input.SemanticRuleID = strings.TrimSpace(input.SemanticRuleID)
	input.SourceUnitIDs = normalizedFeedbackStrings(input.SourceUnitIDs)
	input.ClauseGroupID = strings.TrimSpace(input.ClauseGroupID)
	input.EvidenceIDs = normalizedFeedbackStrings(input.EvidenceIDs)
	input.TargetContractVersion = strings.ToUpper(
		strings.TrimSpace(input.TargetContractVersion),
	)
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.DocID == "" || input.ReviewNote == "" ||
		input.IdempotencyKey == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	label, ok := ruleFeedbackReasonLabel(input.FeedbackKind, input.ReasonCode)
	if !ok {
		return CharterRuleReview{}, ErrAdminConflict
	}

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var batchSnapshot, extractionContract string
	if err := tx.QueryRow(ctx, `
		SELECT source_snapshot_sha256, extraction_contract_version
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid
		FOR UPDATE`,
		input.BatchID,
	).Scan(&batchSnapshot, &extractionContract); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleReview{}, err
	}
	if input.TargetContractVersion == "" {
		if extractionContract == "SOURCE_UNIT_COVERAGE_V1" {
			input.TargetContractVersion = ruleFeedbackTargetSourceUnit
		} else {
			input.TargetContractVersion = ruleFeedbackTargetLegacy
		}
	}
	if input.TargetContractVersion == ruleFeedbackTargetSourceUnit {
		if extractionContract != "SOURCE_UNIT_COVERAGE_V1" {
			return CharterRuleReview{}, ErrAdminConflict
		}
	} else if input.TargetContractVersion == ruleFeedbackTargetLegacy {
		if extractionContract != "LEGACY_CHUNK_V1" {
			return CharterRuleReview{}, ErrAdminConflict
		}
	} else {
		return CharterRuleReview{}, ErrAdminConflict
	}
	var existingFeedbackID string
	err = tx.QueryRow(ctx, `
		SELECT feedback_id::text
		FROM rule_extraction_feedback
		WHERE idempotency_key = $1`,
		input.IdempotencyKey,
	).Scan(&existingFeedbackID)
	if err == nil {
		if err := tx.Commit(ctx); err != nil {
			return CharterRuleReview{}, err
		}
		return p.GetCharterRuleReview(
			ctx,
			accountID,
			input.BatchID,
			input.DocID,
		)
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, err
	}

	sourceFeedback := sourceUnitFeedback{}
	if input.TargetContractVersion == ruleFeedbackTargetSourceUnit {
		sourceFeedback, err = loadSourceUnitFeedback(
			ctx,
			tx,
			accountID,
			input,
		)
		if err != nil {
			return CharterRuleReview{}, err
		}
		input.ClauseID = sourceFeedback.ClauseID
		input.ClauseSection = sourceFeedback.ClauseSection
		input.ClauseStart = sourceFeedback.ClauseStart
		input.ClauseEnd = sourceFeedback.ClauseEnd
		input.ClauseText = sourceFeedback.ClauseText
		input.ClauseSHA256 = sourceFeedback.ClauseSHA256
	} else {
		if input.ClauseID == "" || input.ClauseText == "" ||
			input.SemanticRuleID != "" ||
			len(input.SourceUnitIDs) != 0 ||
			input.ClauseGroupID != "" ||
			len(input.EvidenceIDs) != 0 {
			return CharterRuleReview{}, ErrAdminConflict
		}
		revisionID, err := charterRevisionIDFromDocID(input.DocID)
		if err != nil {
			return CharterRuleReview{}, ErrAdminConflict
		}
		var fullText string
		if err := tx.QueryRow(ctx, `
			SELECT text_content
			FROM charter_processing_artifact
			WHERE revision_id = $1::uuid
			  AND artifact_kind = 'PARSED_TEXT'
			  AND artifact_id = 'parsed-text-v1'`,
			revisionID,
		).Scan(&fullText); errors.Is(err, pgx.ErrNoRows) {
			return CharterRuleReview{}, ErrAdminNotFound
		} else if err != nil {
			return CharterRuleReview{}, err
		}
		computedStart := strings.Index(fullText, input.ClauseText)
		if computedStart < 0 {
			return CharterRuleReview{}, ErrAdminConflict
		}
		input.ClauseSHA256 = sha256Hex(input.ClauseText)
		input.ClauseStart = computedStart
		input.ClauseEnd = computedStart + len(input.ClauseText)
		if input.FeedbackKind == ruleFeedbackWrongRule {
			var status, candidateDoc string
			if err := tx.QueryRow(ctx, `
				SELECT review_status, COALESCE(doc_id, '')
				FROM rule_extraction_candidate
				WHERE candidate_id = $1::uuid AND batch_id = $2::uuid
				FOR UPDATE`,
				input.CandidateID,
				input.BatchID,
			).Scan(&status, &candidateDoc); errors.Is(err, pgx.ErrNoRows) {
				return CharterRuleReview{}, ErrAdminConflict
			} else if err != nil {
				return CharterRuleReview{}, err
			}
			if candidateDoc != input.DocID ||
				(status == "APPROVED" || status == "AUTO_APPROVED") {
				return CharterRuleReview{}, ErrAdminConflict
			}
			if _, err := tx.Exec(ctx, `
				UPDATE rule_extraction_candidate
				SET review_status = 'REJECTED',
				    reviewed_by = $2,
				    reviewed_at = clock_timestamp()
				WHERE candidate_id = $1::uuid`,
				input.CandidateID,
				accountID,
			); err != nil {
				return CharterRuleReview{}, err
			}
		} else if input.FeedbackKind != ruleFeedbackMissingRule {
			return CharterRuleReview{}, ErrAdminConflict
		}
	}
	var skillVersionID, skillContentSHA256 string
	if err := tx.QueryRow(ctx, `
		SELECT skill_version_id, content_sha256
		FROM rule_extraction_skill_version
		WHERE status = 'PUBLISHED'`,
	).Scan(&skillVersionID, &skillContentSHA256); err != nil {
		return CharterRuleReview{}, err
	}
	sourceExtractionVersion := sourceUnitExtractionVersion
	if input.TargetContractVersion == ruleFeedbackTargetSourceUnit {
		if err := tx.QueryRow(ctx, `
			SELECT COALESCE(
				NULLIF(policy.extraction_version, ''),
				$2
			)
			FROM rule_extraction_batch batch
			LEFT JOIN charter_rule_extraction_rollout_policy policy
			  ON policy.policy_version = batch.rollout_policy_version
			WHERE batch.batch_id = $1::uuid`,
			input.BatchID,
			sourceUnitExtractionVersion,
		).Scan(&sourceExtractionVersion); err != nil {
			return CharterRuleReview{}, err
		}
	}
	var feedbackID, jobID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO rule_extraction_feedback (
			batch_id, doc_id, candidate_id, feedback_kind,
			reason_code, reason_label, review_note,
			clause_id, clause_section, clause_start, clause_end,
			clause_text, clause_sha256, source_snapshot_sha256,
			semantic_rule_id, target_contract_version,
			reviewed_by, idempotency_key
		) VALUES (
			$1::uuid, $2, NULLIF($3, '')::uuid, $4,
			$5, $6, $7, $8, $9, $10, $11, $12, $13, $14,
			NULLIF($15, ''), $16, $17, $18
		)
		RETURNING feedback_id::text`,
		input.BatchID,
		input.DocID,
		input.CandidateID,
		input.FeedbackKind,
		input.ReasonCode,
		label,
		input.ReviewNote,
		input.ClauseID,
		input.ClauseSection,
		input.ClauseStart,
		input.ClauseEnd,
		input.ClauseText,
		input.ClauseSHA256,
		batchSnapshot,
		input.SemanticRuleID,
		input.TargetContractVersion,
		accountID,
		input.IdempotencyKey,
	).Scan(&feedbackID); err != nil {
		return CharterRuleReview{}, err
	}
	if input.TargetContractVersion == ruleFeedbackTargetSourceUnit {
		reextractPromptKey, reextractPromptVersion,
			reextractSchemaKey, reextractSchemaVersion :=
			sourceUnitReextractionVersions(
				sourceExtractionVersion,
			)
		for index, unitID := range sourceFeedback.UnitIDs {
			if _, err := tx.Exec(ctx, `
				INSERT INTO rule_extraction_feedback_unit (
					batch_id, feedback_id, unit_id, ordinal
				) VALUES ($1::uuid, $2::uuid, $3, $4)`,
				input.BatchID,
				feedbackID,
				unitID,
				index,
			); err != nil {
				return CharterRuleReview{}, err
			}
		}
		for index, evidence := range sourceFeedback.Evidence {
			if _, err := tx.Exec(ctx, `
				INSERT INTO rule_extraction_feedback_evidence (
					batch_id, feedback_id, candidate_id,
					evidence_id, ordinal
				) VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5)`,
				input.BatchID,
				feedbackID,
				evidence.CandidateID,
				evidence.EvidenceID,
				index,
			); err != nil {
				return CharterRuleReview{}, err
			}
		}
		if err := tx.QueryRow(ctx, `
			INSERT INTO rule_reextraction_job (
				feedback_id, skill_version_id, source_snapshot_sha256,
				unit_snapshot_sha256, skill_content_sha256,
				extraction_version, prompt_key, prompt_version,
				schema_key, schema_version,
				reextraction_contract_version
			) VALUES (
				$1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11
			)
			RETURNING job_id::text`,
			feedbackID,
			skillVersionID,
			batchSnapshot,
			sourceFeedback.UnitSnapshotSHA256,
			skillContentSHA256,
			sourceExtractionVersion,
			reextractPromptKey,
			reextractPromptVersion,
			reextractSchemaKey,
			reextractSchemaVersion,
			ruleReextractionSourceUnit,
		).Scan(&jobID); err != nil {
			return CharterRuleReview{}, err
		}
		for index, unitID := range sourceFeedback.UnitIDs {
			if _, err := tx.Exec(ctx, `
				INSERT INTO rule_reextraction_job_unit (
					job_id, batch_id, unit_id, original_ordinal
				) VALUES ($1::uuid, $2::uuid, $3, $4)`,
				jobID,
				input.BatchID,
				unitID,
				sourceFeedback.Ordinals[index],
			); err != nil {
				return CharterRuleReview{}, err
			}
		}
	} else {
		if err := tx.QueryRow(ctx, `
			INSERT INTO rule_reextraction_job (
				feedback_id, skill_version_id, source_snapshot_sha256,
				unit_snapshot_sha256, skill_content_sha256,
				extraction_version, prompt_key, prompt_version,
				schema_key, schema_version,
				reextraction_contract_version
			) VALUES (
				$1::uuid, $2, $3, $3, $4, 'legacy-v1', $5, $6, $7, $8, $9
			)
			RETURNING job_id::text`,
			feedbackID,
			skillVersionID,
			batchSnapshot,
			skillContentSHA256,
			"m8_rule_reextract",
			"v1",
			"m8_rule_extract_v1",
			"v7",
			ruleReextractionLegacy,
		).Scan(&jobID); err != nil {
			return CharterRuleReview{}, err
		}
	}
	if err := staleCharterReviewOutputs(
		ctx,
		tx,
		input.BatchID,
		input.DocID,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleReview{}, err
	}
	return p.GetCharterRuleReview(
		ctx,
		accountID,
		input.BatchID,
		input.DocID,
	)
}

func (p *PostgresAdmin) CompleteCharterRuleExtractionReview(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) (CharterRuleReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleReview{}, err
	}
	batchID = strings.TrimSpace(batchID)
	docID = strings.TrimSpace(docID)
	if batchID == "" || docID == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var lockedBatchID string
	if err := tx.QueryRow(ctx, `
		SELECT batch_id::text
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid
		FOR UPDATE`,
		batchID,
	).Scan(&lockedBatchID); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleReview{}, err
	}
	facts, err := loadCharterRuleReadiness(
		ctx,
		tx,
		batchID,
		docID,
		charterRuleReadinessOptions{},
	)
	if err != nil {
		return CharterRuleReview{}, err
	}
	readiness := evaluateCharterRuleReadiness(facts)
	if err := ensureCharterRuleReviewAttestation(
		ctx,
		tx,
		accountID,
		batchID,
		docID,
		facts,
		readiness,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleReview{}, err
	}
	return p.GetCharterRuleReview(ctx, accountID, batchID, docID)
}

func ensureCharterRuleReviewAttestation(
	ctx context.Context,
	tx pgx.Tx,
	accountID string,
	batchID string,
	docID string,
	facts charterRuleReadinessFacts,
	readiness CharterRuleExtractionReadiness,
) error {
	if !readiness.CanCompleteReview || facts.Coverage == nil {
		return ErrAdminConflict
	}
	parseQualitySnapshot := charterParseQualitySnapshotHash(
		facts.ParseQuality,
	)
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_review_attestation (
			attestation_id, batch_id, doc_id, revision_id,
			source_snapshot_sha256, unit_snapshot_sha256,
			coverage_ledger_sha256, evidence_set_sha256,
			review_snapshot_sha256, attested_by,
			parse_artifact_id, parse_artifact_sha256,
			parse_quality_policy_version, parse_quality_status,
			parse_quality_diagnostics_sha256
		) VALUES (
			$1::uuid, $2::uuid, $3, $4::uuid,
			$5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15
		)
		ON CONFLICT (batch_id, doc_id, review_snapshot_sha256)
		DO NOTHING`,
		uuid.NewString(),
		batchID,
		docID,
		facts.RevisionID,
		facts.Coverage.SourceSnapshotSHA256,
		facts.Coverage.UnitSnapshotSHA256,
		facts.Coverage.LedgerSHA256,
		facts.EvidenceSetSHA256,
		readiness.ReviewSnapshot,
		accountID,
		facts.ParseQuality.ArtifactID,
		facts.ParseQuality.ArtifactSHA256,
		facts.ParseQuality.QualityPolicyVersion,
		facts.ParseQuality.Status,
		parseQualitySnapshot,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_document_review (
			batch_id, doc_id, status, completed_by, completed_at
		) VALUES (
			$1::uuid, $2, 'COMPLETED', $3, clock_timestamp()
		)
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			status = 'COMPLETED',
			completed_by = EXCLUDED.completed_by,
			completed_at = clock_timestamp(),
			updated_at = clock_timestamp()`,
		batchID,
		docID,
		accountID,
	); err != nil {
		return err
	}
	return nil
}

func (p *PostgresAdmin) RetryRuleReextractionJob(
	ctx context.Context,
	accountID string,
	jobID string,
) (CharterRuleReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleReview{}, err
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var batchID, docID, status, contractVersion string
	var extractionVersion string
	if err := tx.QueryRow(ctx, `
		SELECT feedback.batch_id::text, feedback.doc_id, job.status,
		       job.reextraction_contract_version,
		       COALESCE(job.extraction_version, '')
		FROM rule_reextraction_job job
		JOIN rule_extraction_feedback feedback
		  ON feedback.feedback_id = job.feedback_id
		WHERE job.job_id = $1::uuid
		FOR UPDATE OF job`,
		jobID,
	).Scan(
		&batchID,
		&docID,
		&status,
		&contractVersion,
		&extractionVersion,
	); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleReview{}, err
	}
	if status != "FAILED" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	promptKey, promptVersion, schemaKey, schemaVersion :=
		reextractionRetryVersions(
			contractVersion,
			extractionVersion,
		)
	if _, err := tx.Exec(ctx, `
		UPDATE rule_reextraction_job
		SET status = 'QUEUED',
		    session_id = NULL,
		    run_id = NULL,
		    result_json = '{}'::jsonb,
		    error_message = '',
		    attempt_count = 0,
		    started_at = NULL,
		    completed_at = NULL,
		    lease_owner = '',
		    lease_epoch = lease_epoch + 1,
		    lease_expires_at = NULL,
		    heartbeat_at = NULL,
		    deadline_at = NULL,
		    prompt_key = CASE
		        WHEN $2 = '' THEN prompt_key ELSE $2
		    END,
		    prompt_version = CASE
		        WHEN $3 = '' THEN prompt_version ELSE $3
		    END,
		    schema_key = CASE
		        WHEN $4 = '' THEN schema_key ELSE $4
		    END,
		    schema_version = CASE
		        WHEN $5 = '' THEN schema_version ELSE $5
		    END
		WHERE job_id = $1::uuid`,
		jobID,
		promptKey,
		promptVersion,
		schemaKey,
		schemaVersion,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO rule_extraction_document_review (batch_id, doc_id, status)
		VALUES ($1::uuid, $2, 'IN_REVIEW')
		ON CONFLICT (batch_id, doc_id) DO UPDATE SET
			status = 'IN_REVIEW',
			completed_by = NULL,
			completed_at = NULL,
			updated_at = clock_timestamp()`,
		batchID,
		docID,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterRuleReview{}, err
	}
	return p.GetCharterRuleReview(ctx, accountID, batchID, docID)
}

func reextractionRetryVersions(
	contractVersion string,
	extractionVersion string,
) (promptKey, promptVersion, schemaKey, schemaVersion string) {
	if contractVersion != ruleReextractionSourceUnit {
		return "", "", "", ""
	}
	return sourceUnitReextractionVersions(extractionVersion)
}

func sourceUnitReextractionVersions(
	extractionVersion string,
) (promptKey, promptVersion, schemaKey, schemaVersion string) {
	if extractionVersion == charterClauseContextExtractionVersionV6 {
		return charterClauseContextReextractPromptKey,
			charterClauseContextReextractPromptVersionV15,
			charterClauseContextSchemaKey,
			charterClauseContextSchemaVersion
	}
	if extractionVersion == charterClauseContextExtractionVersion {
		return charterClauseContextReextractPromptKey,
			charterClauseContextReextractPromptVer,
			charterClauseContextSchemaKey,
			charterClauseContextSchemaVersion
	}
	return sourceUnitReextractPromptKey,
		sourceUnitReextractPromptVer,
		sourceUnitExtractionSchemaKey,
		sourceUnitExtractionSchemaVer
}

func (p *PostgresAdmin) PublishRuleExtractionSkill(
	ctx context.Context,
	accountID string,
	skillVersionID string,
) (RuleExtractionSkill, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_PUBLISHER"); err != nil {
		return RuleExtractionSkill{}, err
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return RuleExtractionSkill{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var status string
	if err := tx.QueryRow(ctx, `
		SELECT status
		FROM rule_extraction_skill_version
		WHERE skill_version_id = $1
		FOR UPDATE`,
		skillVersionID,
	).Scan(&status); errors.Is(err, pgx.ErrNoRows) {
		return RuleExtractionSkill{}, ErrAdminNotFound
	} else if err != nil {
		return RuleExtractionSkill{}, err
	}
	if status != "DRAFT" {
		return RuleExtractionSkill{}, ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_skill_version
		SET status = 'SUPERSEDED'
		WHERE status = 'PUBLISHED'`); err != nil {
		return RuleExtractionSkill{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_extraction_skill_version
		SET status = 'PUBLISHED',
		    published_by = $2,
		    published_at = clock_timestamp()
		WHERE skill_version_id = $1`,
		skillVersionID,
		accountID,
	); err != nil {
		return RuleExtractionSkill{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return RuleExtractionSkill{}, err
	}
	skill, _, err := p.loadRuleExtractionSkills(ctx)
	if err != nil {
		return RuleExtractionSkill{}, err
	}
	if skill == nil {
		return RuleExtractionSkill{}, ErrAdminNotFound
	}
	return *skill, nil
}

func (p *PostgresAdmin) loadCharterRuleReviewDocuments(
	ctx context.Context,
	batchID string,
	candidates []AdminCandidate,
) ([]CharterRuleReviewDocument, error) {
	docs := map[string]CharterRuleReviewDocument{}
	unitRows, err := p.pool.Query(ctx, `
		SELECT doc_id
		FROM (
			SELECT DISTINCT doc_id
			FROM rule_source_unit
			WHERE batch_id = $1::uuid
			UNION
			SELECT 'charter:' || source_revision_id::text
			FROM rule_extraction_batch_plan
			WHERE batch_id = $1::uuid
		) document_ids
		ORDER BY doc_id`,
		batchID,
	)
	if err != nil {
		return nil, err
	}
	for unitRows.Next() {
		var docID string
		if err := unitRows.Scan(&docID); err != nil {
			unitRows.Close()
			return nil, err
		}
		document, err := p.loadCharterRuleReviewDocument(ctx, docID)
		if err != nil {
			unitRows.Close()
			return nil, err
		}
		docs[docID] = document
	}
	if err := unitRows.Err(); err != nil {
		unitRows.Close()
		return nil, err
	}
	unitRows.Close()
	for _, candidate := range candidates {
		if candidate.DocID == "" {
			continue
		}
		if _, ok := docs[candidate.DocID]; ok {
			continue
		}
		document, err := p.loadCharterRuleReviewDocument(ctx, candidate.DocID)
		if err != nil {
			return nil, err
		}
		docs[candidate.DocID] = document
	}
	result := make([]CharterRuleReviewDocument, 0, len(docs))
	for _, candidate := range candidates {
		if document, ok := docs[candidate.DocID]; ok {
			document.CandidateCount++
			docs[candidate.DocID] = document
		}
	}
	for _, document := range docs {
		result = append(result, document)
	}
	sort.Slice(result, func(i, j int) bool {
		if result[i].UniversityName != result[j].UniversityName {
			return result[i].UniversityName < result[j].UniversityName
		}
		return result[i].DocID < result[j].DocID
	})
	return result, nil
}

func (p *PostgresAdmin) loadCharterRuleReviewSourceUnits(
	ctx context.Context,
	batchID string,
	docID string,
) ([]CharterRuleReviewSourceUnit, *CharterRuleReviewCoverage, error) {
	return loadCharterRuleReviewSourceUnits(ctx, p.pool, batchID, docID)
}

func loadCharterRuleReviewSourceUnits(
	ctx context.Context,
	querier charterReadinessQuerier,
	batchID string,
	docID string,
) ([]CharterRuleReviewSourceUnit, *CharterRuleReviewCoverage, error) {
	rows, err := querier.Query(ctx, `
		SELECT unit.doc_id, unit.unit_id, unit.clause_group_id,
		       unit.source_section, unit.start_offset, unit.end_offset,
		       unit.text_content, unit.text_sha256,
		       unit.unit_type, unit.unit_role,
		       unit.hard_cue, unit.hard_cue_kinds,
		       COALESCE(disposition.disposition, ''),
		       COALESCE(disposition.disposition_source, ''),
		       COALESCE(disposition.rationale, ''),
		       COALESCE(disposition.decided_by, ''),
		       COALESCE(disposition.failure_code, ''),
		       COALESCE(disposition.failure_message, ''),
		       COALESCE(disposition.attempt_count, 0),
		       COALESCE(disposition.split_depth, 0),
		       COALESCE(exception.reason_code, ''),
		       COALESCE(exception.affected_major_names, ARRAY[]::text[]),
		       COALESCE(exception.affected_offers, '[]'::jsonb),
		       unit.structure_block_id,
		       COALESCE(unit.parse_structure_sha256::text, ''),
		       unit.quality_policy_version,
		       COALESCE(mapped.candidate_ids, ARRAY[]::text[]),
		       COALESCE(observation.prefilter_mode, ''),
		       COALESCE(observation.prefilter_policy_version, ''),
		       COALESCE(observation.prefilter_version, ''),
		       COALESCE(observation.prefilter_attestation_id, ''),
		       COALESCE(observation.proposed_route, ''),
		       COALESCE(observation.effective_route, ''),
		       COALESCE(observation.confidence, 0),
		       COALESCE(observation.reason_code, ''),
		       COALESCE(observation.safe_skip_eligible, FALSE),
		       COALESCE(observation.effective_reason, '')
		FROM rule_source_unit unit
		LEFT JOIN rule_source_unit_disposition disposition
		  ON disposition.batch_id = unit.batch_id
		 AND disposition.unit_id = unit.unit_id
		LEFT JOIN rule_extraction_prefilter_observation observation
		  ON observation.batch_id = unit.batch_id
		 AND observation.unit_id = unit.unit_id
		LEFT JOIN LATERAL (
		    SELECT resolution.reason_code,
		           resolution.affected_major_names,
		           resolution.affected_offers
		    FROM rule_source_unit_exception_resolution resolution
		    WHERE resolution.batch_id = unit.batch_id
		      AND resolution.unit_id = unit.unit_id
		    ORDER BY resolution.reviewed_at DESC, resolution.resolution_id DESC
		    LIMIT 1
		) exception ON TRUE
		LEFT JOIN LATERAL (
		    SELECT array_agg(candidate_id::text ORDER BY candidate_id)
		           AS candidate_ids
		    FROM rule_source_unit_candidate candidate
		    WHERE candidate.batch_id = unit.batch_id
		      AND candidate.unit_id = unit.unit_id
		      AND candidate.active
		) mapped ON TRUE
		WHERE unit.batch_id = $1::uuid AND unit.doc_id = $2
		ORDER BY unit.ordinal`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, nil, err
	}
	units := []CharterRuleReviewSourceUnit{}
	for rows.Next() {
		var unit CharterRuleReviewSourceUnit
		if err := rows.Scan(
			&unit.DocID,
			&unit.UnitID,
			&unit.ClauseGroupID,
			&unit.SourceSection,
			&unit.Start,
			&unit.End,
			&unit.Text,
			&unit.TextSHA256,
			&unit.UnitType,
			&unit.UnitRole,
			&unit.HardCue,
			&unit.HardCueKinds,
			&unit.Disposition,
			&unit.DispositionSource,
			&unit.DispositionRationale,
			&unit.DecidedBy,
			&unit.FailureCode,
			&unit.FailureMessage,
			&unit.AttemptCount,
			&unit.SplitDepth,
			&unit.ExceptionReasonCode,
			&unit.AffectedMajorNames,
			&unit.AffectedOffers,
			&unit.StructureBlockID,
			&unit.ParseStructureSHA256,
			&unit.QualityPolicyVersion,
			&unit.CandidateIDs,
			&unit.PrefilterMode,
			&unit.PrefilterPolicyVersion,
			&unit.PrefilterVersion,
			&unit.PrefilterAttestationID,
			&unit.PrefilterProposedRoute,
			&unit.PrefilterEffectiveRoute,
			&unit.PrefilterConfidence,
			&unit.PrefilterReasonCode,
			&unit.PrefilterSafeSkipEligible,
			&unit.PrefilterEffectiveReason,
		); err != nil {
			rows.Close()
			return nil, nil, err
		}
		units = append(units, unit)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, nil, err
	}
	rows.Close()

	var coverage CharterRuleReviewCoverage
	err = querier.QueryRow(ctx, `
		SELECT extraction_contract_version, unitization_version,
		       hard_cue_inventory_version, source_snapshot_sha256,
		       unit_snapshot_sha256, ledger_sha256,
		       total_units, hard_cue_units, disposed_units,
		       unresolved_units, unresolved_zero_candidate_units,
		       rule_units, advisory_units, not_relevant_units,
		       out_of_v1_scope_units, unsupported_units,
		       no_rule_explained_units,
		       manual_exclusion_units,
		       global_health_prerequisite_units,
		       candidate_count
		FROM rule_extraction_coverage
		WHERE batch_id = $1::uuid AND doc_id = $2`,
		batchID,
		docID,
	).Scan(
		&coverage.ExtractionContractVersion,
		&coverage.UnitizationVersion,
		&coverage.HardCueInventoryVersion,
		&coverage.SourceSnapshotSHA256,
		&coverage.UnitSnapshotSHA256,
		&coverage.LedgerSHA256,
		&coverage.TotalUnits,
		&coverage.HardCueUnits,
		&coverage.DisposedUnits,
		&coverage.UnresolvedUnits,
		&coverage.UnresolvedZeroCandidateUnits,
		&coverage.RuleUnits,
		&coverage.AdvisoryUnits,
		&coverage.NotRelevantUnits,
		&coverage.OutOfV1ScopeUnits,
		&coverage.UnsupportedUnits,
		&coverage.NoRuleExplainedUnits,
		&coverage.ManualExclusionUnits,
		&coverage.GlobalHealthPrerequisiteUnits,
		&coverage.CandidateCount,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return units, nil, nil
	}
	if err != nil {
		return nil, nil, err
	}
	return units, &coverage, nil
}

func (p *PostgresAdmin) loadCharterRuleReviewDocument(
	ctx context.Context,
	docID string,
) (CharterRuleReviewDocument, error) {
	revisionID, err := charterRevisionIDFromDocID(docID)
	if err != nil {
		return CharterRuleReviewDocument{}, err
	}
	var document CharterRuleReviewDocument
	document.DocID = docID
	if err := p.pool.QueryRow(ctx, `
		SELECT revision.title, university.name, revision.application_year
		FROM charter_revision revision
		JOIN university ON university.id = revision.university_id
		WHERE revision.revision_id = $1::uuid`,
		revisionID,
	).Scan(
		&document.Title,
		&document.UniversityName,
		&document.ApplicationYear,
	); err != nil {
		return CharterRuleReviewDocument{}, err
	}
	quality, err := p.loadCharterParseQuality(ctx, revisionID)
	if err != nil {
		return CharterRuleReviewDocument{}, err
	}
	document.ParseQualityStatus = quality.Status
	document.ParseQualityWarnings = quality.Counts.Warning
	document.ParseQualityBlockers = quality.Counts.Blocker
	document.ArtifactVersion = quality.ArtifactID
	return document, nil
}

func (p *PostgresAdmin) loadCharterParseQuality(
	ctx context.Context,
	revisionID string,
) (CharterParseQuality, error) {
	return loadCharterParseQuality(ctx, p.pool, revisionID)
}

func loadCharterParseQuality(
	ctx context.Context,
	querier charterReadinessQuerier,
	revisionID string,
) (CharterParseQuality, error) {
	var artifactID, artifactSHA256, payload, textSHA256 string
	err := querier.QueryRow(ctx, `
		SELECT COALESCE(structure.artifact_id, 'parsed-text-v1'),
		       COALESCE(structure.content_sha256, text.content_sha256),
		       COALESCE(structure.payload::text, ''),
		       text.content_sha256
		FROM charter_processing_artifact text
		LEFT JOIN charter_processing_artifact structure
		  ON structure.revision_id = text.revision_id
		 AND structure.artifact_kind = 'PARSED_STRUCTURE'
		 AND structure.artifact_id = 'parsed-structure-v1'
		WHERE text.revision_id = $1::uuid
		  AND text.artifact_kind = 'PARSED_TEXT'
		  AND text.artifact_id = 'parsed-text-v1'`,
		revisionID,
	).Scan(&artifactID, &artifactSHA256, &payload, &textSHA256)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterParseQuality{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterParseQuality{}, err
	}
	if payload == "" {
		return CharterParseQuality{
			ArtifactID:     artifactID,
			ArtifactSHA256: textSHA256,
			Status:         "LEGACY_UNAVAILABLE",
			Diagnostics:    []CharterParseDiagnostic{},
		}, nil
	}
	var structure CharterParsedStructure
	if err := json.Unmarshal([]byte(payload), &structure); err != nil {
		return CharterParseQuality{}, err
	}
	quality := CharterParseQuality{
		ArtifactID:           artifactID,
		ArtifactSHA256:       artifactSHA256,
		SchemaVersion:        structure.SchemaVersion,
		ParserName:           structure.Parser.Name,
		ParserVersion:        structure.Parser.Version,
		QualityPolicyVersion: structure.QualityPolicyVersion,
		Status:               structure.QualityStatus,
		Diagnostics: append(
			[]CharterParseDiagnostic(nil),
			structure.Diagnostics...,
		),
	}
	if quality.Status == "" {
		quality.Status = CharterParseQualityPass
	}
	for _, diagnostic := range structure.Diagnostics {
		switch diagnostic.Severity {
		case "BLOCKER":
			quality.Counts.Blocker++
		case "WARNING":
			quality.Counts.Warning++
		default:
			quality.Counts.Info++
		}
		if diagnostic.Code == CharterDiagnosticEmptyBody ||
			diagnostic.Severity == "BLOCKER" {
			quality.BlockingForExtraction = true
			quality.BlockingForCompletion = true
		}
		if diagnostic.Code == CharterDiagnosticTableRelationLost {
			quality.BlockingForCompletion = true
		}
	}
	return quality, nil
}

func (p *PostgresAdmin) loadCharterRuleReviewText(
	ctx context.Context,
	docID string,
) (string, string, error) {
	revisionID, err := charterRevisionIDFromDocID(docID)
	if err != nil {
		return "", "", err
	}
	var fullText string
	err = p.pool.QueryRow(ctx, `
		SELECT text_content
		FROM charter_processing_artifact
		WHERE revision_id = $1::uuid
		  AND artifact_kind = 'PARSED_TEXT'
		  AND artifact_id = 'parsed-text-v1'`,
		revisionID,
	).Scan(&fullText)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", "", ErrAdminNotFound
	}
	if err != nil {
		return "", "", err
	}
	return revisionID, fullText, nil
}

func (p *PostgresAdmin) loadCharterRuleReviewFeedback(
	ctx context.Context,
	batchID string,
	docID string,
) ([]CharterRuleReviewFeedback, []RuleReextractionJob, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT feedback.feedback_id::text, feedback.doc_id,
		       COALESCE(feedback.candidate_id::text, ''),
		       feedback.feedback_kind, feedback.reason_code,
		       feedback.reason_label, feedback.review_note,
		       feedback.clause_id, feedback.clause_section,
		       feedback.clause_start, feedback.clause_end,
		       feedback.clause_text, feedback.clause_sha256,
		       COALESCE(feedback.semantic_rule_id, ''),
		       feedback.target_contract_version,
		       ARRAY(
		           SELECT unit_id
		           FROM rule_extraction_feedback_unit unit
		           WHERE unit.feedback_id = feedback.feedback_id
		           ORDER BY unit.ordinal
		       ),
		       COALESCE((
		           SELECT unit.clause_group_id
		           FROM rule_extraction_feedback_unit feedback_unit
		           JOIN rule_source_unit unit
		             ON unit.batch_id = feedback_unit.batch_id
		            AND unit.unit_id = feedback_unit.unit_id
		           WHERE feedback_unit.feedback_id =
		                 feedback.feedback_id
		           ORDER BY feedback_unit.ordinal
		           LIMIT 1
		       ), ''),
		       ARRAY(
		           SELECT evidence_id
		           FROM rule_extraction_feedback_evidence evidence
		           WHERE evidence.feedback_id = feedback.feedback_id
		           ORDER BY evidence.ordinal
		       ),
		       feedback.reviewed_by,
		       to_char(feedback.created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'),
		       job.job_id::text, job.status
		FROM rule_extraction_feedback feedback
		JOIN rule_reextraction_job job
		  ON job.feedback_id = feedback.feedback_id
		WHERE feedback.batch_id = $1::uuid AND feedback.doc_id = $2
		ORDER BY feedback.created_at DESC`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, nil, err
	}
	feedbacks := []CharterRuleReviewFeedback{}
	for rows.Next() {
		var item CharterRuleReviewFeedback
		if err := rows.Scan(
			&item.FeedbackID, &item.DocID, &item.CandidateID,
			&item.FeedbackKind, &item.ReasonCode, &item.ReasonLabel,
			&item.ReviewNote, &item.ClauseID, &item.ClauseSection,
			&item.ClauseStart, &item.ClauseEnd, &item.ClauseText,
			&item.ClauseSHA256, &item.SemanticRuleID,
			&item.TargetContractVersion, &item.SourceUnitIDs,
			&item.ClauseGroupID, &item.EvidenceIDs,
			&item.ReviewedBy, &item.CreatedAt,
			&item.ReextractionJobID, &item.ReextractionStatus,
		); err != nil {
			rows.Close()
			return nil, nil, err
		}
		feedbacks = append(feedbacks, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return nil, nil, err
	}
	rows.Close()

	jobRows, err := p.pool.Query(ctx, `
		SELECT job.job_id::text, job.feedback_id::text,
		       job.skill_version_id, job.skill_content_sha256,
		       job.status, job.attempt_count,
		       ARRAY(
		           SELECT unit_id
		           FROM rule_reextraction_job_unit unit
		           WHERE unit.job_id = job.job_id
		           ORDER BY unit.original_ordinal
		       ),
		       job.source_snapshot_sha256, job.unit_snapshot_sha256,
		       job.extraction_version, job.prompt_key,
		       job.prompt_version, job.schema_key, job.schema_version,
		       job.reextraction_contract_version,
		       job.result_json::text, job.error_message,
		       to_char(job.created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'),
		       COALESCE(to_char(job.started_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'), ''),
		       COALESCE(to_char(job.completed_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'), '')
		FROM rule_reextraction_job job
		JOIN rule_extraction_feedback feedback
		  ON feedback.feedback_id = job.feedback_id
		WHERE feedback.batch_id = $1::uuid AND feedback.doc_id = $2
		ORDER BY job.created_at DESC`,
		batchID,
		docID,
	)
	if err != nil {
		return nil, nil, err
	}
	jobs := []RuleReextractionJob{}
	for jobRows.Next() {
		var item RuleReextractionJob
		var resultJSON string
		if err := jobRows.Scan(
			&item.JobID, &item.FeedbackID, &item.SkillVersionID,
			&item.SkillContentSHA256, &item.Status,
			&item.AttemptCount, &item.RequestedUnitIDs,
			&item.SourceSnapshotSHA256, &item.UnitSnapshotSHA256,
			&item.ExtractionVersion, &item.PromptKey,
			&item.PromptVersion, &item.SchemaKey, &item.SchemaVersion,
			&item.ReextractionContractVersion, &resultJSON,
			&item.ErrorMessage, &item.CreatedAt, &item.StartedAt,
			&item.CompletedAt,
		); err != nil {
			jobRows.Close()
			return nil, nil, err
		}
		item.ResultCandidateIDs = resultCandidateIDs(resultJSON)
		jobs = append(jobs, item)
	}
	if err := jobRows.Err(); err != nil {
		jobRows.Close()
		return nil, nil, err
	}
	jobRows.Close()
	return feedbacks, jobs, nil
}

func (p *PostgresAdmin) loadRuleExtractionExperiences(
	ctx context.Context,
) ([]RuleExtractionExperience, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT experience_id::text, feedback_id::text,
		       COALESCE(skill_draft_version_id, ''),
		       source_skill_version_id, principle_text,
		       outcome_json::text, created_by,
		       to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF')
		FROM rule_extraction_experience
		ORDER BY created_at DESC
		LIMIT 20`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []RuleExtractionExperience{}
	for rows.Next() {
		var item RuleExtractionExperience
		if err := rows.Scan(
			&item.ExperienceID, &item.FeedbackID,
			&item.SkillDraftVersionID, &item.SourceSkillVersionID,
			&item.PrincipleText, &item.OutcomeJSON,
			&item.CreatedBy, &item.CreatedAt,
		); err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func (p *PostgresAdmin) loadRuleExtractionSkills(
	ctx context.Context,
) (*RuleExtractionSkill, *RuleExtractionSkill, error) {
	load := func(status string) (*RuleExtractionSkill, error) {
		var item RuleExtractionSkill
		err := p.pool.QueryRow(ctx, `
			SELECT skill_version_id, COALESCE(parent_skill_version_id, ''),
			       status, content, content_sha256, created_by,
			       to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'),
			       COALESCE(published_by, ''),
			       COALESCE(to_char(published_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS OF'), '')
			FROM rule_extraction_skill_version
			WHERE status = $1
			ORDER BY created_at DESC
			LIMIT 1`,
			status,
		).Scan(
			&item.SkillVersionID, &item.ParentVersionID, &item.Status,
			&item.Content, &item.ContentSHA256, &item.CreatedBy,
			&item.CreatedAt, &item.PublishedBy, &item.PublishedAt,
		)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, nil
		}
		if err != nil {
			return nil, err
		}
		return &item, nil
	}
	published, err := load("PUBLISHED")
	if err != nil {
		return nil, nil, err
	}
	draft, err := load("DRAFT")
	if err != nil {
		return nil, nil, err
	}
	return published, draft, nil
}

func charterRevisionIDFromDocID(docID string) (string, error) {
	docID = strings.TrimSpace(docID)
	if !strings.HasPrefix(docID, "charter:") ||
		len(strings.TrimPrefix(docID, "charter:")) != 36 {
		return "", ErrAdminConflict
	}
	return strings.TrimPrefix(docID, "charter:"), nil
}

func ruleFeedbackReasonLabel(kind, code string) (string, bool) {
	for _, option := range ruleFeedbackReasonOptions {
		if option.Kind == kind && option.Code == code {
			return option.Label, true
		}
	}
	return "", false
}

func sha256Hex(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func resultCandidateIDs(raw string) []string {
	var value struct {
		CandidateIDs []string `json:"candidate_ids"`
	}
	if json.Unmarshal([]byte(raw), &value) != nil {
		return []string{}
	}
	return append([]string(nil), value.CandidateIDs...)
}
