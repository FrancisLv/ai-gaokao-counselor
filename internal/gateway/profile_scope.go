package gateway

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"sort"
	"strings"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

const (
	profileScopeNeedProvince         = "NEED_PROVINCE"
	profileScopeNeedCategory         = "NEED_CATEGORY"
	profileScopeNeedBatch            = "NEED_BATCH"
	profileScopeReady                = "READY"
	profileScopeUnsupportedYear      = "UNSUPPORTED_YEAR"
	profileScopeProvinceNotFound     = "PROVINCE_UNAVAILABLE"
	profileScopeScopeNotFound        = "SCOPE_UNAVAILABLE"
	profileScopeUnavailable          = "UNAVAILABLE"
	DefaultSupportedApplicationYear  = 2025
	applicationYearOptionPastYears   = 1
	applicationYearOptionFutureYears = 5
)

type ProfileScopeResolveInput struct {
	SessionID       string
	Text            string
	Province        string
	ApplicationYear int
	Category        string
	Batch           string
	Profile         map[string]any
}

type ProfileScopeOption struct {
	Province        string `json:"province"`
	ApplicationYear int    `json:"application_year"`
	Category        string `json:"category"`
	Batch           string `json:"batch"`
}

type ProfileScopeResolution struct {
	SessionID       string               `json:"session_id"`
	Status          string               `json:"status"`
	Message         string               `json:"message"`
	Province        string               `json:"province"`
	ApplicationYear int                  `json:"application_year"`
	Category        string               `json:"category"`
	Batch           string               `json:"batch"`
	SupportedYear   int                  `json:"supported_year"`
	AvailableScopes []ProfileScopeOption `json:"available_scopes"`
}

type ProfileScopeResolver interface {
	ResolveProfileScope(
		context.Context,
		string,
		ProfileScopeResolveInput,
	) (ProfileScopeResolution, error)
}

type PostgresProfileScopeResolver struct {
	pool          *pgxpool.Pool
	supportedYear int
}

func NewPostgresProfileScopeResolver(
	pool *pgxpool.Pool,
	supportedYear int,
) *PostgresProfileScopeResolver {
	if supportedYear <= 0 {
		supportedYear = DefaultSupportedApplicationYear
	}
	return &PostgresProfileScopeResolver{
		pool:          pool,
		supportedYear: supportedYear,
	}
}

func (r *PostgresProfileScopeResolver) AvailableApplicationYears() []int32 {
	if r == nil || r.supportedYear <= 0 {
		return nil
	}
	firstYear := r.supportedYear - applicationYearOptionPastYears
	lastYear := r.supportedYear + applicationYearOptionFutureYears
	years := make([]int32, 0, lastYear-firstYear+1)
	for year := firstYear; year <= lastYear; year++ {
		years = append(years, int32(year))
	}
	return years
}

func (r *PostgresProfileScopeResolver) SupportedApplicationYear() int32 {
	if r == nil || r.supportedYear <= 0 {
		return 0
	}
	return int32(r.supportedYear)
}

