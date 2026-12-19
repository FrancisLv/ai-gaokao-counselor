package gateway

import (
	"context"
	"io"
	"net"
	"net/http"
	"strings"
	"testing"
)

type fixedRoundTripper struct {
	response func(*http.Request) *http.Response
	calls    []string
}

func (f *fixedRoundTripper) RoundTrip(
	request *http.Request,
) (*http.Response, error) {
	f.calls = append(f.calls, request.URL.String())
	return f.response(request), nil
}

func mockHTTPResponse(
	request *http.Request,
	status int,
	contentType string,
	body string,
) *http.Response {
	return &http.Response{
		StatusCode: status,
		Header: http.Header{
			"Content-Type": {contentType},
		},
		Body:    io.NopCloser(strings.NewReader(body)),
		Request: request,
	}
}

func TestOfficialDirectoryLinkExtractionKeepsOnlyOfficialRelevantLinks(
	t *testing.T,
) {
	content := []byte(`<html><body>
		<a href="/about">学校简介</a>
		<a href="/zsjy/zs/2025-major-directory.html">2025年招生专业目录</a>
		<a href="https://admissions.example.edu.cn/files/plan.pdf">分省分专业招生计划</a>
		<a href="https://www.gaokao.com/plan">招生专业目录</a>
	</body></html>`)
	links := extractOfficialDirectoryLinks(
		"https://www.example.edu.cn/",
		"https://www.example.edu.cn/",
		content,
	)
	if len(links) != 2 {
		t.Fatalf("links = %#v", links)
	}
	for _, link := range links {
		if !strings.Contains(
			link.URL,
			"example.edu.cn",
		) || link.Origin != "DIRECTORY_LINK" ||
			link.Explicit {
			t.Fatalf("unexpected link = %#v", link)
		}
	}
}

func TestOfficialDirectoryHTTPFetcherFetchesAndClassifiesFailures(
	t *testing.T,
) {
	body := "<table><tr><th>专业类</th><th>包含专业</th></tr>" +
		"<tr><td>材料类</td><td>材料科学与工程</td></tr></table>"
	transport := &fixedRoundTripper{
		response: func(request *http.Request) *http.Response {
			switch request.URL.Path {
			case "/directory.html":
				return mockHTTPResponse(
					request,
					http.StatusOK,
					"text/html; charset=utf-8",
					body,
				)
			case "/missing.html":
				return mockHTTPResponse(
					request,
					http.StatusNotFound,
					"text/html",
					"not found",
				)
			case "/archive.zip":
				return mockHTTPResponse(
					request,
					http.StatusOK,
					"application/zip",
					"PK",
				)
			case "/redirect":
				response := mockHTTPResponse(
					request,
					http.StatusFound,
					"text/html",
					"",
				)
				response.Header.Set(
					"Location",
					"https://www.gaokao.com/directory",
				)
				return response
			default:
				return mockHTTPResponse(
					request,
					http.StatusNotFound,
					"text/html",
					"",
				)
			}
		},
	}
	fetcher := &OfficialDirectoryHTTPFetcher{Transport: transport}
	response, err := fetcher.Fetch(
		context.Background(),
		OfficialDirectoryFetchRequest{
			URL:               "https://www.example.edu.cn/directory.html",
			UniversityWebsite: "https://www.example.edu.cn/",
		},
	)
	if err != nil {
		t.Fatal(err)
	}
	if response.MediaType != "text/html" ||
		len(response.Content) != len(body) ||
		response.ContentSHA256 == "" ||
		response.FinalURL !=
			"https://www.example.edu.cn/directory.html" {
		t.Fatalf("response = %#v", response)
	}

	_, err = fetcher.Fetch(
		context.Background(),
		OfficialDirectoryFetchRequest{
			URL:               "https://www.example.edu.cn/missing.html",
			UniversityWebsite: "https://www.example.edu.cn/",
		},
	)
	var fetchErr *OfficialDirectoryFetchError
	if !asOfficialDirectoryFetchError(err, &fetchErr) ||
		fetchErr.Kind != discoveryErrorSourceInvalid ||
		fetchErr.Code != "DIRECTORY_HTTP_404" {
		t.Fatalf("404 error = %#v", err)
	}

	_, err = fetcher.Fetch(
		context.Background(),
		OfficialDirectoryFetchRequest{
			URL:               "https://www.example.edu.cn/archive.zip",
			UniversityWebsite: "https://www.example.edu.cn/",
		},
	)
	if !asOfficialDirectoryFetchError(err, &fetchErr) ||
		fetchErr.Kind != discoveryErrorParse ||
		fetchErr.Code != "DIRECTORY_MEDIA_TYPE_UNSUPPORTED" {
		t.Fatalf("media error = %#v", err)
	}

	_, err = fetcher.Fetch(
		context.Background(),
		OfficialDirectoryFetchRequest{
			URL:               "https://www.example.edu.cn/redirect",
			UniversityWebsite: "https://www.example.edu.cn/",
		},
	)
	if !asOfficialDirectoryFetchError(err, &fetchErr) ||
		fetchErr.Code != "DIRECTORY_REDIRECT_NOT_OFFICIAL" {
		t.Fatalf("redirect error = %#v", err)
	}
}

func TestOfficialDirectoryFetcherBlocksPrivateAddresses(t *testing.T) {
	for _, raw := range []string{
		"127.0.0.1",
		"10.0.0.1",
		"172.16.0.1",
		"192.168.1.1",
		"100.64.0.1",
		"169.254.1.1",
	} {
		if isPublicOfficialDirectoryIP(net.ParseIP(raw)) {
			t.Fatalf("private address allowed: %s", raw)
		}
	}
	if !isPublicOfficialDirectoryIP(net.ParseIP("8.8.8.8")) {
		t.Fatal("public address rejected")
	}
}

func asOfficialDirectoryFetchError(
	err error,
	target **OfficialDirectoryFetchError,
) bool {
	if err == nil {
		return false
	}
	value, ok := err.(*OfficialDirectoryFetchError)
	if ok {
		*target = value
	}
	return ok
}
