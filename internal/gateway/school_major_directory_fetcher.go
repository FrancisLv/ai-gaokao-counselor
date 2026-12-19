package gateway

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"mime"
	"net"
	"net/http"
	"net/url"
	"path"
	"sort"
	"strings"
	"time"

	"golang.org/x/net/html"
)

const (
	defaultOfficialDirectoryFetchTimeout = 15 * time.Second
	defaultOfficialDirectoryMaxBytes     = 20 << 20
	defaultOfficialDirectoryMaxRedirects = 3
	discoveryErrorNetwork                = "NETWORK"
	discoveryErrorSourceInvalid          = "SOURCE_INVALID"
	discoveryErrorParse                  = "PARSE"
	discoveryErrorBounds                 = "BOUNDS"
)

var blockedPublicIPNetworks = []*net.IPNet{
	mustParseIPNet("100.64.0.0/10"),
	mustParseIPNet("192.0.0.0/24"),
	mustParseIPNet("198.18.0.0/15"),
	mustParseIPNet("192.0.2.0/24"),
	mustParseIPNet("198.51.100.0/24"),
	mustParseIPNet("203.0.113.0/24"),
}

type OfficialDirectoryFetchRequest struct {
	URL               string
	UniversityWebsite string
	UniversityName    string
}

type OfficialDirectoryFetchResponse struct {
	RequestedURL  string
	FinalURL      string
	StatusCode    int
	Headers       map[string]string
	MediaType     string
	Content       []byte
	ContentSHA256 string
	FetchedAt     time.Time
	RedirectChain []string
}

type OfficialDirectoryFetcher interface {
	Fetch(
		context.Context,
		OfficialDirectoryFetchRequest,
	) (OfficialDirectoryFetchResponse, error)
}

type OfficialDirectoryFetchError struct {
	Kind       string
	Code       string
	Message    string
	HTTPStatus int
	Retryable  bool
}

func (e *OfficialDirectoryFetchError) Error() string {
	if e.Message != "" {
		return e.Code + ": " + e.Message
	}
	return e.Code
}

type OfficialDirectoryHTTPFetcher struct {
	Transport http.RoundTripper
	Timeout   time.Duration
	MaxBytes  int64
}

func NewOfficialDirectoryHTTPFetcher(
	transport http.RoundTripper,
) *OfficialDirectoryHTTPFetcher {
	if transport == nil {
		transport = newSafeOfficialDirectoryTransport()
	}
	return &OfficialDirectoryHTTPFetcher{
		Transport: transport,
		Timeout:   defaultOfficialDirectoryFetchTimeout,
		MaxBytes:  defaultOfficialDirectoryMaxBytes,
	}
}

func newSafeOfficialDirectoryTransport() *http.Transport {
	dialer := &net.Dialer{
		Timeout:   10 * time.Second,
		KeepAlive: 30 * time.Second,
	}
	return &http.Transport{
		Proxy: nil,
		DialContext: func(
			ctx context.Context,
			network, address string,
		) (net.Conn, error) {
			return dialPublicOfficialDirectoryAddress(
				ctx,
				dialer,
				network,
				address,
			)
		},
		ForceAttemptHTTP2:     true,
		TLSHandshakeTimeout:   10 * time.Second,
		ResponseHeaderTimeout: 10 * time.Second,
		IdleConnTimeout:       30 * time.Second,
		TLSClientConfig: &tls.Config{
			MinVersion: tls.VersionTLS12,
		},
	}
}

