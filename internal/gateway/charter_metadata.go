package gateway

import (
	"net/url"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

type charterMetadataCandidate struct {
	Title           string
	SchoolName      string
	SchoolID        string
	EnrollmentCode  string
	ApplicationYear int
	Provinces       []string
	Categories      []string
	Batches         []string
	SourceURI       string
	AcquiredFromURI string
}

var (
	charterTitleLinePattern = regexp.MustCompile(
		`(?m)^\s*(?:标题|章程标题)\s*[：:]\s*(.+?)\s*$`,
	)
	charterSchoolLinePattern = regexp.MustCompile(
		`(?m)^\s*(?:学校(?:名称|全称)?|院校名称)\s*[：:]\s*([^\n。；;]{2,80})`,
	)
	charterSchoolIDPattern = regexp.MustCompile(
		`(?m)^\s*(?:school_id|掌上高考院校ID)\s*[：:]\s*([0-9]+)`,
	)
	charterEnrollmentCodePattern = regexp.MustCompile(
		`(?m)^\s*(?:院校标识码|院校代码|学校代码|招生代码)\s*[：:]\s*([0-9]+)`,
	)
	charterSourceLinePattern = regexp.MustCompile(
		`(?m)^\s*(?:来源|原文链接|原文地址|招生网址|招生信息网址|招生信息网|招生网|学校网址|学校官网|本科招生网|招生办公室网址)\s*[：:]\s*(https?://[^\s]+)`,
	)
	charterURLPattern         = regexp.MustCompile(`https?://[^\s，。；、“”<>]+`)
	charterYearInTitlePattern = regexp.MustCompile(
		`^(.*?)(20[0-9]{2})年(.*?)(?:招生章程|招生简章).*$`,
	)
	charterYearPattern        = regexp.MustCompile(`20[0-9]{2}年`)
	charterFacingScopePattern = regexp.MustCompile(
		`面向([^。；\n]{0,180}?)(?:招生|招收|投放招生计划|安排招生计划)`,
	)
	charterAtScopePattern = regexp.MustCompile(
		`在([^，。；\n]{1,40}?)(?:省|市|自治区)?(?:招生|招收)`,
	)
	charterScopeLabelPattern = regexp.MustCompile(
		`(?:招生省份|招生区域|生源省份|招生范围)\s*[：:为]\s*([^。；\n]{0,180})`,
	)
	charterYearInContextPattern = regexp.MustCompile(
		`(20[0-9]{2})年[^。\n]{0,40}(?:招生章程|招生工作|招生录取)`,
	)
)

var charterProvinceNames = []string{
	"北京", "天津", "河北", "山西", "内蒙古",
	"辽宁", "吉林", "黑龙江", "上海", "江苏",
	"浙江", "安徽", "福建", "江西", "山东",
	"河南", "湖北", "湖南", "广东", "广西",
	"海南", "重庆", "四川", "贵州", "云南",
	"西藏", "陕西", "甘肃", "青海", "宁夏",
	"新疆", "香港", "澳门", "台湾",
}

var charterBatchNames = []string{
	"本科提前批",
	"专科提前批",
	"艺术类本科批",
	"体育类本科批",
	"艺术类专科批",
	"体育类专科批",
	"高职专科批",
	"高职（专科）批",
	"本科批",
	"专科批",
}

func inferCharterMetadataCandidate(
	fileName string,
	result CharterParseResult,
) charterMetadataCandidate {
	text := strings.TrimSpace(result.Text)
	hints := result.Metadata
	title := firstNonBlank(
		strings.TrimSpace(hints.Title),
		charterMetadataTitle(text),
		charterMetadataTitleFromFilename(fileName),
	)
	schoolName := firstNonBlank(
		strings.TrimSpace(hints.SchoolName),
		charterMetadataSchoolName(text),
		charterSchoolNameFromTitle(title),
		charterSchoolNameFromTitle(charterMetadataTitleFromFilename(fileName)),
		charterSchoolNameFromFilename(fileName),
	)
	schoolID := firstNonBlank(
		strings.TrimSpace(hints.SchoolID),
		firstRegexGroup(charterSchoolIDPattern, text),
	)
	enrollmentCode := firstNonBlank(
		strings.TrimSpace(hints.EnrollmentCode),
		firstRegexGroup(charterEnrollmentCodePattern, text),
	)
	applicationYear := hints.ApplicationYear
	if applicationYear == 0 {
		applicationYear = firstCharterYear(
			title,
			charterMetadataTitleFromFilename(fileName),
			charterMetadataYearFromText(text),
		)
	}
	provinces := charterMetadataProvinces(text)
	categories := charterMetadataCategories(title, text)
	batches := charterMetadataBatches(title, text)
	sourceHint := firstNonBlank(
		strings.TrimSpace(hints.SourceURI),
		firstRegexGroup(charterSourceLinePattern, text),
		firstCharterURL(text),
	)
	sourceURI := officialCharterSourceURI(sourceHint)
	if sourceURI == "" {
		sourceURI = firstLabeledOfficialCharterURL(text)
	}
	acquiredFromURI := sourceHint
	if acquiredFromURI == "" && sourceURI != "" {
		acquiredFromURI = firstCharterURL(text)
	}
	return charterMetadataCandidate{
		Title:           title,
		SchoolName:      schoolName,
		SchoolID:        schoolID,
		EnrollmentCode:  enrollmentCode,
		ApplicationYear: applicationYear,
		Provinces:       provinces,
		Categories:      categories,
		Batches:         batches,
		SourceURI:       sourceURI,
		AcquiredFromURI: acquiredFromURI,
	}
}

func charterTextMetadataHints(text string) CharterDocumentMetadataHints {
	title := charterMetadataTitle(text)
	return CharterDocumentMetadataHints{
		Title:           title,
		SchoolName:      charterMetadataSchoolName(text),
		SchoolID:        firstRegexGroup(charterSchoolIDPattern, text),
		EnrollmentCode:  firstRegexGroup(charterEnrollmentCodePattern, text),
		ApplicationYear: firstCharterYear(title),
		SourceURI:       firstRegexGroup(charterSourceLinePattern, text),
	}
}

func charterMetadataMissingFields(
	candidate charterMetadataCandidate,
	universityResolved bool,
) []string {
	missing := []string{}
	if strings.TrimSpace(candidate.Title) == "" {
		missing = append(missing, "章程标题")
	}
	if !universityResolved {
		missing = append(missing, "学校")
	}
	if candidate.ApplicationYear == 0 {
		missing = append(missing, "报考年")
	}
	if len(candidate.Provinces) == 0 {
		missing = append(missing, "适用省份")
	}
	if len(candidate.Categories) == 0 {
		missing = append(missing, "科类")
	}
	if len(candidate.Batches) == 0 {
		missing = append(missing, "批次")
	}
	return missing
}

func charterMetadataTitle(text string) string {
	if title := firstRegexGroup(charterTitleLinePattern, text); title != "" {
		return title
	}
	lines := strings.Split(text, "\n")
	limit := len(lines)
	if limit > 120 {
		limit = 120
	}
	for _, line := range lines[:limit] {
		line = strings.TrimSpace(line)
		if len([]rune(line)) < 6 || len([]rune(line)) > 120 {
			continue
		}
		if !strings.Contains(line, "招生章程") &&
			!strings.Contains(line, "招生简章") {
			continue
		}
		if strings.HasPrefix(line, "根据") ||
			strings.HasPrefix(line, "为") ||
			strings.HasPrefix(line, "本章程") ||
			strings.HasPrefix(line, "第一条") {
			continue
		}
		return line
	}
	return ""
}

func charterMetadataTitleFromFilename(fileName string) string {
	base := filepath.Base(fileName)
	extension := filepath.Ext(base)
	title := strings.TrimSuffix(base, extension)
	if strings.Contains(title, "招生章程") ||
		strings.Contains(title, "招生简章") {
		return strings.TrimSpace(strings.ReplaceAll(title, "_", " "))
	}
	return ""
}

func charterSchoolNameFromFilename(fileName string) string {
	base := filepath.Base(fileName)
	base = strings.TrimSuffix(base, filepath.Ext(base))
	if before, _, ok := strings.Cut(base, "_"); ok {
		base = before
	}
	if index := strings.Index(base, "20"); index >= 4 {
		base = base[:index]
	}
	return validCharterSchoolCandidate(base)
}

func charterMetadataSchoolName(text string) string {
	value := firstRegexGroup(charterSchoolLinePattern, text)
	value = strings.TrimSpace(value)
	value = strings.Trim(value, "：:，,。；; ")
	return value
}

func charterSchoolNameFromTitle(title string) string {
	title = strings.TrimSpace(title)
	if title == "" {
		return ""
	}
	match := charterYearInTitlePattern.FindStringSubmatch(title)
	if len(match) == 4 {
		if school := validCharterSchoolCandidate(match[1]); school != "" {
			return school
		}
		return validCharterSchoolCandidate(match[3])
	}
	for _, suffix := range []string{
		"普通本科招生章程",
		"普通高校招生章程",
		"普通高等学历教育招生章程",
		"夏季高考招生章程",
		"普通高考招生章程",
		"本科招生章程",
		"专科招生章程",
		"招生章程",
		"招生简章",
	} {
		if strings.HasSuffix(title, suffix) {
			return validCharterSchoolCandidate(
				strings.TrimSuffix(title, suffix),
			)
		}
	}
	return validCharterSchoolCandidate(title)
}

func validCharterSchoolCandidate(value string) string {
	value = strings.TrimSpace(value)
	value = strings.Trim(value, "：:，,。；; _-")
	for _, suffix := range []string{
		"普通高等学历教育",
		"普通高等教育",
		"普通高校",
		"普通本科",
		"夏季高考",
		"普通高考",
		"全日制",
		"本科",
		"专科",
	} {
		value = strings.TrimSpace(strings.TrimSuffix(value, suffix))
	}
	if len([]rune(value)) < 3 ||
		strings.ContainsAny(value, "。；;，,") {
		return ""
	}
	return value
}

func firstCharterYear(values ...string) int {
	for _, value := range values {
		if value == "" {
			continue
		}
		match := charterYearPattern.FindString(value)
		if match == "" {
			continue
		}
		year, err := strconv.Atoi(strings.TrimSuffix(match, "年"))
		if err == nil && year >= 2000 && year <= 2100 {
			return year
		}
	}
	return 0
}

func charterMetadataYearFromText(text string) string {
	limit := len(text)
	if limit > 6000 {
		limit = 6000
	}
	match := charterYearInContextPattern.FindStringSubmatch(text[:limit])
	if len(match) != 2 {
		return ""
	}
	return match[1] + "年"
}

func charterMetadataProvinces(text string) []string {
	matches := charterFacingScopePattern.FindAllStringSubmatch(text, -1)
	matches = append(
		matches,
		charterAtScopePattern.FindAllStringSubmatch(text, -1)...,
	)
	matches = append(
		matches,
		charterScopeLabelPattern.FindAllStringSubmatch(text, -1)...,
	)
	seen := map[string]bool{}
	result := []string{}
	nationalScope := false
	hunanExcluded := false
	for _, match := range matches {
		scope := match[1]
		excluded := charterExcludedProvinces(scope)
		type provinceOccurrence struct {
			name  string
			index int
		}
		occurrences := []provinceOccurrence{}
		for _, province := range charterProvinceNames {
			index := strings.Index(scope, province)
			if index >= 0 && !seen[province] && !excluded[province] {
				occurrences = append(occurrences, provinceOccurrence{
					name:  province,
					index: index,
				})
			}
		}
		sort.Slice(occurrences, func(i, j int) bool {
			return occurrences[i].index < occurrences[j].index
		})
		for _, occurrence := range occurrences {
			seen[occurrence.name] = true
			result = append(result, occurrence.name)
		}
		if strings.Contains(scope, "全国") ||
			strings.Contains(scope, "各省") ||
			strings.Contains(scope, "31个省") {
			nationalScope = true
			hunanExcluded = hunanExcluded || excluded["湖南"]
		}
	}
	if nationalScope {
		if hunanExcluded {
			return []string{}
		}
		// 本系统只服务湖南省；全国招生范围在业务适用域上归一为湖南。
		return []string{"湖南"}
	}
	if len(result) == 0 {
		// 材料覆盖本身按湖南业务边界导入；文件若声明了其他省份则保留声明。
		result = append(result, "湖南")
	}
	return result
}

func charterExcludedProvinces(scope string) map[string]bool {
	excluded := map[string]bool{}
	for _, marker := range []string{"不含", "不包括", "排除", "除"} {
		cursor := 0
		for {
			index := strings.Index(scope[cursor:], marker)
			if index < 0 {
				break
			}
			start := cursor + index + len(marker)
			tail := scope[start:]
			if marker == "除" {
				if end := strings.Index(tail, "外"); end >= 0 {
					tail = tail[:end]
				}
			}
			if end := strings.IndexAny(tail, "，,。；;\n"); end >= 0 {
				tail = tail[:end]
			}
			for _, province := range charterProvinceNames {
				if strings.Contains(tail, province) {
					excluded[province] = true
				}
			}
			cursor = start
		}
	}
	return excluded
}

func charterMetadataCategories(title string, text string) []string {
	result := []string{}
	if strings.Contains(text, "物理类") ||
		strings.Contains(text, "首选物理") ||
		strings.Contains(text, "物理或历史") ||
		strings.Contains(text, "物理、历史") {
		result = append(result, "物理类")
	}
	if strings.Contains(text, "历史类") ||
		strings.Contains(text, "首选历史") ||
		strings.Contains(text, "物理或历史") ||
		strings.Contains(text, "物理、历史") {
		result = append(result, "历史类")
	}
	if len(result) == 0 && charterAdmissionLevel(title, text) != "" {
		// 湖南普通高考采用 3+1+2；文件未限定科类时由系统适用域展开两类。
		result = append(result, "物理类", "历史类")
	}
	return result
}

func charterMetadataBatches(title string, text string) []string {
	result := []string{}
	for _, batch := range charterBatchNames {
		if strings.Contains(text, batch) {
			result = append(result, batch)
		}
	}
	if len(result) == 0 {
		switch charterAdmissionLevel(title, text) {
		case "本科":
			result = append(result, "本科批")
		case "专科":
			result = append(result, "专科批")
		}
	}
	if containsString(result, "艺术类本科批") ||
		containsString(result, "体育类本科批") {
		result = removeString(result, "本科批")
	}
	if containsString(result, "艺术类专科批") ||
		containsString(result, "体育类专科批") ||
		containsString(result, "高职专科批") ||
		containsString(result, "高职（专科）批") {
		result = removeString(result, "专科批")
	}
	sort.Slice(result, func(i, j int) bool {
		return charterBatchIndex(result[i]) < charterBatchIndex(result[j])
	})
	return result
}

func charterAdmissionLevel(title string, text string) string {
	titleHasUndergraduate := strings.Contains(title, "本科")
	titleHasVocational := strings.Contains(title, "专科") ||
		strings.Contains(title, "高职")
	if titleHasUndergraduate != titleHasVocational {
		if titleHasUndergraduate {
			return "本科"
		}
		return "专科"
	}
	head := text[:minInt(len(text), 4000)]
	headHasUndergraduate := strings.Contains(head, "本科")
	headHasVocational := strings.Contains(head, "专科") ||
		strings.Contains(head, "高职")
	if headHasUndergraduate != headHasVocational {
		if headHasUndergraduate {
			return "本科"
		}
		return "专科"
	}
	return ""
}

func minInt(left int, right int) int {
	if left < right {
		return left
	}
	return right
}

func containsString(values []string, wanted string) bool {
	for _, value := range values {
		if value == wanted {
			return true
		}
	}
	return false
}

func removeString(values []string, unwanted string) []string {
	filtered := values[:0]
	for _, value := range values {
		if value != unwanted {
			filtered = append(filtered, value)
		}
	}
	return filtered
}

func charterBatchIndex(batch string) int {
	for index, value := range charterBatchNames {
		if value == batch {
			return index
		}
	}
	return len(charterBatchNames)
}

func firstCharterURL(text string) string {
	match := charterURLPattern.FindString(text)
	return strings.TrimRight(match, ".,;:!?)]}，。；：！？）】")
}

func firstLabeledOfficialCharterURL(text string) string {
	for _, match := range charterSourceLinePattern.FindAllStringSubmatch(text, -1) {
		if official := officialCharterSourceURI(match[1]); official != "" {
			return official
		}
	}
	return ""
}

func officialCharterSourceURI(value string) string {
	value = strings.TrimSpace(value)
	if value == "" {
		return ""
	}
	parsed, err := url.ParseRequestURI(value)
	if err != nil ||
		(parsed.Scheme != "http" && parsed.Scheme != "https") ||
		parsed.Host == "" {
		return ""
	}
	host := strings.ToLower(parsed.Hostname())
	for _, suffix := range []string{
		".edu.cn",
		".ac.cn",
		".gov.cn",
	} {
		if strings.HasSuffix(host, suffix) {
			return value
		}
	}
	return ""
}

func firstRegexGroup(pattern *regexp.Regexp, value string) string {
	match := pattern.FindStringSubmatch(value)
	if len(match) < 2 {
		return ""
	}
	return strings.TrimSpace(match[1])
}

func firstNonBlank(values ...string) string {
	for _, value := range values {
		if trimmed := strings.TrimSpace(value); trimmed != "" {
			return trimmed
		}
	}
	return ""
}
