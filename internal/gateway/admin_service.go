package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	gatewayv1 "github.com/choucisan/ai-gaokao-counselor/api/gateway/v1"
)

func (s *Service) GetAdminSession(
	ctx context.Context,
	_ *gatewayv1.GetAdminSessionRequest,
) (*gatewayv1.AdminSessionReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if s.admin == nil {
		return nil, status.Error(codes.Unavailable, "ADMIN_SERVICE_UNAVAILABLE")
	}
	if err := s.admin.RequireAdmin(ctx, principal); err != nil {
		return nil, adminStatusError(err)
	}
	roles, err := s.admin.Roles(ctx, principal)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.AdminSessionReply{Roles: roles}, nil
}

func (s *Service) ListRuleExtractionBatches(
	ctx context.Context,
	req *gatewayv1.ListRuleExtractionBatchesRequest,
) (*gatewayv1.ListRuleExtractionBatchesReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	batches, err := s.admin.ListBatches(
		ctx,
		strings.TrimSpace(req.GetStatus()),
		int(req.GetLimit()),
		int(req.GetOffset()),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	reply := &gatewayv1.ListRuleExtractionBatchesReply{}
	for _, batch := range batches {
		reply.Batches = append(reply.Batches, adminBatchView(batch))
	}
	return reply, nil
}

func (s *Service) GetRuleExtractionBatch(
	ctx context.Context,
	req *gatewayv1.GetRuleExtractionBatchRequest,
) (*gatewayv1.RuleExtractionBatchReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetBatchId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "BATCH_ID_REQUIRED")
	}
	batch, candidates, err := s.admin.GetBatch(ctx, req.GetBatchId())
	if err != nil {
		return nil, adminStatusError(err)
	}
	reply := &gatewayv1.RuleExtractionBatchReply{
		Batch: adminBatchView(batch),
	}
	for _, candidate := range candidates {
		reply.Candidates = append(
			reply.Candidates,
			adminCandidateView(candidate),
		)
	}
	return reply, nil
}

func (s *Service) ReviewRuleExtractionCandidate(
	ctx context.Context,
	req *gatewayv1.ReviewRuleExtractionCandidateRequest,
) (*gatewayv1.AdminMutationReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	if err := s.admin.ReviewCandidate(
		ctx,
		principal,
		req.GetCandidateId(),
		strings.ToUpper(strings.TrimSpace(req.GetDecision())),
	); err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.AdminMutationReply{Accepted: true}, nil
}

func (s *Service) PromoteRuleExtractionCandidate(
	ctx context.Context,
	req *gatewayv1.PromoteRuleExtractionCandidateRequest,
) (*gatewayv1.PromoteRuleExtractionCandidateReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	ruleID, version, err := s.admin.PromoteCandidate(
		ctx,
		principal,
		req.GetCandidateId(),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.PromoteRuleExtractionCandidateReply{
		RuleId:  ruleID,
		Version: int32(version),
	}, nil
}

func (s *Service) AttestRuleCoverage(
	ctx context.Context,
	req *gatewayv1.AttestRuleCoverageRequest,
) (*gatewayv1.AdminMutationReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	scope := map[string]any{}
	if strings.TrimSpace(req.GetScopeJson()) != "" {
		if err := json.Unmarshal(
			[]byte(req.GetScopeJson()),
			&scope,
		); err != nil {
			return nil, status.Error(codes.InvalidArgument, "SCOPE_JSON_INVALID")
		}
	}
	if err := s.admin.AttestCoverage(
		ctx,
		principal,
		req.GetBatchId(),
		req.GetRuleType(),
		scope,
		req.GetNotes(),
	); err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.AdminMutationReply{Accepted: true}, nil
}

func (s *Service) PrepareRuleReview(
	ctx context.Context,
	req *gatewayv1.PrepareRuleReviewRequest,
) (*gatewayv1.RuleReviewPlanReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	if strings.TrimSpace(req.GetBatchId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "BATCH_ID_REQUIRED")
	}
	plan, err := s.admin.PrepareRuleReview(
		ctx,
		principal,
		req.GetBatchId(),
		req.GetReviewPolicyVersion(),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.RuleReviewPlanReply{Plan: adminRuleReviewPlanView(plan)}, nil
}

func (s *Service) GetRuleReviewPlan(
	ctx context.Context,
	req *gatewayv1.GetRuleReviewPlanRequest,
) (*gatewayv1.RuleReviewPlanReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetBatchId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "BATCH_ID_REQUIRED")
	}
	plan, err := s.admin.GetRuleReviewPlan(ctx, req.GetBatchId())
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.RuleReviewPlanReply{Plan: adminRuleReviewPlanView(plan)}, nil
}

