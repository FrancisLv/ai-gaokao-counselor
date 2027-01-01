export type ProfileFieldState =
  | "PROVIDED"
  | "UNKNOWN"
  | "DECLINED"
  | "DERIVED"
  | "DEFAULT";

export interface StructuredProfileForm {
  province: string;
  applicationYear: number;
  category: "物理类" | "历史类";
  batch: string;
  score: number;
  subjects: string[];
  riskAppetite: "conservative" | "balanced" | "aggressive";
  priorityDims: string[];
  interests: string[];
  preferredCities: string[];
  preferredTiers: string[];
  requiredProvinces: string[];
  excludedProvinces: string[];
  requiredCities: string[];
  excludedCities: string[];
  requiredTiers: string[];
  requiredMajorNames: string[];
  requiredMajorKeywords: string[];
  excludedMajorKeywords: string[];
  excludedMajorNames: string[];
  excludedUniversities: string[];
}

export interface CreatePlanReply {
  runId: string;
  sessionId: string;
  status: string;
}

export interface ProfileScopeOption {
  province: string;
  application_year: number;
  category: string;
  batch: string;
}

export interface ProfileScopeResolution {
  session_id: string;
  status:
    | "NEED_PROVINCE"
    | "NEED_CATEGORY"
    | "NEED_BATCH"
    | "READY"
    | "UNSUPPORTED_YEAR"
    | "PROVINCE_UNAVAILABLE"
    | "SCOPE_UNAVAILABLE"
    | "UNAVAILABLE";
  message: string;
  province: string;
  application_year: number;
  category: string;
  batch: string;
  supported_year: number;
  available_scopes: ProfileScopeOption[];
}

export interface ProfileFieldView {
  state: ProfileFieldState;
  source: string;
  stringValue?: string;
  intValue?: number;
  stringList?: { values: string[] };
}

export interface HistoricalDemoView {
  schemaVersion: number;
  releaseId: string;
  province: string;
  applicationYear: number;
  category: string;
  batch: string;
  historyYears: number[];
  rankPopulationScope: string;
  retrievalAsOf: string;
  sourceReleaseIds: string[];
  schools: Array<{
    universityId: string;
    name: string;
    majorGroups: string[];
  }>;
  notice: string;
}

export interface IntakeParseView {
  status: "PARSED" | "NEEDS_CLARIFICATION" | "FORM_REQUIRED";
  reason?: string;
  questions?: string[];
  unsupportedRequirements?: string[];
  evidence?: Record<string, string>;
  issues?: Array<{
    issueId: string;
    kind: "QUESTION" | "UNSUPPORTED_REQUIREMENT";
    text: string;
  }>;
}

export interface InterruptView {
  intakeParse?: IntakeParseView;
  historicalDemo?: HistoricalDemoView;
  interruptId: string;
  kind:
    | "INTAKE_ASK"
    | "PROFILE_CONFIRM"
    | "BACKFILL_ASK"
    | "GLOBAL_HEALTH_PREREQUISITE"
    | "READONLY_INQUIRY_CLARIFY";
  state: string;
  profileVersion?: string;
  fields?: Record<string, ProfileFieldView>;
  regionClarification?: RegionClarification;
  affectedGroupCount?: number;
  findings?: Array<{
    code: string;
    fieldKeys: string[];
    blocking: boolean;
    messageKey: string;
  }>;
  globalHealthPrerequisite?: GlobalHealthPrerequisiteView;
  readonlyInquiryClarification?: ReadonlyInquiryClarification;
}

export interface ReadonlyInquiryClarificationOption {
  optionId: string;
  label: string;
}

export interface ReadonlyInquiryClarification {
  schemaVersion: number;
  reasonCode: string;
  questionKey: string;
  missingFields: string[];
  options: ReadonlyInquiryClarificationOption[];
  question: string;
}

export interface GlobalHealthPolicyClauseView {
  clausePath: string;
  clauseHeading: string;
  clauseText: string;
}

export interface GlobalHealthPolicyView {
  policyIdentityId: string;
  policyTitle: string;
  documentNumber: string;
  issuers: string[];
  revisionId: string;
  revisionLabel: string;
  revisionStatus: string;
  clauseId: string;
  clausePath: string;
  clauseHeading: string;
  clauseText: string;
  clauses: GlobalHealthPolicyClauseView[];
  officialUrl: string;
  userFacingUrl: string;
  backupUrl: string;
  revisionSha256: string;
  clauseSha256: string;
}

export interface GlobalHealthPrerequisiteQuestionView {
  questionVersion: string;
  title: string;
  prompt: string;
  boundaryNotice: string;
  options: string[];
  policy: GlobalHealthPolicyView;
}

export interface GlobalHealthPrerequisiteView {
  state: "UNCONFIRMED" | "CONFIRMED_NONE" | "STOPPED";
  questionVersion: string;
  policyAvailable: boolean;
  unavailableReason: string;
  question?: GlobalHealthPrerequisiteQuestionView;
}

export interface BackfillFieldSpec {
  key: string;
  label: string;
  valueType: "ENUM" | "INT" | "VISION" | "STRING";
  options?: Array<{ value: string; label: string }>;
  minimum?: number;
  maximum?: number;
}

export interface RegionPreset {
  id: string;
  name: string;
  provinces: string[];
}

export interface RegionClarification {
  clarificationId: string;
  clarificationKind: "SELECT_PROVINCES";
  reasonCode: string;
  term: string;
  operation: "exclude" | "require" | "withdraw";
  catalogVersion: string;
  provinces: string[];
  presets: RegionPreset[];
}

export interface RegionAnswer {
  clarificationId: string;
  provinces: string[];
  presetIds: string[];
  catalogVersion: string;
  cancelRegionRestriction: boolean;
}

export interface UnverifiedCondition {
  code: string;
  message: string;
}

export interface AlgorithmPreview {
  resultVersion: string;
  runId: string;
  releaseId: string;
  confirmedProfileVersion: string;
  rank: number;
  percentile: number;
  rushCandidates: CandidateWithProb[];
  stableCandidates: CandidateWithProb[];
  safeCandidates: CandidateWithProb[];
  rushTotal?: number;
  stableTotal?: number;
  safeTotal?: number;
  auditBasis?: Record<string, unknown>;
  keptCandidates: CandidateWithProb[];
  rejectedCandidates: RejectedCandidate[];
  wishlist?: {
    candidates: Array<{
      cwp: CandidateWithProb;
      finalRank: number;
      utility?: { score: number };
    }>;
    report?: Record<string, unknown>;
  };
  verificationSummary: Array<{
    key: string;
    status: string;
    detail: string;
  }>;
  unverifiedConditions: UnverifiedCondition[];
  riskNotice: string;
  disclaimer: string;
  internalControlledOnly: boolean;
  formalRecommendation: boolean;
  resultKind: "ALGORITHM_PREVIEW";
}

export interface PolicyEvidenceItem {
  evidenceId: string;
  evidenceType: string;
  contentSha256: string;
  createdAt: string;
  producerVersion: string;
  docId: string;
  chunkId: string;
  title: string;
  documentType: string;
  issuer: string;
  sourceUri: string;
  fetchedAt?: string;
  sectionPath: string;
  excerpt: string;
  excerptSha256: string;
  charStart?: number;
  charEnd?: number;
  regions: string[];
  categories: string[];
  batches: string[];
  validFrom: string;
  validTo?: string;
  releaseId: string;
}

export interface PolicyEvidenceResult {
  resultVersion: string;
  resultKind: "POLICY_EVIDENCE";
  runId: string;
  releaseId: string;
  retrievalStatus: string;
  degradedReason?: string;
  vectorCandidates: number;
  keywordCandidates: number;
  rerankEnabled: boolean;
  rerankModel?: string;
  rerankConfigVersion?: string;
  rerankTimeoutMs?: number;
  relevanceFilteredCandidates: number;
  relevancePolicyVersion?: string;
  evidence: PolicyEvidenceItem[];
}

export interface CandidateWithProb {
  candidate?: {
    universityCode: string;
    universityName: string;
    majorGroup: string;
    schoolTier?: string;
    location?: string;
    majors?: AlgorithmMajor[];
  };
  prob?: {
    probability: number;
    method: string;
    dataYears: number;
    category: string;
  };
}