func (r *PostgresProfileScopeResolver) ResolveProfileScope(
	ctx context.Context,
	principalID string,
	input ProfileScopeResolveInput,
) (ProfileScopeResolution, error) {
	input.Text = strings.TrimSpace(input.Text)
	if len([]rune(input.Text)) > 2000 {
		return ProfileScopeResolution{}, status.Error(
			codes.InvalidArgument,
			"PROFILE_SCOPE_TEXT_TOO_LONG",
		)
	}
	principalID = strings.TrimSpace(principalID)
	if principalID == "" {
		return ProfileScopeResolution{}, status.Error(
			codes.Unauthenticated,
			"PRINCIPAL_REQUIRED",
		)
	}

	sessionID, draft, err := r.loadOrCreateDraft(
		ctx,
		principalID,
		input,
	)
	if err != nil {
		return ProfileScopeResolution{}, err
	}
	scopes, err := r.availableScopes(ctx, r.supportedYear)
	if err != nil {
		return ProfileScopeResolution{}, err
	}
	explicit := parseExplicitProfileScope(input.Text)
	if explicit.Province != "" {
		draft.Province = explicit.Province
	}
	if explicit.ApplicationYear > 0 {
		draft.ApplicationYear = explicit.ApplicationYear
	}
	if explicit.Category != "" {
		draft.Category = explicit.Category
	}
	if explicit.Batch != "" {
		draft.Batch = explicit.Batch
	}
	if draft.ApplicationYear == 0 {
		draft.ApplicationYear = r.supportedYear
	}

	resolution := ProfileScopeResolution{
		SessionID:       sessionID,
		Province:        draft.Province,
		ApplicationYear: draft.ApplicationYear,
		Category:        draft.Category,
		Batch:           draft.Batch,
		SupportedYear:   r.supportedYear,
		AvailableScopes: scopes,
	}
	resolution, statusCode, message := resolveProfileScopeAvailability(
		resolution,
		scopes,
		r.supportedYear,
	)
	resolution.Status = statusCode
	resolution.Message = message
	persistedDraft := draft
	if resolution.Status == profileScopeUnsupportedYear {
		persistedDraft.ApplicationYear = r.supportedYear
	}
	if err := r.saveDraft(
		ctx,
		principalID,
		sessionID,
		persistedDraft,
		input.Profile,
	); err != nil {
		return ProfileScopeResolution{}, err
	}
	return resolution, nil
}

type profileScopeDraft struct {
	Province        string
	ApplicationYear int
	Category        string
	Batch           string
}

func (r *PostgresProfileScopeResolver) loadOrCreateDraft(
	ctx context.Context,
	principalID string,
	input ProfileScopeResolveInput,
) (string, profileScopeDraft, error) {
	draft := profileScopeDraft{
		Province:        strings.TrimSpace(input.Province),
		ApplicationYear: input.ApplicationYear,
		Category:        strings.TrimSpace(input.Category),
		Batch:           strings.TrimSpace(input.Batch),
	}
	if input.Profile != nil {
		if draft.Province == "" {
			draft.Province = strings.TrimSpace(
				stringValue(input.Profile["province"]),
			)
		}
		if draft.ApplicationYear == 0 {
			draft.ApplicationYear = intValue(
				input.Profile["application_year"],
			)
		}
		if draft.Category == "" {
			draft.Category = strings.TrimSpace(
				stringValue(input.Profile["category"]),
			)
		}
		if draft.Batch == "" {
			draft.Batch = strings.TrimSpace(
				stringValue(input.Profile["batch"]),
			)
		}
	}
	sessionID := strings.TrimSpace(input.SessionID)
	if sessionID != "" {
		parsed, err := uuid.Parse(sessionID)
		if err != nil {
			return "", profileScopeDraft{}, status.Error(
				codes.InvalidArgument,
				"INVALID_SESSION_ID",
			)
		}
		var raw []byte
		err = r.pool.QueryRow(ctx, `
			SELECT profile
			FROM chat_session
			WHERE id = $1 AND principal_id = $2`,
			parsed,
			principalID,
		).Scan(&raw)
		if errors.Is(err, pgx.ErrNoRows) {
			return "", profileScopeDraft{}, status.Error(
				codes.NotFound,
				"SESSION_NOT_FOUND",
			)
		}
		if err != nil {
			return "", profileScopeDraft{}, err
		}
		var stored struct {
			Scope profileScopeDraft `json:"profile_scope"`
		}
		if err := json.Unmarshal(raw, &stored); err == nil {
			if draft.Province == "" {
				draft.Province = stored.Scope.Province
			}
			if draft.ApplicationYear == 0 {
				draft.ApplicationYear = stored.Scope.ApplicationYear
			}
			if draft.Category == "" {
				draft.Category = stored.Scope.Category
			}
			if draft.Batch == "" {
				draft.Batch = stored.Scope.Batch
			}
		}
		return parsed.String(), draft, nil
	}
	return uuid.NewString(), draft, nil
}

