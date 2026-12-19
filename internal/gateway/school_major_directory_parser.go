package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/url"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"
)

const (
	schoolMajorDirectoryParserVersion = "school-major-directory-v1"

	SchoolMajorDirectoryMethodDeterministic = "DETERMINISTIC_TABLE"
	SchoolMajorDirectoryMethodModelAssisted = "MODEL_ASSISTED"

	SchoolMajorDirectoryStatusParsed      = "PARSED"
	SchoolMajorDirectoryStatusNeedsReview = "NEEDS_REVIEW"
	SchoolMajorDirectoryStatusFailed      = "FAILED"
)

var (
	// 省级教育考试机构使用的官方域名；未知域名失败关闭，避免误收聚合站。
	schoolMajorDirectoryExamAuthorityRoots = []string{
		"ahzsks.cn",
		"bjeea.cn",
		"chsi.com.cn",
		"cqzk.com.cn",
		"eeafj.cn",
		"ganseea.cn",
		"gxeea.cn",
		"haeea.cn",
		"hbea.edu.cn",
		"hebeea.edu.cn",
		"hneeb.cn",
		"jleea.com.cn",
		"jseea.cn",
		"jxeea.cn",
		"lnzsks.com",
		"nxjyks.cn",
		"qhjyks.com",
		"sceea.cn",
		"sdzk.cn",
		"shmeea.edu.cn",
		"sneea.cn",
		"sxkszx.cn",
		"ynzs.cn",
		"zhaokao.net",
		"zjzs.net",
	}
	schoolMajorDirectoryClassHeaderPatterns = []string{
		"专业类",
		"专业类名称",
		"大类",
		"大类名称",
		"招生大类",
		"类别",
	}
	schoolMajorDirectoryMemberHeaderPatterns = []string{
		"包含专业",
		"包含专业名称",
		"成员专业",
		"专业名称",
		"招生专业",
		"专业",
	}
	schoolMajorDirectoryNonMemberMarkers = []string{
		"校区",
		"校本部",
		"办学地点",
		"就读地点",
		"学费",
		"住宿",
		"外语",
		"语种",
		"学制",
		"元/年",
		"可参加",
		"选拔",
		"分流",
		"双学位",
		"另一校区",
	}
	schoolMajorDirectoryLocalMarkers = []string{
		"含某",
		"双学位项目",
		"可参加",
		"选拔",
		"分流",
		"另一校区",
	}
	schoolMajorDirectoryParentheticalPattern = regexp.MustCompile(
		`[（(]([^（）()]*)[）)]`,
	)
	schoolMajorDirectoryCodePattern = regexp.MustCompile(
		`^([0-9]{6,7}[A-Z]{0,2})[\s:：\-—·]*(.+)$`,
	)
	schoolMajorDirectoryTextNotePattern = regexp.MustCompile(
		`([^\s，,。；;：:（）()]{1,40}类)\s*[：:]?\s*[（(]?\s*` +
			`(包含专业|包括专业|还包含|还包括|包含|包括|含专业)\s*[：:]?\s*` +
			`([^）)。；;\n]+)`,
	)
	schoolMajorDirectoryEvidenceListPattern = regexp.MustCompile(
		`(?:包含专业|包括专业|还包含|还包括|包含|包括|含专业)` +
			`\s*[：:]?\s*([^。；;\n]+)`,
	)
	schoolMajorDirectoryTrailingTypePattern = regexp.MustCompile(
		`\s*[（(][^（）()]*[）)]\s*$`,
	)
)

type SchoolMajorDirectoryMember struct {
	NationalMajorCode string `json:"national_major_code,omitempty"`
	SchoolMajorName   string `json:"school_major_name"`
	BaseMajorName     string `json:"base_major_name"`
}

type SchoolMajorDirectoryEvidence struct {
	Quote       string `json:"quote"`
	StartOffset int    `json:"start_offset"`
	EndOffset   int    `json:"end_offset"`
	QuoteSHA256 string `json:"quote_sha256"`
}

type SchoolMajorDirectoryCandidate struct {
	ClassName           string                         `json:"class_name"`
	NormalizedClassName string                         `json:"normalized_class_name"`
	Complete            bool                           `json:"complete"`
	Members             []SchoolMajorDirectoryMember   `json:"members"`
	Evidence            []SchoolMajorDirectoryEvidence `json:"evidence"`
	ExtractionMethod    string                         `json:"extraction_method"`
}

type SchoolMajorDirectoryIssue struct {
	Code      string `json:"code"`
	Message   string `json:"message"`
	ClassName string `json:"class_name,omitempty"`
}

type SchoolMajorDirectoryParseResult struct {
	ParserVersion    string                          `json:"parser_version"`
	ExtractionMethod string                          `json:"extraction_method"`
	Status           string                          `json:"status"`
	ParsedText       string                          `json:"parsed_text,omitempty"`
	Candidates       []SchoolMajorDirectoryCandidate `json:"candidates"`
	Issues           []SchoolMajorDirectoryIssue     `json:"issues"`
}

