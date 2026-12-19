package gateway

import (
	"net/http"
	"strconv"
	"strings"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	khttp "github.com/go-kratos/kratos/v2/transport/http"
)

func RegisterMajorClassResolutionHistoryRoutes(
	server *khttp.Server,
	service *Service,
) {
	route := server.Route("/")
	route.GET("/v1/admin/major-class-resolution-history", func(ctx khttp.Context) error {
		principal, err := service.requireSchoolMajorDirectoryAdmin(ctx)
		if err != nil {
			return err
		}
		if service.majorClassResolutionHistory == nil {
			return status.Error(
				codes.Unavailable,
				"MAJOR_CLASS_RESOLUTION_HISTORY_UNAVAILABLE",
			)
		}
		filter := MajorClassResolutionHistoryFilter{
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
		view, err := service.majorClassResolutionHistory.
			GetMajorClassResolutionHistory(ctx, principal, filter)
		if err != nil {
			return adminStatusError(err)
		}
		return ctx.Result(http.StatusOK, view)
	})
}
