// Package middleware 提供 Kratos 中间件：recovery / tracing / ratelimit / auth。
package middleware

import (
	"os"

	"github.com/choucisan/ai-gaokao-counselor/internal/pkg/obs"
	"github.com/go-kratos/kratos/v2/middleware"
	"github.com/go-kratos/kratos/v2/middleware/recovery"
)

// Default 返回一组默认中间件（顺序即执行顺序）。
func Default() []middleware.Middleware {
	return []middleware.Middleware{
		recovery.Recovery(),
		obs.HTTPTraceMiddleware(
			os.Getenv("OTEL_SERVICE_NAME"),
		),
	}
}
