package gateway

import (
	"net/http"
	"strconv"
	"strings"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
)

type majorCategoryDiscoveryRetryHTTPRequest struct {
	Reason         string `json:"reason"`
	IdempotencyKey string `json:"idempotency_key"`
}

func RegisterMajorCategoryDiscoveryAdminRoutes(
	server *khttp.Server,
	service *Service,
) {
	route := server.Route("/")
	route.GET("/v1/admin/major-category-discovery-jobs", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if service.majorCategoryDiscoveryJobs == nil {
			return status.Error(
				codes.Unavailable,
				"MAJOR_CATEGORY_DISCOVERY_STORE_UNAVAILABLE",
			)
		}
		filter := MajorCategoryDiscoveryJobFilter{
			UniversityQuery: ctx.Query().Get("university_query"),
			Status:          ctx.Query().Get("status"),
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
		items, err := service.majorCategoryDiscoveryJobs.
			ListMajorCategoryDiscoveryJobs(ctx, principal, filter)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, map[string]any{
			"items": items,
		})
	})
	route.POST("/v1/admin/major-category-discovery-jobs/{job_id}:retry", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if err := validateCSRF(ctx); err != nil {
			return err
		}
		if service.majorCategoryDiscoveryJobs == nil {
			return status.Error(
				codes.Unavailable,
				"MAJOR_CATEGORY_DISCOVERY_STORE_UNAVAILABLE",
			)
		}
		var request majorCategoryDiscoveryRetryHTTPRequest
		if err := decodeJSONBody(ctx.Request(), &request); err != nil {
			return status.Error(
				codes.InvalidArgument,
				"INVALID_REQUEST_BODY",
			)
		}
		item, err := service.majorCategoryDiscoveryJobs.
			RetryMajorCategoryDiscoveryJob(
				ctx,
				principal,
				ctx.Vars().Get("job_id"),
				request.Reason,
				request.IdempotencyKey,
			)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, item)
	})
}
