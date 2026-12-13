package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"strings"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/choucisan/ai-gaokao-counselor/internal/llmgw"
)

func main() {
	var (
		dsn          = flag.String("dsn", "", "LLM gateway PostgreSQL DSN")
		logicalID    = flag.String("logical-call-id", "", "logical call ID pending reconciliation")
		attemptID    = flag.String("attempt-id", "", "provider attempt ID pending reconciliation")
		outcome      = flag.String("outcome", "", "CHARGED or NO_CHARGE")
		inputTokens  = flag.Int64("input-tokens", 0, "provider-confirmed input tokens")
		outputTokens = flag.Int64("output-tokens", 0, "provider-confirmed output tokens")
		evidence     = flag.String("evidence", "", "billing statement or provider evidence reference")
	)
	flag.Parse()

	if strings.TrimSpace(*dsn) == "" {
		*dsn = strings.TrimSpace(os.Getenv("LLMGW_DSN"))
	}
	if *dsn == "" || strings.TrimSpace(*logicalID) == "" ||
		strings.TrimSpace(*attemptID) == "" ||
		strings.TrimSpace(*evidence) == "" {
		fatalf("dsn、logical-call-id、attempt-id 和 evidence 均为必填")
	}
	pool, err := pgxpool.New(context.Background(), *dsn)
	if err != nil {
		fatalf("连接数据库失败: %v", err)
	}
	defer pool.Close()

	reconciler := llmgw.NewReconciler(pool)
	result, err := reconciler.Reconcile(
		context.Background(),
		llmgw.ReconciliationRequest{
			LogicalCallID: strings.TrimSpace(*logicalID),
			AttemptID:     strings.TrimSpace(*attemptID),
			Outcome:       llmgw.ReconciliationOutcome(strings.ToUpper(strings.TrimSpace(*outcome))),
			InputTokens:   *inputTokens,
			OutputTokens:  *outputTokens,
			EvidenceRef:   strings.TrimSpace(*evidence),
		},
	)
	if err != nil {
		fatalf("对账失败: %v", err)
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		fatalf("输出对账结果失败: %v", err)
	}
}

func fatalf(format string, args ...any) {
	_, _ = fmt.Fprintf(os.Stderr, format+"\n", args...)
	os.Exit(1)
}
