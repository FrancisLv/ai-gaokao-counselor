package gateway

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"path/filepath"
	"strings"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
)

const charterImportRequestBodyLimit = 256 << 20

type charterImportHTTPRequest struct {
	SourceChannel  string                `json:"source_channel"`
	Manifest       CharterImportManifest `json:"manifest"`
	Files          []charterHTTPFile     `json:"files"`
	PackageBase64  string                `json:"package_base64"`
	IdempotencyKey string                `json:"idempotency_key"`
}

type charterHTTPFile struct {
	FileName      string `json:"file_name"`
	MediaType     string `json:"media_type"`
	ContentBase64 string `json:"content_base64"`
	SourceURI     string `json:"source_uri,omitempty"`
}

type charterActionHTTPRequest struct {
	IdempotencyKey string `json:"idempotency_key"`
	Reason         string `json:"reason"`
}

type ruleCandidateRevisionHTTPRequest struct {
	NormalizedRule json.RawMessage `json:"normalized_rule"`
	Reason         string          `json:"reason"`
	IdempotencyKey string          `json:"idempotency_key"`
}

type charterRuleReviewFeedbackHTTPRequest struct {
	DocID                 string   `json:"doc_id"`
	CandidateID           string   `json:"candidate_id"`
	FeedbackKind          string   `json:"feedback_kind"`
	ReasonCode            string   `json:"reason_code"`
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
	IdempotencyKey        string   `json:"idempotency_key"`
}

type charterRuleReviewCompleteHTTPRequest struct {
	DocID          string `json:"doc_id"`
	IdempotencyKey string `json:"idempotency_key"`
}

type charterEligibilityAdvisoryReviewHTTPRequest struct {
	DocID          string `json:"doc_id"`
	Decision       string `json:"decision"`
	ReviewNote     string `json:"review_note"`
	IdempotencyKey string `json:"idempotency_key"`
}

type charterGlobalHealthPrerequisiteReviewHTTPRequest struct {
	DocID          string `json:"doc_id"`
	Decision       string `json:"decision"`
	Rationale      string `json:"rationale"`
	IdempotencyKey string `json:"idempotency_key"`
}

type charterAdvisoryResolutionCaseHTTPRequest struct {
	DocID          string `json:"doc_id"`
	CaseKind       string `json:"case_kind"`
	ReasonCode     string `json:"reason_code"`
	Rationale      string `json:"rationale"`
	IdempotencyKey string `json:"idempotency_key"`
}

type charterAdvisoryResolutionTransitionHTTPRequest struct {
	Action                   string `json:"action"`
	Note                     string `json:"note"`
	ExpectedDependencySHA256 string `json:"expected_dependency_sha256"`
	IdempotencyKey           string `json:"idempotency_key"`
}

type charterPublicationSuspensionHTTPRequest struct {
	DocID                    string `json:"doc_id"`
	Suspended                bool   `json:"suspended"`
	Reason                   string `json:"reason"`
	ExpectedDependencySHA256 string `json:"expected_dependency_sha256"`
	IdempotencyKey           string `json:"idempotency_key"`
}

type charterRuleScopeConfirmationHTTPRequest struct {
	DependencySHA256   string `json:"dependency_sha256"`
	PlanSnapshotSHA256 string `json:"plan_snapshot_sha256"`
	Rationale          string `json:"rationale"`
	IdempotencyKey     string `json:"idempotency_key"`
}

type charterRuleSourceUnitDispositionHTTPRequest struct {
	DocID              string   `json:"doc_id"`
	Disposition        string   `json:"disposition"`
	ReasonCode         string   `json:"reason_code"`
	Rationale          string   `json:"rationale"`
	AffectedMajorNames []string `json:"affected_major_names"`
	IdempotencyKey     string   `json:"idempotency_key"`
}

type ruleBindingSampleGenerateHTTPRequest struct {
	RuleSetID       string `json:"rule_set_id"`
	Province        string `json:"province"`
	ApplicationYear int    `json:"application_year"`
	PolicyVersion   string `json:"policy_version"`
	IdempotencyKey  string `json:"idempotency_key"`
}

type ruleBindingSampleReviewHTTPRequest struct {
	Decision       string `json:"decision"`
	Reason         string `json:"reason"`
	IdempotencyKey string `json:"idempotency_key"`
}

type charterRuleSetApprovalHTTPRequest struct {
	BatchID           string   `json:"batch_id"`
	DocID             string   `json:"doc_id"`
	SelectedProvinces []string `json:"selected_provinces"`
	IdempotencyKey    string   `json:"idempotency_key"`
}

type charterRuleSetActionHTTPRequest struct {
	Reason         string `json:"reason"`
	IdempotencyKey string `json:"idempotency_key"`
}

type charterRuleSetViewConfirmationHTTPRequest struct {
	Revision                int      `json:"revision"`
	RulesSHA256             string   `json:"rules_sha256"`
	ExecutionSnapshotSHA256 string   `json:"execution_snapshot_sha256"`
	SelectedProvinces       []string `json:"selected_provinces"`
	IdempotencyKey          string   `json:"idempotency_key"`
}

type charterSpecialPlanNotOfferedHTTPRequest struct {
	TemplateID      string `json:"template_id"`
	Province        string `json:"province"`
	ApplicationYear int    `json:"application_year"`
	Rationale       string `json:"rationale"`
	IdempotencyKey  string `json:"idempotency_key"`
}

type charterRuleHighRiskReviewHTTPRequest struct {
	ExecutionSnapshotSHA256 string `json:"execution_snapshot_sha256"`
	Rationale               string `json:"rationale"`
	IdempotencyKey          string `json:"idempotency_key"`
}

type majorClassResolutionDecisionHTTPRequest struct {
	Action           string   `json:"action"`
	MemberMajorNames []string `json:"member_major_names"`
	Note             string   `json:"note"`
	ScopeKey         string   `json:"scope_key"`
	IdempotencyKey   string   `json:"idempotency_key"`
}