export interface AlgorithmMajor {
  majorCode: string;
  majorName: string;
  subjectReq?: string;
  duration?: string;
  tuition?: number;
  hasTuition?: boolean;
  minScore?: number;
  minRank?: number;
  referenceYear?: number;
  admissionProbability?: number;
  probabilityDataYears?: number;
  planCount?: number;
  recommended?: boolean;
  recommendationRank?: number;
  selectable?: boolean;
  unavailableReason?: string;
}

export interface ReportMajor {
  majorCode: string;
  majorName: string;
  subjectReq: string;
  duration: string;
  minScore?: number;
  minRank?: number;
  referenceYear?: number;
  admissionProbability?: number;
  probabilityDataYears: number;
  probabilitySampleYears?: number[];
  planCount?: number;
  tuition?: number;
  recommended: boolean;
  recommendationRank: number;
  selectable: boolean;
  unavailableReason: string;
  advisories?: ReportEligibilityAdvisory[];
}

export interface ReportEligibilityAdvisory {
  advisoryId: string;
  advisoryKey: string;
  kind: string;
  label: string;
  conditionText: string;
  message: string;
  severity: string;
  sourceUnitId: string;
  evidenceQuote: string;
  scopeBasis: string;
  displayState: "MATCHED" | "GENERIC" | "SUPPRESSED";
  contentSha256: string;
  policyReferences?: ReportPolicyReference[];
}

export interface ReportPolicyReference {
  policyReferenceId: string;
  policyIdentityId: string;
  policyTitle: string;
  documentNumber: string;
  issuers: string[];
  revisionId: string;
  revisionLabel: string;
  clauseId: string;
  clausePath: string;
  clauseHeading: string;
  clauseText: string;
  officialUrl: string;
  officialViewUrl: string;
  backupUrl: string;
  linkState: "PRIMARY" | "BACKUP" | "UNAVAILABLE";
  revisionSha256: string;
  clauseSha256: string;
}

export interface FormalEvidenceCitation {
  evidenceId: string;
  evidenceType: string;
  contentSha256: string;
  label: string;
  sourceUri?: string;
  sectionPath?: string;
  releaseId: string;
}

export interface ProbabilityYearBasis {
  year?: number;
  historyPercentile?: number;
  difference?: number;
  hitStrength?: number;
  timeWeight?: number;
  critical?: boolean;
  mappingMethod?: string;
  mappingConfidence?: number;
}

export interface ProbabilityBasis {
  rawProbability?: number;
  years?: ProbabilityYearBasis[];
  validYears?: number[];
  missingYears?: number[];
  windowYears?: number;
  decayFactor?: number;
  criticalMargin?: number;
  hitStrengthBandWidth?: number;
  rushThreshold?: number;
  stableThreshold?: number;
  safeThreshold?: number;
  minSafeGuardYears?: number;
  minMappingConfidence?: number;
  highConfidenceYears?: number;
  reportYear?: number;
}

export interface StrategyTierGate {
  safeTierEligible?: boolean;
  safeGuardEligible?: boolean;
  blockingReasons?: string[];
}

export interface StrategyTierThresholds {
  rushMin?: number;
  stableMin?: number;
  safeMin?: number;
}

export interface StrategyTierBasis {
  strategyTier?: string;
  historicalEstimationProbability?: number;
  estimationConfidence?: string;
  probabilityAlgorithmVersion?: string;
  probabilityParameterVersion?: string;
  thresholds?: StrategyTierThresholds;
  gate?: StrategyTierGate;
}

export interface FormalReportSection {
  sectionKey: string;
  title: string;
  body: string;
  citations: FormalEvidenceCitation[];
  history?: HistoricalAdmissionReference[];
  majors?: ReportMajor[];
  qualificationResults?: FormalQualificationResult[];
  advisories?: ReportEligibilityAdvisory[];
  advisorySummary?: {
    affectedMajorCount: number;
    advisoryCount: number;
  };
  planCount?: number;
  previousPlanCount?: number;
  planAdjustFactor?: number;
  probability?: number;
  historicalEstimationProbability?: number;
  strategyTier?: string;
  estimationConfidence?: string;
  dataQualityRisks?: string[];
  probabilityAlgorithmVersion?: string;
  probabilityParameterVersion?: string;
  probabilityBasis?: ProbabilityBasis;
  strategyTierGate?: StrategyTierGate;
  strategyTierBasis?: StrategyTierBasis;
  utilityScore?: number;
  finalRank?: number;
  universityCode?: string;
  universityName?: string;
  majorGroup?: string;
}

export interface HistoricalAdmissionReference {
  year: number;
  minScore?: number;
  minRank?: number;
  totalCount?: number;
  mappingMethod?: string;
  mappingConfidence?: number;
}

export interface FormalReport {
  historicalDemo?: HistoricalDemoView;
  reportVersion: string;
  generationMode: string;
  sections: FormalReportSection[];
  claimIds: string[];
  unverifiedFacts: string[];
  degradationReason?: string;
  probabilityAlgorithmVersions?: string[];
  probabilityParameterVersions?: string[];
}

export interface FormalResult {
  resultVersion: string;
  resultKind: "V1_FORMAL";
  releaseId: string;
  confirmedProfileVersion: string;
  verificationStatus: string;
  citationCoverage: number;
  resultState: string;
  staleReason?: string;
  disclaimer: string;
  riskNotice: string;
  noAdmissionGuarantee: string;
  report: FormalReport;
}

export interface WishlistDraftGroup {
  universityCode: string;
  majorGroup: string;
  majorCodes: string[];
}

export interface WishlistDraftRisk {
  groupCount: number;
  rushCount: number;
  stableCount: number;
  safeTierCount: number;
  safeGuardCount: number;
  safeGuardTarget: number;
  safeGuardOk: boolean;
  slipRate: number;
  expectedSatisfaction?: number;
}

export interface WishlistDraftRiskPreview {
  risk: WishlistDraftRisk;
  requiresConfirmation: boolean;
  warningCodes: string[];
}

export interface WishlistDraft {
  draftVersionId: string;
  resultVersion: string;
  runId: string;
  releaseId: string;
  draftVersion: number;
  groups: WishlistDraftGroup[];
  createdAt: string;
  risk?: WishlistDraftRisk;
}

export interface RejectedCandidate {
  candidate?: CandidateWithProb;
  rule: string;
  reason: string;
}

export type ReportExplanationStatus =
  | "ANSWERED"
  | "PARTIAL_ANSWERED"
  | "INSUFFICIENT_EVIDENCE"
  | "CLARIFICATION_REQUIRED"
  | "DECLINED"
  | "HANDOFF_REQUIRED"
  | "OUT_OF_SCOPE"
  | "REFUSED"
  | "FAILED";

export interface ReportExplanationBlock {
  kind:
    | "SUMMARY"
    | "REASON"
    | "FACT"
    | "LIMITATION"
    | "REPORT_EXPLANATION"
    | "POLICY_EXPLANATION"
    | "STRUCTURED_FACT"
    | "BOUNDARY_NOTICE";
  text: string;
  factRefs?: string[];
  evidenceIds?: string[];
  answerMode?: string;
}

export interface ReportExplanationCitation {
  evidenceId: string;
  evidenceType: string;
  label: string;
  sourceUri?: string;
  sectionPath?: string;
  releaseId: string;
  contentSha256: string;
  excerpt?: string;
  applicableCandidateRefs?: string[];
  applicableCandidateLabels?: string[];
}

export interface ReportExplanationAction {
  kind: string;
  label: string;
  messageText?: string;
  handoffId?: string;
  expiresAt?: string;
  actionTarget?: string;
  targetUniversityCode?: string;
  targetUniversityName?: string;
  targetMajorGroup?: string;
  targetSchoolId?: string;
}

export interface ReportExplanation {
  resultVersion: string;
  parentResultVersion: string;
  status: ReportExplanationStatus;
  blocks: ReportExplanationBlock[];
  candidateRefs?: string[];
  factRefs?: string[];
  citations?: ReportExplanationCitation[];
  limitations?: string[];
  suggestedFollowups?: string[];
  suggestedActions?: ReportExplanationAction[];
  degraded: boolean;
  degradationReason?: string;
  answer: string;
  effectiveMode?: string;
  schemaVersion?: string;
}

export type PolicyAnswerStatus =
  | "ANSWERED"
  | "PARTIAL_ANSWERED"
  | "INSUFFICIENT_EVIDENCE"
  | "HANDOFF_REQUIRED"
  | "OUT_OF_SCOPE"
  | "REFUSED"
  | "FAILED";

