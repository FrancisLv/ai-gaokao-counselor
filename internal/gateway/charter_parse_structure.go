package gateway

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"
)

const (
	ParsedStructureSchemaVersion             = "parsed-structure-v1"
	CharterParseQualityPolicyVersion         = "charter-parse-quality-v1"
	CharterBlockHeading                      = "HEADING"
	CharterBlockParagraph                    = "PARAGRAPH"
	CharterBlockListItem                     = "LIST_ITEM"
	CharterBlockTableRow                     = "TABLE_ROW"
	CharterParseQualityPass                  = "PASS"
	CharterParseQualityWarning               = "WARNING"
	CharterParseQualityBlocked               = "BLOCKED"
	CharterDiagnosticTableRelationLost       = "TABLE_RELATION_LOST"
	CharterDiagnosticEmptyBody               = "EMPTY_BODY"
	CharterDiagnosticBodyLengthAbnormal      = "BODY_LENGTH_ABNORMAL"
	CharterDiagnosticArticleSequenceBroken   = "ARTICLE_NUMBER_SEQUENCE_BROKEN"
	CharterDiagnosticPDFHeaderRepeated       = "PDF_PAGE_HEADER_REPEATED"
	CharterDiagnosticPDFFooterRepeated       = "PDF_PAGE_FOOTER_REPEATED"
	CharterDiagnosticTOCDetected             = "TOC_DETECTED"
	CharterDiagnosticDuplicateTOC            = "DUPLICATE_TOC"
	CharterDiagnosticHTMLContentRootInferred = "HTML_CONTENT_ROOT_INFERRED"

	charterMinimumBodyRunes = 20
	charterMaximumBodyRunes = 2_000_000
)

var charterArticleNumberPattern = regexp.MustCompile(
	`(?m)^[ \t]*第([一二三四五六七八九十百千零〇两0-9]+)条`,
)

var charterChapterHeadingPattern = regexp.MustCompile(
	`^[ \t]*(第[一二三四五六七八九十百千零〇两0-9]+章[^\r\n]*)$`,
)

var charterArticleHeadingPattern = regexp.MustCompile(
	`(?m)^[ \t]*(第[一二三四五六七八九十百千零〇两0-9]+条)`,
)

var charterAppendixHeadingPattern = regexp.MustCompile(
	`^[ \t]*((?:附件|附表)(?:[一二三四五六七八九十百千万0-9]+)?[：:]?)[ \t]*(.*)$`,
)

type CharterParsedStructure struct {
	SchemaVersion        string                      `json:"schema_version"`
	Format               string                      `json:"format"`
	Parser               CharterParserIdentity       `json:"parser"`
	QualityPolicyVersion string                      `json:"quality_policy_version"`
	CanonicalText        string                      `json:"-"`
	CanonicalTextSHA256  string                      `json:"canonical_text_sha256"`
	Blocks               []CharterStructureBlock     `json:"blocks"`
	Furniture            []CharterStructureFurniture `json:"furniture"`
	Diagnostics          []CharterParseDiagnostic    `json:"diagnostics"`
	QualityStatus        string                      `json:"quality_status"`
}

type CharterParsedArtifacts struct {
	Text            string                  `json:"text"`
	TextSHA256      string                  `json:"text_sha256"`
	Structure       *CharterParsedStructure `json:"structure"`
	StructureSHA256 string                  `json:"structure_sha256"`
}

type CharterParserIdentity struct {
	Name    string `json:"name"`
	Version string `json:"version"`
}

type CharterStructureBlock struct {
	BlockID      string              `json:"block_id"`
	Ordinal      int                 `json:"ordinal"`
	Kind         string              `json:"kind"`
	Role         string              `json:"role"`
	SectionPath  []string            `json:"section_path"`
	ArticleLabel string              `json:"article_label"`
	Text         string              `json:"text"`
	StartUTF8    int                 `json:"start_utf8"`
	EndUTF8      int                 `json:"end_utf8"`
	TextSHA256   string              `json:"text_sha256"`
	List         *CharterBlockList   `json:"list,omitempty"`
	Table        *CharterBlockTable  `json:"table,omitempty"`
	Locator      CharterBlockLocator `json:"locator"`
}

type CharterBlockList struct {
	ListID    string `json:"list_id"`
	ItemIndex int    `json:"item_index"`
	Depth     int    `json:"depth"`
	Marker    string `json:"marker"`
}