type academicUnitResolutionDecisionHTTPRequest struct {
	Action          string                     `json:"action"`
	MemberOfferings []AcademicUnitPlanOffering `json:"member_offerings"`
	Province        string                     `json:"province"`
	Note            string                     `json:"note"`
	IdempotencyKey  string                     `json:"idempotency_key"`
}

type enrollmentPlanQueryHTTPRequest struct {
	ApplicationYear int      `json:"application_year"`
	Province        string   `json:"province"`
	UniversityName  string   `json:"university_name"`
	Category        string   `json:"category"`
	Batch           string   `json:"batch"`
	MajorGroup      string   `json:"major_group"`
	ProgramType     string   `json:"plan_program_type"`
	MajorNames      []string `json:"major_names"`
	Page            int      `json:"page"`
	PageSize        int      `json:"page_size"`
}

func RegisterCharterAdminRoutes(server *khttp.Server, service *Service) {
	route := server.Route("/")
	RegisterSchoolMajorDirectoryAdminRoutes(server, service)
	RegisterMajorCategoryDiscoveryAdminRoutes(server, service)
	RegisterMajorClassResolutionHistoryRoutes(server, service)
	route.GET("/v1/admin/charter-imports", func(ctx khttp.Context) error {
		if _, err := service.requireCharterAdmin(ctx); err != nil {
			return err
		}
		limit := 100
		if raw := strings.TrimSpace(ctx.Query().Get("limit")); raw != "" {
			if _, err := fmt.Sscan(raw, &limit); err != nil {
				return status.Error(codes.InvalidArgument, "INVALID_LIMIT")
			}
		}
		items, err := service.charters.ListCharterImports(ctx, limit)
		if err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{"imports": items})
	})
	route.GET("/v1/admin/universities", func(ctx khttp.Context) error {
		if _, err := service.requireCharterAdmin(ctx); err != nil {
			return err
		}
		items, err := service.charters.SearchUniversities(
			ctx,
			ctx.Query().Get("query"),
		)
		if err != nil {
			return status.Error(codes.Internal, "UNIVERSITY_SEARCH_FAILED")
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"universities": items,
		})
	})
	route.GET("/v1/admin/enrollment-plans", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		filter := EnrollmentPlanQueryFilter{
			Province:       ctx.Query().Get("province"),
			UniversityName: ctx.Query().Get("university_name"),
			Category:       ctx.Query().Get("category"),
			Batch:          ctx.Query().Get("batch"),
			MajorGroup:     ctx.Query().Get("major_group"),
			ProgramType:    ctx.Query().Get("plan_program_type"),
			MajorNames:     parseEnrollmentPlanMajorNames(ctx.Query().Get("major_names")),
			Page:           1,
			PageSize:       defaultEnrollmentPlanPageSize,
		}
		if raw := strings.TrimSpace(ctx.Query().Get("application_year")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.ApplicationYear); err != nil {
				return status.Error(codes.InvalidArgument, "INVALID_APPLICATION_YEAR")
			}
		}
		if raw := strings.TrimSpace(ctx.Query().Get("page")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.Page); err != nil || filter.Page <= 0 {
				return status.Error(codes.InvalidArgument, "INVALID_PAGE")
			}
		}
		if raw := strings.TrimSpace(ctx.Query().Get("page_size")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.PageSize); err != nil ||
				filter.PageSize <= 0 ||
				filter.PageSize > 100 {
				return status.Error(codes.InvalidArgument, "INVALID_PAGE_SIZE")
			}
		}
		result, err := service.admin.QueryEnrollmentPlans(
			ctx,
			principal,
			filter,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, result)
	})
	route.POST("/v1/admin/enrollment-plans:query", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request enrollmentPlanQueryHTTPRequest
		if err := decodeJSONBody(
			ctx.Request(),
			&request,
		); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if request.PageSize < 0 || request.PageSize > 100 {
			return status.Error(codes.InvalidArgument, "INVALID_PAGE_SIZE")
		}
		result, err := service.admin.QueryEnrollmentPlans(
			ctx,
			principal,
			EnrollmentPlanQueryFilter{
				ApplicationYear: request.ApplicationYear,
				Province:        request.Province,
				UniversityName:  request.UniversityName,
				Category:        request.Category,
				Batch:           request.Batch,
				MajorGroup:      request.MajorGroup,
				ProgramType:     request.ProgramType,
				MajorNames:      request.MajorNames,
				Page:            request.Page,
				PageSize:        request.PageSize,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, result)
	})
	route.POST("/v1/admin/charter-imports:infer-metadata", func(ctx khttp.Context) error {
		if _, err := service.requireCharterReviewer(ctx); err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var request charterHTTPFile
		if err := decodeCharterFileHTTPRequest(ctx.Request(), &request); err != nil {
			return status.Error(codes.InvalidArgument, "METADATA_REQUEST_INVALID")
		}
		content, err := base64.StdEncoding.DecodeString(request.ContentBase64)
		if err != nil {
			return status.Error(codes.InvalidArgument, "FILE_BASE64_INVALID")
		}
		sourceFile := CharterSourceFile{
			MediaType: request.MediaType,
			Content:   content,
		}
		document, err := service.charters.InferCharterMetadata(
			ctx,
			request.FileName,
			sourceFile,
		)
		if err != nil {
			return charterImportStatusError(err)
		}
		if sourceURI := strings.TrimSpace(request.SourceURI); sourceURI != "" {
			document.SourceURI = sourceURI
		}
		duplicate, err := service.charters.InspectCharterDuplicate(
			ctx,
			document,
			sourceFile,
		)
		if err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"document":  document,
			"duplicate": duplicate,
		})
	})
	route.POST("/v1/admin/charter-imports", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		request, err := decodeCharterImportHTTPRequest(ctx.Request())
		if err != nil {
			return status.Error(codes.InvalidArgument, err.Error())
		}
		if strings.TrimSpace(request.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		files := make(map[string]CharterSourceFile, len(request.Files))
		for _, file := range request.Files {
			content, err := base64.StdEncoding.DecodeString(file.ContentBase64)
			if err != nil {
				return status.Error(codes.InvalidArgument, "FILE_BASE64_INVALID")
			}
			files[file.FileName] = CharterSourceFile{
				MediaType: file.MediaType,
				Content:   content,
			}
		}
		batch, err := service.charters.ImportCharterBatch(
			ctx,
			principal,
			CharterImportRequest{
				SourceChannel: request.SourceChannel,
				Actor:         principal,
				Manifest:      request.Manifest,
				Files:         files,
			},
		)
		if err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, batch)
	})
	route.GET("/v1/admin/charter-imports/{import_id}", func(ctx khttp.Context) error {
		if _, err := service.requireCharterAdmin(ctx); err != nil {
			return err
		}
		batch, err := service.charters.GetCharterImport(
			ctx,
			ctx.Vars().Get("import_id"),
		)
		if err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, batch)
	})
	route.POST("/v1/admin/charter-imports/{import_id}:parse", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if err := requireCharterActionKey(ctx.Request()); err != nil {
			return err
		}
		batch, err := service.charters.ParseCharterImport(
			ctx,
			principal,
			ctx.Vars().Get("import_id"),
		)
		if err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, batch)
	})
	route.POST("/v1/admin/charter-imports/{import_id}:start-extraction", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if err := requireCharterActionKey(ctx.Request()); err != nil {
			return err
		}
		batch, err := service.charters.StartCharterExtraction(
			ctx,
			principal,
			ctx.Vars().Get("import_id"),
		)
		if err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, batch)
	})
	route.POST("/v1/admin/charter-revisions/{revision_id}:void", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var payload charterActionHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		if err := service.charters.VoidCharterRevision(
			ctx,
			principal,
			ctx.Vars().Get("revision_id"),
			payload.Reason,
		); err != nil {
			return charterImportStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{"accepted": true})
	})
	route.POST("/v1/admin/rule-extraction-candidates/{candidate_id}:revise", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var payload ruleCandidateRevisionHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if len(payload.NormalizedRule) == 0 ||
			strings.TrimSpace(payload.Reason) == "" ||
			strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "REVISION_FIELDS_REQUIRED")
		}
		var normalizedRule any
		if err := json.Unmarshal(payload.NormalizedRule, &normalizedRule); err != nil {
			return status.Error(codes.InvalidArgument, "NORMALIZED_RULE_INVALID")
		}
		if _, ok := normalizedRule.(map[string]any); !ok {
			return status.Error(codes.InvalidArgument, "NORMALIZED_RULE_INVALID")
		}
		normalizedJSON, err := json.Marshal(normalizedRule)
		if err != nil {
			return status.Error(codes.InvalidArgument, "NORMALIZED_RULE_INVALID")
		}
		revision, err := service.admin.ReviseCandidate(
			ctx,
			principal,
			ctx.Vars().Get("candidate_id"),
			normalizedJSON,
			payload.Reason,
			payload.IdempotencyKey,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, revision)
	})
	route.GET("/v1/admin/charter-rule-reviews/{batch_id}", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		review, err := service.admin.GetCharterRuleReview(
			ctx,
			principal,
			ctx.Vars().Get("batch_id"),
			ctx.Query().Get("doc_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, review)
	})
	route.GET("/v1/admin/charter-rule-sets/available-provinces", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		provinces, err := service.charterRuleSets.ListAvailableCharterRuleProvinces(
			ctx,
			principal,
			ctx.Query().Get("batch_id"),
			ctx.Query().Get("doc_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"provinces": provinces,
		})
	})
	route.GET("/v1/admin/charter-rule-sets/latest", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		ruleSet, err := service.charterRuleSets.GetLatestCharterRuleSet(
			ctx,
			principal,
			ctx.Query().Get("batch_id"),
			ctx.Query().Get("doc_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"rule_set": ruleSet,
		})
	})
	route.GET("/v1/admin/charter-rule-set-views", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		filter := CharterRuleSetViewFilter{}
		if raw := strings.TrimSpace(ctx.Query().Get("application_year")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.ApplicationYear); err != nil {
				return status.Error(codes.InvalidArgument, "INVALID_APPLICATION_YEAR")
			}
		}
		if raw := strings.TrimSpace(ctx.Query().Get("university_id")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.UniversityID); err != nil {
				return status.Error(codes.InvalidArgument, "INVALID_UNIVERSITY_ID")
			}
		}
		filter.Province = ctx.Query().Get("province")
		filter.UniversityQuery = ctx.Query().Get("university_query")
		filter.IncludeHistory = strings.EqualFold(
			ctx.Query().Get("include_history"),
			"true",
		)
		result, err := service.charterRuleSets.ListCharterRuleSetViews(
			ctx,
			principal,
			filter,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, result)
	})
	route.GET("/v1/admin/charter-rule-set-views/{rule_set_id}/provinces/{province}", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		result, err := service.charterRuleSets.GetCharterRuleSetProvinceView(
			ctx,
			principal,
			ctx.Vars().Get("rule_set_id"),
			ctx.Vars().Get("province"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, result)
	})
	route.POST("/v1/admin/charter-rule-sets/{rule_set_id}:confirm-view", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterRuleSetViewConfirmationHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		confirmation, err := service.charterRuleSets.ConfirmCharterRuleSetView(
			ctx,
			principal,
			CharterRuleSetViewConfirmationInput{
				RuleSetID:               ctx.Vars().Get("rule_set_id"),
				Revision:                payload.Revision,
				RulesSHA256:             payload.RulesSHA256,
				ExecutionSnapshotSHA256: payload.ExecutionSnapshotSHA256,
				SelectedProvinces:       payload.SelectedProvinces,
				IdempotencyKey:          payload.IdempotencyKey,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"confirmation": confirmation,
		})
	})
	route.POST("/v1/admin/charter-rule-sets/{rule_set_id}/special-plan-not-offered", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterSpecialPlanNotOfferedHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.TemplateID) == "" ||
			strings.TrimSpace(payload.Province) == "" ||
			payload.ApplicationYear <= 0 ||
			strings.TrimSpace(payload.Rationale) == "" ||
			strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(
				codes.InvalidArgument,
				"SPECIAL_PLAN_CONFIRMATION_FIELDS_REQUIRED",
			)
		}
		result, err := service.charterRuleSets.
			ConfirmCharterSpecialPlanNotOffered(
				ctx,
				principal,
				CharterSpecialPlanNotOfferedConfirmationInput{
					RuleSetID:       ctx.Vars().Get("rule_set_id"),
					TemplateID:      payload.TemplateID,
					Province:        payload.Province,
					ApplicationYear: payload.ApplicationYear,
					Rationale:       payload.Rationale,
					IdempotencyKey:  payload.IdempotencyKey,
				},
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, result)
	})
	route.POST("/v1/admin/charter-rule-sets:approve", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterRuleSetApprovalHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		ruleSet, err := service.charterRuleSets.ApproveCharterRuleSet(
			ctx,
			principal,
			CharterRuleSetApprovalInput{
				BatchID:           payload.BatchID,
				DocID:             payload.DocID,
				SelectedProvinces: payload.SelectedProvinces,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, ruleSet)
	})
	route.GET("/v1/admin/charter-rule-sets/{rule_set_id}/readiness", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		readiness, err := service.charterRuleSets.GetCharterRuleSetReadiness(
			ctx,
			principal,
			ctx.Vars().Get("rule_set_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, readiness)
	})
	route.POST("/v1/admin/charter-rule-sets/{rule_set_id}:publish", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterRuleSetActionHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		readiness, err := service.charterRuleSets.PublishCharterRuleSet(
			ctx,
			principal,
			ctx.Vars().Get("rule_set_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, readiness)
	})
	route.POST("/v1/admin/charter-rule-sets/{rule_set_id}/high-risk-review", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterRuleHighRiskReviewHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" ||
			strings.TrimSpace(payload.ExecutionSnapshotSHA256) == "" ||
			strings.TrimSpace(payload.Rationale) == "" {
			return status.Error(codes.InvalidArgument, "HIGH_RISK_REVIEW_FIELDS_REQUIRED")
		}
		review, err := service.charterRuleSets.ReviewCharterRuleSetHighRisk(
			ctx,
			principal,
			CharterRuleHighRiskReviewInput{
				RuleSetID:               ctx.Vars().Get("rule_set_id"),
				ExecutionSnapshotSHA256: payload.ExecutionSnapshotSHA256,
				Rationale:               payload.Rationale,
				IdempotencyKey:          payload.IdempotencyKey,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, review)
	})
	route.POST("/v1/admin/charter-rule-sets/{rule_set_id}/provinces/{province}:activate", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterRuleSetActionHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" ||
			strings.TrimSpace(payload.Reason) == "" {
			return status.Error(codes.InvalidArgument, "ACTIVATION_FIELDS_REQUIRED")
		}
		readiness, err := service.charterRuleSets.ActivateCharterRuleSetProvince(
			ctx,
			principal,
			ctx.Vars().Get("rule_set_id"),
			ctx.Vars().Get("province"),
			payload.Reason,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, readiness)
	})
	route.POST("/v1/admin/charter-rule-sets/{rule_set_id}/provinces/{province}:suspend", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.charterRuleSets == nil {
			return status.Error(codes.Unavailable, "CHARTER_RULE_SETS_UNAVAILABLE")
		}
		var payload charterRuleSetActionHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" ||
			strings.TrimSpace(payload.Reason) == "" {
			return status.Error(codes.InvalidArgument, "SUSPEND_FIELDS_REQUIRED")
		}
		readiness, err := service.charterRuleSets.SuspendCharterRuleSetProvince(
			ctx,
			principal,
			ctx.Vars().Get("rule_set_id"),
			ctx.Vars().Get("province"),
			payload.Reason,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, readiness)
	})
	route.GET("/v1/admin/major-class-resolutions", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.majorClassResolutions == nil {
			return status.Error(
				codes.Unavailable,
				"MAJOR_CLASS_RESOLUTION_STORE_UNAVAILABLE",
			)
		}
		filter := MajorClassResolutionFilter{
			UniversityQuery: ctx.Query().Get("university_query"),
			Status:          ctx.Query().Get("status"),
			IncludeHistory:  ctx.Query().Get("include_history") == "true",
			Limit:           100,
		}
		if raw := strings.TrimSpace(
			ctx.Query().Get("application_year"),
		); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.ApplicationYear); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_APPLICATION_YEAR",
				)
			}
		}
		if raw := strings.TrimSpace(ctx.Query().Get("limit")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.Limit); err != nil ||
				filter.Limit <= 0 {
				return status.Error(codes.InvalidArgument, "INVALID_LIMIT")
			}
		}
		items, err := service.majorClassResolutions.
			ListMajorClassResolutions(ctx, principal, filter)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
	route.GET("/v1/admin/major-catalogs", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.nationalMajorCatalogs == nil {
			return status.Error(
				codes.Unavailable,
				"MAJOR_CATALOG_STORE_UNAVAILABLE",
			)
		}
		view, err := service.nationalMajorCatalogs.
			GetNationalMajorCatalog(
				ctx,
				principal,
				ctx.Query().Get("catalog_version"),
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, view)
	})
	route.POST("/v1/admin/major-class-resolutions/{resolution_id}:decide", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.majorClassResolutions == nil {
			return status.Error(
				codes.Unavailable,
				"MAJOR_CLASS_RESOLUTION_STORE_UNAVAILABLE",
			)
		}
		var request majorClassResolutionDecisionHTTPRequest
		if err := decodeJSONBody(
			ctx.Request(),
			&request,
		); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		item, err := service.majorClassResolutions.
			DecideMajorClassResolution(
				ctx,
				principal,
				ctx.Vars().Get("resolution_id"),
				MajorClassResolutionDecisionInput{
					Action:           request.Action,
					MemberMajorNames: request.MemberMajorNames,
					Note:             request.Note,
					ScopeKey:         request.ScopeKey,
					IdempotencyKey:   request.IdempotencyKey,
				},
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, item)
	})
	route.GET("/v1/admin/academic-unit-resolutions", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.academicUnitResolutions == nil {
			return status.Error(
				codes.Unavailable,
				"ACADEMIC_UNIT_RESOLUTION_STORE_UNAVAILABLE",
			)
		}
		filter := AcademicUnitResolutionFilter{
			UniversityQuery: ctx.Query().Get("university_query"),
			Status:          ctx.Query().Get("status"),
			IncludeHistory:  ctx.Query().Get("include_history") == "true",
			Limit:           100,
		}
		if raw := strings.TrimSpace(
			ctx.Query().Get("application_year"),
		); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.ApplicationYear); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_APPLICATION_YEAR",
				)
			}
		}
		if raw := strings.TrimSpace(ctx.Query().Get("limit")); raw != "" {
			if _, err := fmt.Sscan(raw, &filter.Limit); err != nil ||
				filter.Limit <= 0 {
				return status.Error(codes.InvalidArgument, "INVALID_LIMIT")
			}
		}
		items, err := service.academicUnitResolutions.
			ListAcademicUnitResolutions(ctx, principal, filter)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{"items": items})
	})
	route.POST("/v1/admin/academic-unit-resolutions/{resolution_id}:decide", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.academicUnitResolutions == nil {
			return status.Error(
				codes.Unavailable,
				"ACADEMIC_UNIT_RESOLUTION_STORE_UNAVAILABLE",
			)
		}
		var request academicUnitResolutionDecisionHTTPRequest
		if err := decodeJSONBody(
			ctx.Request(),
			&request,
		); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		item, err := service.academicUnitResolutions.
			DecideAcademicUnitResolution(
				ctx,
				principal,
				ctx.Vars().Get("resolution_id"),
				AcademicUnitResolutionDecisionInput{
					Action:          request.Action,
					MemberOfferings: request.MemberOfferings,
					Province:        request.Province,
					Note:            request.Note,
					IdempotencyKey:  request.IdempotencyKey,
				},
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, item)
	})
	route.GET("/v1/admin/charter-rule-plan-check-context", func(ctx khttp.Context) error {
		principal, err := service.requireCharterAdmin(ctx)
		if err != nil {
			return err
		}
		if service.charterRulePlanCheck == nil {
			return status.Error(
				codes.Unavailable,
				"CHARTER_RULE_PLAN_CHECK_UNAVAILABLE",
			)
		}
		item, err := service.charterRulePlanCheck.
			ResolveCharterRulePlanCheckContext(
				ctx,
				principal,
				CharterRulePlanCheckInput{
					RuleSetID:  ctx.Query().Get("rule_set_id"),
					TemplateID: ctx.Query().Get("template_id"),
					Province:   ctx.Query().Get("province"),
					Category:   ctx.Query().Get("category"),
					Batch:      ctx.Query().Get("batch"),
				},
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, item)
	})
	route.GET("/v1/admin/rule-province-projections", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if service.ruleBindingSampling == nil {
			return status.Error(codes.Unavailable, "RULE_BINDING_SAMPLING_UNAVAILABLE")
		}
		items, err := service.ruleBindingSampling.ListRuleProvinceProjectionSummaries(
			ctx,
			principal,
			ctx.Query().Get("rule_set_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"provinces": items,
		})
	})
	route.GET("/v1/admin/rule-binding-samples", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if service.ruleBindingSampling == nil {
			return status.Error(codes.Unavailable, "RULE_BINDING_SAMPLING_UNAVAILABLE")
		}
		applicationYear := 0
		if raw := strings.TrimSpace(ctx.Query().Get("application_year")); raw != "" {
			if _, err := fmt.Sscan(raw, &applicationYear); err != nil {
				return status.Error(codes.InvalidArgument, "INVALID_APPLICATION_YEAR")
			}
		}
		items, err := service.ruleBindingSampling.ListRuleBindingSamples(
			ctx,
			principal,
			ctx.Query().Get("rule_set_id"),
			ctx.Query().Get("province"),
			applicationYear,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{"samples": items})
	})
	route.POST("/v1/admin/rule-binding-samples:generate", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.ruleBindingSampling == nil {
			return status.Error(codes.Unavailable, "RULE_BINDING_SAMPLING_UNAVAILABLE")
		}
		var payload ruleBindingSampleGenerateHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		items, err := service.ruleBindingSampling.GenerateRuleBindingSamples(
			ctx,
			principal,
			RuleBindingSampleGenerationInput{
				RuleSetID:       payload.RuleSetID,
				Province:        payload.Province,
				ApplicationYear: payload.ApplicationYear,
				PolicyVersion:   payload.PolicyVersion,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{"samples": items})
	})
	route.POST("/v1/admin/rule-binding-samples/{sample_id}:review", func(ctx khttp.Context) error {
		principal, err := service.requireCharterReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.ruleBindingSampling == nil {
			return status.Error(codes.Unavailable, "RULE_BINDING_SAMPLING_UNAVAILABLE")
		}
		var payload ruleBindingSampleReviewHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		item, err := service.ruleBindingSampling.ReviewRuleBindingSample(
			ctx,
			principal,
			RuleBindingSampleReviewInput{
				SampleID:  ctx.Vars().Get("sample_id"),
				Decision:  payload.Decision,
				Reason:    payload.Reason,
				AccountID: principal,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, item)
	})
	route.POST("/v1/admin/charter-rule-reviews/{batch_id}/feedback", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var payload charterRuleReviewFeedbackHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
		}
		review, err := service.admin.SubmitRuleExtractionFeedback(
			ctx,
			principal,
			RuleExtractionFeedbackInput{
				BatchID:               ctx.Vars().Get("batch_id"),
				DocID:                 payload.DocID,
				CandidateID:           payload.CandidateID,
				FeedbackKind:          payload.FeedbackKind,
				ReasonCode:            payload.ReasonCode,
				ReviewNote:            payload.ReviewNote,
				ClauseID:              payload.ClauseID,
				ClauseSection:         payload.ClauseSection,
				ClauseStart:           payload.ClauseStart,
				ClauseEnd:             payload.ClauseEnd,
				ClauseText:            payload.ClauseText,
				ClauseSHA256:          payload.ClauseSHA256,
				SemanticRuleID:        payload.SemanticRuleID,
				SourceUnitIDs:         payload.SourceUnitIDs,
				ClauseGroupID:         payload.ClauseGroupID,
				EvidenceIDs:           payload.EvidenceIDs,
				TargetContractVersion: payload.TargetContractVersion,
				IdempotencyKey:        payload.IdempotencyKey,
			},
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, review)
	})
	route.POST(
		"/v1/admin/charter-rule-reviews/{batch_id}/candidates/{candidate_id}:confirm-all-majors",
		func(ctx khttp.Context) error {
			principal, err := service.requireRuleReviewer(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterRuleScopeConfirmationHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			if strings.TrimSpace(payload.DependencySHA256) == "" ||
				strings.TrimSpace(payload.PlanSnapshotSHA256) == "" ||
				strings.TrimSpace(payload.Rationale) == "" ||
				strings.TrimSpace(payload.IdempotencyKey) == "" {
				return status.Error(
					codes.InvalidArgument,
					"SCOPE_CONFIRMATION_FIELDS_REQUIRED",
				)
			}
			review, err := service.admin.ConfirmCharterRuleAllMajors(
				ctx,
				principal,
				CharterRuleScopeConfirmationInput{
					BatchID:            ctx.Vars().Get("batch_id"),
					CandidateID:        ctx.Vars().Get("candidate_id"),
					DependencySHA256:   payload.DependencySHA256,
					PlanSnapshotSHA256: payload.PlanSnapshotSHA256,
					Rationale:          payload.Rationale,
					IdempotencyKey:     payload.IdempotencyKey,
				},
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, review)
		},
	)
	route.POST(
		"/v1/admin/charter-rule-reviews/{batch_id}/source-units/{unit_id}:dispose",
		func(ctx khttp.Context) error {
			principal, err := service.requireRuleReviewer(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterRuleSourceUnitDispositionHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			if strings.TrimSpace(payload.DocID) == "" ||
				strings.TrimSpace(payload.Disposition) == "" ||
				strings.TrimSpace(payload.Rationale) == "" ||
				strings.TrimSpace(payload.IdempotencyKey) == "" {
				return status.Error(
					codes.InvalidArgument,
					"SOURCE_UNIT_DISPOSITION_FIELDS_REQUIRED",
				)
			}
			review, err := service.admin.SetCharterRuleSourceUnitDisposition(
				ctx,
				principal,
				CharterRuleSourceUnitDispositionInput{
					BatchID:            ctx.Vars().Get("batch_id"),
					DocID:              payload.DocID,
					UnitID:             ctx.Vars().Get("unit_id"),
					Disposition:        payload.Disposition,
					ReasonCode:         payload.ReasonCode,
					Rationale:          payload.Rationale,
					AffectedMajorNames: payload.AffectedMajorNames,
					IdempotencyKey:     payload.IdempotencyKey,
				},
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, review)
		},
	)
	route.POST(
		"/v1/admin/charter-rule-reviews/{batch_id}/advisories/{advisory_id}:review",
		func(ctx khttp.Context) error {
			principal, err := service.requireRuleReviewer(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterEligibilityAdvisoryReviewHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			input, err := normalizeCharterEligibilityAdvisoryReviewInput(
				CharterEligibilityAdvisoryReviewInput{
					BatchID:        ctx.Vars().Get("batch_id"),
					DocID:          payload.DocID,
					AdvisoryID:     ctx.Vars().Get("advisory_id"),
					Decision:       payload.Decision,
					ReviewNote:     payload.ReviewNote,
					IdempotencyKey: payload.IdempotencyKey,
				},
			)
			if err != nil {
				return status.Error(
					codes.InvalidArgument,
					"ADVISORY_REVIEW_FIELDS_REQUIRED",
				)
			}
			review, err := service.admin.ReviewCharterEligibilityAdvisory(
				ctx,
				principal,
				input,
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, review)
		},
	)
	route.POST(
		"/v1/admin/charter-rule-reviews/{batch_id}/global-health-prerequisites/{prerequisite_id}:review",
		func(ctx khttp.Context) error {
			principal, err := service.requireRuleReviewer(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterGlobalHealthPrerequisiteReviewHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			input, err := normalizeCharterGlobalHealthPrerequisiteReviewInput(
				CharterGlobalHealthPrerequisiteReviewInput{
					BatchID:        ctx.Vars().Get("batch_id"),
					DocID:          payload.DocID,
					PrerequisiteID: ctx.Vars().Get("prerequisite_id"),
					Decision:       payload.Decision,
					Rationale:      payload.Rationale,
					IdempotencyKey: payload.IdempotencyKey,
				},
			)
			if err != nil {
				return status.Error(
					codes.InvalidArgument,
					"GLOBAL_HEALTH_PREREQUISITE_REVIEW_FIELDS_REQUIRED",
				)
			}
			review, err := service.admin.ReviewCharterGlobalHealthPrerequisite(
				ctx,
				principal,
				input,
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, review)
		},
	)
	route.POST(
		"/v1/admin/charter-rule-reviews/{batch_id}/advisories/{advisory_id}/resolution-cases",
		func(ctx khttp.Context) error {
			principal, err := service.requireRuleReviewer(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterAdvisoryResolutionCaseHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			value, err := service.admin.CreateCharterAdvisoryResolutionCase(
				ctx,
				principal,
				CharterAdvisoryResolutionCaseInput{
					BatchID:        ctx.Vars().Get("batch_id"),
					DocID:          payload.DocID,
					AdvisoryID:     ctx.Vars().Get("advisory_id"),
					CaseKind:       payload.CaseKind,
					ReasonCode:     payload.ReasonCode,
					Rationale:      payload.Rationale,
					IdempotencyKey: payload.IdempotencyKey,
				},
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, value)
		},
	)
	route.POST(
		"/v1/admin/advisory-resolution-cases/{case_id}:transition",
		func(ctx khttp.Context) error {
			principal, err := service.requireCharterAdmin(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterAdvisoryResolutionTransitionHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			value, err := service.admin.TransitionCharterAdvisoryResolutionCase(
				ctx,
				principal,
				CharterAdvisoryResolutionTransitionInput{
					CaseID:                   ctx.Vars().Get("case_id"),
					Action:                   payload.Action,
					Note:                     payload.Note,
					ExpectedDependencySHA256: payload.ExpectedDependencySHA256,
					IdempotencyKey:           payload.IdempotencyKey,
				},
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, value)
		},
	)
	route.POST(
		"/v1/admin/charter-rule-reviews/{batch_id}:publication-suspension",
		func(ctx khttp.Context) error {
			principal, err := service.requireRuleReviewer(ctx)
			if err != nil {
				return err
			}
			if err := validateCSRF(ctx); err != nil {
				return err
			}
			var payload charterPublicationSuspensionHTTPRequest
			if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_REQUEST_BODY",
				)
			}
			value, err := service.admin.SetCharterPublicationSuspension(
				ctx,
				principal,
				CharterPublicationSuspensionInput{
					BatchID:                  ctx.Vars().Get("batch_id"),
					DocID:                    payload.DocID,
					Suspended:                payload.Suspended,
					Reason:                   payload.Reason,
					ExpectedDependencySHA256: payload.ExpectedDependencySHA256,
					IdempotencyKey:           payload.IdempotencyKey,
				},
			)
			if err != nil {
				return adminStatusError(err)
			}
			return ctx.Result(http.StatusOK, value)
		},
	)
	route.POST("/v1/admin/charter-rule-reviews/{batch_id}:complete", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		var payload charterRuleReviewCompleteHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		if strings.TrimSpace(payload.DocID) == "" ||
			strings.TrimSpace(payload.IdempotencyKey) == "" {
			return status.Error(codes.InvalidArgument, "DOC_AND_IDEMPOTENCY_KEY_REQUIRED")
		}
		review, err := service.admin.CompleteCharterRuleExtractionReview(
			ctx,
			principal,
			ctx.Vars().Get("batch_id"),
			payload.DocID,
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, review)
	})
	route.POST("/v1/admin/rule-reextraction-jobs/{job_id}:retry", func(ctx khttp.Context) error {
		principal, err := service.requireRuleReviewer(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if err := requireCharterActionKey(ctx.Request()); err != nil {
			return err
		}
		review, err := service.admin.RetryRuleReextractionJob(
			ctx,
			principal,
			ctx.Vars().Get("job_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, review)
	})
	route.POST("/v1/admin/rule-extraction-skills/{skill_version_id}:publish", func(ctx khttp.Context) error {
		principal, err := service.requireRulePublisher(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if err := requireCharterActionKey(ctx.Request()); err != nil {
			return err
		}
		skill, err := service.admin.PublishRuleExtractionSkill(
			ctx,
			principal,
			ctx.Vars().Get("skill_version_id"),
		)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, skill)
	})
}

func (s *Service) requireRuleReviewer(ctx context.Context) (string, error) {
	if s.admin == nil {
		return "", status.Error(codes.Unavailable, "ADMIN_SERVICE_UNAVAILABLE")
	}
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return "", err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return "", err
	}
	if err := s.admin.RequireRole(ctx, principal, "RULE_REVIEWER"); err != nil {
		return "", adminStatusError(err)
	}
	return principal, nil
}

func (s *Service) requireRulePublisher(ctx context.Context) (string, error) {
	if s.admin == nil {
		return "", status.Error(codes.Unavailable, "ADMIN_SERVICE_UNAVAILABLE")
	}
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return "", err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return "", err
	}
	if err := s.admin.RequireRole(ctx, principal, "RULE_PUBLISHER"); err != nil {
		return "", adminStatusError(err)
	}
	return principal, nil
}

func (s *Service) requireCharterAdmin(ctx context.Context) (string, error) {
	if s.admin == nil || s.charters == nil {
		return "", status.Error(codes.Unavailable, "CHARTER_IMPORT_UNAVAILABLE")
	}
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return "", err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return "", err
	}
	return principal, nil
}

func (s *Service) requireCharterReviewer(ctx context.Context) (string, error) {
	principal, err := s.requireCharterAdmin(ctx)
	if err != nil {
		return "", err
	}
	if err := s.admin.RequireRole(ctx, principal, "RULE_REVIEWER"); err != nil {
		return "", adminStatusError(err)
	}
	return principal, nil
}

func decodeCharterImportHTTPRequest(
	request *http.Request,
) (charterImportHTTPRequest, error) {
	var decoded charterImportHTTPRequest
	body, err := io.ReadAll(io.LimitReader(
		request.Body,
		charterImportRequestBodyLimit+1,
	))
	if err != nil {
		return decoded, fmt.Errorf("REQUEST_BODY_INVALID")
	}
	if len(body) > charterImportRequestBodyLimit {
		return decoded, fmt.Errorf("REQUEST_BODY_TOO_LARGE")
	}
	if err := json.Unmarshal(body, &decoded); err != nil {
		return decoded, fmt.Errorf("REQUEST_BODY_INVALID")
	}
	if strings.TrimSpace(decoded.PackageBase64) != "" {
		manifest, files, err := decodeCharterPackage(decoded.PackageBase64)
		if err != nil {
			return decoded, err
		}
		decoded.Manifest = manifest
		decoded.Files = files
	}
	return decoded, nil
}

func decodeCharterFileHTTPRequest(request *http.Request, target any) error {
	body, err := io.ReadAll(io.LimitReader(
		request.Body,
		charterImportRequestBodyLimit+1,
	))
	if err != nil {
		return fmt.Errorf("REQUEST_BODY_INVALID")
	}
	if len(body) > charterImportRequestBodyLimit {
		return fmt.Errorf("REQUEST_BODY_TOO_LARGE")
	}
	return json.Unmarshal(body, target)
}

func decodeCharterPackage(
	encoded string,
) (CharterImportManifest, []charterHTTPFile, error) {
	var manifest CharterImportManifest
	content, err := base64.StdEncoding.DecodeString(encoded)
	if err != nil {
		return manifest, nil, fmt.Errorf("PACKAGE_BASE64_INVALID")
	}
	archive, err := zip.NewReader(bytes.NewReader(content), int64(len(content)))
	if err != nil {
		return manifest, nil, fmt.Errorf("PACKAGE_ZIP_INVALID")
	}
	files := []charterHTTPFile{}
	manifestFound := false
	for _, entry := range archive.File {
		name := filepath.Base(entry.Name)
		if name != entry.Name || strings.TrimSpace(name) == "" {
			return manifest, nil, fmt.Errorf("PACKAGE_PATH_INVALID")
		}
		reader, err := entry.Open()
		if err != nil {
			return manifest, nil, fmt.Errorf("PACKAGE_ENTRY_INVALID")
		}
		payload, readErr := io.ReadAll(io.LimitReader(
			reader,
			charterMaxFileSize+1,
		))
		closeErr := reader.Close()
		if readErr != nil || closeErr != nil {
			return manifest, nil, fmt.Errorf("PACKAGE_ENTRY_INVALID")
		}
		if int64(len(payload)) > charterMaxFileSize {
			return manifest, nil, fmt.Errorf("FILE_TOO_LARGE:%s", name)
		}
		if name == "manifest.json" {
			manifestFound = true
			if err := json.Unmarshal(payload, &manifest); err != nil {
				return manifest, nil, fmt.Errorf("MANIFEST_INVALID")
			}
			continue
		}
		files = append(files, charterHTTPFile{
			FileName:      name,
			MediaType:     mediaTypeForFileName(name),
			ContentBase64: base64.StdEncoding.EncodeToString(payload),
		})
	}
	if !manifestFound {
		return manifest, nil, fmt.Errorf("MANIFEST_MISSING")
	}
	return manifest, files, nil
}

func requireCharterActionKey(request *http.Request) error {
	var payload charterActionHTTPRequest
	if err := decodeJSONBody(request, &payload); err != nil {
		return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
	}
	if strings.TrimSpace(payload.IdempotencyKey) == "" {
		return status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	return nil
}

func decodeJSONBody(request *http.Request, target any) error {
	body, err := io.ReadAll(io.LimitReader(request.Body, 1<<20))
	if err != nil {
		return err
	}
	return json.Unmarshal(body, target)
}

func mediaTypeForFileName(name string) string {
	switch strings.ToLower(filepath.Ext(name)) {
	case ".pdf":
		return "application/pdf"
	case ".html", ".htm":
		return "text/html"
	case ".json":
		return "application/json"
	default:
		return "text/plain"
	}
}

func charterImportStatusError(err error) error {
	switch {
	case errorsIsAdmin(err):
		return adminStatusError(err)
	case strings.Contains(err.Error(), "METADATA_UNIVERSITY_LOOKUP_FAILED"):
		return status.Error(codes.Internal, "CHARTER_IMPORT_FAILED")
	case strings.Contains(err.Error(), "MANIFEST"),
		strings.Contains(err.Error(), "FILE_"),
		strings.Contains(err.Error(), "METADATA"),
		strings.Contains(err.Error(), "INVALID_SOURCE"),
		strings.Contains(err.Error(), "UNSUPPORTED_FILE"),
		strings.Contains(err.Error(), "SOURCE_URI"),
		strings.Contains(err.Error(), "ACQUIRED_AT"),
		strings.Contains(err.Error(), "EFFECTIVE_"),
		strings.Contains(err.Error(), "CHARTER_METADATA"),
		strings.Contains(err.Error(), "VOID_REASON"),
		strings.Contains(err.Error(), "CHARTER_ID"):
		return status.Error(codes.InvalidArgument, err.Error())
	case strings.Contains(err.Error(), "CHARTER_ALREADY_EXISTS"):
		return status.Error(codes.FailedPrecondition, "CHARTER_ALREADY_EXISTS")
	default:
		return status.Error(codes.Internal, "CHARTER_IMPORT_FAILED")
	}
}

func errorsIsAdmin(err error) bool {
	return errors.Is(err, ErrAdminForbidden) ||
		errors.Is(err, ErrAdminNotFound) ||
		errors.Is(err, ErrAdminConflict) ||
		errors.Is(err, ErrAdminDeprecated)
}
