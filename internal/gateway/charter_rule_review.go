package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"sort"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

const (
	ruleFeedbackWrongRule   = "WRONG_RULE"
	ruleFeedbackMissingRule = "MISSING_RULE"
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
	BatchID        string `json:"batch_id"`
	ReleaseID      string `json:"release_id"`
	Status         string `json:"status"`
	CandidateCount int    `json:"candidate_count"`
}

type CharterRuleReviewCandidate struct {
	CandidateID          string          `json:"candidate_id"`
	SourceSection        string          `json:"source_section"`
	SourceText           string          `json:"source_text"`
	ClauseClassification string          `json:"clause_classification"`
	NormalizedRuleJSON   string          `json:"normalized_rule_json"`
	ScopeCompilation     json.RawMessage `json:"scope_compilation"`
	ScopeConfirmation    json.RawMessage `json:"scope_confirmation"`
	CompileStatus        string          `json:"compile_status"`
	CompileReason        string          `json:"compile_reason"`
	ReviewStatus         string          `json:"review_status"`
	ReviewedBy           string          `json:"reviewed_by"`
	ReviewedAt           string          `json:"reviewed_at"`
	CreatedAt            string          `json:"created_at"`
}

type CharterRuleReviewSourceUnit struct {
	UnitID               string   `json:"unit_id"`
	ClauseGroupID        string   `json:"clause_group_id"`
	SourceSection        string   `json:"source_section"`
	Start                int      `json:"start"`
	End                  int      `json:"end"`
	Text                 string   `json:"text"`
	TextSHA256           string   `json:"text_sha256"`
	UnitType             string   `json:"unit_type"`
	UnitRole             string   `json:"unit_role"`
	HardCue              bool     `json:"hard_cue"`
	HardCueKinds         []string `json:"hard_cue_kinds"`
	Disposition          string   `json:"disposition"`
	FailureCode          string   `json:"failure_code"`
	FailureMessage       string   `json:"failure_message"`
	AttemptCount         int      `json:"attempt_count"`
	SplitDepth           int      `json:"split_depth"`
	StructureBlockID     string   `json:"structure_block_id"`
	ParseStructureSHA256 string   `json:"parse_structure_sha256"`
	QualityPolicyVersion string   `json:"quality_policy_version"`
	CandidateIDs         []string `json:"candidate_ids"`
}

type CharterRuleReviewCoverage struct {
	ExtractionContractVersion    string `json:"extraction_contract_version"`
	UnitizationVersion           string `json:"unitization_version"`
	HardCueInventoryVersion      string `json:"hard_cue_inventory_version"`
	SourceSnapshotSHA256         string `json:"source_snapshot_sha256"`
	UnitSnapshotSHA256           string `json:"unit_snapshot_sha256"`
	LedgerSHA256                 string `json:"ledger_sha256"`
	TotalUnits                   int    `json:"total_units"`
	HardCueUnits                 int    `json:"hard_cue_units"`
	DisposedUnits                int    `json:"disposed_units"`
	UnresolvedUnits              int    `json:"unresolved_units"`
	UnresolvedZeroCandidateUnits int    `json:"unresolved_zero_candidate_units"`
	RuleUnits                    int    `json:"rule_units"`
	AdvisoryUnits                int    `json:"advisory_units"`
	NotRelevantUnits             int    `json:"not_relevant_units"`
	UnsupportedUnits             int    `json:"unsupported_units"`
	NoRuleExplainedUnits         int    `json:"no_rule_explained_units"`
	CandidateCount               int    `json:"candidate_count"`
}

type CharterRuleReviewFeedback struct {
	FeedbackID         string `json:"feedback_id"`
	DocID              string `json:"doc_id"`
	CandidateID        string `json:"candidate_id"`
	FeedbackKind       string `json:"feedback_kind"`
	ReasonCode         string `json:"reason_code"`
	ReasonLabel        string `json:"reason_label"`
	ReviewNote         string `json:"review_note"`
	ClauseID           string `json:"clause_id"`
	ClauseSection      string `json:"clause_section"`
	ClauseStart        int    `json:"clause_start"`
	ClauseEnd          int    `json:"clause_end"`
	ClauseText         string `json:"clause_text"`
	ClauseSHA256       string `json:"clause_sha256"`
	ReviewedBy         string `json:"reviewed_by"`
	CreatedAt          string `json:"created_at"`
	ReextractionJobID  string `json:"reextraction_job_id"`
	ReextractionStatus string `json:"reextraction_status"`
}