type CharterBlockTable struct {
	TableID  string             `json:"table_id"`
	RowIndex int                `json:"row_index"`
	Header   bool               `json:"header"`
	Cells    []CharterTableCell `json:"cells"`
}

type CharterTableCell struct {
	ColumnIndex int    `json:"column_index"`
	RowSpan     int    `json:"row_span"`
	ColumnSpan  int    `json:"column_span"`
	Text        string `json:"text"`
	StartUTF8   int    `json:"start_utf8"`
	EndUTF8     int    `json:"end_utf8"`
}

type CharterBlockLocator struct {
	Page     int     `json:"page,omitempty"`
	X        float64 `json:"x,omitempty"`
	Y        float64 `json:"y,omitempty"`
	FontSize float64 `json:"font_size,omitempty"`
}

type CharterStructureFurniture struct {
	Kind       string                `json:"kind"`
	Text       string                `json:"text"`
	TextSHA256 string                `json:"text_sha256"`
	Pages      []int                 `json:"pages"`
	Locators   []CharterBlockLocator `json:"locators"`
}

type CharterParseDiagnostic struct {
	DiagnosticID  string                `json:"diagnostic_id"`
	Code          string                `json:"code"`
	Severity      string                `json:"severity"`
	PolicyVersion string                `json:"policy_version"`
	Details       map[string]any        `json:"details"`
	Locators      []CharterBlockLocator `json:"locators"`
	Quote         string                `json:"quote"`
	StartUTF8     int                   `json:"start_utf8"`
	EndUTF8       int                   `json:"end_utf8"`
}

func buildCharterStructure(
	format string,
	parser CharterParserIdentity,
	blocks []CharterStructureBlock,
	furniture []CharterStructureFurniture,
	diagnostics []CharterParseDiagnostic,
) *CharterParsedStructure {
	if len(blocks) == 0 {
		diagnostics = append(diagnostics, newCharterParseDiagnostic(
			CharterDiagnosticEmptyBody,
			"BLOCKER",
			map[string]any{"reason": "NO_BODY_BLOCKS"},
			nil,
			"",
		))
	}
	annotateCharterStructureBlocks(blocks)
	texts := make([]string, 0, len(blocks))
	for _, block := range blocks {
		texts = append(texts, block.Text)
	}
	canonicalText := strings.Join(texts, "\n")
	if canonicalText != "" {
		bodyRunes := utf8.RuneCountInString(canonicalText)
		if bodyRunes < charterMinimumBodyRunes ||
			bodyRunes > charterMaximumBodyRunes {
			bound := "TOO_SHORT"
			threshold := charterMinimumBodyRunes
			if bodyRunes > charterMaximumBodyRunes {
				bound = "TOO_LONG"
				threshold = charterMaximumBodyRunes
			}
			diagnostics = append(diagnostics, newCharterParseDiagnostic(
				CharterDiagnosticBodyLengthAbnormal,
				"WARNING",
				map[string]any{
					"bound":     bound,
					"actual":    bodyRunes,
					"threshold": threshold,
				},
				nil,
				"",
			))
		}
		previous := 0
		for _, match := range charterArticleNumberPattern.FindAllStringSubmatchIndex(
			canonicalText,
			-1,
		) {
			current, ok := charterArticleNumber(
				canonicalText[match[2]:match[3]],
			)
			if !ok {
				continue
			}
			reason := ""
			switch {
			case previous > 0 && current == previous:
				reason = "DUPLICATE"
			case previous > 0 && current < previous:
				reason = "BACKWARD"
			case previous > 0 && current > previous+1:
				reason = "MISSING"
			}
			if reason != "" {
				diagnostics = append(diagnostics, newCharterParseDiagnostic(
					CharterDiagnosticArticleSequenceBroken,
					"WARNING",
					map[string]any{
						"reason":           reason,
						"previous_article": previous,
						"current_article":  current,
					},
					nil,
					canonicalText[match[0]:match[1]],
				))
			}
			previous = current
		}
	}
	offset := 0
	for index := range blocks {
		if index > 0 {
			offset++
		}
		blocks[index].Ordinal = index
		if blocks[index].Role == "" {
			blocks[index].Role = "BODY"
		}
		blocks[index].StartUTF8 = offset
		blocks[index].EndUTF8 = offset + len([]byte(blocks[index].Text))
		blocks[index].TextSHA256 = charterTextSHA256(blocks[index].Text)
		blocks[index].BlockID = fmt.Sprintf(
			"pblk_%s",
			charterTextSHA256(fmt.Sprintf(
				"%s\x00%d\x00%s\x00%d\x00%s",
				format,
				index,
				blocks[index].Kind,
				blocks[index].StartUTF8,
				blocks[index].TextSHA256,
			))[:24],
		)
		offset = blocks[index].EndUTF8
	}
	annotateCharterTableCells(blocks)
	qualityStatus := CharterParseQualityPass
	for _, diagnostic := range diagnostics {
		switch diagnostic.Severity {
		case "BLOCKER":
			qualityStatus = CharterParseQualityBlocked
		case "WARNING":
			if qualityStatus != CharterParseQualityBlocked {
				qualityStatus = CharterParseQualityWarning
			}
		}
	}
	return &CharterParsedStructure{
		SchemaVersion:        ParsedStructureSchemaVersion,
		Format:               format,
		Parser:               parser,
		QualityPolicyVersion: CharterParseQualityPolicyVersion,
		CanonicalText:        canonicalText,
		CanonicalTextSHA256:  charterTextSHA256(canonicalText),
		Blocks:               blocks,
		Furniture:            furniture,
		Diagnostics:          diagnostics,
		QualityStatus:        qualityStatus,
	}
}