type SchoolMajorDirectoryModelEvidence struct {
	Quote       string `json:"quote"`
	StartOffset *int   `json:"start_offset,omitempty"`
	EndOffset   *int   `json:"end_offset,omitempty"`
}

type SchoolMajorDirectoryModelCandidate struct {
	ClassName        string                              `json:"class_name"`
	MemberMajorNames []string                            `json:"member_major_names"`
	Complete         bool                                `json:"complete"`
	Evidence         []SchoolMajorDirectoryModelEvidence `json:"evidence"`
}

type SchoolMajorDirectoryModelInput struct {
	Candidates []SchoolMajorDirectoryModelCandidate `json:"candidates"`
}

func validateSchoolMajorDirectorySource(
	sourceURL string,
	universityWebsite string,
) error {
	parsed, err := url.Parse(strings.TrimSpace(sourceURL))
	if err != nil || parsed.Hostname() == "" || parsed.User != nil {
		return fmt.Errorf("DIRECTORY_SOURCE_INVALID")
	}
	if !strings.EqualFold(parsed.Scheme, "https") {
		return fmt.Errorf("DIRECTORY_SOURCE_NOT_HTTPS")
	}
	host := strings.ToLower(strings.TrimSuffix(parsed.Hostname(), "."))
	if host == "moe.gov.cn" ||
		strings.HasSuffix(host, ".moe.gov.cn") ||
		strings.HasSuffix(host, ".gov.cn") {
		return nil
	}
	for _, authority := range schoolMajorDirectoryExamAuthorityRoots {
		if host == authority ||
			strings.HasSuffix(host, "."+authority) {
			return nil
		}
	}
	website, err := url.Parse(strings.TrimSpace(universityWebsite))
	if err != nil ||
		strings.TrimSpace(website.Hostname()) == "" {
		return fmt.Errorf("DIRECTORY_SOURCE_NOT_OFFICIAL")
	}
	root := schoolMajorDirectoryRootDomain(
		strings.ToLower(
			strings.TrimSuffix(website.Hostname(), "."),
		),
	)
	if host == root || strings.HasSuffix(host, "."+root) {
		return nil
	}
	return fmt.Errorf("DIRECTORY_SOURCE_NOT_OFFICIAL")
}

func schoolMajorDirectoryRootDomain(host string) string {
	parts := strings.Split(host, ".")
	if len(parts) >= 3 {
		tail := strings.Join(parts[len(parts)-2:], ".")
		switch tail {
		case "edu.cn", "gov.cn", "com.cn", "org.cn", "ac.cn":
			return strings.Join(parts[len(parts)-3:], ".")
		}
	}
	if len(parts) >= 2 {
		return strings.Join(parts[len(parts)-2:], ".")
	}
	return host
}

func schoolMajorDirectoryMediaType(
	fileName string,
	mediaType string,
) (string, error) {
	normalized := strings.ToLower(strings.TrimSpace(mediaType))
	if normalized == "" {
		switch strings.ToLower(filepath.Ext(fileName)) {
		case ".html", ".htm":
			normalized = "text/html"
		case ".pdf":
			normalized = "application/pdf"
		case ".txt":
			normalized = "text/plain"
		}
	}
	switch normalized {
	case "text/html", "application/xhtml+xml",
		"application/pdf", "text/plain":
		return normalized, nil
	default:
		return "", fmt.Errorf("DIRECTORY_MEDIA_TYPE_UNSUPPORTED")
	}
}

