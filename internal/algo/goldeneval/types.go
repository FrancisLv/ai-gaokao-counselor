package goldeneval

import (
	"time"

	"github.com/choucisan/ai-gaokao-counselor/internal/algo/biz"
)

const (
	SchemaVersion = "history-probability-eval-run-v1"

	HardGatePass = "PASS"
	HardGateFail = "FAIL"

	ReleaseGatePass                  = "PASS"
	ReleaseGateFail                  = "FAIL"
	ReleaseGateBlockedPendingSignoff = "BLOCKED_PENDING_SIGNOFF"

	OwnerStatusDraft          = "DRAFT"
	OwnerStatusPendingSignoff = "PENDING_SIGNOFF"
	OwnerStatusSignedOff      = "SIGNED_OFF"

	FindingSingleYearSafeConcentration   = "SINGLE_YEAR_SAFE_CONCENTRATION"
	FindingSingleYearProbabilityCollapse = "SINGLE_YEAR_PROBABILITY_COLLAPSE"
	FindingIntraTierProbabilityCollapse  = "INTRA_TIER_PROBABILITY_COLLAPSE"
)

type Options struct {
	GeneratedAt   string
	GitSHA        string
	WorktreeDirty bool
}

type Parameters struct {
	WindowYears          int     `json:"window_years"`
	DecayFactor          float64 `json:"decay_factor"`
	CriticalMargin       float64 `json:"critical_margin"`
	HitStrengthBandWidth float64 `json:"hit_strength_band_width"`
	RushThreshold        float64 `json:"rush_threshold"`
	StableThreshold      float64 `json:"stable_threshold"`
	SafeThreshold        float64 `json:"safe_threshold"`
	MinMappingConfidence float64 `json:"min_mapping_confidence"`
	MinSafeGuardYears    int     `json:"min_safe_guard_years"`
	HighConfidenceYears  int     `json:"high_confidence_years"`
}

type BoundaryProbe struct {
	RushThreshold    float64  `json:"rush_threshold"`
	ParameterVersion string   `json:"parameter_version,omitempty"`
	CaseIDs          []string `json:"case_ids"`
}

type DatasetManifest struct {
	DatasetVersion              string         `json:"dataset_version"`
	DatasetSHA256               string         `json:"dataset_sha256"`
	CasesFile                   string         `json:"cases_file"`
	CasesSHA256                 string         `json:"cases_sha256"`
	CohortFile                  string         `json:"cohort_file"`
	CohortSHA256                string         `json:"cohort_sha256"`
	CaseCount                   int            `json:"case_count"`
	RequiredCoverage            []string       `json:"required_coverage"`
	CoverageCounts              map[string]int `json:"coverage_counts"`
	EvaluationContractVersion   string         `json:"evaluation_contract_version"`
	ReleaseID                   string         `json:"release_id"`
	CreatedAt                   string         `json:"created_at"`
	Owner                       string         `json:"owner"`
	OwnerStatus                 string         `json:"owner_status"`
	Immutable                   bool           `json:"immutable"`
	PrimaryAlgorithmVersion     string         `json:"primary_algorithm_version"`
	LegacyAlgorithmVersion      string         `json:"legacy_algorithm_version"`
	ProbabilityParameterVersion string         `json:"probability_parameter_version"`
	Parameters                  Parameters     `json:"parameters"`
	BoundaryProbe               BoundaryProbe  `json:"boundary_probe"`
	Notes                       string         `json:"notes"`
}

type UserInput struct {
	Score      int32 `json:"score"`
	Rank       int   `json:"rank"`
	TotalCount int   `json:"total_count"`
}

type CandidateInput struct {
	UniversityCode string       `json:"university_code"`
	UniversityName string       `json:"university_name"`
	MajorGroup     string       `json:"major_group"`
	SubjectReq     []string     `json:"subject_req"`
	Majors         []MajorInput `json:"majors,omitempty"`
}

type MajorInput struct {
	MajorCode  string `json:"major_code"`
	MajorName  string `json:"major_name"`
	SubjectReq string `json:"subject_req,omitempty"`
	MajorNote  string `json:"major_note,omitempty"`
}

type HistoryInput struct {
	Year              int     `json:"year"`
	GroupMinRank      int     `json:"group_min_rank"`
	TotalCount        int     `json:"total_count"`
	MappingMethod     string  `json:"mapping_method"`
	MappingConfidence float64 `json:"mapping_confidence"`
}

type CaseInput struct {
	ReleaseID  string         `json:"release_id"`
	Province   string         `json:"province"`
	ReportYear int            `json:"report_year"`
	Category   string         `json:"category"`
	Batch      string         `json:"batch"`
	User       UserInput      `json:"user"`
	Subjects   []string       `json:"subjects"`
	Candidate  CandidateInput `json:"candidate"`
	History    []HistoryInput `json:"history"`
}