func (s *Service) ListBindingExceptionClusters(
	ctx context.Context,
	req *gatewayv1.ListBindingExceptionClustersRequest,
) (*gatewayv1.ListBindingExceptionClustersReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetBatchId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "BATCH_ID_REQUIRED")
	}
	clusters, err := s.admin.ListBindingExceptionClusters(
		ctx,
		req.GetBatchId(),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	reply := &gatewayv1.ListBindingExceptionClustersReply{}
	for _, cluster := range clusters {
		reply.Clusters = append(
			reply.Clusters,
			adminBindingExceptionClusterView(cluster),
		)
	}
	return reply, nil
}

func (s *Service) ResolveBindingExceptionCluster(
	ctx context.Context,
	req *gatewayv1.ResolveBindingExceptionClusterRequest,
) (*gatewayv1.ResolveBindingExceptionClusterReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	cluster, err := s.admin.ResolveBindingExceptionCluster(
		ctx,
		principal,
		BindingExceptionResolutionInput{
			ClusterID:       req.GetClusterId(),
			ResolutionKind:  req.GetResolutionKind(),
			TargetMajorName: req.GetTargetMajorName(),
			Reason:          req.GetReason(),
			IdempotencyKey:  req.GetIdempotencyKey(),
		},
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.ResolveBindingExceptionClusterReply{
		Cluster: adminBindingExceptionClusterView(cluster),
	}, nil
}

func (s *Service) SubmitRuleReview(
	ctx context.Context,
	req *gatewayv1.SubmitRuleReviewRequest,
) (*gatewayv1.RuleReviewPlanReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	if strings.TrimSpace(req.GetPlanId()) == "" ||
		req.GetExpectedRevision() <= 0 ||
		strings.TrimSpace(req.GetExpectedPlanSha256()) == "" {
		return nil, status.Error(codes.InvalidArgument, "REVIEW_PLAN_IDENTITY_REQUIRED")
	}
	decisions := make([]RuleReviewDecision, 0, len(req.GetDecisions()))
	for _, decision := range req.GetDecisions() {
		decisions = append(decisions, RuleReviewDecision{
			TaskID:             decision.GetTaskId(),
			ExpectedPlanSHA256: decision.GetExpectedPlanSha256(),
			Decision:           decision.GetDecision(),
			Reason:             decision.GetReason(),
		})
	}
	auditDispositions := make(
		[]RuleAuditDisposition,
		0,
		len(req.GetAuditDispositions()),
	)
	for index, disposition := range req.GetAuditDispositions() {
		auditDispositions = append(auditDispositions, RuleAuditDisposition{
			CandidateID:        disposition.GetCandidateId(),
			ExpectedPlanSHA256: disposition.GetExpectedPlanSha256(),
			Disposition:        disposition.GetDisposition(),
			Reason:             disposition.GetReason(),
			CoveredCandidateID: disposition.GetCoveredCandidateId(),
			IdempotencyKey: fmt.Sprintf(
				"%s:audit:%d",
				req.GetIdempotencyKey(),
				index,
			),
		})
	}
	signoffs := make([]RuleCoverageSignoff, 0, len(req.GetSignoffs()))
	for _, signoff := range req.GetSignoffs() {
		scopeJSON := strings.TrimSpace(signoff.GetScopeJson())
		var scope map[string]any
		if scopeJSON == "" || json.Unmarshal([]byte(scopeJSON), &scope) != nil {
			return nil, status.Error(codes.InvalidArgument, "SCOPE_JSON_INVALID")
		}
		signoffs = append(signoffs, RuleCoverageSignoff{
			RuleType: signoff.GetRuleType(),
			Scope:    scopeJSON,
			Notes:    signoff.GetNotes(),
		})
	}
	plan, err := s.admin.SubmitRuleReview(
		ctx,
		principal,
		req.GetPlanId(),
		req.GetExpectedRevision(),
		req.GetExpectedPlanSha256(),
		decisions,
		auditDispositions,
		signoffs,
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.RuleReviewPlanReply{Plan: adminRuleReviewPlanView(plan)}, nil
}

func (s *Service) ConfirmRuleScopeVerification(
	ctx context.Context,
	req *gatewayv1.ConfirmRuleScopeVerificationRequest,
) (*gatewayv1.RuleReviewPlanReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetPlanId()) == "" ||
		strings.TrimSpace(req.GetVerificationId()) == "" ||
		req.GetExpectedRevision() <= 0 ||
		strings.TrimSpace(req.GetExpectedPlanSha256()) == "" ||
		strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "SCOPE_VERIFICATION_IDENTITY_REQUIRED")
	}
	plan, err := s.admin.ConfirmRuleScopeVerification(
		ctx,
		principal,
		req.GetPlanId(),
		req.GetVerificationId(),
		req.GetExpectedPlanSha256(),
		req.GetExpectedRevision(),
		req.GetConclusion(),
		req.GetNotes(),
		req.GetIdempotencyKey(),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.RuleReviewPlanReply{
		Plan: adminRuleReviewPlanView(plan),
	}, nil
}