func parseSchoolMajorDirectorySnapshot(
	content []byte,
	fileName string,
	mediaType string,
) (SchoolMajorDirectoryParseResult, error) {
	if len(bytes.TrimSpace(content)) == 0 {
		return SchoolMajorDirectoryParseResult{},
			fmt.Errorf("DIRECTORY_SNAPSHOT_EMPTY")
	}
	normalizedType, err := schoolMajorDirectoryMediaType(
		fileName,
		mediaType,
	)
	if err != nil {
		return SchoolMajorDirectoryParseResult{}, err
	}
	if normalizedType == "application/pdf" {
		if !bytes.HasPrefix(content, []byte("%PDF-")) {
			return SchoolMajorDirectoryParseResult{},
				fmt.Errorf("DIRECTORY_PDF_SIGNATURE_INVALID")
		}
	} else if !utf8.Valid(content) ||
		strings.ContainsRune(string(content), '\uFFFD') {
		return SchoolMajorDirectoryParseResult{},
			fmt.Errorf("DIRECTORY_TEXT_ENCODING_INVALID")
	}
	parsed, err := (DefaultCharterTextParser{}).Parse(
		context.Background(),
		fileName,
		normalizedType,
		content,
	)
	result := SchoolMajorDirectoryParseResult{
		ParserVersion:    schoolMajorDirectoryParserVersion,
		ExtractionMethod: SchoolMajorDirectoryMethodDeterministic,
		Status:           SchoolMajorDirectoryStatusParsed,
		ParsedText:       parsed.Text,
		Candidates:       []SchoolMajorDirectoryCandidate{},
		Issues:           []SchoolMajorDirectoryIssue{},
	}
	if err != nil {
		result.Status = SchoolMajorDirectoryStatusFailed
		result.Issues = append(
			result.Issues,
			SchoolMajorDirectoryIssue{
				Code:    "DIRECTORY_PARSE_FAILED",
				Message: err.Error(),
			},
		)
		return result, nil
	}
	if parsed.OCRPending ||
		(parsed.Structure != nil &&
			parsed.Structure.Format == "PDF" &&
			strings.TrimSpace(parsed.Text) == "") {
		result.Status = SchoolMajorDirectoryStatusNeedsReview
		result.Issues = append(
			result.Issues,
			SchoolMajorDirectoryIssue{
				Code:    "PDF_TEXT_LAYER_MISSING",
				Message: "PDF 没有可解析文本层，需要 OCR 或人工补充",
			},
		)
		return result, nil
	}
	if parsed.Structure != nil {
		result.Candidates = append(
			result.Candidates,
			parseSchoolMajorDirectoryTables(
				parsed.Text,
				parsed.Structure.Blocks,
				&result.Issues,
			)...,
		)
	}
	result.Candidates = append(
		result.Candidates,
		parseSchoolMajorDirectoryTextNotes(
			parsed.Text,
			&result.Issues,
		)...,
	)
	result.Candidates = mergeSchoolMajorDirectoryCandidates(
		result.Candidates,
		&result.Issues,
	)
	if containsAny(
		parsed.Text,
		schoolMajorDirectoryLocalMarkers,
	) && !hasDirectoryIssue(
		result.Issues,
		"NON_COMPLETE_MEMBER_NOTE",
	) {
		result.Issues = append(
			result.Issues,
			SchoolMajorDirectoryIssue{
				Code:    "NON_COMPLETE_MEMBER_NOTE",
				Message: "备注仅包含局部说明，不能作为完整成员定义",
			},
		)
	}
	if len(result.Candidates) == 0 {
		result.Status = SchoolMajorDirectoryStatusNeedsReview
		result.Issues = append(
			result.Issues,
			SchoolMajorDirectoryIssue{
				Code:    "NO_CLASS_MEMBERS_FOUND",
				Message: "未从官方目录中识别出完整类别成员",
			},
		)
	} else if anyIncompleteCandidate(result.Candidates) ||
		len(result.Issues) > 0 {
		result.Status = SchoolMajorDirectoryStatusNeedsReview
	}
	return result, nil
}

func parseSchoolMajorDirectoryTables(
	parsedText string,
	blocks []CharterStructureBlock,
	issues *[]SchoolMajorDirectoryIssue,
) []SchoolMajorDirectoryCandidate {
	type tableRow struct {
		block CharterStructureBlock
		cells map[int]string
	}
	tables := map[string][]tableRow{}
	tableOrder := []string{}
	for _, block := range blocks {
		if block.Table == nil ||
			block.Kind != CharterBlockTableRow {
			continue
		}
		if _, exists := tables[block.Table.TableID]; !exists {
			tableOrder = append(tableOrder, block.Table.TableID)
		}
		cells := map[int]string{}
		for _, cell := range block.Table.Cells {
			cells[cell.ColumnIndex] = normalizeCharterBlockText(cell.Text)
		}
		tables[block.Table.TableID] = append(
			tables[block.Table.TableID],
			tableRow{block: block, cells: cells},
		)
	}
	result := []SchoolMajorDirectoryCandidate{}
	for _, tableID := range tableOrder {
		rows := tables[tableID]
		sort.SliceStable(rows, func(i, j int) bool {
			return rows[i].block.Table.RowIndex <
				rows[j].block.Table.RowIndex
		})
		headerIndex := -1
		classColumn, memberColumn := -1, -1
		for index, row := range rows {
			if !row.block.Table.Header {
				continue
			}
			columnClass, columnMember :=
				schoolMajorDirectoryTableColumns(row.cells)
			if columnClass >= 0 && columnMember >= 0 {
				headerIndex = index
				classColumn = columnClass
				memberColumn = columnMember
				break
			}
		}
		if headerIndex < 0 {
			for index := 0; index < len(rows) && index < 3; index++ {
				columnClass, columnMember :=
					schoolMajorDirectoryTableColumns(
						rows[index].cells,
					)
				if columnClass >= 0 && columnMember >= 0 {
					headerIndex = index
					classColumn = columnClass
					memberColumn = columnMember
					break
				}
			}
		}
		if headerIndex < 0 {
			continue
		}
		if classColumn < 0 || memberColumn < 0 {
			continue
		}
		lastClass := ""
		byClass := map[string]*SchoolMajorDirectoryCandidate{}
		order := []string{}
		completeByClass := map[string]bool{}
		for _, row := range rows[headerIndex+1:] {
			className := strings.TrimSpace(row.cells[classColumn])
			if className == "" {
				className = lastClass
			} else {
				lastClass = className
			}
			if className == "" {
				continue
			}
			normalizedClass := canonicalPlanCheckMajorName(className)
			if normalizedClass == "" {
				continue
			}
			membersRaw := row.cells[memberColumn]
			members, incomplete := parseSchoolMajorDirectoryMembers(
				membersRaw,
			)
			if len(members) == 0 {
				*issues = append(
					*issues,
					SchoolMajorDirectoryIssue{
						Code:      "DIRECTORY_MEMBER_MISSING",
						Message:   "目录行没有成员专业",
						ClassName: normalizedClass,
					},
				)
				continue
			}
			evidence, ok := schoolMajorDirectoryEvidenceForQuote(
				parsedText,
				row.block.Text,
				row.block.StartUTF8,
				row.block.EndUTF8,
			)
			if !ok {
				continue
			}
			candidate := byClass[normalizedClass]
			if candidate == nil {
				candidate = &SchoolMajorDirectoryCandidate{
					ClassName:           className,
					NormalizedClassName: normalizedClass,
					Complete:            true,
					Members:             []SchoolMajorDirectoryMember{},
					Evidence:            []SchoolMajorDirectoryEvidence{},
					ExtractionMethod:    SchoolMajorDirectoryMethodDeterministic,
				}
				byClass[normalizedClass] = candidate
				order = append(order, normalizedClass)
				completeByClass[normalizedClass] = true
			}
			candidate.Members = mergeSchoolMajorDirectoryMembers(
				candidate.Members,
				members,
			)
			candidate.Evidence = append(
				candidate.Evidence,
				evidence,
			)
			if incomplete {
				completeByClass[normalizedClass] = false
				*issues = append(
					*issues,
					SchoolMajorDirectoryIssue{
						Code:      "INCOMPLETE_MEMBER_LIST",
						Message:   "目录成员包含“等”，不能自动视为完整列表",
						ClassName: normalizedClass,
					},
				)
			}
		}
		for _, className := range order {
			candidate := byClass[className]
			candidate.Complete = completeByClass[className] &&
				len(candidate.Members) > 0
			result = append(result, *candidate)
		}
	}
	return result
}

