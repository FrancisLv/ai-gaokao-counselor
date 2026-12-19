package gateway

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

const schoolMajorDirectoryMaxContentSize = 20 << 20

type SchoolMajorDirectorySnapshotFilter struct {
	UniversityQuery string
	ApplicationYear int
	Limit           int
}

type SchoolMajorDirectoryImportInput struct {
	UniversityID    int64
	ApplicationYear int
	FileName        string
	MediaType       string
	Content         []byte
	SourceURL       string
	SourceVersion   string
	FetchedAt       time.Time
	DiscoveryJobID  string
}

type SchoolMajorDirectorySnapshot struct {
	SnapshotID             string    `json:"snapshot_id"`
	UniversityID           int64     `json:"university_id"`
	UniversityName         string    `json:"university_name"`
	ApplicationYear        int       `json:"application_year"`
	SourceURL              string    `json:"source_url"`
	SourceVersion          string    `json:"source_version"`
	FetchedAt              time.Time `json:"fetched_at"`
	MediaType              string    `json:"media_type"`
	FileName               string    `json:"file_name"`
	SourceKind             string    `json:"source_kind"`
	ContentSHA256          string    `json:"content_sha256"`
	ContentSize            int       `json:"content_size"`
	ParserVersion          string    `json:"parser_version"`
	LatestRunID            string    `json:"latest_run_id"`
	LatestExtractionMethod string    `json:"latest_extraction_method"`
	LatestStatus           string    `json:"latest_status"`
	CandidateCount         int       `json:"candidate_count"`
	IssueCount             int       `json:"issue_count"`
	RawContentURL          string    `json:"raw_content_url"`
	CreatedBy              string    `json:"created_by"`
	CreatedAt              time.Time `json:"created_at"`
}

type SchoolMajorDirectoryExtractionRun struct {
	RunID            string                          `json:"run_id"`
	SnapshotID       string                          `json:"snapshot_id"`
	ExtractionMethod string                          `json:"extraction_method"`
	ParserVersion    string                          `json:"parser_version"`
	Status           string                          `json:"status"`
	Candidates       []SchoolMajorDirectoryCandidate `json:"candidates"`
	Issues           []SchoolMajorDirectoryIssue     `json:"issues"`
	OutputSHA256     string                          `json:"output_sha256"`
	CreatedBy        string                          `json:"created_by"`
	CreatedAt        time.Time                       `json:"created_at"`
}

type SchoolMajorDirectorySnapshotDetail struct {
	SchoolMajorDirectorySnapshot
	Runs []SchoolMajorDirectoryExtractionRun `json:"runs"`
}

type SchoolMajorDirectoryRawContent struct {
	FileName    string
	MediaType   string
	Content     []byte
	SHA256      string
	ContentSize int
}

type SchoolMajorDirectoryStore interface {
	ListSchoolMajorDirectorySnapshots(
		context.Context,
		string,
		SchoolMajorDirectorySnapshotFilter,
	) ([]SchoolMajorDirectorySnapshot, error)
	GetSchoolMajorDirectorySnapshot(
		context.Context,
		string,
		string,
	) (SchoolMajorDirectorySnapshotDetail, error)
	ImportSchoolMajorDirectorySnapshot(
		context.Context,
		string,
		SchoolMajorDirectoryImportInput,
	) (SchoolMajorDirectorySnapshotDetail, error)
	RecordSchoolMajorDirectoryModelCandidates(
		context.Context,
		string,
		string,
		SchoolMajorDirectoryModelInput,
	) (SchoolMajorDirectorySnapshotDetail, error)
	GetSchoolMajorDirectoryRawContent(
		context.Context,
		string,
		string,
	) (SchoolMajorDirectoryRawContent, error)
}

