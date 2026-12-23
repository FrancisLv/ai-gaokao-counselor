package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math"
	"regexp"
	"sort"
	"strings"
	"unicode"
	"unicode/utf8"

	"github.com/ledongthuc/pdf"
	"golang.org/x/net/html"
)

type CharterParseResult struct {
	Text       string
	OCRPending bool
	Metadata   CharterDocumentMetadataHints
	Structure  *CharterParsedStructure
}

type CharterDocumentMetadataHints struct {
	Title           string
	SchoolName      string
	SchoolID        string
	EnrollmentCode  string
	ApplicationYear int
	SourceURI       string
}

type CharterTextParser interface {
	Parse(
		context.Context,
		string,
		string,
		[]byte,
	) (CharterParseResult, error)
}

type DefaultCharterTextParser struct{}

func (DefaultCharterTextParser) Parse(
	_ context.Context,
	fileName string,
	mediaType string,
	content []byte,
) (CharterParseResult, error) {
	switch strings.ToLower(filepathExtension(fileName)) {
	case ".pdf":
		return parseCharterPDF(content)
	case ".html", ".htm":
		return parseCharterHTML(content)
	case ".json":
		return parseCharterJSON(content)
	case ".txt":
		return charterParseStructuredText(string(content), "TXT"), nil
	}
	switch strings.ToLower(mediaType) {
	case "application/pdf":
		return parseCharterPDF(content)
	case "text/html", "application/xhtml+xml":
		return parseCharterHTML(content)
	case "application/json":
		return parseCharterJSON(content)
	case "text/plain":
		return charterParseStructuredText(string(content), "TXT"), nil
	default:
		return CharterParseResult{}, fmt.Errorf("UNSUPPORTED_FILE_TYPE")
	}
}

func parseCharterPDF(content []byte) (CharterParseResult, error) {
	reader, err := pdf.NewReader(bytes.NewReader(content), int64(len(content)))
	if err != nil {
		return CharterParseResult{}, fmt.Errorf("PDF_PARSE_FAILED: %w", err)
	}
	lines := []charterPDFLine{}
	hasTextLayer := false
	for pageNumber := 1; pageNumber <= reader.NumPage(); pageNumber++ {
		content, err := safeCharterPDFPageContent(reader.Page(pageNumber))
		if err != nil {
			return CharterParseResult{}, fmt.Errorf("PDF_TEXT_FAILED: %w", err)
		}
		if len(content.Text) > 0 {
			hasTextLayer = true
		}
		lines = append(lines, charterPDFPageLines(pageNumber, content.Text)...)
	}
	blocks, furniture, diagnostics := charterPDFBodyAndFurniture(lines)
	structure := buildCharterStructure(
		"PDF",
		CharterParserIdentity{Name: "charter-pdf", Version: "6"},
		blocks,
		furniture,
		diagnostics,
	)
	if !hasTextLayer {
		return CharterParseResult{OCRPending: true}, nil
	}
	return CharterParseResult{
		Text:      structure.CanonicalText,
		Metadata:  charterTextMetadataHints(structure.CanonicalText),
		Structure: structure,
	}, nil
}

type charterPDFTextRun struct {
	text     string
	x        float64
	y        float64
	width    float64
	fontSize float64
}

type charterPDFLine struct {
	page     int
	text     string
	x        float64
	y        float64
	endX     float64
	fontSize float64
}

func safeCharterPDFPageContent(page pdf.Page) (
	content pdf.Content,
	err error,
) {
	defer func() {
		if recovered := recover(); recovered != nil {
			err = fmt.Errorf("%v", recovered)
		}
	}()
	return page.Content(), nil
}

