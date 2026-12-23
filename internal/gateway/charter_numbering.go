package gateway

import (
	"regexp"
	"strings"
)

const (
	charterNumberStyleParenArabic  = "PAREN_ARABIC"
	charterNumberStyleParenChinese = "PAREN_CHINESE"
	charterNumberStyleArabic       = "ARABIC_ORDINAL"
	charterNumberStyleChinese      = "CHINESE_ORDINAL"
)

type charterNumberedMarker struct {
	style     string
	ordinal   int
	marker    string
	remainder string
}

var charterNumberedMarkerPatterns = []struct {
	style   string
	pattern *regexp.Regexp
}{
	{
		style: charterNumberStyleParenArabic,
		pattern: regexp.MustCompile(
			`^[（(]([0-9]{1,3})[）)]`,
		),
	},
	{
		style: charterNumberStyleParenChinese,
		pattern: regexp.MustCompile(
			`^[（(]([一二三四五六七八九十百]+)[）)]`,
		),
	},
	{
		style: charterNumberStyleArabic,
		pattern: regexp.MustCompile(
			`^([0-9]{1,3})[.．、]`,
		),
	},
	{
		style: charterNumberStyleChinese,
		pattern: regexp.MustCompile(
			`^([一二三四五六七八九十百千零〇两]+)[、.．]`,
		),
	},
}

func parseCharterNumberedMarker(value string) (charterNumberedMarker, bool) {
	text := strings.TrimSpace(value)
	for _, candidate := range charterNumberedMarkerPatterns {
		indexes := candidate.pattern.FindStringSubmatchIndex(text)
		if indexes == nil {
			continue
		}
		ordinal, ok := charterArticleNumber(
			text[indexes[2]:indexes[3]],
		)
		if !ok {
			return charterNumberedMarker{}, false
		}
		return charterNumberedMarker{
			style:     candidate.style,
			ordinal:   ordinal,
			marker:    text[:indexes[1]],
			remainder: strings.TrimSpace(text[indexes[1]:]),
		}, true
	}
	return charterNumberedMarker{}, false
}