func stringValue(value any) string {
	text, _ := value.(string)
	return text
}

func intValue(value any) int {
	switch typed := value.(type) {
	case float64:
		return int(typed)
	case int:
		return typed
	case int32:
		return int(typed)
	case int64:
		return int(typed)
	default:
		return 0
	}
}

func (r *PostgresProfileScopeResolver) saveDraft(
	ctx context.Context,
	principalID string,
	sessionID string,
	draft profileScopeDraft,
	profile map[string]any,
) error {
	payload := map[string]any{
		"profile_scope": map[string]any{
			"province":         draft.Province,
			"application_year": draft.ApplicationYear,
			"category":         draft.Category,
			"batch":            draft.Batch,
		},
	}
	if profile != nil {
		payload["structured_profile"] = profile
	}
	encoded, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	parsedSessionID, err := uuid.Parse(sessionID)
	if err != nil {
		return status.Error(codes.InvalidArgument, "INVALID_SESSION_ID")
	}
	if _, err := r.pool.Exec(ctx, `
		INSERT INTO chat_session (
			id, user_id, principal_id, status, current_node, profile
		) VALUES ($1, $2, $4, 'active', 'PROFILE_SCOPE', $3::jsonb)
		ON CONFLICT (id) DO UPDATE
		SET profile = COALESCE(chat_session.profile, '{}'::jsonb) || EXCLUDED.profile,
		    updated_at = clock_timestamp()
		WHERE chat_session.principal_id = $4`,
		parsedSessionID,
		principalID,
		string(encoded),
		principalID,
	); err != nil {
		return err
	}
	return nil
}