func charterPDFPageLines(
	pageNumber int,
	runs []pdf.Text,
) []charterPDFLine {
	ordered := make([]charterPDFTextRun, 0, len(runs))
	for _, run := range runs {
		text := normalizeCharterBlockText(run.S)
		if text == "" {
			continue
		}
		ordered = append(ordered, charterPDFTextRun{
			text:     text,
			x:        run.X,
			y:        run.Y,
			width:    run.W,
			fontSize: run.FontSize,
		})
	}
	sort.SliceStable(ordered, func(left, right int) bool {
		if math.Abs(ordered[left].y-ordered[right].y) > 0.5 {
			return ordered[left].y > ordered[right].y
		}
		if ordered[left].x != ordered[right].x {
			return ordered[left].x < ordered[right].x
		}
		return ordered[left].text < ordered[right].text
	})
	lines := []charterPDFLine{}
	for _, run := range ordered {
		tolerance := math.Max(3, run.fontSize*0.4)
		if len(lines) > 0 &&
			math.Abs(lines[len(lines)-1].y-run.y) <= tolerance {
			line := &lines[len(lines)-1]
			separator := ""
			if run.x > line.endX+math.Max(2, run.fontSize*0.35) {
				separator = " "
			}
			line.text = normalizeCharterBlockText(
				line.text + separator + run.text,
			)
			line.x = math.Min(line.x, run.x)
			line.y = (line.y + run.y) / 2
			line.endX = math.Max(line.endX, run.x+run.width)
			if run.fontSize > 0 {
				line.fontSize = run.fontSize
			}
			continue
		}
		lines = append(lines, charterPDFLine{
			page:     pageNumber,
			text:     run.text,
			x:        run.x,
			y:        run.y,
			endX:     run.x + run.width,
			fontSize: run.fontSize,
		})
	}
	sort.SliceStable(lines, func(left, right int) bool {
		if lines[left].y != lines[right].y {
			return lines[left].y > lines[right].y
		}
		return lines[left].x < lines[right].x
	})
	return lines
}

func charterPDFBodyAndFurniture(
	lines []charterPDFLine,
) (
	[]CharterStructureBlock,
	[]CharterStructureFurniture,
	[]CharterParseDiagnostic,
) {
	removed := make([]bool, len(lines))
	lineIndexesByText := map[string][]int{}
	for index, line := range lines {
		if line.y >= 740 || line.y <= 60 {
			lineIndexesByText[line.text] = append(
				lineIndexesByText[line.text],
				index,
			)
		}
	}
	repeatedTexts := []string{}
	for text, indexes := range lineIndexesByText {
		pages := map[int]bool{}
		for _, index := range indexes {
			pages[lines[index].page] = true
		}
		if len(pages) >= 2 {
			repeatedTexts = append(repeatedTexts, text)
		}
	}
	sort.Strings(repeatedTexts)
	furniture := []CharterStructureFurniture{}
	diagnostics := []CharterParseDiagnostic{}
	for _, text := range repeatedTexts {
		indexes := lineIndexesByText[text]
		kind := "PAGE_HEADER"
		code := CharterDiagnosticPDFHeaderRepeated
		if lines[indexes[0]].y <= 60 {
			kind = "PAGE_FOOTER"
			code = CharterDiagnosticPDFFooterRepeated
		}
		pages := []int{}
		locators := []CharterBlockLocator{}
		for _, index := range indexes {
			removed[index] = true
			line := lines[index]
			if len(pages) == 0 || pages[len(pages)-1] != line.page {
				pages = append(pages, line.page)
			}
			locators = append(locators, charterPDFLocator(line))
		}
		furniture = append(furniture, CharterStructureFurniture{
			Kind:       kind,
			Text:       text,
			TextSHA256: charterTextSHA256(text),
			Pages:      pages,
			Locators:   locators,
		})
		diagnostics = append(diagnostics, newCharterParseDiagnostic(
			code,
			"INFO",
			map[string]any{
				"page_count": len(pages),
				"pages":      pages,
			},
			locators,
			text,
		))
	}

	tocIndexes := []int{}
	inTOC := false
	tocRegionCount := 0
	for index, line := range lines {
		if removed[index] {
			continue
		}
		switch {
		case line.text == "目录" || line.text == "目次" ||
			line.text == "Contents":
			inTOC = true
			tocRegionCount++
		case inTOC && !strings.Contains(line.text, ".."):
			inTOC = false
		}
		if inTOC {
			removed[index] = true
			tocIndexes = append(tocIndexes, index)
		}
	}
	if len(tocIndexes) > 0 {
		texts := []string{}
		locators := []CharterBlockLocator{}
		pages := []int{}
		for _, index := range tocIndexes {
			line := lines[index]
			texts = append(texts, line.text)
			locators = append(locators, charterPDFLocator(line))
			if len(pages) == 0 || pages[len(pages)-1] != line.page {
				pages = append(pages, line.page)
			}
		}
		text := strings.Join(texts, " | ")
		furniture = append(furniture, CharterStructureFurniture{
			Kind:       "TOC",
			Text:       text,
			TextSHA256: charterTextSHA256(text),
			Pages:      pages,
			Locators:   locators,
		})
		diagnostics = append(diagnostics, newCharterParseDiagnostic(
			CharterDiagnosticTOCDetected,
			"INFO",
			map[string]any{"pages": pages},
			locators,
			text,
		))
		if tocRegionCount > 1 {
			diagnostics = append(diagnostics, newCharterParseDiagnostic(
				CharterDiagnosticDuplicateTOC,
				"WARNING",
				map[string]any{"region_count": tocRegionCount},
				locators,
				text,
			))
		}
	}

	blocks := make([]CharterStructureBlock, 0, len(lines))
	for index, line := range lines {
		if removed[index] {
			continue
		}
		blocks = append(blocks, CharterStructureBlock{
			Kind:    CharterBlockParagraph,
			Text:    line.text,
			Locator: charterPDFLocator(line),
		})
	}
	return blocks, furniture, diagnostics
}