func dialPublicOfficialDirectoryAddress(
	ctx context.Context,
	dialer *net.Dialer,
	network string,
	address string,
) (net.Conn, error) {
	host, port, err := net.SplitHostPort(address)
	if err != nil {
		return nil, &OfficialDirectoryFetchError{
			Kind:      discoveryErrorSourceInvalid,
			Code:      "DIRECTORY_FETCH_ADDRESS_INVALID",
			Message:   err.Error(),
			Retryable: true,
		}
	}
	addresses, err := net.DefaultResolver.LookupIPAddr(ctx, host)
	if err != nil {
		return nil, &OfficialDirectoryFetchError{
			Kind:      discoveryErrorNetwork,
			Code:      "DIRECTORY_FETCH_DNS_FAILED",
			Message:   err.Error(),
			Retryable: true,
		}
	}
	var lastErr error
	for _, address := range addresses {
		if !isPublicOfficialDirectoryIP(address.IP) {
			lastErr = &OfficialDirectoryFetchError{
				Kind: discoveryErrorSourceInvalid,
				Code: "DIRECTORY_FETCH_PRIVATE_ADDRESS",
				Message: "官方域名解析到非公网地址，" +
					"已拒绝抓取",
				Retryable: true,
			}
			continue
		}
		conn, dialErr := dialer.DialContext(
			ctx,
			network,
			net.JoinHostPort(address.IP.String(), port),
		)
		if dialErr == nil {
			return conn, nil
		}
		lastErr = &OfficialDirectoryFetchError{
			Kind:      discoveryErrorNetwork,
			Code:      "DIRECTORY_FETCH_NETWORK_FAILED",
			Message:   dialErr.Error(),
			Retryable: true,
		}
	}
	if lastErr != nil {
		return nil, lastErr
	}
	return nil, &OfficialDirectoryFetchError{
		Kind:      discoveryErrorNetwork,
		Code:      "DIRECTORY_FETCH_NETWORK_FAILED",
		Retryable: true,
	}
}

func (f *OfficialDirectoryHTTPFetcher) Fetch(
	ctx context.Context,
	request OfficialDirectoryFetchRequest,
) (OfficialDirectoryFetchResponse, error) {
	if err := validateSchoolMajorDirectorySource(
		request.URL,
		request.UniversityWebsite,
	); err != nil {
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:      discoveryErrorSourceInvalid,
			Code:      strings.TrimSpace(err.Error()),
			Message:   "来源域名不在允许的官方白名单内",
			Retryable: false,
		}
	}
	cleanURL := strings.TrimSpace(request.URL)
	transport := f.Transport
	if transport == nil {
		transport = newSafeOfficialDirectoryTransport()
	}
	timeout := f.Timeout
	if timeout <= 0 {
		timeout = defaultOfficialDirectoryFetchTimeout
	}
	maxBytes := f.MaxBytes
	if maxBytes <= 0 {
		maxBytes = defaultOfficialDirectoryMaxBytes
	}
	redirectChain := []string{cleanURL}
	var redirectErr *OfficialDirectoryFetchError
	client := &http.Client{
		Transport: transport,
		Timeout:   timeout,
		CheckRedirect: func(
			next *http.Request,
			via []*http.Request,
		) error {
			if len(via) > defaultOfficialDirectoryMaxRedirects {
				redirectErr = &OfficialDirectoryFetchError{
					Kind:      discoveryErrorSourceInvalid,
					Code:      "DIRECTORY_FETCH_TOO_MANY_REDIRECTS",
					Message:   "重定向次数超过上限",
					Retryable: true,
				}
				return redirectErr
			}
			if err := validateSchoolMajorDirectorySource(
				next.URL.String(),
				request.UniversityWebsite,
			); err != nil {
				redirectErr = &OfficialDirectoryFetchError{
					Kind:      discoveryErrorSourceInvalid,
					Code:      "DIRECTORY_REDIRECT_NOT_OFFICIAL",
					Message:   "重定向目标不在官方白名单内",
					Retryable: true,
				}
				return redirectErr
			}
			redirectChain = append(redirectChain, next.URL.String())
			return nil
		},
	}
	httpRequest, err := http.NewRequestWithContext(
		ctx,
		http.MethodGet,
		cleanURL,
		nil,
	)
	if err != nil {
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:      discoveryErrorSourceInvalid,
			Code:      "DIRECTORY_FETCH_URL_INVALID",
			Message:   err.Error(),
			Retryable: false,
		}
	}
	httpRequest.Header.Set(
		"User-Agent",
		"ai-gaokao-counselor-directory-discovery/1.0",
	)
	httpRequest.Header.Set(
		"Accept",
		"text/html,application/xhtml+xml,application/pdf,"+
			"text/plain;q=0.9,*/*;q=0.1",
	)
	httpRequest.Header.Set("Accept-Language", "zh-CN,zh;q=0.9")
	response, err := client.Do(httpRequest)
	if err != nil {
		if redirectErr != nil {
			return OfficialDirectoryFetchResponse{}, redirectErr
		}
		var fetchErr *OfficialDirectoryFetchError
		if errors.As(err, &fetchErr) {
			return OfficialDirectoryFetchResponse{}, fetchErr
		}
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:      discoveryErrorNetwork,
			Code:      "DIRECTORY_FETCH_NETWORK_FAILED",
			Message:   err.Error(),
			Retryable: true,
		}
	}
	defer response.Body.Close()
	if response.StatusCode < http.StatusOK ||
		response.StatusCode >= http.StatusMultipleChoices {
		kind := discoveryErrorNetwork
		code := fmt.Sprintf(
			"DIRECTORY_HTTP_%d",
			response.StatusCode,
		)
		if response.StatusCode == http.StatusNotFound ||
			response.StatusCode == http.StatusGone {
			kind = discoveryErrorSourceInvalid
		}
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:       kind,
			Code:       code,
			Message:    "官方目录抓取返回非成功状态",
			HTTPStatus: response.StatusCode,
			Retryable:  true,
		}
	}
	content, err := io.ReadAll(io.LimitReader(response.Body, maxBytes+1))
	if err != nil {
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:      discoveryErrorNetwork,
			Code:      "DIRECTORY_FETCH_BODY_FAILED",
			Message:   err.Error(),
			Retryable: true,
		}
	}
	if int64(len(content)) > maxBytes {
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:       discoveryErrorBounds,
			Code:       "DIRECTORY_FETCH_BODY_TOO_LARGE",
			Message:    "官方目录响应超过大小上限",
			HTTPStatus: response.StatusCode,
			Retryable:  true,
		}
	}
	finalURL := response.Request.URL.String()
	mediaType, err := officialDirectoryResponseMediaType(
		response.Header.Get("Content-Type"),
		finalURL,
		content,
	)
	if err != nil {
		return OfficialDirectoryFetchResponse{}, &OfficialDirectoryFetchError{
			Kind:       discoveryErrorParse,
			Code:       err.Error(),
			Message:    "官方目录响应媒体类型不受支持",
			HTTPStatus: response.StatusCode,
			Retryable:  false,
		}
	}
	sum := sha256.Sum256(content)
	headers := map[string]string{}
	for _, key := range []string{
		"Content-Type",
		"Content-Length",
		"ETag",
		"Last-Modified",
		"Cache-Control",
		"Content-Disposition",
		"Content-Location",
	} {
		if value := strings.TrimSpace(response.Header.Get(key)); value != "" {
			headers[strings.ToLower(key)] = value
		}
	}
	return OfficialDirectoryFetchResponse{
		RequestedURL:  cleanURL,
		FinalURL:      finalURL,
		StatusCode:    response.StatusCode,
		Headers:       headers,
		MediaType:     mediaType,
		Content:       content,
		ContentSHA256: hex.EncodeToString(sum[:]),
		FetchedAt:     time.Now().UTC(),
		RedirectChain: redirectChain,
	}, nil
}