func (r *PostgresProfileScopeResolver) availableScopes(
	ctx context.Context,
	supportedYear int,
) ([]ProfileScopeOption, error) {
	rows, err := r.pool.Query(ctx, `
		WITH latest AS (
		    SELECT DISTINCT ON (
		               scope.province,
		               scope.application_year,
		               scope.category,
		               scope.batch
		           )
		           scope.province,
		           scope.application_year,
		           scope.category,
		           scope.batch
		    FROM release r
		    JOIN release_scope scope
		      ON scope.release_id = r.release_id
		    WHERE r.status = 'PUBLISHED'
		      AND r.revoked_at IS NULL
		      AND scope.application_year = $1
		      AND EXISTS (
		          SELECT 1
		          FROM enrollment_plan plan
		          WHERE plan.province = scope.province
		            AND plan.year = scope.application_year
		            AND plan.category = scope.category
		            AND plan.batch = scope.batch
		      )
		      AND EXISTS (
		          SELECT 1
		          FROM score_rank_map score
		          WHERE score.province = scope.province
		            AND score.year = scope.application_year
		            AND score.category = scope.category
		            AND score.batch = scope.batch
		      )
		      AND EXISTS (
		          SELECT 1
		          FROM major_admission admission
		          WHERE admission.province = scope.province
		            AND admission.category = scope.category
		            AND admission.batch = scope.batch
		            AND admission.year < scope.application_year
		      )
		      AND EXISTS (
		          SELECT 1
		          FROM admission_group_lineage lineage
		          WHERE lineage.target_year = scope.application_year
		            AND lineage.target_category = scope.category
		            AND lineage.target_batch = scope.batch
		      )
		    ORDER BY scope.province,
		             scope.application_year,
		             scope.category,
		             scope.batch,
		             r.published_at DESC NULLS LAST,
		             r.created_at DESC,
		             r.release_id DESC
		)
		SELECT province, application_year, category, batch
		FROM latest
		ORDER BY province, application_year, category, batch`,
		supportedYear,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	options := []ProfileScopeOption{}
	for rows.Next() {
		var option ProfileScopeOption
		if err := rows.Scan(
			&option.Province,
			&option.ApplicationYear,
			&option.Category,
			&option.Batch,
		); err != nil {
			return nil, err
		}
		options = append(options, option)
	}
	return options, rows.Err()
}

func resolveProfileScopeAvailability(
	resolution ProfileScopeResolution,
	available []ProfileScopeOption,
	supportedYear int,
) (ProfileScopeResolution, string, string) {
	if resolution.ApplicationYear != supportedYear {
		return resolution, profileScopeUnsupportedYear,
			fmt.Sprintf("当前系统仅支持 %d 年。", supportedYear)
	}
	if resolution.Province == "" {
		return resolution, profileScopeNeedProvince,
			"请提供你在哪个省市参加高考。"
	}
	provinceScopes := make([]ProfileScopeOption, 0)
	for _, option := range available {
		if option.Province == resolution.Province &&
			option.ApplicationYear == resolution.ApplicationYear {
			provinceScopes = append(provinceScopes, option)
		}
	}
	if len(provinceScopes) == 0 {
		return resolution, profileScopeProvinceNotFound,
			fmt.Sprintf(
				"当前系统没有%s %d 年的高考数据。",
				resolution.Province,
				resolution.ApplicationYear,
			)
	}
	if resolution.Category == "" {
		categories := distinctScopeValues(provinceScopes, func(
			option ProfileScopeOption,
		) string {
			return option.Category
		})
		if len(categories) == 1 {
			resolution.Category = categories[0]
		} else {
			return resolution, profileScopeNeedCategory,
				"请选择科类：" + strings.Join(categories, "、") + "。"
		}
	}
	categoryScopes := make([]ProfileScopeOption, 0)
	for _, option := range provinceScopes {
		if option.Category == resolution.Category {
			categoryScopes = append(categoryScopes, option)
		}
	}
	if len(categoryScopes) == 0 {
		return resolution, profileScopeScopeNotFound,
			fmt.Sprintf(
				"当前没有“%s %d 年 %s”对应的可用招生计划或规则数据。",
				resolution.Province,
				resolution.ApplicationYear,
				resolution.Category,
			)
	}
	if resolution.Batch == "" {
		batches := distinctScopeValues(categoryScopes, func(
			option ProfileScopeOption,
		) string {
			return option.Batch
		})
		if len(batches) == 1 {
			resolution.Batch = batches[0]
		} else {
			return resolution, profileScopeNeedBatch,
				"请选择批次：" + strings.Join(batches, "、") + "。"
		}
	}
	for _, option := range categoryScopes {
		if option.Batch == resolution.Batch {
			return resolution, profileScopeReady, "当前报考范围可用。"
		}
	}
	return resolution, profileScopeScopeNotFound, fmt.Sprintf(
		"当前没有“%s %d 年 %s %s”对应的可用招生计划或规则数据。",
		resolution.Province,
		resolution.ApplicationYear,
		resolution.Category,
		resolution.Batch,
	)
}

func distinctScopeValues(
	options []ProfileScopeOption,
	value func(ProfileScopeOption) string,
) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, option := range options {
		item := strings.TrimSpace(value(option))
		if item == "" || seen[item] {
			continue
		}
		seen[item] = true
		result = append(result, item)
	}
	sort.Strings(result)
	return result
}

type explicitProfileScope struct {
	Province        string
	ApplicationYear int
	Category        string
	Batch           string
}

var (
	profileScopeYearBeforeCandidate = regexp.MustCompile(
		`(20\d{2})\s*(?:年|届)?(?:的)?[\p{Han}]{0,12}(?:高考|考生)`,
	)
	profileScopeYearAfterExam = regexp.MustCompile(
		`(?:高考|报考|参加高考)(?:年份|年)?\s*(?:是|为|:|：)?\s*(20\d{2})`,
	)
	profileScopeCategoryPattern = regexp.MustCompile(`物理类|历史类`)
	profileScopeBatchPattern    = regexp.MustCompile(
		`本科提前批|专科提前批|本科批（特殊类型）|本科批|专科批|高职专科批`,
	)
	profileScopeProvincePatterns = buildProfileScopeProvincePatterns()
)

