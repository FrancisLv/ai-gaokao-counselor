package gateway

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"strings"
	"unicode"

	"github.com/ledongthuc/pdf"
	"golang.org/x/net/html"
)

type CharterParseResult struct {
	Text       string
	OCRPending bool
	Metadata   CharterDocumentMetadataHints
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
		return charterParseText(string(content)), nil
	}
	switch strings.ToLower(mediaType) {
	case "application/pdf":
		return parseCharterPDF(content)
	case "text/html", "application/xhtml+xml":
		return parseCharterHTML(content)
	case "application/json":
		return parseCharterJSON(content)
	case "text/plain":
		return charterParseText(string(content)), nil
	default:
		return CharterParseResult{}, fmt.Errorf("UNSUPPORTED_FILE_TYPE")
	}
}

func parseCharterPDF(content []byte) (CharterParseResult, error) {
	reader, err := pdf.NewReader(bytes.NewReader(content), int64(len(content)))
	if err != nil {
		return CharterParseResult{}, fmt.Errorf("PDF_PARSE_FAILED: %w", err)
	}
	plain, err := reader.GetPlainText()
	if err != nil {
		return CharterParseResult{}, fmt.Errorf("PDF_TEXT_FAILED: %w", err)
	}
	text, err := io.ReadAll(plain)
	if err != nil {
		return CharterParseResult{}, fmt.Errorf("PDF_TEXT_FAILED: %w", err)
	}
	result := charterParseText(string(text))
	if result.Text == "" {
		return CharterParseResult{OCRPending: true}, nil
	}
	return result, nil
}

func parseCharterHTML(content []byte) (CharterParseResult, error) {
	document, err := html.Parse(bytes.NewReader(content))
	if err != nil {
		return CharterParseResult{}, fmt.Errorf("HTML_PARSE_FAILED: %w", err)
	}
	var builder strings.Builder
	var walk func(*html.Node)
	walk = func(node *html.Node) {
		if node.Type == html.TextNode {
			builder.WriteString(node.Data)
			builder.WriteByte('\n')
		}
		for child := node.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
	}
	walk(document)
	return charterParseText(builder.String()), nil
}

func parseCharterJSON(content []byte) (CharterParseResult, error) {
	var payload any
	if err := json.Unmarshal(content, &payload); err != nil {
		return CharterParseResult{}, fmt.Errorf("JSON_PARSE_FAILED: %w", err)
	}
	for _, key := range []string{"full_text", "content", "text"} {
		if value := charterJSONText(payload, key); value != "" {
			result := charterParseText(value)
			result.Metadata = charterJSONMetadata(payload)
			return result, nil
		}
	}
	if value, ok := payload.(string); ok {
		return charterParseText(value), nil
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

func filepathExtension(fileName string) string {
	index := strings.LastIndex(fileName, ".")
	if index < 0 {
		return ""
	}
	return fileName[index:]
}