type RuleReextractionJob struct {
	JobID              string   `json:"job_id"`
	FeedbackID         string   `json:"feedback_id"`
	SkillVersionID     string   `json:"skill_version_id"`
	Status             string   `json:"status"`
	AttemptCount       int      `json:"attempt_count"`
	ResultCandidateIDs []string `json:"result_candidate_ids"`
	ErrorMessage       string   `json:"error_message"`
	CreatedAt          string   `json:"created_at"`
	StartedAt          string   `json:"started_at"`
	CompletedAt        string   `json:"completed_at"`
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
	Batch                 CharterRuleReviewBatch        `json:"batch"`
	Documents             []CharterRuleReviewDocument   `json:"documents"`
	SelectedDocument      CharterRuleReviewDocument     `json:"selected_document"`
	RevisionID            string                        `json:"revision_id"`
	FullText              string                        `json:"full_text"`
	ParseQuality          CharterParseQuality           `json:"parse_quality"`
	Candidates            []CharterRuleReviewCandidate  `json:"candidates"`
	SourceUnits           []CharterRuleReviewSourceUnit `json:"source_units"`
	Coverage              *CharterRuleReviewCoverage    `json:"coverage"`
	Feedbacks             []CharterRuleReviewFeedback   `json:"feedbacks"`
	Jobs                  []RuleReextractionJob         `json:"jobs"`
	Experiences           []RuleExtractionExperience    `json:"experiences"`
	PublishedSkill        *RuleExtractionSkill          `json:"published_skill"`
	LatestDraftSkill      *RuleExtractionSkill          `json:"latest_draft_skill"`
	DocumentReviewStatus  string                        `json:"document_review_status"`
	ReviewCompletedBy     string                        `json:"review_completed_by"`
	ReviewCompletedAt     string                        `json:"review_completed_at"`
	FeedbackReasonOptions []RuleFeedbackReasonOption    `json:"feedback_reason_options"`
	ReviewBlockers        []string                      `json:"review_blockers"`
}

type RuleExtractionFeedbackInput struct {
	BatchID        string
	DocID          string
	CandidateID    string
	FeedbackKind   string
	ReasonCode     string
	ReviewNote     string
	ClauseID       string
	ClauseSection  string
	ClauseStart    int
	ClauseEnd      int
	ClauseText     string
	ClauseSHA256   string
	IdempotencyKey string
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
}