func annotateCharterStructureBlocks(blocks []CharterStructureBlock) {
	hasExplicitArticles := false
	for index := range blocks {
		if charterArticleHeadingPattern.MatchString(
			strings.TrimSpace(blocks[index].Text),
		) {
			hasExplicitArticles = true
			break
		}
	}
	if !hasExplicitArticles &&
		charterUsesConventionalNumbering(blocks) {
		annotateConventionalNumberedBlocks(blocks)
		return
	}

	sectionPath := []string{}
	articleLabel := ""
	hasArticles := false
	inAppendix := false
	for _, block := range blocks {
		if block.Kind != CharterBlockHeading &&
			charterArticleHeadingPattern.MatchString(
				strings.TrimSpace(block.Text),
			) {
			hasArticles = true
			break
		}
	}
	for index := range blocks {
		block := &blocks[index]
		text := strings.TrimSpace(block.Text)
		if text == "" {
			continue
		}
		appendixLabel, isAppendix := charterAppendixHeading(text)
		if isAppendix {
			inAppendix = true
			articleLabel = ""
			sectionPath = []string{appendixLabel}
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			block.Role = "CONTEXT"
			continue
		}
		if block.Kind == CharterBlockHeading {
			if match := charterChapterHeadingPattern.FindStringSubmatch(text); match != nil {
				sectionPath = []string{match[1]}
				articleLabel = ""
				inAppendix = false
				block.SectionPath = append([]string(nil), sectionPath...)
				block.ArticleLabel = ""
				block.Role = "CONTEXT"
				continue
			}
			if match := charterArticleHeadingPattern.FindStringSubmatch(text); match != nil {
				articleLabel = charterArticleSectionLabel(
					text,
					match[1],
				)
				inAppendix = false
				block.SectionPath = append(
					append([]string(nil), sectionPath...),
					articleLabel,
				)
				block.ArticleLabel = articleLabel
				block.Role = "CONTEXT"
				continue
			}
			sectionPath = append(sectionPath, text)
			articleLabel = ""
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			block.Role = "CONTEXT"
			continue
		}
		if match := charterChapterHeadingPattern.FindStringSubmatch(text); match != nil {
			sectionPath = []string{match[1]}
			articleLabel = ""
			inAppendix = false
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			block.Role = "CONTEXT"
			continue
		}
		matches := charterArticleHeadingPattern.FindStringSubmatchIndex(text)
		if len(matches) > 0 && matches[0] == 0 {
			label := text[matches[2]:matches[3]]
			remainder := strings.TrimSpace(text[matches[1]:])
			articleLabel = label
			isHeadingOnly := remainder == ""
			if remainder != "" &&
				charterLooksLikeArticleTitle(remainder) {
				articleLabel = charterArticleSectionLabel(text, label)
				isHeadingOnly = true
			}
			inAppendix = false
			block.SectionPath = append(
				append([]string(nil), sectionPath...),
				articleLabel,
			)
			block.ArticleLabel = articleLabel
			if isHeadingOnly {
				block.Role = "CONTEXT"
			} else {
				block.Role = "BODY"
			}
			continue
		}
		if articleLabel == "" && hasArticles && !inAppendix {
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			block.Role = "CONTEXT"
			continue
		}
		block.SectionPath = append([]string(nil), sectionPath...)
		if articleLabel != "" {
			block.SectionPath = append(
				block.SectionPath,
				articleLabel,
			)
		}
		block.ArticleLabel = articleLabel
		block.Role = "BODY"
	}
}