func charterPDFLocator(line charterPDFLine) CharterBlockLocator {
	return CharterBlockLocator{
		Page:     line.page,
		X:        line.x,
		Y:        line.y,
		FontSize: line.fontSize,
	}
}

func parseCharterHTML(content []byte) (CharterParseResult, error) {
	document, err := html.Parse(bytes.NewReader(content))
	if err != nil {
		return CharterParseResult{}, fmt.Errorf("HTML_PARSE_FAILED: %w", err)
	}
	blocks := []CharterStructureBlock{}
	furniture := []CharterStructureFurniture{}
	diagnostics := []CharterParseDiagnostic{}
	if !charterHTMLHasContentRoot(document) {
		diagnostics = append(diagnostics, newCharterParseDiagnostic(
			CharterDiagnosticHTMLContentRootInferred,
			"INFO",
			map[string]any{"fallback_root": "body"},
			nil,
			"",
		))
	}
	nextListID := 1
	nextTableID := 1
	var walk func(*html.Node, int)
	var walkList func(*html.Node, int)
	walkList = func(list *html.Node, depth int) {
		listID := fmt.Sprintf("list_%d", nextListID)
		nextListID++
		itemIndex := 0
		for child := list.FirstChild; child != nil; child = child.NextSibling {
			if child.Type != html.ElementNode ||
				!strings.EqualFold(child.Data, "li") {
				continue
			}
			itemIndex++
			text := normalizeCharterBlockText(
				charterHTMLInlineText(child, map[string]bool{
					"ul": true, "ol": true, "table": true,
				}),
			)
			if text != "" {
				blocks = append(blocks, CharterStructureBlock{
					Kind: CharterBlockListItem,
					Text: text,
					List: &CharterBlockList{
						ListID:    listID,
						ItemIndex: itemIndex,
						Depth:     depth,
					},
				})
			}
			for descendant := child.FirstChild; descendant != nil; descendant = descendant.NextSibling {
				if descendant.Type == html.ElementNode &&
					(strings.EqualFold(descendant.Data, "ul") ||
						strings.EqualFold(descendant.Data, "ol")) {
					walkList(descendant, depth+1)
				}
			}
		}
	}
	walk = func(node *html.Node, depth int) {
		if node.Type == html.ElementNode {
			switch strings.ToLower(node.Data) {
			case "script", "style", "noscript", "template", "svg", "canvas":
				return
			case "header", "footer", "nav":
				kind := map[string]string{
					"header": "PAGE_HEADER",
					"footer": "PAGE_FOOTER",
					"nav":    "NAVIGATION",
				}[strings.ToLower(node.Data)]
				if text := normalizeCharterBlockText(
					charterHTMLInlineText(node, nil),
				); text != "" {
					furniture = append(furniture, CharterStructureFurniture{
						Kind:       kind,
						Text:       text,
						TextSHA256: charterTextSHA256(text),
					})
				}
				return
			case "ul", "ol":
				walkList(node, depth)
				return
			case "table":
				tableID := fmt.Sprintf("table_%d", nextTableID)
				nextTableID++
				tableBlocks, tableDiagnostics := charterHTMLTableBlocks(
					node,
					tableID,
				)
				blocks = append(blocks, tableBlocks...)
				diagnostics = append(diagnostics, tableDiagnostics...)
				return
			case "h1", "h2", "h3", "h4", "h5", "h6":
				if text := normalizeCharterBlockText(
					charterHTMLInlineText(node, nil),
				); text != "" {
					blocks = append(blocks, CharterStructureBlock{
						Kind: CharterBlockHeading,
						Text: text,
					})
				}
				return
			case "p":
				if text := normalizeCharterBlockText(
					charterHTMLInlineText(node, nil),
				); text != "" {
					blocks = append(blocks, CharterStructureBlock{
						Kind: CharterBlockParagraph,
						Text: text,
					})
				}
				return
			}
		}
		for child := node.FirstChild; child != nil; child = child.NextSibling {
			walk(child, depth)
		}
	}
	walk(document, 0)
	structure := buildCharterStructure(
		"HTML",
		CharterParserIdentity{Name: "charter-html", Version: "6"},
		blocks,
		furniture,
		diagnostics,
	)
	return CharterParseResult{
		Text:      structure.CanonicalText,
		Metadata:  charterTextMetadataHints(structure.CanonicalText),
		Structure: structure,
	}, nil
}

