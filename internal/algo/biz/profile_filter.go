package biz

import "strings"

type profileFilterReason struct {
	Code   string
	Detail string
}

// FilterCandidatesByProfile applies explicit, user-requested hard filters.
// Preferences such as PreferredCities remain soft utility inputs; only the
// Required*/Excluded* sets change candidate identities or visible majors.
func FilterCandidatesByProfile(candidates []Candidate, profile UserProfile) []Candidate {
	if len(candidates) == 0 {
		return nil
	}
	filtered := make([]Candidate, 0, len(candidates))
	for _, candidate := range candidates {
		next, reasons := filterCandidateByProfile(candidate, profile)
		if len(reasons) == 0 {
			filtered = append(filtered, next)
		}
	}
	return filtered
}

func filterCandidatesByProfileWithReasons(
	candidates []Candidate,
	profile UserProfile,
) ([]Candidate, map[GroupKey][]profileFilterReason) {
	if len(candidates) == 0 {
		return nil, map[GroupKey][]profileFilterReason{}
	}
	filtered := make([]Candidate, 0, len(candidates))
	reasonsByKey := make(map[GroupKey][]profileFilterReason)
	for _, candidate := range candidates {
		next, reasons := filterCandidateByProfile(candidate, profile)
		if len(reasons) == 0 {
			filtered = append(filtered, next)
			continue
		}
		key := GroupKey{
			UniversityCode: candidate.UniversityCode,
			MajorGroup:     candidate.MajorGroup,
		}
		reasonsByKey[key] = reasons
	}
	return filtered, reasonsByKey
}

func filterCandidateByProfile(
	candidate Candidate,
	profile UserProfile,
) (Candidate, []profileFilterReason) {
	reasons := make([]profileFilterReason, 0)
	if len(profile.RequiredProvinces) > 0 &&
		!matchesAny(candidate.Province, profile.RequiredProvinces) {
		reasons = append(reasons, profileFilterReason{
			Code: CandidateDispositionReasonProfileRequiredProvince,
			Detail: "院校所在省份不符合你设置的只看省份：" +
				strings.Join(profile.RequiredProvinces, "、"),
		})
	}
	if matchesAny(candidate.Province, profile.ExcludedProvinces) {
		reasons = append(reasons, profileFilterReason{
			Code: CandidateDispositionReasonProfileExcludedProvince,
			Detail: "院校所在省份命中你设置的排除省份：" +
				strings.Join(profile.ExcludedProvinces, "、"),
		})
	}
	if len(profile.RequiredCities) > 0 &&
		!matchesAny(candidate.Location, profile.RequiredCities) {
		reasons = append(reasons, profileFilterReason{
			Code: CandidateDispositionReasonProfileRequiredCity,
			Detail: "院校所在城市不符合你设置的只看城市：" +
				strings.Join(profile.RequiredCities, "、"),
		})
	}
	if matchesAny(candidate.Location, profile.ExcludedCities) {
		reasons = append(reasons, profileFilterReason{
			Code: CandidateDispositionReasonProfileExcludedCity,
			Detail: "院校所在城市命中你设置的排除城市：" +
				strings.Join(profile.ExcludedCities, "、"),
		})
	}
	if len(profile.RequiredTiers) > 0 &&
		!containsNormalized(profile.RequiredTiers, candidate.SchoolTier) {
		reasons = append(reasons, profileFilterReason{
			Code: CandidateDispositionReasonProfileRequiredTier,
			Detail: "院校层次不符合你设置的只看层次：" +
				strings.Join(profile.RequiredTiers, "、"),
		})
	}
	if matchesAny(candidate.UniversityName, profile.ExcludedUniversities) {
		reasons = append(reasons, profileFilterReason{
			Code: CandidateDispositionReasonProfileExcludedUniversity,
			Detail: "院校命中你设置的排除学校：" +
				strings.Join(profile.ExcludedUniversities, "、"),
		})
	}

	if len(profile.RequiredMajorNames) > 0 ||
		len(profile.RequiredMajorKeywords) > 0 ||
		len(profile.ExcludedMajorKeywords) > 0 ||
		len(profile.ExcludedMajorNames) > 0 {
		majors := filterMajors(candidate.Majors, profile)
		if len(majors) == 0 {
			parts := make([]string, 0, 4)
			if len(profile.RequiredMajorNames) > 0 {
				parts = append(
					parts,
					"只看专业："+strings.Join(profile.RequiredMajorNames, "、"),
				)
			}
			if len(profile.RequiredMajorKeywords) > 0 {
				parts = append(
					parts,
					"只看专业关键词："+strings.Join(profile.RequiredMajorKeywords, "、"),
				)
			}
			if len(profile.ExcludedMajorNames) > 0 {
				parts = append(
					parts,
					"排除专业："+strings.Join(profile.ExcludedMajorNames, "、"),
				)
			}
			if len(profile.ExcludedMajorKeywords) > 0 {
				parts = append(
					parts,
					"排除专业关键词："+strings.Join(profile.ExcludedMajorKeywords, "、"),
				)
			}
			reasons = append(reasons, profileFilterReason{
				Code:   CandidateDispositionReasonProfileMajorFilter,
				Detail: "组内没有符合专业筛选条件的专业（" + strings.Join(parts, "；") + "）",
			})
		} else {
			candidate.Majors = majors
		}
	}
	if len(reasons) > 0 {
		return candidate, reasons
	}
	return candidate, nil
}

func filterMajors(
	majors []MajorDetail,
	profile UserProfile,
) []MajorDetail {
	filtered := make([]MajorDetail, 0, len(majors))
	for _, major := range majors {
		if len(profile.RequiredMajorNames) > 0 &&
			!containsNormalized(profile.RequiredMajorNames, major.MajorName) {
			continue
		}
		if len(profile.RequiredMajorKeywords) > 0 &&
			!matchesAny(major.MajorName, profile.RequiredMajorKeywords) {
			continue
		}
		if matchesAny(major.MajorName, profile.ExcludedMajorKeywords) {
			continue
		}
		if containsNormalized(profile.ExcludedMajorNames, major.MajorName) {
			continue
		}
		filtered = append(filtered, major)
	}
	return filtered
}

func matchesAny(value string, needles []string) bool {
	for _, needle := range needles {
		needle = strings.TrimSpace(needle)
		if needle == "" {
			continue
		}
		if strings.Contains(value, needle) || strings.Contains(needle, value) {
			return true
		}
	}
	return false
}

func containsNormalized(values []string, target string) bool {
	target = strings.TrimSpace(target)
	for _, value := range values {
		if strings.TrimSpace(value) == target {
			return true
		}
	}
	return false
}