func charterUsesConventionalNumbering(
	blocks []CharterStructureBlock,
) bool {
	hasSection := false
	hasArticle := false
	for index := range blocks {
		text := strings.TrimSpace(blocks[index].Text)
		marker, ok := parseCharterNumberedMarker(text)
		if ok &&
			marker.style == charterNumberStyleChinese &&
			marker.remainder != "" {
			hasSection = true
		}
		if ok && marker.style == charterNumberStyleArabic {
			hasArticle = true
		}
		if hasSection && hasArticle {
			return true
		}
	}
	return false
}

func annotateConventionalNumberedBlocks(
	blocks []CharterStructureBlock,
) {
	sectionPath := []string{}
	subsectionPath := []string{}
	articleLabel := ""
	inAppendix := false

	for index := range blocks {
		block := &blocks[index]
		text := strings.TrimSpace(block.Text)
		if text == "" {
			continue
		}
		if appendixLabel, isAppendix := charterAppendixHeading(
			text,
		); isAppendix {
			inAppendix = true
			sectionPath = []string{appendixLabel}
			subsectionPath = nil
			articleLabel = ""
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			block.Role = "CONTEXT"
			continue
		}
		if inAppendix {
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			if block.Role == "" {
				block.Role = "BODY"
			}
			continue
		}
		marker, hasMarker := parseCharterNumberedMarker(text)
		if hasMarker && marker.style == charterNumberStyleChinese {
			sectionPath = []string{
				charterConventionalSectionLabel(text, marker),
			}
			subsectionPath = nil
			articleLabel = ""
			block.SectionPath = append([]string(nil), sectionPath...)
			block.ArticleLabel = ""
			block.Role = charterConventionalSectionRole(
				blocks,
				index,
				marker.remainder,
			)
			continue
		}
		if hasMarker &&
			marker.style == charterNumberStyleParenChinese &&
			charterConventionalParenthesizedSubsection(
				blocks,
				index,
				marker,
				articleLabel,
			) {
			subsectionPath = []string{
				charterConventionalSectionLabel(text, marker),
			}
			articleLabel = ""
			block.SectionPath = append(
				append([]string(nil), sectionPath...),
				subsectionPath...,
			)
			block.ArticleLabel = ""
			block.Role = charterConventionalSectionRole(
				blocks,
				index,
				marker.remainder,
			)
			continue
		}
		if hasMarker && marker.style == charterNumberStyleArabic {
			articleLabel = charterConventionalArticleLabel(
				marker.marker,
				marker.remainder,
			)
			block.SectionPath = append(
				append(
					append([]string(nil), sectionPath...),
					subsectionPath...,
				),
				articleLabel,
			)
			block.ArticleLabel = articleLabel
			block.Role = "BODY"
			continue
		}
		block.SectionPath = append(
			append([]string(nil), sectionPath...),
			subsectionPath...,
		)
		if articleLabel != "" {
			block.SectionPath = append(
				block.SectionPath,
				articleLabel,
			)
		}
		block.ArticleLabel = articleLabel
		block.Role = "BODY"
	}
}

func charterConventionalSectionLabel(
	text string,
	marker charterNumberedMarker,
) string {
	trimmed := strings.TrimSpace(text)
	remainder := strings.TrimSpace(marker.remainder)
	if colon := strings.IndexAny(remainder, "：:"); colon >= 0 {
		heading := strings.TrimSpace(remainder[:colon])
		if heading != "" {
			return strings.TrimSpace(marker.marker + heading)
		}
	}
	return trimmed
}

func charterConventionalParenthesizedSubsection(
	blocks []CharterStructureBlock,
	index int,
	marker charterNumberedMarker,
	articleLabel string,
) bool {
	if marker.style != charterNumberStyleParenChinese ||
		strings.TrimSpace(marker.remainder) == "" {
		return false
	}
	if strings.TrimSpace(articleLabel) == "" {
		return true
	}
	if !charterLooksLikeArticleTitle(marker.remainder) {
		return false
	}
	for nextIndex := index + 1; nextIndex < len(blocks); nextIndex++ {
		next := strings.TrimSpace(blocks[nextIndex].Text)
		if next == "" {
			continue
		}
		nextMarker, ok := parseCharterNumberedMarker(next)
		return ok &&
			nextMarker.style == charterNumberStyleArabic &&
			nextMarker.ordinal == 1
	}
	return false
}