func officialDirectoryResponseMediaType(
	contentType string,
	rawURL string,
	content []byte,
) (string, error) {
	parsedType, _, err := mime.ParseMediaType(contentType)
	if err == nil {
		parsedType = strings.ToLower(parsedType)
		switch parsedType {
		case "text/html", "application/xhtml+xml",
			"application/pdf", "text/plain":
			return parsedType, nil
		case "application/octet-stream", "":
			// 部分官网省略准确扩展类型，继续使用 URL 扩展名和内容嗅探。
		default:
			return "", fmt.Errorf(
				"DIRECTORY_MEDIA_TYPE_UNSUPPORTED",
			)
		}
	}
	parsedURL, err := url.Parse(rawURL)
	if err == nil {
		switch strings.ToLower(path.Ext(parsedURL.Path)) {
		case ".html", ".htm":
			return "text/html", nil
		case ".pdf":
			return "application/pdf", nil
		case ".txt":
			return "text/plain", nil
		}
	}
	if len(content) > 0 {
		sample := content
		if len(sample) > 512 {
			sample = sample[:512]
		}
		detected := strings.ToLower(
			strings.SplitN(
				http.DetectContentType(sample),
				";",
				2,
			)[0],
		)
		switch detected {
		case "text/html", "application/pdf", "text/plain":
			return detected, nil
		}
	}
	return "", fmt.Errorf("DIRECTORY_MEDIA_TYPE_UNSUPPORTED")
}