func (s *Service) EvaluateRuleRelease(
	ctx context.Context,
	req *gatewayv1.EvaluateRuleReleaseRequest,
) (*gatewayv1.EvaluateRuleReleaseReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetPlanId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "REVIEW_PLAN_ID_REQUIRED")
	}
	readiness, err := s.admin.EvaluateRuleRelease(ctx, req.GetPlanId())
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.EvaluateRuleReleaseReply{
		Readiness: adminRuleReleaseReadiness(readiness),
	}, nil
}

func (s *Service) PublishRuleReview(
	ctx context.Context,
	req *gatewayv1.PublishRuleReviewRequest,
) (*gatewayv1.RuleReviewPlanReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	if strings.TrimSpace(req.GetPlanId()) == "" {
		return nil, status.Error(codes.InvalidArgument, "REVIEW_PLAN_ID_REQUIRED")
	}
	plan, err := s.admin.PublishRuleReview(
		ctx,
		principal,
		req.GetPlanId(),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.RuleReviewPlanReply{Plan: adminRuleReviewPlanView(plan)}, nil
}

func (s *Service) ListRuleVersions(
	ctx context.Context,
	req *gatewayv1.ListRuleVersionsRequest,
) (*gatewayv1.ListRuleVersionsReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	rules, err := s.admin.ListRules(
		ctx,
		strings.TrimSpace(req.GetReleaseId()),
		int(req.GetLimit()),
		int(req.GetOffset()),
	)
	if err != nil {
		return nil, adminStatusError(err)
	}
	reply := &gatewayv1.ListRuleVersionsReply{}
	for _, rule := range rules {
		reply.Rules = append(reply.Rules, &gatewayv1.RuleVersionAdminView{
			RuleId:                    rule.RuleID,
			Version:                   int32(rule.Version),
			RuleKey:                   rule.RuleKey,
			RuleType:                  rule.RuleType,
			ScopeJson:                 rule.ScopeJSON,
			RequiredProfileFieldsJson: rule.RequiredFieldsJSON,
			ExpressionJson:            rule.ExpressionJSON,
			ReasonCode:                rule.ReasonCode,
			ReviewStatus:              rule.ReviewStatus,
			ReleaseId:                 rule.ReleaseID,
			ReviewedBy:                rule.ReviewedBy,
			PublishedBy:               rule.PublishedBy,
			FailureReason:             rule.FailureReason,
			ScopeVerificationStatus:   rule.ScopeVerificationStatus,
		})
	}
	return reply, nil
}

func (s *Service) TransitionRuleVersion(
	ctx context.Context,
	req *gatewayv1.TransitionRuleVersionRequest,
) (*gatewayv1.AdminMutationReply, error) {
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return nil, err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return nil, err
	}
	if err := validateCSRF(ctx); err != nil {
		return nil, err
	}
	if strings.TrimSpace(req.GetIdempotencyKey()) == "" {
		return nil, status.Error(codes.InvalidArgument, "IDEMPOTENCY_KEY_REQUIRED")
	}
	if err := s.admin.TransitionRule(
		ctx,
		principal,
		req.GetRuleId(),
		int(req.GetVersion()),
		strings.ToUpper(strings.TrimSpace(req.GetTarget())),
		req.GetReleaseId(),
		req.GetReason(),
	); err != nil {
		return nil, adminStatusError(err)
	}
	return &gatewayv1.AdminMutationReply{Accepted: true}, nil
}

func (s *Service) requireAdminRequest(
	ctx context.Context,
	principal string,
) error {
	if s.admin == nil {
		return status.Error(codes.Unavailable, "ADMIN_SERVICE_UNAVAILABLE")
	}
	if err := s.admin.RequireAdmin(ctx, principal); err != nil {
		return adminStatusError(err)
	}
	return nil
}