func charterConventionalSectionRole(
	blocks []CharterStructureBlock,
	index int,
	remainder string,
) string {
	trimmed := strings.TrimSpace(remainder)
	if trimmed == "" {
		return "CONTEXT"
	}
	if colon := strings.IndexAny(trimmed, "：:"); colon >= 0 &&
		strings.TrimSpace(trimmed[colon+1:]) != "" {
		return "BODY"
	}
	if len([]rune(trimmed)) > 32 ||
		strings.ContainsAny(trimmed, "。；;！？!?") {
		return "BODY"
	}
	for nextIndex := index + 1; nextIndex < len(blocks); nextIndex++ {
		next := strings.TrimSpace(blocks[nextIndex].Text)
		if next == "" {
			continue
		}
		marker, ok := parseCharterNumberedMarker(next)
		if ok && marker.style == charterNumberStyleChinese {
			return "BODY"
		}
		return "CONTEXT"
	}
	return "BODY"
}

func charterConventionalArticleLabel(
	marker string,
	remainder string,
) string {
	marker = strings.TrimSpace(marker)
	trimmed := strings.TrimSpace(remainder)
	if trimmed == "" ||
		!charterLooksLikeArticleTitle(trimmed) ||
		strings.ContainsAny(trimmed, "：:") {
		return marker
	}
	return marker + " " + trimmed
}

func charterArticleSectionLabel(text string, label string) string {
	trimmed := strings.TrimSpace(text)
	remainder := strings.TrimSpace(
		strings.TrimPrefix(trimmed, label),
	)
	if remainder == "" ||
		!charterLooksLikeArticleTitle(remainder) {
		return label
	}
	return label + " " + remainder
}

func charterLooksLikeArticleTitle(remainder string) bool {
	if len([]rune(strings.TrimSpace(remainder))) > 32 {
		return false
	}
	return !strings.ContainsAny(remainder, "。；;！？!?")
}

func charterAppendixHeading(value string) (string, bool) {
	text := strings.TrimSpace(value)
	match := charterAppendixHeadingPattern.FindStringSubmatch(text)
	if match == nil {
		return "", false
	}
	label := strings.TrimSpace(match[1])
	remainder := strings.TrimSpace(match[2])
	if remainder != "" {
		if label == "附件" || label == "附表" {
			return remainder, true
		}
		label += " " + remainder
	}
	return label, true
}

func annotateCharterTableCells(blocks []CharterStructureBlock) {
	for index := range blocks {
		table := blocks[index].Table
		if table == nil {
			continue
		}
		cursor := 0
		for cellIndex := range table.Cells {
			cell := &table.Cells[cellIndex]
			if cell.Text == "" {
				continue
			}
			relative := strings.Index(blocks[index].Text[cursor:], cell.Text)
			if relative < 0 {
				continue
			}
			cell.StartUTF8 = cursor + relative
			cell.EndUTF8 = cell.StartUTF8 + len([]byte(cell.Text))
			cursor = cell.EndUTF8
		}
	}
}

func charterArticleNumber(value string) (int, bool) {
	if number, err := strconv.Atoi(value); err == nil {
		return number, number > 0
	}
	digits := map[rune]int{
		'零': 0, '〇': 0,
		'一': 1, '二': 2, '两': 2, '三': 3, '四': 4,
		'五': 5, '六': 6, '七': 7, '八': 8, '九': 9,
	}
	total := 0
	current := 0
	for _, character := range value {
		switch character {
		case '十':
			if current == 0 {
				current = 1
			}
			total += current * 10
			current = 0
		case '百':
			if current == 0 {
				current = 1
			}
			total += current * 100
			current = 0
		case '千':
			if current == 0 {
				current = 1
			}
			total += current * 1000
			current = 0
		default:
			digit, ok := digits[character]
			if !ok {
				return 0, false
			}
			current = digit
		}
	}
	total += current
	return total, total > 0
}

func charterTextSHA256(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

func charterStructureArtifact(
	structure *CharterParsedStructure,
) ([]byte, string, error) {
	payload, err := json.Marshal(structure)
	if err != nil {
		return nil, "", err
	}
	return payload, charterTextSHA256(string(payload)), nil
}

func normalizeCharterBlockText(value string) string {
	return strings.Join(strings.Fields(value), " ")
}