export interface PolicyAnswerBlock {
  kind:
    | "POLICY_EXPLANATION"
    | "STRUCTURED_FACT"
    | "BOUNDARY_NOTICE";
  text: string;
  factRefs?: string[];
  evidenceIds?: string[];
}

export interface PolicyAnswerAction {
  kind: string;
  label: string;
  messageText?: string;
  handoffId?: string;
  expiresAt?: string;
  actionTarget?: string;
  targetUniversityCode?: string;
  targetUniversityName?: string;
  targetMajorGroup?: string;
  targetSchoolId?: string;
}

export interface PolicyAnswer {
  resultVersion: string;
  runId: string;
  effectiveMode: "POLICY_QA" | string;
  schemaVersion: string;
  status: PolicyAnswerStatus;
  blocks: PolicyAnswerBlock[];
  candidateRefs?: string[];
  limitations?: string[];
  suggestedFollowups?: string[];
  suggestedActions?: PolicyAnswerAction[];
  degraded: boolean;
  degradationReason?: string;
  answer: string;
  answerMode?: string;
}

export interface EligibilityCheckTarget {
  universityCode: string;
  universityName: string;
  majorGroup: string;
  schoolId?: string;
}

export interface FormalQualificationResult {
  candidateRef: string;
  universityCode: string;
  universityId: number | string;
  universityName: string;
  majorGroup: string;
  schoolId: string;
  status: string;
  reasonDetails: string[];
  recommended: boolean;
  pendingTarget: boolean;
}

export interface EligibilityResult {
  resultVersion: string;
  runId: string;
  status: string;
  answer: string;
  qualificationResults: FormalQualificationResult[];
  suggestedActions?: ReportExplanationAction[];
  degraded: boolean;
  degradationReason?: string;
  schemaVersion?: string;
}

export interface RunView {
  runId: string;
  sessionId: string;
  taskKind: string;
  state:
    | "QUEUED"
    | "RUNNING"
    | "WAITING_HITL"
    | "EXPIRED"
    | "STALE"
    | "BLOCKED"
    | "SUCCEEDED"
    | "FAILED"
    | "CANCELLED";
  stage: string;
  terminalReason?: string;
  stateVersion: number | string;
  releaseId: string;
  dataRevisionSetId?: string;
  confirmedProfileVersion?: string;
  currentInterrupt?: InterruptView;
  resultPreview?: AlgorithmPreview;
  policyEvidence?: PolicyEvidenceResult;
  formalResult?: FormalResult;
  expiresAt?: string;
  conversationAnswer?: string;
  reportExplanation?: ReportExplanation;
  policyAnswer?: PolicyAnswer;
  eligibilityResult?: EligibilityResult;
  personalizedContentBlocked?: boolean;
  personalizedContentBlockReason?: string;
}

export interface PolicyQueryForm {
  queryText: string;
  province: string;
  applicationYear: number;
  category: "物理类" | "历史类" | "不限" | "";
  batch: "本科批" | "不限" | "";
  schoolIds: string;
  documentTypes: string;
  mode: "hybrid" | "vector" | "keyword";
  sessionId?: string;
}

export interface RunEvent {
  runId: string;
  eventSeq: number | string;
  type: "STATE_CHANGED" | "PROGRESS" | "INTERRUPT" | "RESULT" | "ERROR";
  stage: string;
  stateVersion: number | string;
  occurredAt?: string;
  payloadVersion?: number | string;
  payload?: Record<string, unknown>;
}

export interface CancelReceipt {
  accepted: boolean;
  reason?: string;
  runId: string;
  state: string;
  stage: string;
}

export interface ChatMessageView {
  messageId: string;
  runId?: string;
  role: "USER" | "ASSISTANT" | "SYSTEM";
  kind: "TEXT" | "PROGRESS" | "RESULT" | "ERROR";
  content: string;
  createdAt?: string;
  metadata?: Record<string, string>;
  reportExplanation?: ReportExplanation;
  policyAnswer?: PolicyAnswer;
  eligibilityResult?: EligibilityResult;
}

export interface SessionSummary {
  sessionId: string;
  title: string;
  latestRunId?: string;
  latestState: string;
  latestResultVersion?: string;
  latestResultKind?: string;
  runCount: number;
  createdAt?: string;
  updatedAt?: string;
}

export interface SessionRun {
  runId: string;
  taskKind: string;
  state: RunView["state"];
  stage: string;
  terminalReason?: string;
  parentResultVersion?: string;
  resultVersion?: string;
  resultKind?: string;
  createdAt?: string;
  updatedAt?: string;
}

export interface ChatSessionDetail {
  summary: SessionSummary;
  messages: ChatMessageView[];
  runs: SessionRun[];
  profileFields: Record<string, ProfileFieldView>;
}

export interface ConversationReply {
  sessionId: string;
  runId?: string;
  taskKind?: string;
  status: string;
  assistantMessage: string;
  regionClarification?: RegionClarification;
}

export interface AdminSession {
  employeeId?: string;
  username?: string;
  displayName?: string;
  mfaRequired?: boolean;
  roles: Array<"RULE_REVIEWER" | "RULE_PUBLISHER" | "DATA_GOVERNANCE">;
}

export interface AdminExtractionBatch {
  batchId: string;
  releaseId: string;
  status: string;
  sourceSnapshotSha256: string;
  promptTemplateKey: string;
  promptTemplateVersion: string;
  responseSchemaKey: string;
  responseSchemaVersion: string;
  modelId: string;
  createdBy: string;
  createdAt: string;
  completedAt?: string;
  errorMessage?: string;
  candidateCount: number;
  pendingCount: number;
  approvedCount: number;
  rejectedCount: number;
  schoolNames: string[];
  applicationYears: number[];
  reviewPlanStatus?: string;
  completedBatchCount: number;
  totalBatchCount: number;
  processedUnitCount: number;
  totalUnitCount: number;
  elapsedSeconds: number;
  progressState?:
    | "RUNNING"
    | "RECOVERING"
    | "INFRASTRUCTURE_FAILURE"
    | "CONTENT_FAILURE"
    | "COMPLETED"
    | string;
  recoveryCount?: number;
  retryable?: boolean;
  lastFailureCode?: string;
  contentFailureCount?: number;
  activeCallCount?: number;
}

export interface AdminRuleProvinceProjection {
  rule_set_id: string;
  province: string;
  application_year: number;
  projection_count: number;
  not_applicable_count: number;
  clean_count: number;
  high_risk_count: number;
  exception_count: number;
  pending_count: number;
  stale_count: number;
  sample_pending_count: number;
  sample_failed_count: number;
  activation_status: string;
}