type ExpectedV2 struct {
	IncludedUnderDefaultThreshold   bool      `json:"included_under_default_threshold"`
	RawProbability                  float64   `json:"raw_probability"`
	HistoricalEstimationProbability float64   `json:"historical_estimation_probability"`
	HitStrengths                    []float64 `json:"hit_strengths"`
	EstimationConfidence            string    `json:"estimation_confidence"`
	StrategyTier                    string    `json:"strategy_tier"`
	SafeTierEligible                bool      `json:"safe_tier_eligible"`
	SafeGuardEligible               bool      `json:"safe_guard_eligible"`
	BlockingReasons                 []string  `json:"blocking_reasons"`
	DataQualityRisks                []string  `json:"data_quality_risks"`
	MissingYears                    []int     `json:"missing_years"`
	RequiresBoundaryProbe           bool      `json:"requires_boundary_probe"`
}

type ExpectedV1 struct {
	Included                        bool    `json:"included"`
	HistoricalEstimationProbability float64 `json:"historical_estimation_probability"`
	StrategyTier                    string  `json:"strategy_tier"`
}

type GoldenCase struct {
	CaseID      string     `json:"case_id"`
	Coverage    string     `json:"coverage"`
	Description string     `json:"description"`
	Input       CaseInput  `json:"input"`
	ExpectedV2  ExpectedV2 `json:"expected_v2"`
	ExpectedV1  ExpectedV1 `json:"expected_v1"`
}

type Cohort struct {
	CohortVersion string            `json:"cohort_version"`
	ReleaseID     string            `json:"release_id"`
	Province      string            `json:"province"`
	ReportYear    int               `json:"report_year"`
	Category      string            `json:"category"`
	Batch         string            `json:"batch"`
	User          UserInput         `json:"user"`
	Subjects      []string          `json:"subjects"`
	Candidates    []CohortCandidate `json:"candidates"`
}

type CohortCandidate struct {
	CandidateID    string         `json:"candidate_id"`
	CohortGroup    string         `json:"cohort_group"`
	UniversityName string         `json:"university_name"`
	History        []HistoryInput `json:"history"`
}

type GoldenDataset struct {
	Manifest DatasetManifest
	Cases    []GoldenCase
	Cohort   Cohort
}

type MetricSummary struct {
	CaseCount                    int     `json:"case_count"`
	PassedCaseCount              int     `json:"passed_case_count"`
	FailedCaseCount              int     `json:"failed_case_count"`
	CasePassRate                 float64 `json:"case_pass_rate"`
	LegacyV1PassedCaseCount      int     `json:"legacy_v1_passed_case_count"`
	LegacyV1CasePassRate         float64 `json:"legacy_v1_case_pass_rate"`
	ProbabilityBoundsPassed      bool    `json:"probability_bounds_passed"`
	MonotonicityPassed           bool    `json:"monotonicity_passed"`
	ConfidenceMappingPassed      bool    `json:"confidence_mapping_passed"`
	SingleYearSafeGatePassed     bool    `json:"single_year_safe_gate_passed"`
	LegacyV1CompatibilityPassed  bool    `json:"legacy_v1_compatibility_passed"`
	DistributionGateFindingCount int     `json:"distribution_gate_finding_count"`
}

type AlgorithmChecks struct {
	Monotonicity          bool `json:"monotonicity"`
	ProbabilityBounds     bool `json:"probability_bounds"`
	ConfidenceMapping     bool `json:"confidence_mapping"`
	SingleYearSafeGate    bool `json:"single_year_safe_gate"`
	LegacyV1Compatibility bool `json:"legacy_v1_compatibility"`
}

type CaseResult struct {
	CaseID             string        `json:"case_id"`
	Coverage           string        `json:"coverage"`
	Passed             bool          `json:"passed"`
	FirstDifference    string        `json:"first_difference,omitempty"`
	ExpectedV2         ExpectedV2    `json:"expected_v2"`
	ActualV2           *ObservedCase `json:"actual_v2,omitempty"`
	LegacyV1Passed     bool          `json:"legacy_v1_passed"`
	LegacyV1Difference string        `json:"legacy_v1_difference,omitempty"`
	ActualV1           *ObservedV1   `json:"actual_v1,omitempty"`
}

type ObservedCase struct {
	Included                        bool      `json:"included"`
	RawProbability                  float64   `json:"raw_probability"`
	HistoricalEstimationProbability float64   `json:"historical_estimation_probability"`
	HitStrengths                    []float64 `json:"hit_strengths"`
	EstimationConfidence            string    `json:"estimation_confidence"`
	StrategyTier                    string    `json:"strategy_tier"`
	SafeTierEligible                bool      `json:"safe_tier_eligible"`
	SafeGuardEligible               bool      `json:"safe_guard_eligible"`
	BlockingReasons                 []string  `json:"blocking_reasons"`
	DataQualityRisks                []string  `json:"data_quality_risks"`
	MissingYears                    []int     `json:"missing_years"`
	ProbabilityAlgorithmVersion     string    `json:"probability_algorithm_version"`
	ProbabilityParameterVersion     string    `json:"probability_parameter_version"`
}

