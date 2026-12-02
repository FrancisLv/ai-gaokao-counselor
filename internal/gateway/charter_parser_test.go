package gateway

import (
	"context"
	"strings"
	"testing"
)

func TestDefaultCharterTextParserExtractsHTMLAndJSONText(t *testing.T) {
	parser := DefaultCharterTextParser{}
	htmlResult, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte("<html><body><h1>招生章程</h1><p>英语不低于120分。</p></body></html>"),
	)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(htmlResult.Text, "招生章程") ||
		!strings.Contains(htmlResult.Text, "英语不低于120分") {
		t.Fatalf("html text = %q", htmlResult.Text)
	}
	jsonResult, err := parser.Parse(
		context.Background(),
		"charter.json",
		"application/json",
		[]byte(`{"title":"招生章程","full_text":"体检要求以章程为准。"}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if jsonResult.Text != "体检要求以章程为准。" {
		t.Fatalf("json text = %q", jsonResult.Text)
	}
}