func schoolMajorDirectoryTableColumns(
	cells map[int]string,
) (int, int) {
	columns := make([]int, 0, len(cells))
	for column := range cells {
		columns = append(columns, column)
	}
	sort.Ints(columns)
	classColumn, memberColumn := -1, -1
	for _, column := range columns {
		text := cells[column]
		if classColumn < 0 &&
			schoolMajorDirectoryHeaderMatches(
				text,
				schoolMajorDirectoryClassHeaderPatterns,
			) {
			classColumn = column
			continue
		}
		if memberColumn < 0 &&
			schoolMajorDirectoryHeaderMatches(
				text,
				schoolMajorDirectoryMemberHeaderPatterns,
			) {
			memberColumn = column
		}
	}
	return classColumn, memberColumn
}

func parseSchoolMajorDirectoryTextNotes(
	parsedText string,
	issues *[]SchoolMajorDirectoryIssue,
) []SchoolMajorDirectoryCandidate {
	matches := schoolMajorDirectoryTextNotePattern.FindAllStringSubmatchIndex(
		parsedText,
		-1,
	)
	result := []SchoolMajorDirectoryCandidate{}
	for _, match := range matches {
		className := parsedText[match[2]:match[3]]
		membersRaw := parsedText[match[6]:match[7]]
		members, incomplete := parseSchoolMajorDirectoryMembers(
			membersRaw,
		)
		if len(members) == 0 {
			continue
		}
		quote := parsedText[match[0]:match[1]]
		normalizedClass := canonicalPlanCheckMajorName(className)
		if incomplete {
			*issues = append(
				*issues,
				SchoolMajorDirectoryIssue{
					Code:      "INCOMPLETE_MEMBER_LIST",
					Message:   "备注包含“等”，不能自动视为完整列表",
					ClassName: normalizedClass,
				},
			)
		}
		result = append(result, SchoolMajorDirectoryCandidate{
			ClassName:           className,
			NormalizedClassName: normalizedClass,
			Complete:            !incomplete,
			Members:             members,
			Evidence: []SchoolMajorDirectoryEvidence{{
				Quote:       quote,
				StartOffset: match[0],
				EndOffset:   match[1],
				QuoteSHA256: schoolMajorDirectorySHA256(quote),
			}},
			ExtractionMethod: SchoolMajorDirectoryMethodDeterministic,
		})
	}
	return result
}

func schoolMajorDirectoryHeaderMatches(
	header string,
	patterns []string,
) bool {
	normalized := strings.Trim(
		strings.NewReplacer(
			" ", "",
			"\n", "",
			"\r", "",
			"\t", "",
			"（", "(",
			"）", ")",
		).Replace(strings.TrimSpace(header)),
		"。；;，,：:",
	)
	for _, pattern := range patterns {
		if normalized == pattern ||
			strings.Contains(normalized, pattern) {
			if pattern == "专业" &&
				strings.Contains(normalized, "专业类") {
				continue
			}
			return true
		}
	}
	return false
}