func adminStatusError(err error) error {
	switch {
	case errors.Is(err, ErrAdminForbidden):
		return status.Error(codes.PermissionDenied, "ADMIN_FORBIDDEN")
	case errors.Is(err, ErrAdminNotFound):
		return status.Error(codes.NotFound, "ADMIN_NOT_FOUND")
	case errors.Is(err, errAcademicUnitStillOffered):
		return status.Error(
			codes.FailedPrecondition,
			"ACADEMIC_UNIT_STILL_OFFERED_IN_PROVINCE",
		)
	case errors.Is(err, ErrAdminConflict):
		return status.Error(codes.FailedPrecondition, "ADMIN_CONFLICT")
	case errors.Is(err, ErrAdminPolicyReferenceUnresolved):
		return status.Error(
			codes.FailedPrecondition,
			"ADVISORY_POLICY_REFERENCE_UNRESOLVED",
		)
	case errors.Is(err, ErrCharterRuleSetViewConfirmationRequired):
		return status.Error(
			codes.FailedPrecondition,
			"RULE_SET_VIEW_CONFIRMATION_REQUIRED",
		)
	case errors.Is(err, ErrAdminRevisionInvalid):
		message := strings.TrimPrefix(
			err.Error(),
			"ADMIN_REVISION_INVALID: ",
		)
		return status.Error(codes.InvalidArgument, message)
	case errors.Is(err, errEnrollmentPlanPageSizeInvalid):
		return status.Error(codes.InvalidArgument, "INVALID_PAGE_SIZE")
	case errors.Is(err, ErrAdminDeprecated):
		return status.Error(codes.FailedPrecondition, "ADMIN_WORKFLOW_DEPRECATED")
	default:
		return status.Error(codes.Internal, "ADMIN_STORE_UNAVAILABLE")
	}
}

func adminBatchView(batch AdminBatch) *gatewayv1.RuleExtractionBatchView {
	return &gatewayv1.RuleExtractionBatchView{
		BatchId:               batch.BatchID,
		ReleaseId:             batch.ReleaseID,
		Status:                batch.Status,
		SourceSnapshotSha256:  batch.SourceSnapshotSHA256,
		PromptTemplateKey:     batch.PromptTemplateKey,
		PromptTemplateVersion: batch.PromptTemplateVersion,
		ResponseSchemaKey:     batch.ResponseSchemaKey,
		ResponseSchemaVersion: batch.ResponseSchemaVersion,
		ModelId:               batch.ModelID,
		CreatedBy:             batch.CreatedBy,
		CreatedAt:             adminTime(batch.CreatedAt),
		CompletedAt:           adminOptionalTime(batch.CompletedAt),
		ErrorMessage:          batch.ErrorMessage,
		CandidateCount:        int32(batch.CandidateCount),
		PendingCount:          int32(batch.PendingCount),
		ApprovedCount:         int32(batch.ApprovedCount),
		RejectedCount:         int32(batch.RejectedCount),
		SchoolNames:           append([]string(nil), batch.SchoolNames...),
		ApplicationYears:      append([]int32(nil), batch.ApplicationYears...),
		ReviewPlanStatus:      batch.ReviewPlanStatus,
		CompletedBatchCount:   int32(batch.CompletedBatchCount),
		TotalBatchCount:       int32(batch.TotalBatchCount),
		ProcessedUnitCount:    int32(batch.ProcessedUnitCount),
		TotalUnitCount:        int32(batch.TotalUnitCount),
		ElapsedSeconds:        batch.ElapsedSeconds,
		ProgressState:         batch.ProgressState,
		RecoveryCount:         int32(batch.RecoveryCount),
		Retryable:             batch.Retryable,
		LastFailureCode:       batch.LastFailureCode,
		ContentFailureCount:   int32(batch.ContentFailureCount),
		ActiveCallCount:       int32(batch.ActiveCallCount),
	}
}