func charterHTMLHasContentRoot(node *html.Node) bool {
	if node.Type == html.ElementNode {
		switch strings.ToLower(node.Data) {
		case "main", "article", "section":
			return true
		}
	}
	for child := node.FirstChild; child != nil; child = child.NextSibling {
		if charterHTMLHasContentRoot(child) {
			return true
		}
	}
	return false
}

func charterHTMLTableBlocks(
	table *html.Node,
	tableID string,
) ([]CharterStructureBlock, []CharterParseDiagnostic) {
	rows := []*html.Node{}
	var collectRows func(*html.Node)
	collectRows = func(node *html.Node) {
		for child := node.FirstChild; child != nil; child = child.NextSibling {
			if child.Type != html.ElementNode {
				continue
			}
			switch strings.ToLower(child.Data) {
			case "tr":
				rows = append(rows, child)
			case "thead", "tbody", "tfoot":
				collectRows(child)
			}
		}
	}
	collectRows(table)
	occupied := map[[2]int]bool{}
	result := make([]CharterStructureBlock, 0, len(rows))
	for rowIndex, row := range rows {
		columnIndex := 0
		cells := []CharterTableCell{}
		rowTexts := []string{}
		header := strings.EqualFold(row.Parent.Data, "thead")
		for child := row.FirstChild; child != nil; child = child.NextSibling {
			if child.Type != html.ElementNode {
				continue
			}
			tag := strings.ToLower(child.Data)
			if tag != "td" && tag != "th" {
				continue
			}
			rowSpan := max(charterHTMLIntAttribute(child, "rowspan", 1), 1)
			columnSpan := max(charterHTMLIntAttribute(child, "colspan", 1), 1)
			for occupied[[2]int{rowIndex, columnIndex}] {
				columnIndex++
			}
			text := normalizeCharterBlockText(charterHTMLInlineText(child, nil))
			for rowOffset := 0; rowOffset < rowSpan; rowOffset++ {
				for columnOffset := 0; columnOffset < columnSpan; columnOffset++ {
					occupied[[2]int{rowIndex + rowOffset, columnIndex + columnOffset}] = true
				}
			}
			cells = append(cells, CharterTableCell{
				ColumnIndex: columnIndex,
				RowSpan:     rowSpan,
				ColumnSpan:  columnSpan,
				Text:        text,
			})
			if text != "" {
				rowTexts = append(rowTexts, text)
			}
			columnIndex += columnSpan
			if tag != "th" {
				header = false
			}
		}
		if len(cells) == 0 {
			continue
		}
		result = append(result, CharterStructureBlock{
			Kind: CharterBlockTableRow,
			Text: strings.Join(rowTexts, " | "),
			Table: &CharterBlockTable{
				TableID:  tableID,
				RowIndex: rowIndex,
				Header:   header,
				Cells:    cells,
			},
		})
	}
	expectedColumns := 0
	actualColumnsByRow := make([]int, len(rows))
	for rowIndex := range rows {
		actualColumns := 0
		for columnIndex := 0; columnIndex < 256; columnIndex++ {
			if !occupied[[2]int{rowIndex, columnIndex}] {
				continue
			}
			actualColumns++
		}
		actualColumnsByRow[rowIndex] = actualColumns
		if actualColumns > expectedColumns {
			expectedColumns = actualColumns
		}
	}
	diagnostics := []CharterParseDiagnostic{}
	if expectedColumns > 1 {
		for rowIndex, actualColumns := range actualColumnsByRow {
			if actualColumns == 0 || actualColumns == expectedColumns {
				continue
			}
			quote := ""
			if rowIndex < len(result) {
				quote = result[rowIndex].Text
			}
			diagnostics = append(diagnostics, newCharterParseDiagnostic(
				CharterDiagnosticTableRelationLost,
				"WARNING",
				map[string]any{
					"reason":           "ROW_INCOMPLETE",
					"table_id":         tableID,
					"row_index":        rowIndex,
					"expected_columns": expectedColumns,
					"actual_columns":   actualColumns,
				},
				nil,
				quote,
			))
		}
	}
	return result, diagnostics
}