func parseSchoolMajorDirectoryMembers(
	raw string,
) ([]SchoolMajorDirectoryMember, bool) {
	cleaned := stripSchoolMajorDirectoryNonMemberParentheticals(raw)
	parts := splitSchoolMajorDirectoryTopLevel(cleaned)
	members := []SchoolMajorDirectoryMember{}
	incomplete := strings.Contains(cleaned, "等")
	for _, part := range parts {
		item := strings.TrimSpace(strings.Trim(part, "。；;，,：: "))
		if item == "" {
			continue
		}
		if strings.Contains(item, "等") {
			incomplete = true
			item = strings.SplitN(item, "等", 2)[0]
		}
		item = strings.TrimSpace(item)
		if item == "" ||
			containsAny(item, schoolMajorDirectoryNonMemberMarkers) ||
			containsAny(item, schoolMajorDirectoryLocalMarkers) {
			continue
		}
		code := ""
		if match := schoolMajorDirectoryCodePattern.FindStringSubmatch(
			item,
		); match != nil {
			code = match[1]
			item = strings.TrimSpace(match[2])
		}
		name := canonicalPlanCheckMajorName(item)
		if name == "" {
			continue
		}
		members = append(
			members,
			SchoolMajorDirectoryMember{
				NationalMajorCode: code,
				SchoolMajorName:   name,
				BaseMajorName: schoolMajorDirectoryBaseMajorName(
					name,
				),
			},
		)
	}
	return mergeSchoolMajorDirectoryMembers(
		[]SchoolMajorDirectoryMember{},
		members,
	), incomplete
}

func stripSchoolMajorDirectoryNonMemberParentheticals(
	value string,
) string {
	return schoolMajorDirectoryParentheticalPattern.ReplaceAllStringFunc(
		value,
		func(match string) string {
			inner := strings.TrimSpace(
				match[1 : len(match)-1],
			)
			segments := splitOnAny(inner, "；;，,")
			kept := []string{}
			for _, segment := range segments {
				segment = strings.TrimSpace(segment)
				if segment == "" ||
					containsAny(
						segment,
						schoolMajorDirectoryNonMemberMarkers,
					) {
					continue
				}
				kept = append(kept, segment)
			}
			if len(kept) == 0 {
				return ""
			}
			return "（" + strings.Join(kept, "，") + "）"
		},
	)
}

func splitSchoolMajorDirectoryTopLevel(value string) []string {
	result := []string{}
	current := strings.Builder{}
	depth := 0
	for _, character := range value {
		switch character {
		case '（', '(':
			depth++
		case '）', ')':
			if depth > 0 {
				depth--
			}
		}
		if depth == 0 && strings.ContainsRune(
			"、，,；;\n",
			character,
		) {
			if current.Len() > 0 {
				result = append(result, current.String())
				current.Reset()
			}
			continue
		}
		current.WriteRune(character)
	}
	if current.Len() > 0 {
		result = append(result, current.String())
	}
	return result
}

func splitOnAny(value string, separators string) []string {
	return strings.FieldsFunc(value, func(r rune) bool {
		return strings.ContainsRune(separators, r)
	})
}

func schoolMajorDirectoryBaseMajorName(value string) string {
	result := canonicalPlanCheckMajorName(value)
	for {
		next := strings.TrimSpace(
			schoolMajorDirectoryTrailingTypePattern.ReplaceAllString(
				result,
				"",
			),
		)
		if next == result {
			return next
		}
		result = next
	}
}

func mergeSchoolMajorDirectoryMembers(
	existing []SchoolMajorDirectoryMember,
	added []SchoolMajorDirectoryMember,
) []SchoolMajorDirectoryMember {
	result := append(
		[]SchoolMajorDirectoryMember(nil),
		existing...,
	)
	seen := map[string]bool{}
	for _, member := range result {
		seen[member.SchoolMajorName] = true
	}
	for _, member := range added {
		if member.SchoolMajorName == "" ||
			seen[member.SchoolMajorName] {
			continue
		}
		seen[member.SchoolMajorName] = true
		result = append(result, member)
	}
	return result
}

func schoolMajorDirectoryEvidenceForQuote(
	parsedText string,
	quote string,
	start int,
	end int,
) (SchoolMajorDirectoryEvidence, bool) {
	quote = strings.TrimSpace(quote)
	if quote == "" {
		return SchoolMajorDirectoryEvidence{}, false
	}
	if start >= 0 &&
		end <= len(parsedText) &&
		start < end &&
		parsedText[start:end] == quote {
		return SchoolMajorDirectoryEvidence{
			Quote:       quote,
			StartOffset: start,
			EndOffset:   end,
			QuoteSHA256: schoolMajorDirectorySHA256(quote),
		}, true
	}
	index := strings.Index(parsedText, quote)
	if index < 0 {
		return SchoolMajorDirectoryEvidence{}, false
	}
	return SchoolMajorDirectoryEvidence{
		Quote:       quote,
		StartOffset: index,
		EndOffset:   index + len(quote),
		QuoteSHA256: schoolMajorDirectorySHA256(quote),
	}, true
}