type ObservedV1 struct {
	Included                        bool     `json:"included"`
	HistoricalEstimationProbability *float64 `json:"historical_estimation_probability,omitempty"`
	StrategyTier                    string   `json:"strategy_tier,omitempty"`
	ProbabilityAlgorithmVersion     string   `json:"probability_algorithm_version,omitempty"`
}

type FailureDetail struct {
	CaseID   string `json:"case_id"`
	Coverage string `json:"coverage"`
	Field    string `json:"field"`
	Expected any    `json:"expected"`
	Actual   any    `json:"actual"`
}

type ProbabilityBin struct {
	Label string `json:"label"`
	Count int    `json:"count"`
}

type TierDistribution struct {
	CandidateCount  int              `json:"candidate_count"`
	IncludedCount   int              `json:"included_count"`
	FilteredCount   int              `json:"filtered_count"`
	Tiers           map[string]int   `json:"tiers"`
	ProbabilityBins []ProbabilityBin `json:"probability_bins"`
}

type CohortCandidateOutcome struct {
	CandidateID      string  `json:"candidate_id"`
	CohortGroup      string  `json:"cohort_group"`
	Included         bool    `json:"included"`
	StrategyTier     string  `json:"strategy_tier"`
	Probability      float64 `json:"probability"`
	HitStrength      float64 `json:"hit_strength"`
	Confidence       string  `json:"confidence"`
	SafeTierEligible bool    `json:"safe_tier_eligible"`
}

type TierChange struct {
	CandidateID   string  `json:"candidate_id"`
	CohortGroup   string  `json:"cohort_group"`
	FromV1        string  `json:"from_v1"`
	ToV2          string  `json:"to_v2"`
	V1Probability float64 `json:"v1_probability"`
	V2Probability float64 `json:"v2_probability"`
}

type DistributionFinding struct {
	Code    string  `json:"code"`
	Group   string  `json:"group,omitempty"`
	Tier    string  `json:"tier,omitempty"`
	Message string  `json:"message"`
	Value   float64 `json:"value,omitempty"`
	Limit   float64 `json:"limit,omitempty"`
}

type DistributionReport struct {
	V1                                 TierDistribution      `json:"v1"`
	V2                                 TierDistribution      `json:"v2"`
	TierChanges                        []TierChange          `json:"tier_changes"`
	TierChangeCount                    int                   `json:"tier_change_count"`
	SingleYearCandidateCount           int                   `json:"single_year_candidate_count"`
	SingleYearIncludedCount            int                   `json:"single_year_included_count"`
	SingleYearSafeCount                int                   `json:"single_year_safe_count"`
	SingleYearDistinctProbabilityCount int                   `json:"single_year_distinct_probability_count"`
	SingleYearDistinctProbabilityRatio float64               `json:"single_year_distinct_probability_ratio"`
	GateFindings                       []DistributionFinding `json:"gate_findings"`
	V1BaselineFindings                 []DistributionFinding `json:"v1_baseline_findings"`
	MonotonicityPassed                 bool                  `json:"monotonicity_passed"`
}

type Report struct {
	SchemaVersion          string             `json:"schema_version"`
	GeneratedAt            string             `json:"generated_at"`
	DatasetVersion         string             `json:"dataset_version"`
	DatasetSHA256          string             `json:"dataset_sha256"`
	CasesSHA256            string             `json:"cases_sha256"`
	CohortSHA256           string             `json:"cohort_sha256"`
	OwnerStatus            string             `json:"owner_status"`
	ExecutionMode          string             `json:"execution_mode"`
	AlgorithmVersion       string             `json:"algorithm_version"`
	ParameterVersion       string             `json:"parameter_version"`
	LegacyAlgorithmVersion string             `json:"legacy_algorithm_version"`
	Thresholds             Parameters         `json:"thresholds"`
	GitSHA                 string             `json:"git_sha"`
	WorktreeDirty          bool               `json:"worktree_dirty"`
	HardGateStatus         string             `json:"hard_gate_status"`
	ReleaseGateStatus      string             `json:"release_gate_status"`
	AuthoritativeQuality   bool               `json:"authoritative_quality"`
	Metrics                MetricSummary      `json:"metrics"`
	Checks                 AlgorithmChecks    `json:"checks"`
	Distribution           DistributionReport `json:"distribution"`
	CaseResults            []CaseResult       `json:"case_results"`
	FailureDetails         []FailureDetail    `json:"failure_details"`
	Limitations            []string           `json:"limitations"`
}

type admissionFixture struct {
	candidates []biz.Candidate
	history    map[biz.GroupKey][]biz.AdmissionRecord
}

type rankFixture struct {
	user UserInput
}

func normalizeOptions(options Options) Options {
	if options.GeneratedAt == "" {
		options.GeneratedAt = time.Now().UTC().Format(time.RFC3339)
	}
	return options
}