func adminCandidateView(
	candidate AdminCandidate,
) *gatewayv1.RuleExtractionCandidateView {
	view := &gatewayv1.RuleExtractionCandidateView{
		CandidateId:              candidate.CandidateID,
		BatchId:                  candidate.BatchID,
		DocId:                    candidate.DocID,
		ChunkId:                  candidate.ChunkID,
		SourceSection:            candidate.SourceSection,
		SourceText:               candidate.SourceText,
		SourceSha256:             candidate.SourceSHA256,
		ClauseClassification:     candidate.ClauseClassification,
		NormalizedRuleJson:       candidate.NormalizedRuleJSON,
		CompileStatus:            candidate.CompileStatus,
		CompileReason:            candidate.CompileReason,
		ReviewStatus:             candidate.ReviewStatus,
		ReviewedBy:               candidate.ReviewedBy,
		ReviewedAt:               adminOptionalTime(candidate.ReviewedAt),
		PromotedRuleId:           candidate.PromotedRuleID,
		PromotedRuleVersion:      int32(candidate.PromotedRuleVersion),
		CreatedAt:                adminTime(candidate.CreatedAt),
		RuleTemplateId:           candidate.RuleTemplateID,
		RuleBindingId:            candidate.RuleBindingID,
		MappingSummaryJson:       candidate.MappingSummaryJSON,
		AuditFindingIndex:        int32(candidate.AuditFindingIndex),
		AuditDisposition:         candidate.AuditDisposition,
		AuditDispositionReason:   candidate.AuditDispositionReason,
		AuditResolvedCandidateId: candidate.AuditResolvedCandidateID,
	}
	if candidate.ScopeContext != nil {
		view.ScopeContext = adminRuleScopeContextView(candidate.ScopeContext)
	}
	if candidate.ScopeVerification != nil {
		view.ScopeVerification = adminRuleScopeVerificationView(
			candidate.ScopeVerification,
		)
	}
	return view
}

func adminRuleScopeVerificationView(
	verification *RuleScopeVerification,
) *gatewayv1.RuleScopeVerificationView {
	view := &gatewayv1.RuleScopeVerificationView{
		VerificationId:         verification.VerificationID,
		GroupKey:               verification.GroupKey,
		RuleTemplateId:         verification.RuleTemplateID,
		RuleBindingId:          verification.RuleBindingID,
		ProfessionalObjectType: verification.ProfessionalObjectType,
		MachineStatus:          verification.MachineStatus,
		EvidenceJson:           verification.EvidenceJSON,
		BindingSnapshotJson:    verification.BindingSnapshotJSON,
		BindingSha256:          verification.BindingSHA256,
		DependencySha256:       verification.DependencySHA256,
		AutoPolicyVersion:      verification.AutoPolicyVersion,
		BlockingReason:         verification.BlockingReason,
		CandidateIds:           append([]string(nil), verification.CandidateIDs...),
	}
	for _, layer := range verification.Layers {
		view.Layers = append(view.Layers, &gatewayv1.RuleScopeVerificationLayerView{
			Key:          layer.Key,
			Label:        layer.Label,
			Status:       layer.Status,
			SourceType:   layer.SourceType,
			Summary:      layer.Summary,
			EvidenceJson: layer.EvidenceJSON,
		})
	}
	if verification.Signoff != nil {
		view.Conclusion = verification.Signoff.Conclusion
		view.Notes = verification.Signoff.Notes
		view.ReviewedBy = verification.Signoff.ReviewedBy
		view.ReviewedAt = adminOptionalTime(verification.Signoff.ReviewedAt)
	}
	return view
}

func adminRuleScopeContextView(
	context *AdminRuleScopeContext,
) *gatewayv1.RuleScopeContextView {
	view := &gatewayv1.RuleScopeContextView{
		UniversityId:      context.UniversityID,
		UniversityName:    context.UniversityName,
		SchoolId:          context.SchoolID,
		Province:          context.Province,
		ApplicationYear:   int32(context.ApplicationYear),
		Category:          context.Category,
		Batch:             context.Batch,
		MajorGroup:        context.MajorGroup,
		MajorCode:         context.MajorCode,
		SelectedMajorName: context.SelectedMajor,
	}
	for _, major := range context.Majors {
		view.Majors = append(view.Majors, &gatewayv1.RuleScopeMajorView{
			MajorCode: major.MajorCode,
			MajorName: major.MajorName,
		})
	}
	return view
}

