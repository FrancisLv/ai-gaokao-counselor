package biz

import "strings"

const (
	CandidateDispositionStageCandidatePool        = "CANDIDATE_POOL"
	CandidateDispositionStageSubjectRequirement   = "SUBJECT_REQUIREMENT"
	CandidateDispositionStageProfileFilter        = "PROFILE_FILTER"
	CandidateDispositionStageNoHistory            = "NO_HISTORY"
	CandidateDispositionStageProbabilityThreshold = "PROBABILITY_THRESHOLD"
)

const (
	CandidateDispositionReasonSubjectMismatch           = "SUBJECT_REQUIREMENT_MISMATCH"
	CandidateDispositionReasonSubjectInvalid            = "SUBJECT_REQUIREMENT_UNPARSEABLE"
	CandidateDispositionReasonProfileRequiredProvince   = "PROFILE_REQUIRED_PROVINCE_MISMATCH"
	CandidateDispositionReasonProfileExcludedProvince   = "PROFILE_EXCLUDED_PROVINCE"
	CandidateDispositionReasonProfileRequiredCity       = "PROFILE_REQUIRED_CITY_MISMATCH"
	CandidateDispositionReasonProfileExcludedCity       = "PROFILE_EXCLUDED_CITY"
	CandidateDispositionReasonProfileRequiredTier       = "PROFILE_REQUIRED_TIER_MISMATCH"
	CandidateDispositionReasonProfileExcludedUniversity = "PROFILE_EXCLUDED_UNIVERSITY"
	CandidateDispositionReasonProfileMajorFilter        = "PROFILE_MAJOR_FILTER_NO_MATCH"
	CandidateDispositionReasonNoReliableHistory         = "NO_RELIABLE_HISTORY"
	CandidateDispositionReasonBelowRushThreshold        = "BELOW_RUSH_THRESHOLD"
)

// CandidateDisposition 是招生计划范围内单个院校专业组的确定性处置快照。
type CandidateDisposition struct {
	Candidate     Candidate
	Stage         string
	ReasonCodes   []string
	ReasonDetails []string
}

func buildCandidateDispositions(
	candidates []Candidate,
	subjectRejected []RejectedCandidate,
	profileReasons map[GroupKey][]profileFilterReason,
	profileKept []Candidate,
	withProb []CandidateWithProb,
	eligibleForRecommendation map[GroupKey]struct{},
) []CandidateDisposition {
	dispositions := make([]CandidateDisposition, 0, len(candidates))
	indexByKey := make(map[GroupKey]int, len(candidates))
	for _, candidate := range candidates {
		snapshot := candidate
		snapshot.HistoryData = nil
		key := GroupKey{
			UniversityCode: candidate.UniversityCode,
			MajorGroup:     candidate.MajorGroup,
		}
		indexByKey[key] = len(dispositions)
		dispositions = append(dispositions, CandidateDisposition{
			Candidate: snapshot,
			Stage:     CandidateDispositionStageCandidatePool,
		})
	}
	for _, rejected := range subjectRejected {
		key := GroupKey{
			UniversityCode: rejected.Candidate.UniversityCode,
			MajorGroup:     rejected.Candidate.MajorGroup,
		}
		index, ok := indexByKey[key]
		if !ok {
			continue
		}
		code := CandidateDispositionReasonSubjectMismatch
		if strings.Contains(rejected.Reason, "无法解析") {
			code = CandidateDispositionReasonSubjectInvalid
		}
		dispositions[index].Stage = CandidateDispositionStageSubjectRequirement
		dispositions[index].ReasonCodes = []string{code}
		dispositions[index].ReasonDetails = []string{rejected.Reason}
	}
	for key, reasons := range profileReasons {
		index, ok := indexByKey[key]
		if !ok {
			continue
		}
		dispositions[index].Stage = CandidateDispositionStageProfileFilter
		dispositions[index].ReasonCodes = make([]string, 0, len(reasons))
		dispositions[index].ReasonDetails = make([]string, 0, len(reasons))
		for _, reason := range reasons {
			dispositions[index].ReasonCodes = append(
				dispositions[index].ReasonCodes,
				reason.Code,
			)
			dispositions[index].ReasonDetails = append(
				dispositions[index].ReasonDetails,
				reason.Detail,
			)
		}
	}
	probByKey := make(map[GroupKey]CandidateWithProb, len(withProb))
	for _, item := range withProb {
		key := GroupKey{
			UniversityCode: item.Candidate.UniversityCode,
			MajorGroup:     item.Candidate.MajorGroup,
		}
		probByKey[key] = item
	}
	for _, candidate := range profileKept {
		key := GroupKey{
			UniversityCode: candidate.UniversityCode,
			MajorGroup:     candidate.MajorGroup,
		}
		index, ok := indexByKey[key]
		if !ok {
			continue
		}
		prob, estimated := probByKey[key]
		if !estimated ||
			prob.DataYears == 0 ||
			prob.EstimationConfidence == EstimationConfidenceUnavailable {
			dispositions[index].Stage = CandidateDispositionStageNoHistory
			dispositions[index].ReasonCodes = []string{
				CandidateDispositionReasonNoReliableHistory,
			}
			dispositions[index].ReasonDetails = []string{
				"缺少可用的历史录取参考，无法形成可靠推荐",
			}
			continue
		}
		if _, selected := eligibleForRecommendation[key]; selected {
			dispositions[index].Stage = CandidateDispositionStageCandidatePool
			dispositions[index].ReasonCodes = nil
			dispositions[index].ReasonDetails = nil
			continue
		}
		dispositions[index].Stage = CandidateDispositionStageProbabilityThreshold
		dispositions[index].ReasonCodes = []string{
			CandidateDispositionReasonBelowRushThreshold,
		}
		dispositions[index].ReasonDetails = []string{
			"历史估计概率未达到本方案的最低推荐门槛",
		}
	}
	return dispositions
}
