package llmgw

import (
	"errors"
	"strings"
	"testing"
)

type timeoutTransportError struct{}

func (timeoutTransportError) Error() string   { return "request timeout" }
func (timeoutTransportError) Timeout() bool   { return true }
func (timeoutTransportError) Temporary() bool { return true }

func TestProviderTimeoutClassificationRecognizesTransportTimeout(
	t *testing.T,
) {
	if !isProviderTimeout(timeoutTransportError{}) {
		t.Fatal("transport timeout was not classified as provider timeout")
	}
	if isProviderTimeout(errors.New("connection reset")) {
		t.Fatal("non-timeout transport error was classified as timeout")
	}
}

func TestProviderErrorDetailIsSanitizedAndBounded(t *testing.T) {
	detail := providerErrorDetail(timeoutTransportError{})
	if !strings.Contains(detail, "timeoutTransportError") ||
		!strings.Contains(detail, "request timeout") {
		t.Fatalf("detail = %q", detail)
	}
	long := providerErrorDetail(errors.New(strings.Repeat("x", 2000)))
	if len([]rune(long)) > 1000 {
		t.Fatalf("detail length = %d", len([]rune(long)))
	}
}