func (p *PostgresAdmin) GetCharterRuleReview(
	ctx context.Context,
	accountID string,
	batchID string,
	docID string,
) (CharterRuleReview, error) {
	if err := p.RequireRole(ctx, accountID, "RULE_REVIEWER"); err != nil {
		return CharterRuleReview{}, err
	}
	batch, candidates, err := p.GetBatch(ctx, strings.TrimSpace(batchID))
	if err != nil {
		return CharterRuleReview{}, err
	}
	documents, err := p.loadCharterRuleReviewDocuments(
		ctx,
		batchID,
		batch.ReleaseID,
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
	selectedCandidates := []CharterRuleReviewCandidate{}
	for _, candidate := range candidates {
		if candidate.DocID == selected.DocID {
			reviewedAt := ""
			if candidate.ReviewedAt != nil {
				reviewedAt = candidate.ReviewedAt.Format(time.RFC3339Nano)
			}
			selectedCandidates = append(
				selectedCandidates,
				CharterRuleReviewCandidate{
					CandidateID:          candidate.CandidateID,
					SourceSection:        candidate.SourceSection,
					SourceText:           candidate.SourceText,
					ClauseClassification: candidate.ClauseClassification,
					NormalizedRuleJSON:   candidate.NormalizedRuleJSON,
					ScopeCompilation:     rawJSON(candidate.ScopeCompilationJSON),
					ScopeConfirmation:    rawJSON(candidate.ScopeConfirmationJSON),
					CompileStatus:        candidate.CompileStatus,
					CompileReason:        candidate.CompileReason,
					ReviewStatus:         candidate.ReviewStatus,
					ReviewedBy:           candidate.ReviewedBy,
					ReviewedAt:           reviewedAt,
					CreatedAt:            candidate.CreatedAt.Format(time.RFC3339Nano),
				},
			)
		}
	}
	sourceUnits, coverage, err := p.loadCharterRuleReviewSourceUnits(
		ctx,
		batchID,
		selected.DocID,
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
	return CharterRuleReview{
		Batch: CharterRuleReviewBatch{
			BatchID:        batch.BatchID,
			ReleaseID:      batch.ReleaseID,
			Status:         batch.Status,
			CandidateCount: batch.CandidateCount,
		},
		Documents:             documents,
		SelectedDocument:      selected,
		RevisionID:            revisionID,
		FullText:              fullText,
		ParseQuality:          parseQuality,
		Candidates:            selectedCandidates,
		SourceUnits:           sourceUnits,
		Coverage:              coverage,
		Feedbacks:             feedbacks,
		Jobs:                  jobs,
		Experiences:           experiences,
		PublishedSkill:        publishedSkill,
		LatestDraftSkill:      latestDraft,
		DocumentReviewStatus:  reviewStatus,
		ReviewCompletedBy:     completedBy,
		ReviewCompletedAt:     completedAt,
		FeedbackReasonOptions: append([]RuleFeedbackReasonOption(nil), ruleFeedbackReasonOptions...),
		ReviewBlockers: majorScopeBlockersForDoc(
			candidates,
			selected.DocID,
			batch.PromptTemplateKey == "m8_rule_extract_units",
		),
	}, nil
}

func rawJSON(value string) json.RawMessage {
	if strings.TrimSpace(value) == "" {
		return json.RawMessage("null")
	}
	return json.RawMessage(value)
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
	input.IdempotencyKey = strings.TrimSpace(input.IdempotencyKey)
	if input.DocID == "" || input.ClauseID == "" ||
		input.ClauseText == "" || input.ReviewNote == "" ||
		input.IdempotencyKey == "" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	label, ok := ruleFeedbackReasonLabel(input.FeedbackKind, input.ReasonCode)
	if !ok {
		return CharterRuleReview{}, ErrAdminConflict
	}
	_, fullText, err := p.loadCharterRuleReviewText(ctx, input.DocID)
	if err != nil {
		return CharterRuleReview{}, err
	}
	computedStart := strings.Index(fullText, input.ClauseText)
	if computedStart < 0 {
		return CharterRuleReview{}, ErrAdminConflict
	}
	input.ClauseSHA256 = sha256Hex(input.ClauseText)
	input.ClauseStart = computedStart
	input.ClauseEnd = computedStart + len(input.ClauseText)

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterRuleReview{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var batchSnapshot string
	if err := tx.QueryRow(ctx, `
		SELECT source_snapshot_sha256
		FROM rule_extraction_batch
		WHERE batch_id = $1::uuid`,
		input.BatchID,
	).Scan(&batchSnapshot); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleReview{}, err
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
	var skillVersionID string
	if err := tx.QueryRow(ctx, `
		SELECT skill_version_id
		FROM rule_extraction_skill_version
		WHERE status = 'PUBLISHED'`).Scan(&skillVersionID); err != nil {
		return CharterRuleReview{}, err
	}
	var feedbackID, jobID string
	if err := tx.QueryRow(ctx, `
		INSERT INTO rule_extraction_feedback (
			batch_id, doc_id, candidate_id, feedback_kind,
			reason_code, reason_label, review_note,
			clause_id, clause_section, clause_start, clause_end,
			clause_text, clause_sha256, source_snapshot_sha256,
			reviewed_by, idempotency_key
		) VALUES (
			$1::uuid, $2, NULLIF($3, '')::uuid, $4,
			$5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16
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
		accountID,
		input.IdempotencyKey,
	).Scan(&feedbackID); err != nil {
		return CharterRuleReview{}, err
	}
	if err := tx.QueryRow(ctx, `
		INSERT INTO rule_reextraction_job (feedback_id, skill_version_id)
		VALUES ($1::uuid, $2)
		RETURNING job_id::text`,
		feedbackID,
		skillVersionID,
	).Scan(&jobID); err != nil {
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
		input.BatchID,
		input.DocID,
	); err != nil {
		return CharterRuleReview{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_review_plan
		SET status = 'STALE',
		    revision = revision + 1,
		    updated_at = clock_timestamp()
		WHERE batch_id = $1::uuid AND status <> 'STALE'`,
		input.BatchID,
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
	batch, candidates, err := p.GetBatch(ctx, batchID)
	if err != nil {
		return CharterRuleReview{}, err
	}
	if blockers := majorScopeBlockersForDoc(
		candidates,
		docID,
		batch.PromptTemplateKey == "m8_rule_extract_units",
	); len(blockers) > 0 {
		return CharterRuleReview{}, ErrAdminConflict
	}
	revisionID, err := charterRevisionIDFromDocID(docID)
	if err != nil {
		return CharterRuleReview{}, err
	}
	parseQuality, err := p.loadCharterParseQuality(ctx, revisionID)
	if err != nil {
		return CharterRuleReview{}, err
	}
	if parseQuality.BlockingForCompletion {
		return CharterRuleReview{}, ErrAdminConflict
	}
	var activeJobs int
	if err := p.pool.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM rule_reextraction_job job
		JOIN rule_extraction_feedback feedback
		  ON feedback.feedback_id = job.feedback_id
		WHERE feedback.batch_id = $1::uuid
		  AND feedback.doc_id = $2
		  AND job.status <> 'SUCCEEDED'`,
		batchID,
		docID,
	).Scan(&activeJobs); err != nil {
		return CharterRuleReview{}, err
	}
	if activeJobs > 0 {
		return CharterRuleReview{}, ErrAdminConflict
	}
	if _, err := p.pool.Exec(ctx, `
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
		return CharterRuleReview{}, err
	}
	return p.GetCharterRuleReview(ctx, accountID, batchID, docID)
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
	var batchID, docID, status string
	if err := tx.QueryRow(ctx, `
		SELECT feedback.batch_id::text, feedback.doc_id, job.status
		FROM rule_reextraction_job job
		JOIN rule_extraction_feedback feedback
		  ON feedback.feedback_id = job.feedback_id
		WHERE job.job_id = $1::uuid
		FOR UPDATE OF job`,
		jobID,
	).Scan(&batchID, &docID, &status); errors.Is(err, pgx.ErrNoRows) {
		return CharterRuleReview{}, ErrAdminNotFound
	} else if err != nil {
		return CharterRuleReview{}, err
	}
	if status != "FAILED" {
		return CharterRuleReview{}, ErrAdminConflict
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_reextraction_job
		SET status = 'QUEUED',
		    session_id = NULL,
		    run_id = NULL,
		    result_json = '{}'::jsonb,
		    error_message = '',
		    started_at = NULL,
		    completed_at = NULL
		WHERE job_id = $1::uuid`,
		jobID,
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
	releaseID string,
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
			SELECT 'charter:' || revision_id::text
			FROM release_charter_revision
			WHERE release_id = $2
		) document_ids
		ORDER BY doc_id`,
		batchID,
		releaseID,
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
	rows, err := p.pool.Query(ctx, `
		SELECT unit.unit_id, unit.clause_group_id,
		       unit.source_section, unit.start_offset, unit.end_offset,
		       unit.text_content, unit.text_sha256,
		       unit.unit_type, unit.unit_role,
		       unit.hard_cue, unit.hard_cue_kinds,
		       COALESCE(disposition.disposition, ''),
		       COALESCE(disposition.failure_code, ''),
		       COALESCE(disposition.failure_message, ''),
		       COALESCE(disposition.attempt_count, 0),
		       COALESCE(disposition.split_depth, 0),
		       unit.structure_block_id,
		       COALESCE(unit.parse_structure_sha256::text, ''),
		       unit.quality_policy_version,
		       COALESCE(mapped.candidate_ids, ARRAY[]::text[])
		FROM rule_source_unit unit
		LEFT JOIN rule_source_unit_disposition disposition
		  ON disposition.batch_id = unit.batch_id
		 AND disposition.unit_id = unit.unit_id
		LEFT JOIN LATERAL (
		    SELECT array_agg(candidate_id::text ORDER BY candidate_id)
		           AS candidate_ids
		    FROM rule_source_unit_candidate candidate
		    WHERE candidate.batch_id = unit.batch_id
		      AND candidate.unit_id = unit.unit_id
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
			&unit.FailureCode,
			&unit.FailureMessage,
			&unit.AttemptCount,
			&unit.SplitDepth,
			&unit.StructureBlockID,
			&unit.ParseStructureSHA256,
			&unit.QualityPolicyVersion,
			&unit.CandidateIDs,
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
	err = p.pool.QueryRow(ctx, `
		SELECT extraction_contract_version, unitization_version,
		       hard_cue_inventory_version, source_snapshot_sha256,
		       unit_snapshot_sha256, ledger_sha256,
		       total_units, hard_cue_units, disposed_units,
		       unresolved_units, unresolved_zero_candidate_units,
		       rule_units, advisory_units, not_relevant_units,
		       unsupported_units, no_rule_explained_units,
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
		&coverage.UnsupportedUnits,
		&coverage.NoRuleExplainedUnits,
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
	var artifactID, artifactSHA256, payload, textSHA256 string
	err := p.pool.QueryRow(ctx, `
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
			&item.ClauseSHA256, &item.ReviewedBy, &item.CreatedAt,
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
		       job.skill_version_id, job.status, job.attempt_count,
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
			&item.Status, &item.AttemptCount, &resultJSON,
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