func adminRuleReviewPlanView(plan RuleReviewPlan) *gatewayv1.RuleReviewPlanView {
	view := &gatewayv1.RuleReviewPlanView{
		PlanId:                  plan.PlanID,
		BatchId:                 plan.BatchID,
		ReleaseId:               plan.ReleaseID,
		SourceSnapshotSha256:    plan.SourceSnapshotSHA256,
		ReviewPolicyVersion:     plan.ReviewPolicyVersion,
		PlanSha256:              plan.PlanSHA256,
		Revision:                plan.Revision,
		Status:                  plan.Status,
		CandidateCount:          int32(plan.CandidateCount),
		InformationalCount:      int32(plan.InformationalCount),
		AutoCount:               int32(plan.AutoCount),
		AutoEligibleCount:       int32(plan.AutoEligibleCount),
		ExceptionCount:          int32(plan.ExceptionCount),
		SampleCount:             int32(plan.SampleCount),
		AutoReviewEnabled:       plan.AutoReviewEnabled,
		AutoReviewShadowEnabled: plan.AutoReviewShadowEnabled,
		AuditFindingCount:       int32(plan.AuditFindingCount),
		AuditUnresolvedCount:    int32(plan.AuditUnresolvedCount),
		PatternFamilyCount:      int32(plan.PatternFamilyCount),
		BindingExceptionClusterCount: int32(
			plan.BindingExceptionClusterCount,
		),
		ScopeVerificationCount:   int32(plan.ScopeVerificationCount),
		ScopeVerificationPending: int32(plan.ScopeVerificationPending),
		ScopeVerificationBlocked: int32(plan.ScopeVerificationBlocked),
		Readiness:                adminRuleReleaseReadiness(plan.Readiness),
	}
	for _, task := range plan.Tasks {
		taskView := &gatewayv1.RuleReviewTaskView{
			TaskId:          task.TaskID,
			Lane:            task.Lane,
			RiskReason:      task.RiskReason,
			RuleType:        task.RuleType,
			TaskKey:         task.TaskKey,
			Status:          task.Status,
			DecisionReason:  task.DecisionReason,
			ReviewedBy:      task.ReviewedBy,
			ReviewedAt:      adminOptionalTime(task.ReviewedAt),
			PatternFamilyId: task.PatternFamilyID,
		}
		for _, member := range task.Members {
			taskView.CandidateIds = append(taskView.CandidateIds, member.CandidateID)
			taskView.Members = append(taskView.Members, adminCandidateView(member))
		}
		view.Tasks = append(view.Tasks, taskView)
	}
	for _, cluster := range plan.BindingExceptionClusters {
		view.BindingExceptionClusters = append(
			view.BindingExceptionClusters,
			adminBindingExceptionClusterView(cluster),
		)
	}
	return view
}

func adminBindingExceptionClusterView(
	cluster BindingExceptionCluster,
) *gatewayv1.BindingExceptionClusterView {
	return &gatewayv1.BindingExceptionClusterView{
		ClusterId:                 cluster.ClusterID,
		ReleaseId:                 cluster.ReleaseID,
		Province:                  cluster.Province,
		ApplicationYear:           int32(cluster.ApplicationYear),
		Category:                  cluster.Category,
		Batch:                     cluster.Batch,
		Kind:                      cluster.Kind,
		SourceMajorName:           cluster.SourceMajorName,
		AdapterVersion:            cluster.AdapterVersion,
		AdapterSha256:             cluster.AdapterSHA256,
		Status:                    cluster.Status,
		MemberCount:               int32(cluster.MemberCount),
		ResolutionKind:            cluster.ResolutionKind,
		TargetMajorName:           cluster.TargetMajorName,
		ResolutionReason:          cluster.ResolutionReason,
		ReviewedBy:                cluster.ReviewedBy,
		ResolutionAt:              adminOptionalTime(cluster.ResolutionAt),
		SuggestedTargetMajorName:  cluster.SuggestedTargetMajorName,
		SuggestedTargetMajorGroup: cluster.SuggestedTargetMajorGroup,
		SuggestedTargetMajorCode:  cluster.SuggestedTargetMajorCode,
		SuggestionRationale:       cluster.SuggestionRationale,
		SuggestionStatus:          cluster.SuggestionStatus,
		SuggestionModelId:         cluster.SuggestionModelID,
		DataRevisionId:            cluster.DataRevisionID,
	}
}

func adminRuleReleaseReadiness(
	readiness RuleReleaseReadiness,
) *gatewayv1.RuleReleaseReadiness {
	return &gatewayv1.RuleReleaseReadiness{
		Ready:           readiness.Ready,
		Status:          readiness.Status,
		BlockingReasons: append([]string(nil), readiness.BlockingReasons...),
	}
}

func adminTime(value time.Time) string {
	if value.IsZero() {
		return ""
	}
	return value.UTC().Format(time.RFC3339)
}

func adminOptionalTime(value *time.Time) string {
	if value == nil {
		return ""
	}
	return adminTime(*value)
}