func newCharterParseDiagnostic(
	code string,
	severity string,
	details map[string]any,
	locators []CharterBlockLocator,
	quote string,
) CharterParseDiagnostic {
	payload := fmt.Sprintf("%s\x00%s\x00%v\x00%s", code, severity, details, quote)
	return CharterParseDiagnostic{
		DiagnosticID:  fmt.Sprintf("diag_%s", charterTextSHA256(payload)[:24]),
		Code:          code,
		Severity:      severity,
		PolicyVersion: CharterParseQualityPolicyVersion,
		Details:       details,
		Locators:      locators,
		Quote:         quote,
		StartUTF8:     -1,
		EndUTF8:       -1,
	}
}

func charterHTMLIntAttribute(node *html.Node, key string, fallback int) int {
	for _, attribute := range node.Attr {
		if strings.EqualFold(attribute.Key, key) {
			var value int
			if _, err := fmt.Sscanf(strings.TrimSpace(attribute.Val), "%d", &value); err == nil {
				return value
			}
			return fallback
		}
	}
	return fallback
}

func charterHTMLInlineText(node *html.Node, excluded map[string]bool) string {
	var builder strings.Builder
	var walk func(*html.Node)
	walk = func(current *html.Node) {
		if current.Type == html.ElementNode &&
			excluded[strings.ToLower(current.Data)] {
			return
		}
		if current.Type == html.TextNode {
			builder.WriteString(current.Data)
		}
		for child := current.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
	}
	walk(node)
	return builder.String()
}

func parseCharterJSON(content []byte) (CharterParseResult, error) {
	var payload any
	if err := json.Unmarshal(content, &payload); err != nil {
		return CharterParseResult{}, fmt.Errorf("JSON_PARSE_FAILED: %w", err)
	}
	for _, key := range []string{"full_text", "content", "text"} {
		if value := charterJSONText(payload, key); value != "" {
			result := charterParseStructuredText(value, "JSON")
			result.Metadata = charterJSONMetadata(payload)
			return result, nil
		}
	}
	if value, ok := payload.(string); ok {
		return charterParseStructuredText(value, "JSON"), nil
	}
	return CharterParseResult{}, fmt.Errorf("JSON_TEXT_MISSING")
}

func charterJSONMetadata(payload any) CharterDocumentMetadataHints {
	object, ok := payload.(map[string]any)
	if !ok {
		return CharterDocumentMetadataHints{}
	}
	return CharterDocumentMetadataHints{
		Title:           charterJSONString(object, "title"),
		SchoolName:      charterJSONString(object, "school_name", "school"),
		SchoolID:        charterJSONString(object, "school_id"),
		EnrollmentCode:  charterJSONString(object, "enrollment_code"),
		ApplicationYear: charterJSONInteger(object, "year", "application_year"),
		SourceURI:       charterJSONString(object, "url", "source_uri"),
	}
}

func charterJSONText(payload any, key string) string {
	object, ok := payload.(map[string]any)
	if !ok {
		return ""
	}
	value, _ := object[key].(string)
	return value
}

func charterJSONString(object map[string]any, keys ...string) string {
	for _, key := range keys {
		switch value := object[key].(type) {
		case string:
			if trimmed := strings.TrimSpace(value); trimmed != "" {
				return trimmed
			}
		case float64:
			if value == float64(int64(value)) {
				return fmt.Sprintf("%d", int64(value))
			}
		}
	}
	return ""
}

func charterJSONInteger(object map[string]any, keys ...string) int {
	for _, key := range keys {
		switch value := object[key].(type) {
		case float64:
			year := int(value)
			if year >= 2000 && year <= 2100 {
				return year
			}
		case string:
			var year int
			if _, err := fmt.Sscanf(strings.TrimSpace(value), "%d", &year); err == nil &&
				year >= 2000 && year <= 2100 {
				return year
			}
		}
	}
	return 0
}