func (p *PostgresAdmin) ListSchoolMajorDirectorySnapshots(
	ctx context.Context,
	accountID string,
	filter SchoolMajorDirectorySnapshotFilter,
) ([]SchoolMajorDirectorySnapshot, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"DATA_GOVERNANCE",
		"RULE_REVIEWER",
	); err != nil {
		return nil, err
	}
	if filter.Limit <= 0 || filter.Limit > 200 {
		filter.Limit = 100
	}
	rows, err := p.pool.Query(ctx, `
		SELECT snapshot.snapshot_id::text,
		       snapshot.university_id,
		       university.name,
		       snapshot.application_year,
		       snapshot.source_url,
		       snapshot.source_version,
		       snapshot.fetched_at,
		       snapshot.media_type,
		       snapshot.file_name,
		       snapshot.source_kind,
		       snapshot.content_sha256::text,
		       snapshot.content_size,
		       snapshot.parser_version,
		       COALESCE(latest.run_id::text, ''),
		       COALESCE(latest.extraction_method, ''),
		       COALESCE(latest.status, ''),
		       COALESCE(
		           jsonb_array_length(latest.candidates),
		           0
		       ) AS candidate_count,
		       COALESCE(
		           jsonb_array_length(latest.issues),
		           0
		       ) AS issue_count,
		       '/v1/admin/school-major-directories/' ||
		           snapshot.snapshot_id::text || '/raw',
		       snapshot.created_by,
		       snapshot.created_at
		FROM school_major_directory_snapshot snapshot
		JOIN university ON university.id = snapshot.university_id
		LEFT JOIN LATERAL (
		    SELECT run.run_id,
		           run.extraction_method,
		           run.status,
		           run.candidates,
		           run.issues
		    FROM school_major_directory_extraction_run run
		    WHERE run.snapshot_id = snapshot.snapshot_id
		    ORDER BY run.created_at DESC, run.run_id DESC
		    LIMIT 1
		) latest ON TRUE
		WHERE ($1 = '' OR university.name ILIKE '%' || $1 || '%')
		  AND ($2 = 0 OR snapshot.application_year = $2)
		ORDER BY snapshot.created_at DESC,
		         snapshot.university_id,
		         snapshot.snapshot_id
		LIMIT $3`,
		strings.TrimSpace(filter.UniversityQuery),
		filter.ApplicationYear,
		filter.Limit,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []SchoolMajorDirectorySnapshot{}
	for rows.Next() {
		item, err := scanSchoolMajorDirectorySnapshot(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func scanSchoolMajorDirectorySnapshot(
	row pgx.Row,
) (SchoolMajorDirectorySnapshot, error) {
	var item SchoolMajorDirectorySnapshot
	err := row.Scan(
		&item.SnapshotID,
		&item.UniversityID,
		&item.UniversityName,
		&item.ApplicationYear,
		&item.SourceURL,
		&item.SourceVersion,
		&item.FetchedAt,
		&item.MediaType,
		&item.FileName,
		&item.SourceKind,
		&item.ContentSHA256,
		&item.ContentSize,
		&item.ParserVersion,
		&item.LatestRunID,
		&item.LatestExtractionMethod,
		&item.LatestStatus,
		&item.CandidateCount,
		&item.IssueCount,
		&item.RawContentURL,
		&item.CreatedBy,
		&item.CreatedAt,
	)
	return item, err
}

func (p *PostgresAdmin) GetSchoolMajorDirectorySnapshot(
	ctx context.Context,
	accountID string,
	snapshotID string,
) (SchoolMajorDirectorySnapshotDetail, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"DATA_GOVERNANCE",
		"RULE_REVIEWER",
	); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	if _, err := uuid.Parse(strings.TrimSpace(snapshotID)); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: DIRECTORY_SNAPSHOT_ID_INVALID",
			ErrAdminRevisionInvalid,
		)
	}
	detail := SchoolMajorDirectorySnapshotDetail{
		Runs: []SchoolMajorDirectoryExtractionRun{},
	}
	row := p.pool.QueryRow(ctx, `
		SELECT snapshot.snapshot_id::text,
		       snapshot.university_id,
		       university.name,
		       snapshot.application_year,
		       snapshot.source_url,
		       snapshot.source_version,
		       snapshot.fetched_at,
		       snapshot.media_type,
		       snapshot.file_name,
		       snapshot.source_kind,
		       snapshot.content_sha256::text,
		       snapshot.content_size,
		       snapshot.parser_version,
		       COALESCE(latest.run_id::text, ''),
		       COALESCE(latest.extraction_method, ''),
		       COALESCE(latest.status, ''),
		       COALESCE(
		           jsonb_array_length(latest.candidates),
		           0
		       ) AS candidate_count,
		       COALESCE(
		           jsonb_array_length(latest.issues),
		           0
		       ) AS issue_count,
		       '/v1/admin/school-major-directories/' ||
		           snapshot.snapshot_id::text || '/raw',
		       snapshot.created_by,
		       snapshot.created_at
		FROM school_major_directory_snapshot snapshot
		JOIN university ON university.id = snapshot.university_id
		LEFT JOIN LATERAL (
		    SELECT run.run_id,
		           run.extraction_method,
		           run.status,
		           run.candidates,
		           run.issues
		    FROM school_major_directory_extraction_run run
		    WHERE run.snapshot_id = snapshot.snapshot_id
		    ORDER BY run.created_at DESC, run.run_id DESC
		    LIMIT 1
		) latest ON TRUE
		WHERE snapshot.snapshot_id = $1::uuid`,
		snapshotID,
	)
	snapshot, err := scanSchoolMajorDirectorySnapshot(row)
	if errors.Is(err, pgx.ErrNoRows) {
		return SchoolMajorDirectorySnapshotDetail{}, ErrAdminNotFound
	}
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	detail.SchoolMajorDirectorySnapshot = snapshot
	runs, err := p.listSchoolMajorDirectoryRuns(ctx, snapshotID)
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	detail.Runs = runs
	return detail, nil
}