export interface AdminRuleBindingSample {
  sample_id: string;
  binding_id: string;
  rule_set_id: string;
  data_revision_id: string;
  template_id: string;
  province: string;
  application_year: number;
  category: string;
  batch: string;
  projection_sha256: string;
  policy_version: string;
  status: string;
  matched_offers_json: string;
  missing_major_names: string[];
  ambiguous_major_names: string[];
  unresolved_major_class_names?: string[];
  major_class_diagnostics?: MajorClassDiagnostic[];
  reviewed_by: string;
  review_reason: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface AdminMajorClassResolution {
  resolution_id: string;
  university_id: number;
  university_name: string;
  application_year: number;
  source_revision_id: string;
  source_class_name: string;
  normalized_class_name: string;
  status:
    | "AUTO_VERIFIED"
    | "PROPOSED"
    | "UNRESOLVED"
    | "CONFIRMED_NOT_OFFERED"
    | "DEFERRED"
    | "STALE";
  standard_class_code: string;
  standard_class_name: string;
  catalog_version?: string;
  catalog_source_uri?: string;
  catalog_content_sha256?: string;
  catalog_coverage_status?: string;
  member_majors?: MajorCatalogMember[];
  definition_key?: string;
  definition_scope_json?: string;
  source_type?: string;
  source_version?: string;
  input_sha256?: string;
  source_snapshot_id?: string;
  source_extraction_run_id?: string;
  member_major_names: string[];
  evidence_summary: string;
  evidence_json: string;
  evidence_sha256: string;
  resolution_scope_key: string;
  version: number;
  impact_rule_count: number;
  impact_major_group_count: number;
  decision_note: string;
  confirmed_by: string;
  confirmed_at: string | null;
  created_at: string;
}

export interface MajorClassResolutionDependencySummary {
  resolution_id: string;
  version: number;
  status: string;
  source_type: string;
  source_version: string;
  catalog_version: string;
  source_snapshot_id: string;
  source_extraction_run_id: string;
  member_major_names: string[];
  evidence_sha256: string;
  input_sha256: string;
  dependency_sha256: string;
  upstream_dependency_sha256: string;
  plan_revision_ids: string[];
  official_snapshot_sha256s: string[];
  plan_snapshot_sha256: string;
  decision_sha256: string;
  created_by: string;
  created_at: string;
  current: boolean;
}

export interface MajorClassResolutionVersionChain {
  definition_key: string;
  university_id: number;
  university_name: string;
  application_year: number;
  normalized_class_name: string;
  definition_scope_json: string;
  current_version: number;
  versions: MajorClassResolutionDependencySummary[];
}

export interface MajorClassDependencyChangeEvent {
  event_id: string;
  recompute_job_id: string;
  university_id: number;
  university_name: string;
  application_year: number;
  change_kind: string;
  source_id: string;
  source_sha256: string;
  affected_class_names: string[];
  affected_provinces: string[];
  requeued_rule_set_count: number;
  payload: Record<string, unknown>;
  detected_at: string;
}

export interface MajorClassResolutionRecomputeJobView {
  job_id: string;
  university_id: number;
  university_name: string;
  application_year: number;
  status: string;
  generation: number;
  affected_class_names: string[];
  affected_provinces: string[];
  new_version_count: number;
  requeued_rule_set_count: number;
  attempt_count: number;
  last_event_kind: string;
  last_source_id: string;
  last_source_sha256: string;
  error_message: string;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface MajorClassResolutionHistoryView {
  changes: MajorClassDependencyChangeEvent[];
  recompute_jobs: MajorClassResolutionRecomputeJobView[];
  version_chains: MajorClassResolutionVersionChain[];
}

export interface MajorCatalogMember {
  national_major_code: string;
  national_major_name: string;
  school_major_name: string;
  base_major_name: string;
}

export type NationalMajorType =
  | "BASIC"
  | "SPECIAL"
  | "STATE_CONTROLLED";

export interface NationalMajorCatalogVersion {
  catalog_version: string;
  effective_year: number;
  source_uri: string;
  content_sha256: string;
  coverage_status: "COMPLETE" | "PARTIAL";
  is_sealed: boolean;
  created_at: string;
  class_count: number;
  major_count: number;
  basic_major_count: number;
  special_major_count: number;
  state_controlled_major_count: number;
}

export interface NationalMajorCatalogMajor {
  major_code: string;
  major_name: string;
  major_type: NationalMajorType;
  member_order: number;
}

export interface NationalMajorCatalogClass {
  class_code: string;
  class_name: string;
  class_order: number;
  major_count: number;
  majors: NationalMajorCatalogMajor[];
}

export interface NationalMajorCatalogView {
  versions: NationalMajorCatalogVersion[];
  catalog_version: string;
  classes: NationalMajorCatalogClass[];
}

export interface SchoolMajorDirectoryMember {
  national_major_code?: string;
  school_major_name: string;
  base_major_name: string;
}

export interface SchoolMajorDirectoryEvidence {
  quote: string;
  start_offset: number;
  end_offset: number;
  quote_sha256: string;
}

export interface SchoolMajorDirectoryCandidate {
  class_name: string;
  normalized_class_name: string;
  complete: boolean;
  members: SchoolMajorDirectoryMember[];
  evidence: SchoolMajorDirectoryEvidence[];
  extraction_method: string;
}

export interface SchoolMajorDirectoryModelCandidate {
  class_name: string;
  member_major_names: string[];
  complete: boolean;
  evidence: Array<{
    quote: string;
    start_offset?: number;
    end_offset?: number;
  }>;
}

export interface SchoolMajorDirectoryIssue {
  code: string;
  message: string;
  class_name?: string;
}

export interface SchoolMajorDirectoryExtractionRun {
  run_id: string;
  snapshot_id: string;
  extraction_method: string;
  parser_version: string;
  status: "PARSED" | "NEEDS_REVIEW" | "FAILED";
  candidates: SchoolMajorDirectoryCandidate[];
  issues: SchoolMajorDirectoryIssue[];
  output_sha256: string;
  created_by: string;
  created_at: string;
}

export interface SchoolMajorDirectorySnapshot {
  snapshot_id: string;
  university_id: number;
  university_name: string;
  application_year: number;
  source_url: string;
  source_version: string;
  fetched_at: string;
  media_type: string;
  file_name: string;
  source_kind: "MANUAL_UPLOAD" | "AUTO_DISCOVERY";
  content_sha256: string;
  content_size: number;
  parser_version: string;
  latest_run_id: string;
  latest_extraction_method: string;
  latest_status: "PARSED" | "NEEDS_REVIEW" | "FAILED" | "";
  candidate_count: number;
  issue_count: number;
  raw_content_url: string;
  created_by: string;
  created_at: string;
}

export interface SchoolMajorDirectorySnapshotDetail
  extends SchoolMajorDirectorySnapshot {
  runs: SchoolMajorDirectoryExtractionRun[];
}

export interface MajorCategoryDiscoverySourceCandidate {
  url: string;
  origin: string;
  explicit: boolean;
}

export interface MajorCategoryDiscoveryAttempt {
  attempt: number;
  url: string;
  origin: string;
  stage: string;
  error_kind: string;
  error_code: string;
  error_message: string;
  http_status: number;
  media_type: string;
  content_sha256: string;
  redirect_chain: string[];
  started_at: string;
  finished_at: string;
  matched_classes: string[];
}

export interface MajorCategoryDiscoveryJob {
  job_id: string;
  university_id: number;
  university_name: string;
  university_website: string;
  application_year: number;
  source_revision_id: string;
  trigger_class_names: string[];
  status:
    | "QUEUED"
    | "RUNNING"
    | "RETRY_WAIT"
    | "SUCCEEDED"
    | "NEEDS_MATERIAL";
  attempt_count: number;
  max_attempts: number;
  progress_stage: string;
  progress_detail: string;
  source_candidates: MajorCategoryDiscoverySourceCandidate[];
  attempt_history: MajorCategoryDiscoveryAttempt[];
  last_error_kind: string;
  last_error_code: string;
  error_message: string;
  last_http_status: number;
  http_metadata: Record<string, unknown>;
  result_json: Record<string, unknown>;
  next_attempt_at: string | null;
  lease_owner: string;
  lease_epoch: number;
  lease_expires_at: string | null;
  heartbeat_at: string | null;
  deadline_at: string | null;
  snapshot_id: string;
  extraction_run_id: string;
  resolution_mode: string;
  requeued_rule_set_count: number;
  force_refresh: boolean;
  created_by: string;
  updated_by: string;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface AcademicUnitPlanOffering {
  major_name: string;
  plan_program_type: string;
  tuition?: number;
  major_groups?: string[];
}

export interface AdminAcademicUnitResolution {
  resolution_id: string;
  university_id: number;
  university_name: string;
  application_year: number;
  source_revision_id: string;
  source_unit_name: string;
  normalized_unit_name: string;
  status:
    | "AUTO_VERIFIED"
    | "PROPOSED"
    | "CONFIRMED"
    | "UNRESOLVED"
    | "STALE";
  member_offerings: AcademicUnitPlanOffering[];
  available_offerings: AcademicUnitPlanOffering[];
  available_provinces: string[];
  not_offered_provinces: string[];
  evidence_summary: string;
  evidence_json: string;
  evidence_sha256: string;
  plan_snapshot_sha256: string;
  version: number;
  impact_rule_count: number;
  impact_major_group_count: number;
  decision_note: string;
  confirmed_by: string;
  confirmed_at: string | null;
  created_at: string;
}

export interface AdminCharterRuleSet {
  rule_set_id: string;
  batch_id: string;
  doc_id: string;
  revision: number;
  status: string;
  selected_provinces: string[];
  rule_count: number;
  advisory_count?: number;
  rules_sha256: string;
  approved_by: string;
  approved_at: string;
  error_message: string;
}

export interface AdminCharterRuleSetProvinceReadiness {
  province: string;
  application_year: number;
  projection_count: number;
  not_applicable_count: number;
  unsupported_special_plan_count: number;
  special_plan_not_matched_count?: number;
  clean_count: number;
  high_risk_count: number;
  high_risk_passed_count: number;
  exception_count: number;
  pending_count: number;
  stale_count: number;
  sample_passed_count: number;
  sample_pending_count: number;
  sample_failed_count: number;
  activation_status: string;
  adapter_version: string;
  adapter_sha256: string;
  plan_snapshot_sha256: string;
  ready_for_publish: boolean;
  ready_for_activation: boolean;
  blocking_reasons: string[];
}

export interface AdminCharterRuleSetReadiness {
  rule_set_id: string;
  status: string;
  legacy: boolean;
  publish_ready: boolean;
  approval_valid: boolean;
  approval_snapshot_sha256: string;
  blocking_reasons: string[];
  provinces: AdminCharterRuleSetProvinceReadiness[];
  view_confirmed: boolean;
  view_confirmed_by: string;
  view_confirmed_at: string | null;
}

export interface AdminCharterRuleSetViewUniversityOption {
  university_id: number;
  university_name: string;
}

export interface AdminCharterRuleSetViewOptions {
  application_years: number[];
  provinces: string[];
  universities: AdminCharterRuleSetViewUniversityOption[];
}

export interface AdminCharterRuleSetProvinceView {
  rule_set_id: string;
  batch_id: string;
  doc_id: string;
  revision: number;
  status: string;
  rule_count: number;
  rules_sha256: string;
  approved_by: string;
  approved_at: string;
  university_id: number;
  university_name: string;
  school_id: string;
  application_year: number;
  province: string;
  selected_provinces: string[];
  view_confirmed: boolean;
  view_confirmed_by: string;
  view_confirmed_at: string | null;
  execution_snapshot_sha256: string;
  readiness: AdminCharterRuleSetProvinceReadiness;
}

export interface AdminCharterRuleSetViewList {
  items: AdminCharterRuleSetProvinceView[];
  options: AdminCharterRuleSetViewOptions;
}

export interface AdminCharterRuleSetViewOffer {
  major_group: string;
  major_code: string;
  major_name: string;
  rule_selected: boolean;
  match_kind: "DIRECT" | "CONTAINED" | string;
}

export interface AdminCharterRuleSetViewMajorGroup {
  major_group: string;
  majors: AdminCharterRuleSetViewOffer[];
}

export interface CharterV1ScopeExclusion {
  major_names: string[];
  reason_code: string;
  policy_version: string;
  art_special_major_roster_version?: string;
}

export interface AdminCharterRuleSetRuleView {
  rule_id: string;
  template_id?: string;
  rule_key: string;
  rule_type: string;
  category: string;
  batch: string;
  quality_status: string;
  source_section: string;
  source_text: string;
  major_selectors: string[];
  academic_unit_names?: string[];
  special_plan_names?: string[];
  v1_scope_exclusions?: CharterV1ScopeExclusion[];
  applicability_mode?: string;
  applicable_provinces?: string[];
  major_codes: string[];
  matched_offers: AdminCharterRuleSetViewOffer[];
  major_groups: AdminCharterRuleSetViewMajorGroup[];
  direct_offer_count: number;
  contained_offer_count: number;
  missing_major_names: string[];
  ambiguous_major_names: string[];
  unresolved_major_class_names?: string[];
  major_class_diagnostics?: MajorClassDiagnostic[];
  scope_json: string;
  required_profile_fields_json: string;
  expression_json: string;
  reason_code: string;
  source_chunk_id: string;
  source_sha256: string;
  evidence_id: string;
  review_status: string;
}

export interface MajorClassMatchedPlanRow {
  major_group: string;
  major_code: string;
  major_name: string;
  match_kind: "CATEGORY" | "MEMBER";
  matched_source_name?: string;
  selected_resolution_id?: string;
  selected_definition_key?: string;
  selected_definition_scope?: Record<string, unknown>;
}

export interface MajorClassSelectedDefinition {
  resolution_id: string;
  definition_key: string;
  definition_scope: Record<string, unknown>;
  status: string;
  source_type: string;
  source_version?: string;
  member_major_names: string[];
  member_majors: MajorCatalogMember[];
  evidence_summary: string;
  matched_plan_rows: MajorClassMatchedPlanRow[];
}

export interface MajorClassDiagnostic {
  source_class_name: string;
  status: string;
  source_status?: string;
  standard_class_code: string;
  standard_class_name: string;
  member_major_names: string[];
  member_majors?: MajorCatalogMember[];
  evidence_summary: string;
  resolution_id: string;
  definition_key?: string;
  definition_scope?: Record<string, unknown>;
  catalog_version?: string;
  catalog_source_uri?: string;
  catalog_coverage_status?: string;
  source_type?: string;
  source_version?: string;
  plan_applicability_status?:
    | "APPLICABLE"
    | "NOT_APPLICABLE"
    | "CONFLICT";
  plan_applicability_reason?: string;
  matched_plan_rows?: MajorClassMatchedPlanRow[];
  selected_definitions?: MajorClassSelectedDefinition[];
  conflict?: boolean;
  conflict_reason?: string;
  conflict_plan_rows?: Array<{
    major_group: string;
    major_code: string;
    major_name: string;
    candidate_definition_keys: string[];
  }>;
}

export interface AdminCharterRuleSetNonExecutableView {
  template_id: string;
  rule_key: string;
  rule_type: string;
  reason_code?: string;
  expression_json?: string;
  scope_basis?: string;
  category: string;
  batch: string;
  quality_status: string;
  reason: string;
  major_selectors?: string[];
  academic_unit_names?: string[];
  unresolved_academic_unit_names?: string[];
  special_plan_names?: string[];
  v1_scope_exclusions?: CharterV1ScopeExclusion[];
  applicability_mode?: string;
  applicable_provinces?: string[];
  special_plan_match_status?: string;
  can_confirm_special_plan_not_offered?: boolean;
  special_plan_not_offered_confirmed?: boolean;
  missing_major_names: string[];
  ambiguous_major_names: string[];
  unresolved_major_class_names?: string[];
  major_class_diagnostics?: MajorClassDiagnostic[];
  source_section?: string;
  source_text?: string;
}

export interface AdminCharterRuleSetProvinceDetail {
  view: AdminCharterRuleSetProvinceView;
  rules: AdminCharterRuleSetRuleView[];
  not_applicable: AdminCharterRuleSetNonExecutableView[];
  unsupported_special_plans: AdminCharterRuleSetNonExecutableView[];
  blocked: AdminCharterRuleSetNonExecutableView[];
}

export interface AdminCharterRuleSetViewConfirmation {
  confirmation_id: string;
  rule_set_id: string;
  revision: number;
  rules_sha256: string;
  execution_snapshot_id: string;
  execution_snapshot_sha256: string;
  selected_provinces: string[];
  reviewed_by: string;
  confirmed_at: string;
}

export interface AdminCharterSpecialPlanNotOfferedConfirmation {
  confirmation_id: string;
  rule_set_id: string;
  template_id: string;
  data_revision_id: string;
  province: string;
  application_year: number;
  special_plan_names: string[];
  confirmed_by: string;
  confirmed_at: string;
}

export interface AdminCharterSpecialPlanNotOfferedConfirmationResult {
  confirmations: AdminCharterSpecialPlanNotOfferedConfirmation[];
}

export interface AdminCharterRuleHighRiskReview {
  review_group_id: string;
  rule_set_id: string;
  execution_snapshot_sha256: string;
  high_risk_sha256: string;
  template_ids: string[];
  review_status: string;
  rationale: string;
  reviewed_by: string;
  reviewed_at: string;
}

export interface EnrollmentPlanQueryOptions {
  application_years: number[];
  categories: string[];
  program_types: string[];
}

export interface EnrollmentPlanQueryItem {
  id: number;
  application_year: number;
  province: string;
  university_id: number;
  university_name: string;
  university_code: string;
  category: string;
  batch: string;
  major_group: string;
  major_code: string;
  major_name: string;
  plan_program_type: string;
  plan_count: number;
  subject_req: string;
  duration: string;
  tuition: number | null;
  major_note: string;
}

export interface EnrollmentPlanQueryResult {
  items: EnrollmentPlanQueryItem[];
  total: number;
  total_pages: number;
  major_groups: string[];
  major_group_count: number;
  page: number;
  page_size: number;
  options: EnrollmentPlanQueryOptions;
}

export interface AdminCharterRulePlanCheckContext {
  rule_set_id: string;
  template_id: string;
  major_names: string[];
}

export interface AdminExtractionCandidate {
  candidateId: string;
  batchId: string;
  docId: string;
  chunkId: string;
  sourceSection: string;
  sourceText: string;
  sourceSha256: string;
  clauseClassification: string;
  normalizedRuleJson: string;
  compileStatus: string;
  compileReason: string;
  reviewStatus:
    | "PENDING"
    | "AUTO_APPROVED"
    | "APPROVED"
    | "REJECTED"
    | "EXCLUDED";
  reviewedBy?: string;
  reviewedAt?: string;
  promotedRuleId?: string;
  promotedRuleVersion: number;
  createdAt: string;
  ruleTemplateId?: string;
  ruleBindingId?: string;
  mappingSummaryJson?: string;
  auditFindingIndex?: number;
  auditDisposition?: string;
  auditDispositionReason?: string;
  auditResolvedCandidateId?: string;
  scopeContext?: AdminRuleScopeContext;
  scopeVerification?: AdminRuleScopeVerification;
}

export interface AdminRuleScopeMajor {
  majorCode: string;
  majorName: string;
}

export interface AdminRuleScopeContext {
  universityId: number;
  universityName: string;
  schoolId: string;
  province: string;
  applicationYear: number;
  category: string;
  batch: string;
  majorGroup: string;
  majorCode: string;
  selectedMajorName: string;
  majors: AdminRuleScopeMajor[];
}

export interface AdminRuleScopeVerificationLayer {
  key: "IDENTITY" | "APPLICABILITY" | "PROFESSIONAL_OBJECT" | "PLAN_BINDING";
  label: string;
  status: "PASSED" | "NEEDS_REVIEW" | "BLOCKED";
  sourceType: string;
  summary: string;
  evidenceJson: string;
}

export interface AdminRuleScopeVerification {
  verificationId: string;
  groupKey: string;
  ruleTemplateId: string;
  ruleBindingId: string;
  professionalObjectType:
    | "ALL_CURRENT_PLAN_MAJORS"
    | "MAJOR_GROUP"
    | "SPECIFIC_MAJORS"
    | "UNRESOLVED";
  machineStatus: "PASSED" | "NEEDS_REVIEW" | "BLOCKED";
  layers: AdminRuleScopeVerificationLayer[];
  evidenceJson: string;
  bindingSnapshotJson: string;
  bindingSha256: string;
  dependencySha256: string;
  autoPolicyVersion: string;
  blockingReason: string;
  candidateIds: string[];
  conclusion: "" | "VERIFIED" | "REJECTED";
  notes: string;
  reviewedBy: string;
  reviewedAt: string;
}

export interface AdminRuleReleaseReadiness {
  ready: boolean;
  status: string;
  blockingReasons: string[];
}

export interface CharterRuleReviewDocument {
  doc_id: string;
  title: string;
  university_name: string;
  application_year: number;
  candidate_count: number;
  parse_quality_status:
    | "PASS"
    | "WARNING"
    | "BLOCKED"
    | "LEGACY_UNAVAILABLE";
  parse_quality_warning_count: number;
  parse_quality_blocker_count: number;
  artifact_version: string;
}

export interface CharterParseDiagnostic {
  diagnostic_id: string;
  code: string;
  severity: "INFO" | "WARNING" | "BLOCKER";
  policy_version: string;
  details: Record<string, unknown>;
  locators: Array<{
    page?: number;
    x?: number;
    y?: number;
    font_size?: number;
  }>;
  quote: string;
  start_utf8: number;
  end_utf8: number;
}

export interface CharterParseQuality {
  artifact_id: string;
  artifact_sha256: string;
  schema_version: string;
  parser_name: string;
  parser_version: string;
  quality_policy_version: string;
  status: "PASS" | "WARNING" | "BLOCKED" | "LEGACY_UNAVAILABLE";
  blocking_for_extraction: boolean;
  blocking_for_completion: boolean;
  counts: {
    blocker: number;
    warning: number;
    info: number;
  };
  diagnostics: CharterParseDiagnostic[];
}

export interface RuleFeedbackReasonOption {
  kind: "WRONG_RULE" | "MISSING_RULE" | "MISSING_ADVISORY";
  code: string;
  label: string;
  description: string;
}

export interface CharterRuleReviewFeedback {
  feedback_id: string;
  doc_id: string;
  candidate_id: string;
  feedback_kind: "WRONG_RULE" | "MISSING_RULE" | "MISSING_ADVISORY";
  reason_code: string;
  reason_label: string;
  review_note: string;
  clause_id: string;
  clause_section: string;
  clause_start: number;
  clause_end: number;
  clause_text: string;
  clause_sha256: string;
  semantic_rule_id: string;
  source_unit_ids: string[];
  clause_group_id: string;
  evidence_ids: string[];
  target_contract_version:
    | "LEGACY_CLAUSE_V1"
    | "SOURCE_UNIT_FEEDBACK_V1";
  reviewed_by: string;
  created_at: string;
  reextraction_job_id: string;
  reextraction_status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED";
}

export interface RuleReextractionJob {
  job_id: string;
  feedback_id: string;
  skill_version_id: string;
  skill_content_sha256: string;
  status: "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED";
  attempt_count: number;
  requested_unit_ids: string[];
  source_snapshot_sha256: string;
  unit_snapshot_sha256: string;
  extraction_version: string;
  prompt_key: string;
  prompt_version: string;
  schema_key: string;
  schema_version: string;
  reextraction_contract_version:
    | "LEGACY_CLAUSE_V1"
    | "SOURCE_UNIT_REEXTRACT_V1";
  result_candidate_ids: string[];
  error_message: string;
  created_at: string;
  started_at: string;
  completed_at: string;
}

export interface RuleExtractionSkill {
  skill_version_id: string;
  parent_version_id: string;
  status: "DRAFT" | "PUBLISHED" | "SUPERSEDED";
  content: string;
  content_sha256: string;
  created_by: string;
  created_at: string;
  published_by: string;
  published_at: string;
}

export interface RuleExtractionExperience {
  experience_id: string;
  feedback_id: string;
  skill_draft_version_id: string;
  source_skill_version_id: string;
  principle_text: string;
  outcome_json: string;
  created_by: string;
  created_at: string;
}

export interface CharterRuleReviewCandidate {
  candidate_id: string;
  doc_id?: string;
  source_section: string;
  source_text: string;
  clause_classification: string;
  normalized_rule_json: string;
  rule_template_semantic?: {
    template_id?: string;
    applicability_mode?: string;
    applicable_provinces?: string[];
    excluded_provinces?: string[];
    source_scope_basis?: string;
    source_major_names?: string[];
    academic_unit_names?: string[];
    special_plan_names?: string[];
    v1_scope_exclusions?: CharterV1ScopeExclusion[];
    all_majors_explicit?: boolean;
  } | null;
  scope_compilation?: CharterMajorScopeCompilation | null;
  scope_confirmation?: CharterRuleScopeConfirmation | null;
  compile_status: string;
  compile_reason: string;
  review_status: string;
  reviewed_by: string;
  reviewed_at: string;
  created_at: string;
  evidence?: CharterRuleReviewEvidence[];
  primary_evidence?: CharterRuleReviewEvidence[];
  evidence_set_sha256?: string;
  semantic_rule_id?: string;
  semantic_identity_sha256?: string;
  semantic_identity_version?:
    | "semantic-rules-v1"
    | "semantic-rules-v2"
    | "semantic-rules-v3";
  merged_candidate_ids?: string[];
  merged_candidate_count?: number;
  merged_evidence_count?: number;
  source_priority?: number;
  semantic_representative?: boolean;
}

export interface CharterRuleReviewEvidence {
  evidence_id: string;
  source_unit_id: string;
  quote: string;
  start: number;
  end: number;
  quote_sha256: string;
  source_unit_sha256: string;
  role:
    | "CONDITION"
    | "MAJOR_SCOPE"
    | "APPLICABILITY"
    | "EXCEPTION"
    | "SUPPORT";
}

export interface CharterRuleReviewBlocker {
  code: string;
  message: string;
  stage: "REVIEW_COMPLETION" | "RULE_SET_APPROVAL";
  severity: "BLOCKER" | "WARNING";
  candidate_id: string;
  source_unit_id: string;
}

export interface CharterMajorScopeOffer {
  province: string;
  application_year: number;
  category: string;
  batch: string;
  major_group: string;
  major_code: string;
  major_name: string;
}

export interface CharterMajorScopeDiagnostic {
  code: string;
  source_major_name?: string;
  candidate_offers?: CharterMajorScopeOffer[];
  adapter_version?: string;
  adapter_sha256?: string;
  plan_snapshot_sha256?: string;
}

export interface CharterMajorScopeCompilation {
  scope_basis: string;
  source_major_names: string[];
  compiled_scope_status:
    | "COMPILED"
    | "PARTIAL"
    | "ALL_MAJORS"
    | "NOT_APPLICABLE"
    | "AMBIGUOUS"
    | "NEEDS_REVIEW"
    | "INVALID";
  compiled_offers: CharterMajorScopeOffer[];
  matches: Array<{
    source_major_name: string;
    match_kind: "DIRECT" | "ALIAS" | "CONTAINED" | string;
    offers: CharterMajorScopeOffer[];
  }>;
  missing_major_names: string[];
  ambiguous_major_names: string[];
  diagnostics: CharterMajorScopeDiagnostic[];
  adapter_version: string;
  adapter_sha256: string;
  plan_snapshot_sha256: string;
  dependency_sha256: string;
}

export interface CharterRuleScopeConfirmation {
  confirmation_id: string;
  dependency_sha256: string;
  plan_snapshot_sha256: string;
  rationale: string;
  confirmed_by: string;
  confirmed_at: string;
}

export interface CharterRulePrefilterTrace {
  prefilter_mode?: string;
  prefilter_policy_version?: string;
  prefilter_version?: string;
  prefilter_attestation_id?: string;
  prefilter_proposed_route?: string;
  prefilter_effective_route?: string;
  prefilter_confidence?: number;
  prefilter_reason_code?: string;
  prefilter_safe_skip_eligible?: boolean;
  prefilter_effective_reason?: string;
}

export interface CharterClauseContextMember {
  unit_id: string;
  start: number;
  end: number;
  relative_start: number;
  relative_end: number;
  unit_type: "ARTICLE" | "ITEM" | "PARAGRAPH" | "TABLE_ROW" | string;
  unit_role: string;
  text_sha256: string;
}

export interface CharterClauseContext {
  context_id: string;
  grouping_version: string;
  grouping_basis:
    | "CLAUSE_GROUP"
    | "LEAD_IN_ITEMS"
    | "SECTION_GROUP"
    | "SINGLETON"
    | "TABLE_ROW"
    | string;
  doc_id: string;
  source_section: string;
  start: number;
  end: number;
  text: string;
  text_sha256: string;
  lead_unit_id: string;
  members: CharterClauseContextMember[];
}

export interface CharterRuleReviewSourceUnit
  extends CharterRulePrefilterTrace {
  doc_id?: string;
  unit_id: string;
  clause_group_id: string;
  source_section: string;
  start: number;
  end: number;
  text: string;
  text_sha256: string;
  unit_type: "ARTICLE" | "ITEM" | "PARAGRAPH" | "TABLE_ROW";
  unit_role: string;
  hard_cue: boolean;
  hard_cue_kinds: string[];
  disposition: string;
  disposition_source?: string;
  disposition_rationale?: string;
  decided_by?: string;
  failure_code?: string;
  failure_message?: string;
  attempt_count?: number;
  split_depth?: number;
  exception_reason_code?: string;
  affected_major_names?: string[];
  affected_offers?: Array<{
    province: string;
    application_year: number;
    category: string;
    batch: string;
    major_group: string;
    major_code: string;
    major_name: string;
  }>;
  structure_block_id?: string;
  parse_structure_sha256?: string;
  quality_policy_version?: string;
  candidate_ids: string[];
}

export interface CharterEligibilityAdvisory {
  advisory_id: string;
  advisory_key: string;
  doc_id: string;
  source_unit_id: string;
  kind: "HEALTH" | "LANGUAGE";
  condition_text: string;
  message: string;
  severity: "CAUTION";
  scope_basis:
    | "NAMED_MAJORS"
    | "ALL_MAJORS_EXPLICIT"
    | "POLICY_SCOPED";
  major_names: string[];
  audience_field: string;
  audience_values: string[];
  review_status: "PENDING" | "APPROVED" | "REJECTED" | "IGNORED";
  reviewed_by: string;
  reviewed_at: string;
  review_note: string;
  content_sha256: string;
  evidence: Array<{
    evidence_id: string;
    source_unit_id: string;
    quote: string;
    start: number;
    end: number;
    quote_sha256: string;
    source_unit_sha256: string;
    role: string;
  }>;
  policy_references?: CharterEligibilityPolicyReference[];
  policy_reference_error_code?: string;
  policy_reference_error?: string;
}

export interface CharterEligibilityPolicyReference {
  policy_reference_id: string;
  policy_identity_id: string;
  policy_title: string;
  document_number: string;
  issuers: string[];
  revision_id: string;
  revision_label: string;
  revision_status: "PENDING_REVIEW" | "ACTIVE" | "SUPERSEDED" | "RETIRED";
  clause_id: string;
  clause_path: string;
  clause_heading: string;
  clause_text: string;
  official_url: string;
  user_facing_url: string;
  backup_url: string;
  match_method: "DETERMINISTIC_ALIAS" | "MANUAL";
  review_status: "PENDING" | "APPROVED" | "REJECTED";
  reviewed_by: string;
  reviewed_at: string;
  revision_sha256: string;
  clause_sha256: string;
}

export interface CharterGlobalHealthPrerequisite {
  prerequisite_id: string;
  prerequisite_key: string;
  doc_id: string;
  source_unit_id: string;
  source_unit_ids: string[];
  source_text: string;
  source_text_sha256: string;
  policy_identity_id: string;
  policy_title: string;
  document_number: string;
  issuers: string[];
  policy_revision_id: string;
  revision_label: string;
  revision_status: "" | "PENDING_REVIEW" | "ACTIVE" | "SUPERSEDED" | "RETIRED";
  policy_clause_id: string;
  clause_path: string;
  clause_heading: string;
  clause_text: string;
  official_url: string;
  user_facing_url: string;
  backup_url: string;
  revision_sha256: string;
  clause_sha256: string;
  match_method:
    | "DETERMINISTIC_EXACT_CLAUSE_TEXT"
    | "DETERMINISTIC_GROUP_EXACT_TEXT"
    | "UNRESOLVED";
  match_error_code: string;
  match_error_message: string;
  scope_kind: "NATIONAL_BASELINE" | "SCHOOL_SPECIFIC" | "UNRESOLVED";
  review_status:
    | "PENDING_REVIEW"
    | "VERIFIED"
    | "APPROVED_SCHOOL_SPECIFIC"
    | "REJECTED";
  review_rationale: string;
  reviewed_by: string;
  reviewed_at: string;
  dependency_status: "CURRENT" | "STALE" | "UNLINKED";
  evidence: CharterRuleReviewEvidence[];
}

export interface CharterGlobalHealthPrerequisiteReviewResult {
  prerequisite_id: string;
  review_status:
    | "VERIFIED"
    | "APPROVED_SCHOOL_SPECIFIC"
    | "REJECTED";
  scope_kind: "NATIONAL_BASELINE" | "SCHOOL_SPECIFIC" | "UNRESOLVED";
  reviewed_by: string;
  reviewed_at: string;
  review_rationale: string;
}

export interface CharterEligibilityAdvisoryReviewResult {
  advisory_id: string;
  review_status: "APPROVED" | "REJECTED" | "IGNORED";
  reviewed_by: string;
  reviewed_at: string;
  review_note: string;
}

export interface CharterAdvisoryResolutionEvent {
  event_id: string;
  event_type:
    | "CREATED"
    | "LINKED"
    | "STARTED"
    | "RESOLVED"
    | "UNRESOLVABLE"
    | "REVIEW_ACCEPTED"
    | "REOPENED";
  from_status: string;
  to_status: string;
  actor_id: string;
  actor_role: string;
  note: string;
  dependency_sha256: string;
  created_at: string;
}

export interface CharterAdvisoryResolutionCase {
  case_id: string;
  batch_id: string;
  doc_id: string;
  case_kind:
    | "POLICY_GOVERNANCE"
    | "ADVISORY_SCOPE_REEXTRACTION"
    | "PLAN_BINDING_RESOLUTION";
  status:
    | "OPEN"
    | "IN_PROGRESS"
    | "PENDING_REVIEW"
    | "RESOLVED"
    | "UNRESOLVABLE";
  reason_code: string;
  rationale: string;
  advisory_ids: string[];
  source_unit_ids: string[];
  dependency_sha256: string;
  dependency_stale: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
  events: CharterAdvisoryResolutionEvent[];
}

export interface CharterPublicationSuspension {
  batch_id: string;
  doc_id: string;
  active: boolean;
  reason: string;
  dependency_sha256: string;
  changed_by: string;
  changed_at: string;
}

export interface CharterRuleReviewCoverage {
  extraction_contract_version: string;
  unitization_version: string;
  hard_cue_inventory_version: string;
  source_snapshot_sha256: string;
  unit_snapshot_sha256: string;
  ledger_sha256: string;
  total_units: number;
  hard_cue_units: number;
  disposed_units: number;
  unresolved_units: number;
  unresolved_zero_candidate_units: number;
  rule_units: number;
  advisory_units: number;
  not_relevant_units: number;
  out_of_v1_scope_units?: number;
  unsupported_units: number;
  no_rule_explained_units: number;
  manual_exclusion_units: number;
  global_health_prerequisite_units?: number;
  candidate_count: number;
}

export interface CharterRulePrefilterEfficiency {
  prefilter_mode:
    | "DISABLED"
    | "SHADOW"
    | "ENABLED"
    | "UNKNOWN"
    | string;
  source_unit_count: number;
  prefilter_stage_count: number;
  prefilter_stage_context_count?: number | null;
  blocking_gate_count: number;
  blocking_gate_context_count?: number | null;
  safe_skip_count: number;
  safe_skip_context_count?: number | null;
  main_model_processed_count: number;
  main_model_processed_context_count?: number | null;
  main_model_batch_count: number;
  prefilter_call_count: number;
  main_model_call_count: number;
  baseline_batch_count: number | null;
  prefilter_actual_cost_micro_cny: number | null;
  main_model_actual_cost_micro_cny: number | null;
  estimated_no_prefilter_main_cost_micro_cny: number | null;
  estimated_net_saving_micro_cny: number | null;
  estimate_status: "AVAILABLE" | "UNAVAILABLE" | string;
  estimate_unavailable_reason?: string;
}

export interface CharterRuleReview {
  batch: {
    batch_id: string;
    release_id: string;
    status: string;
    candidate_count: number;
    extraction_contract_version: string;
  };
  documents: CharterRuleReviewDocument[];
  selected_document: CharterRuleReviewDocument;
  revision_id: string;
  full_text: string;
  parse_quality: CharterParseQuality;
  readiness: CharterRuleExtractionReadiness;
  candidates: CharterRuleReviewCandidate[];
  advisories?: CharterEligibilityAdvisory[];
  global_health_prerequisites?: CharterGlobalHealthPrerequisite[];
  source_units: CharterRuleReviewSourceUnit[];
  clause_contexts?: CharterClauseContext[];
  coverage: CharterRuleReviewCoverage | null;
  prefilter_efficiency?: CharterRulePrefilterEfficiency | null;
  feedbacks: CharterRuleReviewFeedback[];
  jobs: RuleReextractionJob[];
  experiences: RuleExtractionExperience[];
  published_skill: RuleExtractionSkill | null;
  latest_draft_skill: RuleExtractionSkill | null;
  document_review_status: "IN_REVIEW" | "COMPLETED";
  review_completed_by: string;
  review_completed_at: string;
  review_validity: "VALID" | "STALE" | "LEGACY";
  review_blockers: CharterRuleReviewBlocker[];
  feedback_reason_options: RuleFeedbackReasonOption[];
  resolution_cases?: CharterAdvisoryResolutionCase[];
  publication_suspension?: CharterPublicationSuspension | null;
}

export interface CharterRuleExtractionReadiness {
  contract_version: string;
  legacy: boolean;
  revision_id: string;
  can_complete_review: boolean;
  can_approve_rule_set: boolean;
  review_snapshot: string;
  coverage: CharterRuleReviewCoverage | null;
  blockers: CharterRuleReviewBlocker[];
}

export interface AdminRuleReviewTask {
  taskId: string;
  lane: "INFORMATIONAL" | "AUDIT" | "AUTO" | "EXCEPTION" | "SAMPLE";
  riskReason: string;
  ruleType: string;
  taskKey: string;
  patternFamilyId: string;
  status: "PENDING" | "APPROVED" | "REJECTED";
  decisionReason: string;
  reviewedBy?: string;
  reviewedAt?: string;
  candidateIds: string[];
  members: AdminExtractionCandidate[];
}

export interface AdminRuleReviewPlan {
  planId: string;
  batchId: string;
  releaseId: string;
  sourceSnapshotSha256: string;
  reviewPolicyVersion: string;
  planSha256: string;
  revision: number;
  status: string;
  candidateCount: number;
  informationalCount: number;
  autoCount: number;
  autoEligibleCount: number;
  exceptionCount: number;
  sampleCount: number;
  auditFindingCount?: number;
  auditUnresolvedCount?: number;
  autoReviewEnabled: boolean;
  autoReviewShadowEnabled: boolean;
  patternFamilyCount: number;
  bindingExceptionClusterCount: number;
  bindingExceptionClusters: AdminBindingExceptionCluster[];
  scopeVerificationCount: number;
  scopeVerificationPending: number;
  scopeVerificationBlocked: number;
  tasks: AdminRuleReviewTask[];
  readiness: AdminRuleReleaseReadiness;
}

export interface AdminBindingExceptionCluster {
  clusterId: string;
  releaseId: string;
  dataRevisionId?: string;
  province: string;
  applicationYear: number;
  category: string;
  batch: string;
  kind: string;
  sourceMajorName: string;
  adapterVersion: string;
  adapterSha256: string;
  status: "OPEN" | "RESOLVED" | "DISMISSED";
  memberCount: number;
  resolutionKind: string;
  targetMajorName: string;
  resolutionReason: string;
  reviewedBy: string;
  resolutionAt: string;
  suggestedTargetMajorName: string;
  suggestedTargetMajorGroup: string;
  suggestedTargetMajorCode: string;
  suggestionRationale: string;
  suggestionStatus: string;
  suggestionModelId: string;
}

export interface CharterUniversity {
  university_id: number;
  school_id: string;
  name: string;
  province: string;
}

export interface CharterExtractionProgress {
  batch_id: string;
  progress_state: string;
  completed_batch_count: number;
  total_batch_count: number;
  processed_unit_count: number;
  total_unit_count: number;
  retryable: boolean;
  failure_code: string;
}

export interface CharterImportItem {
  item_index: number;
  revision_id: string;
  charter_id: string;
  file_name: string;
  title: string;
  university_id: number;
  school_id: string;
  application_year: number;
  source_uri: string;
  acquired_from_uri: string;
  source_uri_type: string;
  provinces: string[];
  categories: string[];
  batches: string[];
  effective_from: string;
  effective_to: string;
  acquired_method: string;
  file_sha256: string;
  status: string;
  provenance_status: string;
  error_code: string;
  error_message: string;
  rule_extraction_batch_id: string;
  extraction_progress?: CharterExtractionProgress;
  created_at: string;
}

export interface CharterImportBatch {
  import_id: string;
  source_channel: string;
  manifest_sha256: string;
  status: string;
  created_by: string;
  created_at: string;
  items: CharterImportItem[];
}

export interface CharterImportMaterial {
  charter_id: string;
  revision_id: string;
  file_name: string;
  title: string;
  university_id: number;
  university_name: string;
  application_year: number;
  status: string;
  created_at: string;
  is_current: boolean;
}

export interface CharterDuplicateInspection {
  exists: boolean;
  exact: boolean;
  charter_id: string;
  revision_id: string;
  import_id: string;
  title: string;
  status: string;
}

export interface CharterMetadataInference {
  document: Record<string, unknown>;
  duplicate?: CharterDuplicateInspection;
}

export interface CharterImportSummary {
  import_id: string;
  source_channel: string;
  manifest_sha256: string;
  status: string;
  created_by: string;
  created_at: string;
  file_count: number;
  university_names?: string[];
  document_titles?: string[];
  materials?: CharterImportMaterial[];
}

export interface AdminRuleVersion {
  ruleId: string;
  version: number;
  ruleKey: string;
  ruleType: string;
  scopeJson: string;
  requiredProfileFieldsJson: string;
  expressionJson: string;
  reasonCode: string;
  reviewStatus: string;
  releaseId?: string;
  reviewedBy?: string;
  publishedBy?: string;
  failureReason?: string;
  scopeVerificationStatus?: "VERIFIED" | "UNVERIFIED" | "LEGACY_SCOPE_UNVERIFIED";
}