func buildProfileScopeProvincePatterns() []struct {
	pattern  *regexp.Regexp
	province string
} {
	result := make([]struct {
		pattern  *regexp.Regexp
		province string
	}, 0, len(charterProvinceNames))
	for _, province := range charterProvinceNames {
		name := regexp.QuoteMeta(province)
		pattern := regexp.MustCompile(
			`(?:(?:我是|本人是|我在|来自|生源地为?|生源是|户籍在|学籍在)\s*` +
				name +
				`(?:市|省|自治区|壮族自治区|回族自治区|维吾尔自治区)?` +
				`\s*(?:20\d{2}\s*年?)?\s*(?:的)?(?:考生|高考|生源|参加高考))` +
				`|(?:` + name +
				`(?:市|省|自治区|壮族自治区|回族自治区|维吾尔自治区)?` +
				`\s*(?:20\d{2}\s*年?)?\s*(?:的)?(?:考生|高考|参加高考))` +
				`|(?:(?:高考省份|生源省份|生源地|报考省份)\s*(?:是|为|:|：)?\s*` + name + `)`,
		)
		result = append(result, struct {
			pattern  *regexp.Regexp
			province string
		}{pattern: pattern, province: province})
	}
	return result
}

func parseExplicitProfileScope(text string) explicitProfileScope {
	result := explicitProfileScope{}
	bestProvinceAt := -1
	for _, candidate := range profileScopeProvincePatterns {
		location := candidate.pattern.FindStringIndex(text)
		if location != nil && location[0] >= bestProvinceAt {
			bestProvinceAt = location[0]
			result.Province = candidate.province
		}
	}
	for _, pattern := range []*regexp.Regexp{
		profileScopeYearBeforeCandidate,
		profileScopeYearAfterExam,
	} {
		match := pattern.FindAllStringSubmatch(text, -1)
		if len(match) == 0 {
			continue
		}
		var year int
		if _, err := fmt.Sscan(match[len(match)-1][1], &year); err == nil {
			result.ApplicationYear = year
		}
	}
	if match := profileScopeCategoryPattern.FindAllString(text, -1); len(match) > 0 {
		result.Category = match[len(match)-1]
	}
	if match := profileScopeBatchPattern.FindAllString(text, -1); len(match) > 0 {
		result.Batch = match[len(match)-1]
	}
	return result
}

type profileScopeResolveHTTPRequest struct {
	SessionID       string         `json:"session_id"`
	Text            string         `json:"text"`
	Province        string         `json:"province"`
	ApplicationYear int            `json:"application_year"`
	Category        string         `json:"category"`
	Batch           string         `json:"batch"`
	Profile         map[string]any `json:"profile"`
}

func RegisterProfileScopeRoutes(server *khttp.Server, service *Service) {
	route := server.Route("/")
	route.POST("/v1/profile-scope:resolve", func(ctx khttp.Context) error {
		principal, err := service.requirePrincipal(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.profileScopes == nil {
			return status.Error(
				codes.Unavailable,
				"PROFILE_SCOPE_SERVICE_UNAVAILABLE",
			)
		}
		var payload profileScopeResolveHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &payload); err != nil {
			return status.Error(codes.InvalidArgument, "INVALID_REQUEST_BODY")
		}
		_, examYear, category, err := service.requireExamAccount(
			ctx,
			principal,
		)
		if err != nil {
			return err
		}
		payload.ApplicationYear = examYear
		payload.Category = category
		result, err := service.profileScopes.ResolveProfileScope(
			ctx,
			principal,
			ProfileScopeResolveInput{
				SessionID:       payload.SessionID,
				Text:            payload.Text,
				Province:        payload.Province,
				ApplicationYear: payload.ApplicationYear,
				Category:        payload.Category,
				Batch:           payload.Batch,
				Profile:         payload.Profile,
			},
		)
		if err != nil {
			return err
		}
		return ctx.Result(http.StatusOK, result)
	})
}