func charterParseText(value string) CharterParseResult {
	value = strings.TrimPrefix(value, "\ufeff")
	value = strings.ReplaceAll(value, "\r\n", "\n")
	value = strings.ReplaceAll(value, "\r", "\n")
	lines := strings.Split(value, "\n")
	normalized := make([]string, 0, len(lines))
	for _, line := range lines {
		line = strings.TrimSpace(line)
		if line == "" && len(normalized) > 0 &&
			normalized[len(normalized)-1] == "" {
			continue
		}
		if line == "" {
			continue
		}
		normalized = append(normalized, line)
	}
	text := strings.Join(normalized, "\n")
	text = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) && r != '\n' && r != '\t' {
			return -1
		}
		return r
	}, text)
	text = strings.TrimSpace(text)
	return CharterParseResult{
		Text:     text,
		Metadata: charterTextMetadataHints(text),
	}
}

func charterParseStructuredText(value string, format string) CharterParseResult {
	parsed := charterParseText(value)
	blocks := []CharterStructureBlock{}
	for _, line := range strings.Split(parsed.Text, "\n") {
		line = normalizeCharterBlockText(line)
		if line == "" {
			continue
		}
		blocks = append(blocks, CharterStructureBlock{
			Kind: CharterBlockParagraph,
			Text: line,
		})
	}
	blocks, diagnostics := inferCharterPlainTextMajorTables(blocks)
	blocks = coalesceCharterParagraphContinuations(blocks)
	structure := buildCharterStructure(
		format,
		CharterParserIdentity{
			Name:    "charter-" + strings.ToLower(format),
			Version: "8",
		},
		blocks,
		nil,
		diagnostics,
	)
	return CharterParseResult{
		Text:      structure.CanonicalText,
		Metadata:  parsed.Metadata,
		Structure: structure,
	}
}

var charterPlainTextListMarkerPattern = regexp.MustCompile(
	`^[ \t]*(?:[（(]?(?:[0-9]+|[一二三四五六七八九十]+)[）)、.．]|[-*•])`,
)

var charterPlainTextFieldLabelPattern = regexp.MustCompile(
	`^[^，。；：:]{1,16}[：:]`,
)

func coalesceCharterParagraphContinuations(
	blocks []CharterStructureBlock,
) []CharterStructureBlock {
	if len(blocks) < 2 {
		return blocks
	}
	result := make([]CharterStructureBlock, 0, len(blocks))
	for _, block := range blocks {
		if len(result) == 0 ||
			!charterParagraphsAreContinuation(
				result[len(result)-1],
				block,
			) {
			result = append(result, block)
			continue
		}
		current := &result[len(result)-1]
		current.Text = joinCharterContinuation(
			current.Text,
			block.Text,
		)
		current.TextSHA256 = charterTextSHA256(current.Text)
	}
	return result
}

func charterParagraphsAreContinuation(
	previous CharterStructureBlock,
	next CharterStructureBlock,
) bool {
	if previous.Kind != CharterBlockParagraph ||
		next.Kind != CharterBlockParagraph ||
		previous.Table != nil ||
		next.Table != nil ||
		previous.List != nil ||
		next.List != nil {
		return false
	}
	left := strings.TrimSpace(previous.Text)
	right := strings.TrimSpace(next.Text)
	if left == "" || right == "" ||
		charterPlainTextStartsStructure(right) {
		return false
	}
	if charterChapterHeadingPattern.MatchString(left) {
		return false
	}
	if _, ok := charterAppendixHeading(left); ok {
		return false
	}
	if matches := charterArticleHeadingPattern.FindStringSubmatchIndex(
		left,
	); len(matches) > 0 && matches[0] == 0 {
		remainder := strings.TrimSpace(left[matches[1]:])
		if remainder == "" ||
			charterLooksLikeArticleTitle(remainder) {
			return false
		}
	}
	if marker, ok := parseCharterNumberedMarker(left); ok &&
		marker.style == charterNumberStyleChinese {
		return false
	}
	leftLast, _ := utf8.DecodeLastRuneInString(left)
	rightFirst, _ := utf8.DecodeRuneInString(right)
	if strings.ContainsRune("（(《【[、，,：:", leftLast) ||
		strings.ContainsRune("）)》】]，。；、：:", rightFirst) {
		return true
	}
	return !strings.ContainsRune("。！？!?；;", leftLast)
}

func charterPlainTextStartsStructure(value string) bool {
	if charterArticleHeadingPattern.MatchString(value) ||
		charterChapterHeadingPattern.MatchString(value) {
		return true
	}
	if _, ok := charterAppendixHeading(value); ok {
		return true
	}
	return charterPlainTextListMarkerPattern.MatchString(value) ||
		charterPlainTextFieldLabelPattern.MatchString(value)
}