func mergeSchoolMajorDirectoryCandidates(
	candidates []SchoolMajorDirectoryCandidate,
	issues *[]SchoolMajorDirectoryIssue,
) []SchoolMajorDirectoryCandidate {
	result := []SchoolMajorDirectoryCandidate{}
	byKey := map[string]int{}
	byClassMembers := map[string]map[string]bool{}
	for _, candidate := range candidates {
		memberKey := schoolMajorDirectoryMemberKey(candidate.Members)
		key := candidate.NormalizedClassName + "\x00" + memberKey
		if index, exists := byKey[key]; exists {
			result[index].Complete = result[index].Complete &&
				candidate.Complete
			result[index].Evidence = mergeSchoolMajorDirectoryEvidence(
				result[index].Evidence,
				candidate.Evidence,
			)
			continue
		}
		if byClassMembers[candidate.NormalizedClassName] == nil {
			byClassMembers[candidate.NormalizedClassName] = map[string]bool{}
		}
		byClassMembers[candidate.NormalizedClassName][memberKey] = true
		byKey[key] = len(result)
		result = append(result, candidate)
	}
	for className, sets := range byClassMembers {
		if len(sets) <= 1 {
			continue
		}
		*issues = append(
			*issues,
			SchoolMajorDirectoryIssue{
				Code:      "DIRECTORY_CLASS_CONFLICT",
				Message:   "同一官方目录快照对同名类别给出不同成员",
				ClassName: className,
			},
		)
		for index := range result {
			if result[index].NormalizedClassName == className {
				result[index].Complete = false
			}
		}
	}
	sort.SliceStable(result, func(i, j int) bool {
		if result[i].NormalizedClassName !=
			result[j].NormalizedClassName {
			return result[i].NormalizedClassName <
				result[j].NormalizedClassName
		}
		return schoolMajorDirectoryMemberKey(result[i].Members) <
			schoolMajorDirectoryMemberKey(result[j].Members)
	})
	return result
}

func mergeSchoolMajorDirectoryEvidence(
	existing []SchoolMajorDirectoryEvidence,
	added []SchoolMajorDirectoryEvidence,
) []SchoolMajorDirectoryEvidence {
	result := append(
		[]SchoolMajorDirectoryEvidence(nil),
		existing...,
	)
	seen := map[string]bool{}
	for _, evidence := range result {
		seen[fmt.Sprintf(
			"%d:%d:%s",
			evidence.StartOffset,
			evidence.EndOffset,
			evidence.QuoteSHA256,
		)] = true
	}
	for _, evidence := range added {
		key := fmt.Sprintf(
			"%d:%d:%s",
			evidence.StartOffset,
			evidence.EndOffset,
			evidence.QuoteSHA256,
		)
		if seen[key] {
			continue
		}
		seen[key] = true
		result = append(result, evidence)
	}
	return result
}

func schoolMajorDirectoryMemberKey(
	members []SchoolMajorDirectoryMember,
) string {
	names := make([]string, 0, len(members))
	for _, member := range members {
		names = append(names, member.SchoolMajorName)
	}
	return strings.Join(names, "\x1f")
}

func anyIncompleteCandidate(
	candidates []SchoolMajorDirectoryCandidate,
) bool {
	for _, candidate := range candidates {
		if !candidate.Complete {
			return true
		}
	}
	return false
}

func containsAny(value string, markers []string) bool {
	for _, marker := range markers {
		if strings.Contains(value, marker) {
			return true
		}
	}
	return false
}

func hasDirectoryIssue(
	issues []SchoolMajorDirectoryIssue,
	code string,
) bool {
	for _, issue := range issues {
		if issue.Code == code {
			return true
		}
	}
	return false
}

