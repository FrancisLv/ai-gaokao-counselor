package gateway

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"mime"
	"net/http"
	"strconv"
	"strings"
	"time"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
)

const schoolMajorDirectoryHTTPBodyLimit = 32 << 20

type schoolMajorDirectoryImportHTTPRequest struct {
	UniversityID    int64  `json:"university_id"`
	ApplicationYear int    `json:"application_year"`
	FileName        string `json:"file_name"`
	MediaType       string `json:"media_type"`
	ContentBase64   string `json:"content_base64"`
	SourceURL       string `json:"source_url"`
	SourceVersion   string `json:"source_version"`
	FetchedAt       string `json:"fetched_at"`
	DiscoveryJobID  string `json:"discovery_job_id"`
}

func RegisterSchoolMajorDirectoryAdminRoutes(
	server *khttp.Server,
	service *Service,
) {
	route := server.Route("/")
	route.GET("/v1/admin/school-major-directories", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if service.schoolMajorDirectories == nil {
			return status.Error(
				codes.Unavailable,
				"SCHOOL_MAJOR_DIRECTORY_STORE_UNAVAILABLE",
			)
		}
		filter := SchoolMajorDirectorySnapshotFilter{
			UniversityQuery: ctx.Query().Get("university_query"),
			Limit:           100,
		}
		if raw := strings.TrimSpace(
			ctx.Query().Get("application_year"),
		); raw != "" {
			year, err := strconv.Atoi(raw)
			if err != nil || year <= 0 {
				return status.Error(
					codes.InvalidArgument,
					"INVALID_APPLICATION_YEAR",
				)
			}
			filter.ApplicationYear = year
		}
		if raw := strings.TrimSpace(ctx.Query().Get("limit")); raw != "" {
			limit, err := strconv.Atoi(raw)
			if err != nil || limit <= 0 || limit > 200 {
				return status.Error(codes.InvalidArgument, "INVALID_LIMIT")
			}
			filter.Limit = limit
		}
		items, err := service.schoolMajorDirectories.
			ListSchoolMajorDirectorySnapshots(ctx, principal, filter)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"items": items,
		})
	})
	route.POST("/v1/admin/school-major-directories:import", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.schoolMajorDirectories == nil {
			return status.Error(
				codes.Unavailable,
				"SCHOOL_MAJOR_DIRECTORY_STORE_UNAVAILABLE",
			)
		}
		var request schoolMajorDirectoryImportHTTPRequest
		if err := decodeSchoolMajorDirectoryJSONBody(
			ctx.Request(),
			&request,
		); err != nil {
			return status.Error(codes.InvalidArgument, err.Error())
		}
		content, err := base64.StdEncoding.DecodeString(
			strings.TrimSpace(request.ContentBase64),
		)
		if err != nil {
			return status.Error(
				codes.InvalidArgument,
				"DIRECTORY_CONTENT_BASE64_INVALID",
			)
		}
		fetchedAt, err := time.Parse(
			time.RFC3339,
			strings.TrimSpace(request.FetchedAt),
		)
		if err != nil {
			return status.Error(
				codes.InvalidArgument,
				"DIRECTORY_FETCHED_AT_INVALID",
			)
		}
		detail, err := service.schoolMajorDirectories.
			ImportSchoolMajorDirectorySnapshot(
				ctx,
				principal,
				SchoolMajorDirectoryImportInput{
					UniversityID:    request.UniversityID,
					ApplicationYear: request.ApplicationYear,
					FileName:        request.FileName,
					MediaType:       request.MediaType,
					Content:         content,
					SourceURL:       request.SourceURL,
					SourceVersion:   request.SourceVersion,
					FetchedAt:       fetchedAt,
					DiscoveryJobID:  request.DiscoveryJobID,
				},
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, detail)
	})
	route.GET("/v1/admin/school-major-directories/{snapshot_id}", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if service.schoolMajorDirectories == nil {
			return status.Error(
				codes.Unavailable,
				"SCHOOL_MAJOR_DIRECTORY_STORE_UNAVAILABLE",
			)
		}
		detail, err := service.schoolMajorDirectories.
			GetSchoolMajorDirectorySnapshot(
				ctx,
				principal,
				ctx.Vars().Get("snapshot_id"),
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, detail)
	})
	route.POST("/v1/admin/school-major-directories/{snapshot_id}:model-candidates", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.schoolMajorDirectories == nil {
			return status.Error(
				codes.Unavailable,
				"SCHOOL_MAJOR_DIRECTORY_STORE_UNAVAILABLE",
			)
		}
		var payload SchoolMajorDirectoryModelInput
		if err := decodeSchoolMajorDirectoryJSONBody(
			ctx.Request(),
			&payload,
		); err != nil {
			return status.Error(codes.InvalidArgument, err.Error())
		}
		detail, err := service.schoolMajorDirectories.
			RecordSchoolMajorDirectoryModelCandidates(
				ctx,
				principal,
				ctx.Vars().Get("snapshot_id"),
				payload,
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, detail)
	})
	route.GET("/v1/admin/school-major-directories/{snapshot_id}/raw", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if service.schoolMajorDirectories == nil {
			return status.Error(
				codes.Unavailable,
				"SCHOOL_MAJOR_DIRECTORY_STORE_UNAVAILABLE",
			)
		}
		raw, err := service.schoolMajorDirectories.
			GetSchoolMajorDirectoryRawContent(
				ctx,
				principal,
				ctx.Vars().Get("snapshot_id"),
			)
		if err != nil {
			return adminStatusError(err)
		}
		fileName := strings.TrimSpace(raw.FileName)
		if fileName == "" {
			fileName = "school-major-directory-snapshot"
		}
		disposition := mime.FormatMediaType(
			"inline",
			map[string]string{"filename": fileName},
		)
		response := ctx.Response()
		response.Header().Set("Content-Type", raw.MediaType)
		response.Header().Set("Content-Disposition", disposition)
		response.Header().Set("Content-Security-Policy", "sandbox")
		response.Header().Set("X-Content-Type-Options", "nosniff")
		response.Header().Set("Cache-Control", "private, no-store")
		response.Header().Set("X-Content-SHA256", raw.SHA256)
		response.WriteHeader(http.StatusOK)
		_, err = response.Write(raw.Content)
		return err
	})
}

func (s *Service) requireSchoolMajorDirectoryAdmin(
	ctx khttp.Context,
) (string, error) {
	if s.admin == nil {
		return "", status.Error(codes.Unavailable, "ADMIN_SERVICE_UNAVAILABLE")
	}
	principal, err := s.requirePrincipal(ctx)
	if err != nil {
		return "", err
	}
	if err := s.requireAdminRequest(ctx, principal); err != nil {
		return "", err
	}
	return principal, nil
}

func decodeSchoolMajorDirectoryJSONBody(
	request *http.Request,
	target any,
) error {
	body, err := io.ReadAll(io.LimitReader(
		request.Body,
		schoolMajorDirectoryHTTPBodyLimit+1,
	))
	if err != nil {
		return fmt.Errorf("DIRECTORY_REQUEST_BODY_INVALID")
	}
	if len(body) > schoolMajorDirectoryHTTPBodyLimit {
		return fmt.Errorf("DIRECTORY_REQUEST_BODY_TOO_LARGE")
	}
	if err := json.Unmarshal(body, target); err != nil {
		return fmt.Errorf("DIRECTORY_REQUEST_BODY_INVALID")
	}
	return nil
}