func joinCharterContinuation(left string, right string) string {
	left = strings.TrimSpace(left)
	right = strings.TrimSpace(right)
	if left == "" {
		return right
	}
	if right == "" {
		return left
	}
	leftLast, _ := utf8.DecodeLastRuneInString(left)
	rightFirst, _ := utf8.DecodeRuneInString(right)
	if isASCIIAlphaNumeric(leftLast) &&
		isASCIIAlphaNumeric(rightFirst) {
		return left + " " + right
	}
	return left + right
}

func isASCIIAlphaNumeric(value rune) bool {
	return value >= '0' && value <= '9' ||
		value >= 'A' && value <= 'Z' ||
		value >= 'a' && value <= 'z'
}

func inferCharterPlainTextMajorTables(
	blocks []CharterStructureBlock,
) ([]CharterStructureBlock, []CharterParseDiagnostic) {
	result := make([]CharterStructureBlock, 0, len(blocks))
	diagnostics := []CharterParseDiagnostic{}
	for index := 0; index < len(blocks); {
		width, dataStart, ok :=
			charterPlainTextMajorTableHeader(blocks, index)
		if !ok || len(result) == 0 ||
			!charterPlainTextMajorTableTitle(result[len(result)-1].Text) {
			result = append(result, blocks[index])
			index++
			continue
		}
		next := dataStart
		rowCells := [][]CharterStructureBlock{}
		for next < len(blocks) {
			span := charterPlainTextTableRowSpan(blocks, next, width)
			if span < 3 ||
				next+span > len(blocks) ||
				!charterPlainTextTableRowCells(blocks[next:next+span]) {
				break
			}
			row := append(
				[]CharterStructureBlock(nil),
				blocks[next:next+span]...,
			)
			rowCells = append(rowCells, row)
			next += span
		}
		tableID := fmt.Sprintf(
			"table_plain_%s",
			charterTextSHA256(
				result[len(result)-1].Text + "\x00" +
					charterPlainTextTableCellsText(
						blocks[index:index+width],
					),
			)[:24],
		)
		if len(rowCells) == 0 {
			diagnostics = append(diagnostics, newCharterParseDiagnostic(
				CharterDiagnosticTableRelationLost,
				"WARNING",
				map[string]any{
					"reason":   "PLAIN_TEXT_ROWS_MISSING",
					"table_id": tableID,
				},
				nil,
				result[len(result)-1].Text,
			))
			result = append(result, blocks[index])
			index++
			continue
		}
		title := result[len(result)-1]
		result = result[:len(result)-1]
		title.Kind = CharterBlockHeading
		title.Role = ""
		title.ArticleLabel = ""
		title.SectionPath = nil
		title.Table = nil
		result = append(result, title)
		result = append(
			result,
			charterPlainTextTableRow(
				tableID,
				0,
				true,
				blocks[index:index+width],
			),
		)
		for rowIndex, cells := range rowCells {
			result = append(
				result,
				charterPlainTextTableRow(
					tableID,
					rowIndex+1,
					false,
					cells,
				),
			)
		}
		index = next
	}
	return result, diagnostics
}

func charterPlainTextMajorTableHeader(
	blocks []CharterStructureBlock,
	start int,
) (int, int, bool) {
	if start >= len(blocks) {
		return 0, 0, false
	}
	firstText := normalizeCharterBlockText(blocks[start].Text)
	dataStart := -1
	switch {
	case firstText == "序号":
		limit := min(start+13, len(blocks))
		for index := start + 1; index < limit; index++ {
			if charterPlainTextTableIndex(blocks[index].Text) {
				dataStart = index
				break
			}
		}
	case firstText == "专业",
		strings.Contains(firstText, "专业名称"),
		strings.Contains(firstText, "招生专业目录"):
		limit := min(start+13, len(blocks))
		for index := start + 1; index < limit; index++ {
			if strings.Contains(
				normalizeCharterBlockText(blocks[index].Text),
				"备注",
			) {
				dataStart = index + 1
				break
			}
		}
	}
	if dataStart < 0 {
		return 0, 0, false
	}
	width := dataStart - start
	if width < 3 || width > 12 {
		return 0, 0, false
	}
	majorIndex := -1
	subjectIndex := -1
	for index := start; index < dataStart; index++ {
		text := normalizeCharterBlockText(blocks[index].Text)
		switch {
		case text == "专业",
			strings.Contains(text, "招生专业目录"),
			strings.Contains(text, "专业名称"),
			strings.Contains(text, "专业（类）"):
			majorIndex = index - start
		case strings.Contains(text, "选考科目要求"),
			strings.Contains(text, "选科要求"):
			subjectIndex = index - start
		}
	}
	if majorIndex < 0 || subjectIndex < 0 {
		return 0, 0, false
	}
	return width, dataStart, true
}