func extractOfficialDirectoryLinks(
	baseURL string,
	universityWebsite string,
	content []byte,
) []MajorCategoryDiscoverySourceCandidate {
	document, err := html.Parse(strings.NewReader(string(content)))
	if err != nil {
		return []MajorCategoryDiscoverySourceCandidate{}
	}
	base, err := url.Parse(baseURL)
	if err != nil {
		return []MajorCategoryDiscoverySourceCandidate{}
	}
	type scoredLink struct {
		candidate MajorCategoryDiscoverySourceCandidate
		score     int
		order     int
	}
	byURL := map[string]scoredLink{}
	order := 0
	var walk func(*html.Node)
	walk = func(node *html.Node) {
		if node.Type == html.ElementNode &&
			strings.EqualFold(node.Data, "a") {
			href := ""
			for _, attribute := range node.Attr {
				if strings.EqualFold(attribute.Key, "href") {
					href = strings.TrimSpace(attribute.Val)
					break
				}
			}
			if href != "" {
				text := strings.Join(
					strings.Fields(charterHTMLInlineText(node, nil)),
					" ",
				)
				resolved, ok := resolveOfficialDirectoryLink(
					base,
					href,
				)
				if ok {
					score := officialDirectoryLinkScore(
						text,
						resolved,
					)
					if score > 0 {
						if err := validateSchoolMajorDirectorySource(
							resolved.String(),
							universityWebsite,
						); err == nil {
							key := resolved.String()
							if current, exists := byURL[key]; !exists ||
								score > current.score {
								byURL[key] = scoredLink{
									candidate: MajorCategoryDiscoverySourceCandidate{
										URL:      key,
										Origin:   "DIRECTORY_LINK",
										Explicit: false,
									},
									score: score,
									order: order,
								}
								order++
							}
						}
					}
				}
			}
		}
		for child := node.FirstChild; child != nil; child = child.NextSibling {
			walk(child)
		}
	}
	walk(document)
	scored := make([]scoredLink, 0, len(byURL))
	for _, item := range byURL {
		scored = append(scored, item)
	}
	sort.SliceStable(scored, func(i, j int) bool {
		if scored[i].score != scored[j].score {
			return scored[i].score > scored[j].score
		}
		return scored[i].order < scored[j].order
	})
	limit := len(scored)
	if limit > 10 {
		limit = 10
	}
	result := make(
		[]MajorCategoryDiscoverySourceCandidate,
		0,
		limit,
	)
	for _, item := range scored[:limit] {
		result = append(result, item.candidate)
	}
	return result
}

func resolveOfficialDirectoryLink(
	base *url.URL,
	href string,
) (*url.URL, bool) {
	lower := strings.ToLower(strings.TrimSpace(href))
	if lower == "" ||
		strings.HasPrefix(lower, "javascript:") ||
		strings.HasPrefix(lower, "mailto:") ||
		strings.HasPrefix(lower, "#") {
		return nil, false
	}
	resolved, err := base.Parse(href)
	if err != nil ||
		!strings.EqualFold(resolved.Scheme, "https") ||
		resolved.Hostname() == "" {
		return nil, false
	}
	resolved.Fragment = ""
	return resolved, true
}

func officialDirectoryLinkScore(text string, target *url.URL) int {
	combined := strings.ToLower(
		strings.TrimSpace(text) + " " + target.String(),
	)
	for _, keyword := range []string{
		"招生专业目录",
		"专业目录",
		"招生专业一览",
		"专业一览",
		"分省分专业",
		"分专业计划",
		"专业计划",
		"招生计划",
		"选科要求",
		"专业设置",
		"major-directory",
		"major_directory",
		"admission-directory",
	} {
		if strings.Contains(combined, keyword) {
			return 100
		}
	}
	for _, keyword := range []string{
		"本科招生",
		"招生信息",
		"招生网",
		"admissions",
	} {
		if strings.Contains(combined, keyword) {
			return 60
		}
	}
	if strings.EqualFold(path.Ext(target.Path), ".pdf") &&
		containsAny(combined, []string{"招生", "专业", "计划"}) {
		return 80
	}
	return 0
}

func isPublicOfficialDirectoryIP(ip net.IP) bool {
	if ip == nil ||
		ip.IsLoopback() ||
		ip.IsPrivate() ||
		ip.IsUnspecified() ||
		ip.IsMulticast() ||
		ip.IsLinkLocalUnicast() ||
		ip.IsLinkLocalMulticast() ||
		ip.IsInterfaceLocalMulticast() {
		return false
	}
	for _, network := range blockedPublicIPNetworks {
		if network.Contains(ip) {
			return false
		}
	}
	return true
}

func mustParseIPNet(value string) *net.IPNet {
	_, network, err := net.ParseCIDR(value)
	if err != nil {
		panic(err)
	}
	return network
}
