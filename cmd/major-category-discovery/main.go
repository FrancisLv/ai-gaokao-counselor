package main

import (
	"context"
	"encoding/json"
	"flag"
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"github.com/choucisan/ai-gaokao-counselor/internal/gateway"
)

func main() {
	dsn := flag.String(
		"dsn",
		os.Getenv("GATEWAY_DSN"),
		"PostgreSQL DSN",
	)
	workerID := flag.String("worker-id", "", "worker lease owner")
	leaseSeconds := flag.Int("lease-seconds", 60, "lease TTL")
	retryDelaySeconds := flag.Int(
		"retry-delay-seconds",
		30,
		"delay before retrying a failed discovery",
	)
	pollIntervalSeconds := flag.Int(
		"poll-interval-seconds",
		5,
		"watch poll interval in seconds",
	)
	limit := flag.Int("limit", 3, "maximum jobs per poll")
	watch := flag.Bool("watch", false, "poll continuously")
	flag.Parse()

	if *dsn == "" {
		log.Fatal("--dsn or GATEWAY_DSN is required")
	}
	if *leaseSeconds <= 0 || *retryDelaySeconds < 0 || *limit <= 0 {
		log.Fatal("lease/limit must be positive and retry delay non-negative")
	}
	if *watch && *pollIntervalSeconds <= 0 {
		log.Fatal("watch poll interval must be positive")
	}
	ctx := context.Background()
	pool, err := pgxpool.New(ctx, *dsn)
	if err != nil {
		log.Fatal(err)
	}
	defer pool.Close()
	worker, err := gateway.NewMajorCategoryDiscoveryWorker(
		pool,
		gateway.MajorCategoryDiscoveryWorkerOptions{
			WorkerID:      *workerID,
			LeaseDuration: time.Duration(*leaseSeconds) * time.Second,
			RetryDelay: time.Duration(*retryDelaySeconds) *
				time.Second,
		},
	)
	if err != nil {
		log.Fatal(err)
	}

	if !*watch {
		summary, err := worker.ProcessOnce(ctx, *limit)
		if err != nil {
			log.Fatal(err)
		}
		output, _ := json.Marshal(summary)
		os.Stdout.Write(append(output, '\n'))
		return
	}

	watchCtx, stop := signal.NotifyContext(
		ctx,
		syscall.SIGINT,
		syscall.SIGTERM,
	)
	defer stop()
	for {
		summary, err := worker.ProcessOnce(watchCtx, *limit)
		if err != nil && watchCtx.Err() == nil {
			log.Printf("major category discovery failed: %v", err)
		}
		if watchCtx.Err() == nil &&
			(summary.Processed > 0 || err != nil) {
			output, _ := json.Marshal(summary)
			os.Stdout.Write(append(output, '\n'))
		}
		select {
		case <-watchCtx.Done():
			return
		case <-time.After(
			time.Duration(*pollIntervalSeconds) * time.Second,
		):
		}
	}
}