func (p *PostgresAdmin) listSchoolMajorDirectoryRuns(
	ctx context.Context,
	snapshotID string,
) ([]SchoolMajorDirectoryExtractionRun, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT run_id::text,
		       snapshot_id::text,
		       extraction_method,
		       parser_version,
		       status,
		       candidates::text,
		       issues::text,
		       output_sha256::text,
		       created_by,
		       created_at
		FROM school_major_directory_extraction_run
		WHERE snapshot_id = $1::uuid
		ORDER BY created_at DESC, run_id DESC`,
		snapshotID,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []SchoolMajorDirectoryExtractionRun{}
	for rows.Next() {
		item, err := scanSchoolMajorDirectoryRun(rows)
		if err != nil {
			return nil, err
		}
		result = append(result, item)
	}
	return result, rows.Err()
}

func scanSchoolMajorDirectoryRun(
	row pgx.Row,
) (SchoolMajorDirectoryExtractionRun, error) {
	var item SchoolMajorDirectoryExtractionRun
	var candidatesRaw, issuesRaw string
	if err := row.Scan(
		&item.RunID,
		&item.SnapshotID,
		&item.ExtractionMethod,
		&item.ParserVersion,
		&item.Status,
		&candidatesRaw,
		&issuesRaw,
		&item.OutputSHA256,
		&item.CreatedBy,
		&item.CreatedAt,
	); err != nil {
		return SchoolMajorDirectoryExtractionRun{}, err
	}
	item.Candidates = []SchoolMajorDirectoryCandidate{}
	item.Issues = []SchoolMajorDirectoryIssue{}
	if err := json.Unmarshal(
		[]byte(candidatesRaw),
		&item.Candidates,
	); err != nil {
		return SchoolMajorDirectoryExtractionRun{}, err
	}
	if err := json.Unmarshal(
		[]byte(issuesRaw),
		&item.Issues,
	); err != nil {
		return SchoolMajorDirectoryExtractionRun{}, err
	}
	return item, nil
}

func (p *PostgresAdmin) ImportSchoolMajorDirectorySnapshot(
	ctx context.Context,
	accountID string,
	input SchoolMajorDirectoryImportInput,
) (SchoolMajorDirectorySnapshotDetail, error) {
	if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	if input.UniversityID <= 0 ||
		input.ApplicationYear <= 0 ||
		strings.TrimSpace(input.SourceURL) == "" ||
		input.FetchedAt.IsZero() {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: DIRECTORY_IMPORT_FIELDS_REQUIRED",
			ErrAdminRevisionInvalid,
		)
	}
	if len(input.Content) == 0 {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: DIRECTORY_SNAPSHOT_EMPTY",
			ErrAdminRevisionInvalid,
		)
	}
	if len(input.Content) > schoolMajorDirectoryMaxContentSize {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: DIRECTORY_SNAPSHOT_TOO_LARGE",
			ErrAdminRevisionInvalid,
		)
	}
	var universityName, universityWebsite string
	err := p.pool.QueryRow(ctx, `
		SELECT name, COALESCE(website, '')
		FROM university
		WHERE id = $1`,
		input.UniversityID,
	).Scan(&universityName, &universityWebsite)
	if errors.Is(err, pgx.ErrNoRows) {
		return SchoolMajorDirectorySnapshotDetail{}, ErrAdminNotFound
	}
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	if err := validateSchoolMajorDirectorySource(
		input.SourceURL,
		universityWebsite,
	); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: %s",
			ErrAdminRevisionInvalid,
			err.Error(),
		)
	}
	parsed, err := parseSchoolMajorDirectorySnapshot(
		input.Content,
		input.FileName,
		input.MediaType,
	)
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: %s",
			ErrAdminRevisionInvalid,
			err.Error(),
		)
	}
	normalizedMediaType, err := schoolMajorDirectoryMediaType(
		input.FileName,
		input.MediaType,
	)
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: %s",
			ErrAdminRevisionInvalid,
			err.Error(),
		)
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	changeClassNames := []string{}
	if jobID := strings.TrimSpace(input.DiscoveryJobID); jobID != "" {
		if parsedJobID, parseErr := uuid.Parse(jobID); parseErr == nil {
			var triggerClassNames []string
			lookupErr := tx.QueryRow(ctx, `
				SELECT trigger_class_names
				FROM major_category_discovery_job
				WHERE job_id = $1::uuid
				FOR UPDATE`,
				parsedJobID,
			).Scan(&triggerClassNames)
			if lookupErr != nil && !errors.Is(
				lookupErr,
				pgx.ErrNoRows,
			) {
				return SchoolMajorDirectorySnapshotDetail{}, lookupErr
			}
			if lookupErr == nil {
				changeClassNames = triggerClassNames
			}
		}
	}
	stored, err := persistSchoolMajorDirectorySnapshot(
		ctx,
		tx,
		schoolMajorDirectoryPersistInput{
			UniversityID:     input.UniversityID,
			ApplicationYear:  input.ApplicationYear,
			FileName:         input.FileName,
			MediaType:        normalizedMediaType,
			Content:          input.Content,
			SourceURL:        input.SourceURL,
			SourceVersion:    input.SourceVersion,
			FetchedAt:        input.FetchedAt,
			Parsed:           parsed,
			SourceKind:       "MANUAL_UPLOAD",
			HTTPMetadata:     json.RawMessage(`{}`),
			CreatedBy:        accountID,
			ChangeClassNames: changeClassNames,
		},
	)
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	if strings.TrimSpace(input.DiscoveryJobID) != "" {
		if err := completeDiscoveryJobFromManualUpload(
			ctx,
			tx,
			input.DiscoveryJobID,
			accountID,
			input.UniversityID,
			input.ApplicationYear,
			stored.SnapshotID,
			stored.RunID,
			parsed,
			stored.RequeuedRuleSetCount,
			stored.RunReused,
		); err != nil {
			return SchoolMajorDirectorySnapshotDetail{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	return p.GetSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		stored.SnapshotID,
	)
}

type schoolMajorDirectoryPersistInput struct {
	UniversityID     int64
	ApplicationYear  int
	FileName         string
	MediaType        string
	Content          []byte
	SourceURL        string
	SourceVersion    string
	FetchedAt        time.Time
	Parsed           SchoolMajorDirectoryParseResult
	SourceKind       string
	HTTPMetadata     json.RawMessage
	CreatedBy        string
	ChangeClassNames []string
}

type schoolMajorDirectoryPersistResult struct {
	SnapshotID           string
	RunID                string
	SnapshotReused       bool
	RunReused            bool
	RequeuedRuleSetCount int
}

func persistSchoolMajorDirectorySnapshot(
	ctx context.Context,
	tx pgx.Tx,
	input schoolMajorDirectoryPersistInput,
) (schoolMajorDirectoryPersistResult, error) {
	sum := sha256.Sum256(input.Content)
	contentSHA256 := hex.EncodeToString(sum[:])
	sourceVersion := strings.TrimSpace(input.SourceVersion)
	if sourceVersion == "" {
		sourceVersion = "directory-" + contentSHA256[:16]
	}
	parserVersion := input.Parsed.ParserVersion
	if parserVersion == "" {
		parserVersion = schoolMajorDirectoryParserVersion
	}
	runInput := SchoolMajorDirectoryParseResult{
		ParserVersion:    parserVersion,
		ExtractionMethod: SchoolMajorDirectoryMethodDeterministic,
		Status:           input.Parsed.Status,
		Candidates:       input.Parsed.Candidates,
		Issues:           input.Parsed.Issues,
	}
	outputSHA256, candidatesJSON, issuesJSON, err :=
		schoolMajorDirectoryRunPayload(runInput)
	if err != nil {
		return schoolMajorDirectoryPersistResult{}, err
	}
	sourceKind := strings.TrimSpace(input.SourceKind)
	if sourceKind == "" {
		sourceKind = "MANUAL_UPLOAD"
	}
	httpMetadata := input.HTTPMetadata
	if len(httpMetadata) == 0 {
		httpMetadata = json.RawMessage(`{}`)
	}
	result := schoolMajorDirectoryPersistResult{}
	err = tx.QueryRow(ctx, `
		INSERT INTO school_major_directory_snapshot (
		    university_id, application_year, source_url,
		    source_version, fetched_at, media_type, file_name,
		    source_kind, http_metadata,
		    content_sha256, content_size, parser_version,
		    parsed_text, raw_content, created_by
		) VALUES (
		    $1, $2, $3, $4, $5, $6, $7,
		    $8, $9::jsonb,
		    $10, $11, $12, $13, $14, $15
		)
		ON CONFLICT (
		    university_id, application_year, source_url,
		    source_version, content_sha256, parser_version
		) DO NOTHING
		RETURNING snapshot_id::text`,
		input.UniversityID,
		input.ApplicationYear,
		strings.TrimSpace(input.SourceURL),
		sourceVersion,
		input.FetchedAt,
		input.MediaType,
		strings.TrimSpace(input.FileName),
		sourceKind,
		string(httpMetadata),
		contentSHA256,
		len(input.Content),
		parserVersion,
		input.Parsed.ParsedText,
		input.Content,
		input.CreatedBy,
	).Scan(&result.SnapshotID)
	if errors.Is(err, pgx.ErrNoRows) {
		result.SnapshotReused = true
		err = tx.QueryRow(ctx, `
			SELECT snapshot_id::text
			FROM school_major_directory_snapshot
			WHERE university_id = $1
			  AND application_year = $2
			  AND source_url = $3
			  AND source_version = $4
			  AND content_sha256 = $5
			  AND parser_version = $6`,
			input.UniversityID,
			input.ApplicationYear,
			strings.TrimSpace(input.SourceURL),
			sourceVersion,
			contentSHA256,
			parserVersion,
		).Scan(&result.SnapshotID)
	}
	if err != nil {
		return schoolMajorDirectoryPersistResult{}, err
	}
	err = tx.QueryRow(ctx, `
		INSERT INTO school_major_directory_extraction_run (
		    snapshot_id, extraction_method, parser_version,
		    status, candidates, issues, output_sha256,
		    created_by
		) VALUES (
		    $1::uuid, $2, $3, $4, $5::jsonb,
		    $6::jsonb, $7, $8
		)
		ON CONFLICT (
		    snapshot_id, extraction_method, output_sha256
		) DO NOTHING
		RETURNING run_id::text`,
		result.SnapshotID,
		runInput.ExtractionMethod,
		parserVersion,
		runInput.Status,
		candidatesJSON,
		issuesJSON,
		outputSHA256,
		input.CreatedBy,
	).Scan(&result.RunID)
	if errors.Is(err, pgx.ErrNoRows) {
		result.RunReused = true
		err = tx.QueryRow(ctx, `
			SELECT run_id::text
			FROM school_major_directory_extraction_run
			WHERE snapshot_id = $1::uuid
			  AND extraction_method = $2
			  AND output_sha256 = $3`,
			result.SnapshotID,
			runInput.ExtractionMethod,
			outputSHA256,
		).Scan(&result.RunID)
	}
	if err != nil {
		return schoolMajorDirectoryPersistResult{}, err
	}
	if !result.RunReused {
		classNames := append(
			[]string(nil),
			input.ChangeClassNames...,
		)
		for _, candidate := range input.Parsed.Candidates {
			if candidate.NormalizedClassName != "" {
				classNames = append(
					classNames,
					candidate.NormalizedClassName,
				)
			}
		}
		classNames = uniqueSortedStringValues(classNames)
		if len(classNames) > 0 {
			change, err := enqueueMajorClassDependencyChange(
				ctx,
				tx,
				MajorClassDependencyChangeInput{
					UniversityID:    input.UniversityID,
					ApplicationYear: input.ApplicationYear,
					ChangeKind:      "OFFICIAL_SNAPSHOT",
					SourceID: result.SnapshotID +
						":" + result.RunID,
					SourceSHA256: contentSHA256,
					ClassNames:   classNames,
					Payload: map[string]any{
						"snapshot_id":       result.SnapshotID,
						"extraction_run_id": result.RunID,
						"source_url": strings.TrimSpace(
							input.SourceURL,
						),
						"source_kind":    sourceKind,
						"content_sha256": contentSHA256,
						"parser_version": parserVersion,
					},
					IdempotencyKey: "OFFICIAL_SNAPSHOT:" +
						result.SnapshotID + ":" + result.RunID,
				},
			)
			if err != nil {
				return schoolMajorDirectoryPersistResult{}, err
			}
			result.RequeuedRuleSetCount =
				change.RequeuedRuleSetCount
		}
	}
	return result, nil
}

func (p *PostgresAdmin) RecordSchoolMajorDirectoryModelCandidates(
	ctx context.Context,
	accountID string,
	snapshotID string,
	input SchoolMajorDirectoryModelInput,
) (SchoolMajorDirectorySnapshotDetail, error) {
	if err := p.RequireRole(ctx, accountID, "DATA_GOVERNANCE"); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	if _, err := uuid.Parse(strings.TrimSpace(snapshotID)); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, fmt.Errorf(
			"%w: DIRECTORY_SNAPSHOT_ID_INVALID",
			ErrAdminRevisionInvalid,
		)
	}
	var parsedText, parserVersion string
	err := p.pool.QueryRow(ctx, `
		SELECT parsed_text, parser_version
		FROM school_major_directory_snapshot
		WHERE snapshot_id = $1::uuid`,
		snapshotID,
	).Scan(&parsedText, &parserVersion)
	if errors.Is(err, pgx.ErrNoRows) {
		return SchoolMajorDirectorySnapshotDetail{}, ErrAdminNotFound
	}
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	result := validateSchoolMajorDirectoryModelCandidates(
		parsedText,
		input.Candidates,
	)
	if len(input.Candidates) == 0 {
		result.Status = SchoolMajorDirectoryStatusFailed
		result.Issues = append(
			result.Issues,
			SchoolMajorDirectoryIssue{
				Code:    "MODEL_CANDIDATES_REQUIRED",
				Message: "没有提交模型辅助候选",
			},
		)
	}
	result.ParserVersion = parserVersion
	if result.ParserVersion == "" {
		result.ParserVersion = schoolMajorDirectoryParserVersion
	}
	outputSHA256, candidatesJSON, issuesJSON, err :=
		schoolMajorDirectoryRunPayload(result)
	if err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	if _, err := p.pool.Exec(ctx, `
		INSERT INTO school_major_directory_extraction_run (
		    snapshot_id, extraction_method, parser_version,
		    status, candidates, issues, output_sha256,
		    created_by
		) VALUES (
		    $1::uuid, $2, $3, $4, $5::jsonb,
		    $6::jsonb, $7, $8
		)
		ON CONFLICT (
		    snapshot_id, extraction_method, output_sha256
		) DO NOTHING`,
		snapshotID,
		result.ExtractionMethod,
		result.ParserVersion,
		result.Status,
		candidatesJSON,
		issuesJSON,
		outputSHA256,
		accountID,
	); err != nil {
		return SchoolMajorDirectorySnapshotDetail{}, err
	}
	return p.GetSchoolMajorDirectorySnapshot(
		ctx,
		accountID,
		snapshotID,
	)
}

func (p *PostgresAdmin) GetSchoolMajorDirectoryRawContent(
	ctx context.Context,
	accountID string,
	snapshotID string,
) (SchoolMajorDirectoryRawContent, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"DATA_GOVERNANCE",
		"RULE_REVIEWER",
	); err != nil {
		return SchoolMajorDirectoryRawContent{}, err
	}
	if _, err := uuid.Parse(strings.TrimSpace(snapshotID)); err != nil {
		return SchoolMajorDirectoryRawContent{}, fmt.Errorf(
			"%w: DIRECTORY_SNAPSHOT_ID_INVALID",
			ErrAdminRevisionInvalid,
		)
	}
	var raw SchoolMajorDirectoryRawContent
	err := p.pool.QueryRow(ctx, `
		SELECT file_name, media_type, raw_content,
		       content_sha256::text, content_size
		FROM school_major_directory_snapshot
		WHERE snapshot_id = $1::uuid`,
		snapshotID,
	).Scan(
		&raw.FileName,
		&raw.MediaType,
		&raw.Content,
		&raw.SHA256,
		&raw.ContentSize,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return SchoolMajorDirectoryRawContent{}, ErrAdminNotFound
	}
	return raw, err
}

func schoolMajorDirectoryRunPayload(
	result SchoolMajorDirectoryParseResult,
) (string, string, string, error) {
	if result.Candidates == nil {
		result.Candidates = []SchoolMajorDirectoryCandidate{}
	}
	if result.Issues == nil {
		result.Issues = []SchoolMajorDirectoryIssue{}
	}
	candidatesPayload, err := json.Marshal(result.Candidates)
	if err != nil {
		return "", "", "", err
	}
	issuesPayload, err := json.Marshal(result.Issues)
	if err != nil {
		return "", "", "", err
	}
	outputPayload, err := json.Marshal(struct {
		ParserVersion    string                          `json:"parser_version"`
		ExtractionMethod string                          `json:"extraction_method"`
		Status           string                          `json:"status"`
		Candidates       []SchoolMajorDirectoryCandidate `json:"candidates"`
		Issues           []SchoolMajorDirectoryIssue     `json:"issues"`
	}{
		ParserVersion:    result.ParserVersion,
		ExtractionMethod: result.ExtractionMethod,
		Status:           result.Status,
		Candidates:       result.Candidates,
		Issues:           result.Issues,
	})
	if err != nil {
		return "", "", "", err
	}
	sum := sha256.Sum256(outputPayload)
	return hex.EncodeToString(sum[:]),
		string(candidatesPayload),
		string(issuesPayload),
		nil
}