func schoolMajorDirectorySHA256(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func validateSchoolMajorDirectoryModelCandidates(
	parsedText string,
	candidates []SchoolMajorDirectoryModelCandidate,
) SchoolMajorDirectoryParseResult {
	result := SchoolMajorDirectoryParseResult{
		ParserVersion:    schoolMajorDirectoryParserVersion,
		ExtractionMethod: SchoolMajorDirectoryMethodModelAssisted,
		Status:           SchoolMajorDirectoryStatusParsed,
		Candidates:       []SchoolMajorDirectoryCandidate{},
		Issues:           []SchoolMajorDirectoryIssue{},
	}
	for _, input := range candidates {
		className := strings.TrimSpace(input.ClassName)
		normalizedClass := canonicalPlanCheckMajorName(className)
		if normalizedClass == "" {
			result.Issues = append(
				result.Issues,
				SchoolMajorDirectoryIssue{
					Code:    "MODEL_CLASS_NAME_REQUIRED",
					Message: "模型候选缺少类别名称",
				},
			)
			continue
		}
		memberNames := []string{}
		seenMemberNames := map[string]bool{}
		for _, raw := range input.MemberMajorNames {
			name := canonicalPlanCheckMajorName(raw)
			if name != "" && !seenMemberNames[name] {
				seenMemberNames[name] = true
				memberNames = append(memberNames, name)
			}
		}
		if len(memberNames) == 0 {
			result.Issues = append(
				result.Issues,
				SchoolMajorDirectoryIssue{
					Code:      "MODEL_MEMBERS_REQUIRED",
					Message:   "模型候选缺少成员专业",
					ClassName: normalizedClass,
				},
			)
			continue
		}
		validEvidence := []SchoolMajorDirectoryEvidence{}
		rejected := false
		for _, evidence := range input.Evidence {
			quote := strings.TrimSpace(evidence.Quote)
			if quote == "" {
				continue
			}
			start, end := -1, -1
			hasStart := evidence.StartOffset != nil
			hasEnd := evidence.EndOffset != nil
			if hasStart != hasEnd {
				result.Issues = append(
					result.Issues,
					SchoolMajorDirectoryIssue{
						Code:      "MODEL_EVIDENCE_OFFSET_MISMATCH",
						Message:   "模型证据偏移必须同时提供起点和终点",
						ClassName: normalizedClass,
					},
				)
				rejected = true
				continue
			}
			if hasStart {
				start = *evidence.StartOffset
				end = *evidence.EndOffset
				if start < 0 ||
					end > len(parsedText) ||
					start >= end ||
					parsedText[start:end] != quote {
					result.Issues = append(
						result.Issues,
						SchoolMajorDirectoryIssue{
							Code:      "MODEL_EVIDENCE_OFFSET_MISMATCH",
							Message:   "模型证据偏移与已保存原文不一致",
							ClassName: normalizedClass,
						},
					)
					rejected = true
					continue
				}
			} else {
				index := strings.Index(parsedText, quote)
				if index < 0 {
					result.Issues = append(
						result.Issues,
						SchoolMajorDirectoryIssue{
							Code:      "MODEL_EVIDENCE_NOT_IN_SOURCE",
							Message:   "模型引用的原文不在已保存快照中",
							ClassName: normalizedClass,
						},
					)
					rejected = true
					continue
				}
				if strings.Contains(
					parsedText[index+len(quote):],
					quote,
				) {
					result.Issues = append(
						result.Issues,
						SchoolMajorDirectoryIssue{
							Code: "MODEL_EVIDENCE_AMBIGUOUS",
							Message: "模型证据在已保存原文中" +
								"出现多次，必须提供唯一定位偏移",
							ClassName: normalizedClass,
						},
					)
					rejected = true
					continue
				}
				start, end = index, index+len(quote)
			}
			validEvidence = append(
				validEvidence,
				SchoolMajorDirectoryEvidence{
					Quote:       quote,
					StartOffset: start,
					EndOffset:   end,
					QuoteSHA256: schoolMajorDirectorySHA256(quote),
				},
			)
		}
		if len(validEvidence) == 0 && !rejected {
			result.Issues = append(
				result.Issues,
				SchoolMajorDirectoryIssue{
					Code:      "MODEL_EVIDENCE_NOT_IN_SOURCE",
					Message:   "模型候选没有提供可验证的原文证据",
					ClassName: normalizedClass,
				},
			)
			rejected = true
		}
		if rejected {
			continue
		}
		combinedQuotes := ""
		for _, evidence := range validEvidence {
			combinedQuotes += evidence.Quote + "\n"
		}
		classFound := false
		for _, evidence := range validEvidence {
			if schoolMajorDirectoryEvidenceContainsToken(
				evidence.Quote,
				className,
				false,
			) {
				classFound = true
				break
			}
		}
		if !classFound {
			result.Issues = append(
				result.Issues,
				SchoolMajorDirectoryIssue{
					Code:      "MODEL_CLASS_NOT_IN_SOURCE",
					Message:   "模型类别名称未出现在原文证据中",
					ClassName: normalizedClass,
				},
			)
			continue
		}
		members := []SchoolMajorDirectoryMember{}
		memberRejected := false
		for _, name := range memberNames {
			found := false
			for _, evidence := range validEvidence {
				if schoolMajorDirectoryEvidenceContainsToken(
					evidence.Quote,
					name,
					true,
				) {
					found = true
					break
				}
			}
			if !found {
				result.Issues = append(
					result.Issues,
					SchoolMajorDirectoryIssue{
						Code:      "MODEL_MEMBER_NOT_IN_SOURCE",
						Message:   "模型补充的成员未出现在逐字证据中",
						ClassName: normalizedClass,
					},
				)
				memberRejected = true
				break
			}
			members = append(
				members,
				SchoolMajorDirectoryMember{
					SchoolMajorName: name,
					BaseMajorName: schoolMajorDirectoryBaseMajorName(
						name,
					),
				},
			)
		}
		if memberRejected {
			continue
		}
		complete := input.Complete
		if !complete || strings.Contains(combinedQuotes, "等") {
			complete = false
			result.Issues = append(
				result.Issues,
				SchoolMajorDirectoryIssue{
					Code:      "MODEL_CANDIDATE_INCOMPLETE",
					Message:   "模型候选未证明成员列表完整",
					ClassName: normalizedClass,
				},
			)
		} else {
			deterministicMembers, deterministicComplete :=
				schoolMajorDirectoryDeterministicEvidenceMembers(
					combinedQuotes,
				)
			switch {
			case !deterministicComplete:
				complete = false
				result.Issues = append(
					result.Issues,
					SchoolMajorDirectoryIssue{
						Code: "MODEL_COMPLETE_LIST_UNVERIFIED",
						Message: "模型声称成员完整，" +
							"但原文证据不能通过确定性完整列表校验",
						ClassName: normalizedClass,
					},
				)
			case !sameSchoolMajorDirectoryMembers(
				deterministicMembers,
				members,
			):
				complete = false
				result.Issues = append(
					result.Issues,
					SchoolMajorDirectoryIssue{
						Code:      "MODEL_COMPLETE_LIST_MISMATCH",
						Message:   "模型成员列表与原文证据中的完整列表不一致",
						ClassName: normalizedClass,
					},
				)
			}
		}
		result.Candidates = append(
			result.Candidates,
			SchoolMajorDirectoryCandidate{
				ClassName:           className,
				NormalizedClassName: normalizedClass,
				Complete:            complete,
				Members:             members,
				Evidence:            validEvidence,
				ExtractionMethod:    SchoolMajorDirectoryMethodModelAssisted,
			},
		)
	}
	result.Candidates = mergeSchoolMajorDirectoryCandidates(
		result.Candidates,
		&result.Issues,
	)
	if len(result.Candidates) == 0 {
		result.Status = SchoolMajorDirectoryStatusFailed
	} else if len(result.Issues) > 0 ||
		anyIncompleteCandidate(result.Candidates) {
		result.Status = SchoolMajorDirectoryStatusNeedsReview
	}
	return result
}

func schoolMajorDirectoryEvidenceContainsToken(
	quote string,
	token string,
	requireMemberBoundary bool,
) bool {
	compactQuote := compactSchoolMajorDirectoryText(quote)
	compactToken := compactSchoolMajorDirectoryText(token)
	if compactQuote == "" || compactToken == "" {
		return false
	}
	if !requireMemberBoundary {
		return strings.Contains(compactQuote, compactToken)
	}
	pattern := regexp.MustCompile(
		`(?:^|[\s：:,，、;；|（(【\[]|包含|包括|含)` +
			regexp.QuoteMeta(compactToken) +
			`(?:$|[\s：:,，、;；|）)】\]]|等)`,
	)
	return pattern.MatchString(compactQuote)
}

func schoolMajorDirectoryDeterministicEvidenceMembers(
	quote string,
) ([]SchoolMajorDirectoryMember, bool) {
	segments := []string{}
	for _, line := range strings.Split(quote, "\n") {
		if strings.TrimSpace(line) == "" {
			continue
		}
		if strings.Contains(line, "|") {
			parts := strings.Split(line, "|")
			memberSegment := strings.TrimSpace(
				parts[len(parts)-1],
			)
			if memberSegment != "" &&
				!schoolMajorDirectoryHeaderMatches(
					memberSegment,
					schoolMajorDirectoryMemberHeaderPatterns,
				) {
				segments = append(segments, memberSegment)
			}
		}
	}
	for _, match := range schoolMajorDirectoryEvidenceListPattern.
		FindAllStringSubmatch(quote, -1) {
		if len(match) > 1 {
			segments = append(segments, match[1])
		}
	}
	members := []SchoolMajorDirectoryMember{}
	found := false
	complete := true
	for _, segment := range segments {
		parsed, incomplete := parseSchoolMajorDirectoryMembers(segment)
		if len(parsed) == 0 {
			continue
		}
		found = true
		complete = complete && !incomplete
		members = mergeSchoolMajorDirectoryMembers(members, parsed)
	}
	return members, found && complete && len(members) > 0
}

func sameSchoolMajorDirectoryMembers(
	left []SchoolMajorDirectoryMember,
	right []SchoolMajorDirectoryMember,
) bool {
	if len(left) != len(right) {
		return false
	}
	leftNames := make([]string, 0, len(left))
	for _, member := range left {
		leftNames = append(leftNames, member.SchoolMajorName)
	}
	rightNames := make([]string, 0, len(right))
	for _, member := range right {
		rightNames = append(rightNames, member.SchoolMajorName)
	}
	sort.Strings(leftNames)
	sort.Strings(rightNames)
	for index := range leftNames {
		if leftNames[index] != rightNames[index] {
			return false
		}
	}
	return true
}

func compactSchoolMajorDirectoryText(value string) string {
	replacer := strings.NewReplacer(
		" ", "",
		"\n", "",
		"\r", "",
		"\t", "",
		"（", "(",
		"）", ")",
	)
	return replacer.Replace(value)
}
