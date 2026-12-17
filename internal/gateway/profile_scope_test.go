package gateway

import "testing"

func TestParseExplicitProfileScopeDistinguishesExamProvinceFromLocation(
	t *testing.T,
) {
	tests := []struct {
		text     string
		province string
		year     int
		category string
	}{
		{
			text:     "我是北京考生",
			province: "北京",
		},
		{
			text:     "我想去北京读书",
			province: "",
		},
		{
			text:     "我是 2024 年北京考生，物理类",
			province: "北京",
			year:     2024,
			category: "物理类",
		},
		{
			text:     "湖南 2025 年高考，历史类",
			province: "湖南",
			year:     2025,
			category: "历史类",
		},
	}
	for _, test := range tests {
		t.Run(test.text, func(t *testing.T) {
			got := parseExplicitProfileScope(test.text)
			if got.Province != test.province ||
				got.ApplicationYear != test.year ||
				got.Category != test.category {
				t.Fatalf("parseExplicitProfileScope(%q) = %#v", test.text, got)
			}
		})
	}
}