func charterPlainTextMajorTableTitle(value string) bool {
	text := normalizeCharterBlockText(value)
	if text == "附件" || text == "附表" ||
		strings.HasPrefix(text, "附件：") ||
		strings.HasPrefix(text, "附表：") {
		return true
	}
	return len([]rune(text)) <= 120 &&
		strings.Contains(text, "专业") &&
		(strings.Contains(text, "一览表") ||
			strings.HasSuffix(text, "表"))
}

func charterPlainTextTableRowCells(
	cells []CharterStructureBlock,
) bool {
	if len(cells) == 0 {
		return false
	}
	first := normalizeCharterBlockText(cells[0].Text)
	if first == "" {
		return false
	}
	if len([]rune(first)) > 80 ||
		strings.ContainsAny(first, "。；;") {
		return false
	}
	return true
}

func charterPlainTextTableRowSpan(
	blocks []CharterStructureBlock,
	start int,
	width int,
) int {
	if width <= 3 || start+width-1 >= len(blocks) {
		return min(width, len(blocks)-start)
	}
	if normalizeCharterBlockText(blocks[start].Text) == "职高对口" {
		return width - 1
	}
	candidateNote := blocks[start+width-1].Text
	if charterPlainTextTableNote(candidateNote) {
		return width
	}
	if start+width < len(blocks) &&
		!charterPlainTextTableSubjectValue(candidateNote) &&
		charterPlainTextTableSubjectValue(blocks[start+width].Text) {
		return width - 1
	}
	return width
}

func charterPlainTextTableNote(value string) bool {
	text := normalizeCharterBlockText(value)
	return strings.Contains(text, "只招") ||
		strings.Contains(text, "仅招") ||
		strings.Contains(text, "限招") ||
		strings.Contains(text, "面向") ||
		strings.Contains(text, "备注") ||
		strings.Contains(text, "须") ||
		strings.Contains(text, "需") ||
		strings.Contains(text, "要求")
}

func charterPlainTextTableSubjectValue(value string) bool {
	text := normalizeCharterBlockText(value)
	if text == "物理" || text == "历史" ||
		text == "化学" || text == "生物" ||
		text == "政治" || text == "思想政治" ||
		text == "地理" || text == "职高对口" {
		return true
	}
	return strings.Contains(text, "选考") ||
		strings.Contains(text, "选科") ||
		strings.Contains(text, "不提科目") ||
		strings.HasPrefix(text, "物理+") ||
		strings.HasPrefix(text, "历史+") ||
		strings.HasPrefix(text, "化学+") ||
		strings.HasPrefix(text, "生物+") ||
		strings.HasPrefix(text, "政治+") ||
		strings.HasPrefix(text, "思想政治+") ||
		strings.HasPrefix(text, "地理+")
}

func charterPlainTextTableIndex(value string) bool {
	text := normalizeCharterBlockText(value)
	if text == "" {
		return false
	}
	for _, character := range text {
		if character < '0' || character > '9' {
			return false
		}
	}
	return true
}

func charterPlainTextTableCellsText(
	cells []CharterStructureBlock,
) string {
	values := make([]string, 0, len(cells))
	for _, cell := range cells {
		values = append(values, normalizeCharterBlockText(cell.Text))
	}
	return strings.Join(values, " | ")
}

func charterPlainTextTableRow(
	tableID string,
	rowIndex int,
	header bool,
	cells []CharterStructureBlock,
) CharterStructureBlock {
	tableCells := make([]CharterTableCell, 0, len(cells))
	values := make([]string, 0, len(cells))
	for index, cell := range cells {
		text := normalizeCharterBlockText(cell.Text)
		values = append(values, text)
		tableCells = append(tableCells, CharterTableCell{
			ColumnIndex: index,
			RowSpan:     1,
			ColumnSpan:  1,
			Text:        text,
		})
	}
	return CharterStructureBlock{
		Kind: CharterBlockTableRow,
		Text: strings.Join(values, " | "),
		Table: &CharterBlockTable{
			TableID:  tableID,
			RowIndex: rowIndex,
			Header:   header,
			Cells:    tableCells,
		},
	}
}

func filepathExtension(fileName string) string {
	index := strings.LastIndex(fileName, ".")
	if index < 0 {
		return ""
	}
	return fileName[index:]
}
