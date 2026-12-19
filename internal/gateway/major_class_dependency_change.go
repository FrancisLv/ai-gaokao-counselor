package gateway

import (
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"
)

type MajorClassDependencyChangeInput struct {
	UniversityID    int64
	ApplicationYear int
	ChangeKind      string
	SourceID        string
	SourceSHA256    string
	ClassNames      []string
	Provinces       []string
	Payload         map[string]any
	IdempotencyKey  string
}

type MajorClassDependencyChangeResult struct {
	EventID              string
	RecomputeJobID       string
	RequeuedRuleSetCount int
}

func enqueueMajorClassDependencyChange(
	ctx context.Context,
	tx pgx.Tx,
	input MajorClassDependencyChangeInput,
) (MajorClassDependencyChangeResult, error) {
	classNames := uniqueSortedStringValues(input.ClassNames)
	provinces := uniqueSortedStringValues(input.Provinces)
	payload := input.Payload
	if payload == nil {
		payload = map[string]any{}
	}
	payloadJSON, err := json.Marshal(payload)
	if err != nil {
		return MajorClassDependencyChangeResult{}, err
	}
	idempotencyKey := strings.TrimSpace(input.IdempotencyKey)
	if idempotencyKey == "" {
		return MajorClassDependencyChangeResult{}, fmt.Errorf(
			"MAJOR_CLASS_DEPENDENCY_IDEMPOTENCY_REQUIRED",
		)
	}
	var result MajorClassDependencyChangeResult
	err = tx.QueryRow(ctx, `
		SELECT event_id::text,
		       recompute_job_id::text,
		       requeued_rule_set_count
		FROM enqueue_major_class_dependency_change(
		    $1, $2, $3, $4, $5,
		    $6::text[], $7::text[], $8::jsonb, $9
		)`,
		input.UniversityID,
		input.ApplicationYear,
		strings.TrimSpace(input.ChangeKind),
		strings.TrimSpace(input.SourceID),
		strings.TrimSpace(input.SourceSHA256),
		classNames,
		provinces,
		string(payloadJSON),
		idempotencyKey,
	).Scan(
		&result.EventID,
		&result.RecomputeJobID,
		&result.RequeuedRuleSetCount,
	)
	return result, err
}

func uniqueSortedStringValues(values []string) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, value := range values {
		normalized := strings.TrimSpace(value)
		if normalized == "" || seen[normalized] {
			continue
		}
		seen[normalized] = true
		result = append(result, normalized)
	}
	sort.Strings(result)
	return result
}
