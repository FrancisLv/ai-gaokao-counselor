package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

type CharterImportBatch struct {
	ImportID      string              `json:"import_id"`
	SourceChannel string              `json:"source_channel"`
	ManifestSHA   string              `json:"manifest_sha256"`
	Status        string              `json:"status"`
	CreatedBy     string              `json:"created_by"`
	CreatedAt     time.Time           `json:"created_at"`
	Items         []CharterImportItem `json:"items"`
}

type CharterImportBatchSummary struct {
	ImportID        string                  `json:"import_id"`
	SourceChannel   string                  `json:"source_channel"`
	ManifestSHA     string                  `json:"manifest_sha256"`
	Status          string                  `json:"status"`
	CreatedBy       string                  `json:"created_by"`
	CreatedAt       time.Time               `json:"created_at"`
	FileCount       int                     `json:"file_count"`
	UniversityNames []string                `json:"university_names"`
	DocumentTitles  []string                `json:"document_titles"`
	Materials       []CharterImportMaterial `json:"materials"`
}

type CharterImportMaterial struct {
	CharterID       string    `json:"charter_id"`
	RevisionID      string    `json:"revision_id"`
	FileName        string    `json:"file_name"`
	Title           string    `json:"title"`
	UniversityID    int64     `json:"university_id"`
	UniversityName  string    `json:"university_name"`
	ApplicationYear int       `json:"application_year"`
	Status          string    `json:"status"`
	CreatedAt       time.Time `json:"created_at"`
	IsCurrent       bool      `json:"is_current"`
}

type CharterDuplicateInspection struct {
	Exists     bool   `json:"exists"`
	Exact      bool   `json:"exact"`
	CharterID  string `json:"charter_id"`
	RevisionID string `json:"revision_id"`
	ImportID   string `json:"import_id"`
	Title      string `json:"title"`
	Status     string `json:"status"`
}

type CharterImportItem struct {
	ItemIndex             int                        `json:"item_index"`
	RevisionID            string                     `json:"revision_id"`
	CharterID             string                     `json:"charter_id"`
	FileName              string                     `json:"file_name"`
	Title                 string                     `json:"title"`
	UniversityID          int64                      `json:"university_id"`
	SchoolID              string                     `json:"school_id"`
	ApplicationYear       int                        `json:"application_year"`
	SourceURI             string                     `json:"source_uri"`
	AcquiredFromURI       string                     `json:"acquired_from_uri"`
	SourceURIType         string                     `json:"source_uri_type"`
	Provinces             []string                   `json:"provinces"`
	Categories            []string                   `json:"categories"`
	Batches               []string                   `json:"batches"`
	EffectiveFrom         string                     `json:"effective_from"`
	EffectiveTo           string                     `json:"effective_to"`
	AcquiredMethod        string                     `json:"acquired_method"`
	FileSHA256            string                     `json:"file_sha256"`
	Status                string                     `json:"status"`
	Provenance            string                     `json:"provenance_status"`
	ErrorCode             string                     `json:"error_code"`
	ErrorMessage          string                     `json:"error_message"`
	RuleExtractionBatchID string                     `json:"rule_extraction_batch_id"`
	ExtractionProgress    *CharterExtractionProgress `json:"extraction_progress,omitempty"`
	CreatedAt             time.Time                  `json:"created_at"`
}

type CharterExtractionProgress struct {
	BatchID             string `json:"batch_id"`
	ProgressState       string `json:"progress_state"`
	CompletedBatchCount int    `json:"completed_batch_count"`
	TotalBatchCount     int    `json:"total_batch_count"`
	ProcessedUnitCount  int    `json:"processed_unit_count"`
	TotalUnitCount      int    `json:"total_unit_count"`
	Retryable           bool   `json:"retryable"`
	FailureCode         string `json:"failure_code"`
}

type CharterUniversity struct {
	UniversityID int64  `json:"university_id"`
	SchoolID     string `json:"school_id"`
	Name         string `json:"name"`
	Province     string `json:"province"`
}

type PostgresCharterImports struct {
	pool    *pgxpool.Pool
	objects CharterObjectStore
	parser  CharterTextParser
}

func NewPostgresCharterImports(
	pool *pgxpool.Pool,
	objects CharterObjectStore,
) (*PostgresCharterImports, error) {
	if pool == nil || objects == nil {
		return nil, fmt.Errorf("charter import dependencies are required")
	}
	return &PostgresCharterImports{
		pool:    pool,
		objects: objects,
		parser:  DefaultCharterTextParser{},
	}, nil
}

func (p *PostgresCharterImports) ImportCharterBatch(
	ctx context.Context,
	actor string,
	request CharterImportRequest,
) (CharterImportBatch, error) {
	plan, err := buildCharterImportPlan(request)
	if err != nil {
		return CharterImportBatch{}, err
	}
	existing, err := p.GetCharterImport(ctx, plan.ImportID)
	if err == nil {
		if !retryableFailedCharterImport(existing) {
			return existing, nil
		}
		if err := p.deleteEmptyFailedCharterImport(ctx, plan.ImportID); err != nil {
			return CharterImportBatch{}, err
		}
	} else if !errors.Is(err, ErrAdminNotFound) {
		return CharterImportBatch{}, err
	}
	unchangedImportID, err := p.findUnchangedCorrectionImport(ctx, plan)
	if err != nil {
		return CharterImportBatch{}, err
	}
	if unchangedImportID != "" {
		return p.GetCharterImport(ctx, unchangedImportID)
	}
	storedURIs := make(map[string]string, len(plan.Items))
	for _, item := range plan.Items {
		if item.Status == "FAILED" {
			continue
		}
		file := request.Files[item.FileName]
		extension := strings.ToLower(filepath.Ext(item.FileName))
		key := "charters/" + item.Revision.FileSHA256[:2] + "/" +
			item.Revision.FileSHA256 + extension
		uri, err := p.objects.Put(ctx, key, file.Content, item.Revision.MediaType)
		if err != nil {
			return CharterImportBatch{}, err
		}
		storedURIs[item.FileName] = uri
	}

	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterImportBatch{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	tag, err := tx.Exec(ctx, `
		INSERT INTO charter_import_batch (
			import_id, source_channel, manifest_sha256,
			status, created_by
		) VALUES ($1, $2, $3, 'VALIDATING', $4)
		ON CONFLICT (import_id) DO NOTHING`,
		plan.ImportID,
		plan.SourceChannel,
		plan.PlanSHA256,
		actor,
	)
	if err != nil {
		return CharterImportBatch{}, err
	}
	if tag.RowsAffected() == 0 {
		if err := tx.Commit(ctx); err != nil {
			return CharterImportBatch{}, err
		}
		return p.GetCharterImport(ctx, plan.ImportID)
	}
	statuses := make([]string, 0, len(plan.Items))
	for _, item := range plan.Items {
		if item.Status == "FAILED" {
			statuses = append(statuses, "FAILED")
			if _, err := tx.Exec(ctx, `
				INSERT INTO charter_import_item (
					import_id, item_index, revision_id, file_name,
					status, error_code, error_message
				) VALUES ($1, $2, NULL, $3, 'FAILED', $4, $5)`,
				plan.ImportID,
				item.Index,
				item.FileName,
				item.ErrorCode,
				item.ErrorMessage,
			); err != nil {
				return CharterImportBatch{}, err
			}
			if _, err := tx.Exec(ctx, `
				INSERT INTO charter_import_event (
					import_id, event_kind, actor, reason
				) VALUES ($1, 'VALIDATION_FAILED', $2, $3)`,
				plan.ImportID,
				actor,
				item.ErrorCode+": "+item.ErrorMessage,
			); err != nil {
				return CharterImportBatch{}, err
			}
			continue
		}
		revisionID, revisionStatus, err := p.persistCharterRevision(
			ctx,
			tx,
			actor,
			item.Revision,
			storedURIs[item.FileName],
		)
		if err != nil {
			if _, updateErr := tx.Exec(ctx, `
				UPDATE charter_import_batch
				SET status = 'FAILED', updated_at = NOW()
				WHERE import_id = $1`,
				plan.ImportID,
			); updateErr != nil {
				return CharterImportBatch{}, updateErr
			}
			if err := tx.Commit(ctx); err != nil {
				return CharterImportBatch{}, err
			}
			return CharterImportBatch{}, err
		}
		statuses = append(statuses, revisionStatus)
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_import_item (
				import_id, item_index, revision_id, file_name, status
			) VALUES ($1, $2, $3::uuid, $4, $5)
			ON CONFLICT (import_id, item_index) DO NOTHING`,
			plan.ImportID,
			item.Index,
			revisionID,
			item.FileName,
			revisionStatus,
		); err != nil {
			return CharterImportBatch{}, err
		}
		eventKind := "FILE_STORED"
		if item.Revision.SupersedesRevisionID != "" {
			eventKind = "CORRECTED"
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_import_event (
				import_id, revision_id, event_kind, actor, payload
			) VALUES ($1, $2::uuid, $3, $4, $5::jsonb)`,
			plan.ImportID,
			revisionID,
			eventKind,
			actor,
			mustJSON(map[string]any{
				"file_name":   item.FileName,
				"file_sha256": item.Revision.FileSHA256,
				"storage_uri": storedURIs[item.FileName],
				"source_uri":  item.Revision.SourceURI,
				"provenance":  item.Revision.ProvenanceStatus,
			}),
		); err != nil {
			return CharterImportBatch{}, err
		}
	}
	batchStatus := charterImportBatchStatus(statuses)
	if _, err := tx.Exec(ctx, `
		UPDATE charter_import_batch
		SET status = $2, updated_at = NOW()
		WHERE import_id = $1`,
		plan.ImportID,
		batchStatus,
	); err != nil {
		return CharterImportBatch{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_import_event (
			import_id, event_kind, actor, payload
		) VALUES (
			$1, 'IMPORT_CREATED', $2,
			jsonb_build_object('status', $3::text)
		)`,
		plan.ImportID,
		actor,
		batchStatus,
	); err != nil {
		return CharterImportBatch{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterImportBatch{}, err
	}
	batch, err := p.GetCharterImport(ctx, plan.ImportID)
	if err != nil {
		return CharterImportBatch{}, err
	}
	for _, status := range statuses {
		if status == "STAGED" {
			return p.ParseCharterImport(ctx, actor, plan.ImportID)
		}
	}
	return batch, nil
}

func (p *PostgresCharterImports) findUnchangedCorrectionImport(
	ctx context.Context,
	plan CharterImportPlan,
) (string, error) {
	if len(plan.Items) != 1 ||
		plan.Items[0].Status == "FAILED" ||
		plan.Items[0].Revision.SupersedesRevisionID == "" {
		return "", nil
	}
	revision := plan.Items[0].Revision
	var currentRevisionID, currentHash, currentTitle, currentSourceURI string
	var currentProvinces, currentCategories, currentBatches []string
	err := p.pool.QueryRow(ctx, `
		SELECT current_revision_id::text,
		       revision.file_sha256, revision.title,
		       COALESCE(revision.source_uri, ''),
		       revision.provinces, revision.categories, revision.batches
		FROM charter_identity identity
		JOIN charter_revision revision
		  ON revision.revision_id = identity.current_revision_id
		WHERE identity.university_id = $1
		  AND identity.application_year = $2
		  AND identity.document_type = 'charter'`,
		revision.UniversityID,
		revision.ApplicationYear,
	).Scan(
		&currentRevisionID,
		&currentHash,
		&currentTitle,
		&currentSourceURI,
		&currentProvinces,
		&currentCategories,
		&currentBatches,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	if !charterRevisionMatchesPlan(
		currentHash,
		currentTitle,
		currentSourceURI,
		currentProvinces,
		currentCategories,
		currentBatches,
		revision,
	) {
		return "", nil
	}
	var importID string
	err = p.pool.QueryRow(ctx, `
		SELECT item.import_id
		FROM charter_import_item item
		JOIN charter_import_batch batch
		  ON batch.import_id = item.import_id
		WHERE item.revision_id = $1::uuid
		  AND batch.status <> 'VOIDED'
		ORDER BY batch.created_at DESC, batch.import_id DESC
		LIMIT 1`,
		currentRevisionID,
	).Scan(&importID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", nil
	}
	return importID, err
}

func charterRevisionMatchesPlan(
	currentHash string,
	currentTitle string,
	currentSourceURI string,
	currentProvinces []string,
	currentCategories []string,
	currentBatches []string,
	revision CharterRevisionPlan,
) bool {
	return currentHash == revision.FileSHA256 &&
		currentTitle == revision.Title &&
		currentSourceURI == revision.SourceURI &&
		stringSlicesEqual(currentProvinces, revision.Provinces) &&
		stringSlicesEqual(currentCategories, revision.Categories) &&
		stringSlicesEqual(currentBatches, revision.Batches)
}

func retryableFailedCharterImport(batch CharterImportBatch) bool {
	return batch.Status == "FAILED" && len(batch.Items) == 0
}

func (p *PostgresCharterImports) deleteEmptyFailedCharterImport(
	ctx context.Context,
	importID string,
) error {
	_, err := p.pool.Exec(ctx, `
		DELETE FROM charter_import_batch batch
		WHERE batch.import_id = $1
		  AND batch.status = 'FAILED'
		  AND NOT EXISTS (
		      SELECT 1
		      FROM charter_import_item item
		      WHERE item.import_id = batch.import_id
		  )`,
		importID,
	)
	return err
}

func (p *PostgresCharterImports) InferCharterMetadata(
	ctx context.Context,
	fileName string,
	file CharterSourceFile,
) (CharterManifestDocument, error) {
	fileName = strings.TrimSpace(fileName)
	if fileName == "" || filepath.Base(fileName) != fileName {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_FILE_NAME_INVALID",
		)
	}
	extension := strings.ToLower(filepath.Ext(fileName))
	if !charterAllowedExtensions[extension] {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_FILE_TYPE_UNSUPPORTED",
		)
	}
	if len(file.Content) == 0 {
		return CharterManifestDocument{}, fmt.Errorf("METADATA_FILE_EMPTY")
	}
	if int64(len(file.Content)) > charterMaxFileSize {
		return CharterManifestDocument{}, fmt.Errorf("METADATA_FILE_TOO_LARGE")
	}
	if extension == ".pdf" &&
		!bytes.HasPrefix(file.Content, []byte("%PDF")) {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_FILE_TYPE_MISMATCH",
		)
	}
	if extension != ".pdf" && !utf8.Valid(file.Content) {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_FILE_ENCODING_INVALID",
		)
	}
	parsed, err := p.parser.Parse(ctx, fileName, file.MediaType, file.Content)
	if err != nil {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_PARSE_FAILED: %w",
			err,
		)
	}
	if parsed.OCRPending || strings.TrimSpace(parsed.Text) == "" {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_PARSE_FAILED: 文件正文为空或为扫描件，需先完成 OCR",
		)
	}
	candidate := inferCharterMetadataCandidate(fileName, parsed)
	university, resolved, err := p.resolveCharterUniversity(
		ctx,
		candidate.SchoolID,
		candidate.EnrollmentCode,
		candidate.SchoolName,
	)
	if err != nil {
		return CharterManifestDocument{}, err
	}
	if !resolved && candidate.SchoolName != "" {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_UNIVERSITY_NOT_FOUND: %s",
			candidate.SchoolName,
		)
	}
	if candidate.Title == "" && resolved && candidate.ApplicationYear > 0 {
		candidate.Title = fmt.Sprintf(
			"%s%d年招生章程",
			university.Name,
			candidate.ApplicationYear,
		)
	}
	missing := charterMetadataMissingFields(candidate, resolved)
	if len(missing) > 0 {
		return CharterManifestDocument{}, fmt.Errorf(
			"METADATA_INCOMPLETE: 无法识别%s，请上传包含这些信息的完整章程",
			strings.Join(missing, "、"),
		)
	}
	return CharterManifestDocument{
		UniversityID:    university.UniversityID,
		SchoolID:        university.SchoolID,
		ApplicationYear: candidate.ApplicationYear,
		Title:           candidate.Title,
		Provinces:       candidate.Provinces,
		Categories:      candidate.Categories,
		Batches:         candidate.Batches,
		SourceURI:       candidate.SourceURI,
		AcquiredFromURI: candidate.AcquiredFromURI,
		AcquiredAt:      time.Now().UTC().Format(time.RFC3339),
		AcquiredMethod:  "MANUAL_FILE_UPLOAD",
		EffectiveFrom: fmt.Sprintf(
			"%04d-01-01",
			candidate.ApplicationYear,
		),
		FileName: fileName,
	}, nil
}

func (p *PostgresCharterImports) InspectCharterDuplicate(
	ctx context.Context,
	document CharterManifestDocument,
	file CharterSourceFile,
) (CharterDuplicateInspection, error) {
	fileHash := sha256.Sum256(file.Content)
	revision := CharterRevisionPlan{
		UniversityID:    document.UniversityID,
		ApplicationYear: document.ApplicationYear,
		Title:           strings.TrimSpace(document.Title),
		Provinces:       normalizedStrings(document.Provinces),
		Categories:      normalizedStrings(document.Categories),
		Batches:         normalizedStrings(document.Batches),
		SourceURI:       strings.TrimSpace(document.SourceURI),
		FileSHA256:      hex.EncodeToString(fileHash[:]),
	}
	var inspection CharterDuplicateInspection
	var currentHash, currentTitle, currentSourceURI string
	var currentProvinces, currentCategories, currentBatches []string
	err := p.pool.QueryRow(ctx, `
		SELECT identity.charter_id::text,
		       revision.revision_id::text,
		       COALESCE(owner.import_id, ''),
		       revision.title,
		       revision.status,
		       revision.file_sha256,
		       COALESCE(revision.source_uri, ''),
		       revision.provinces,
		       revision.categories,
		       revision.batches
		FROM charter_identity identity
		JOIN charter_revision revision
		  ON revision.revision_id = identity.current_revision_id
		LEFT JOIN LATERAL (
		    SELECT item.import_id
		    FROM charter_import_item item
		    JOIN charter_import_batch batch
		      ON batch.import_id = item.import_id
		    WHERE item.revision_id = revision.revision_id
		      AND batch.status <> 'VOIDED'
		    ORDER BY batch.created_at DESC, batch.import_id DESC
		    LIMIT 1
		) owner ON TRUE
		WHERE identity.university_id = $1
		  AND identity.application_year = $2
		  AND identity.document_type = 'charter'`,
		document.UniversityID,
		document.ApplicationYear,
	).Scan(
		&inspection.CharterID,
		&inspection.RevisionID,
		&inspection.ImportID,
		&currentTitle,
		&inspection.Status,
		&currentHash,
		&currentSourceURI,
		&currentProvinces,
		&currentCategories,
		&currentBatches,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterDuplicateInspection{}, nil
	}
	if err != nil {
		return CharterDuplicateInspection{}, err
	}
	inspection.Exists = true
	inspection.Title = currentTitle
	inspection.Exact = charterRevisionMatchesPlan(
		currentHash,
		currentTitle,
		currentSourceURI,
		currentProvinces,
		currentCategories,
		currentBatches,
		revision,
	)
	return inspection, nil
}

func (p *PostgresCharterImports) resolveCharterUniversity(
	ctx context.Context,
	schoolID string,
	enrollmentCode string,
	schoolName string,
) (CharterUniversity, bool, error) {
	identifiers := []struct {
		column string
		value  string
	}{
		{column: "school_id", value: strings.TrimSpace(schoolID)},
		{column: "enrollment_code", value: strings.TrimSpace(enrollmentCode)},
		{column: "btrim(name)", value: strings.TrimSpace(schoolName)},
	}
	for _, identifier := range identifiers {
		if identifier.value == "" {
			continue
		}
		university, found, err := p.lookupCharterUniversity(
			ctx,
			identifier.column,
			identifier.value,
		)
		if err != nil {
			return CharterUniversity{}, false, fmt.Errorf(
				"METADATA_UNIVERSITY_LOOKUP_FAILED: %w",
				err,
			)
		}
		if found {
			return university, true, nil
		}
	}
	return CharterUniversity{}, false, nil
}

func (p *PostgresCharterImports) lookupCharterUniversity(
	ctx context.Context,
	column string,
	value string,
) (CharterUniversity, bool, error) {
	query := fmt.Sprintf(`
		SELECT id, COALESCE(school_id, ''), name, province
		FROM university
		WHERE %s = $1
		ORDER BY id
		LIMIT 1`,
		column,
	)
	var university CharterUniversity
	err := p.pool.QueryRow(ctx, query, value).Scan(
		&university.UniversityID,
		&university.SchoolID,
		&university.Name,
		&university.Province,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterUniversity{}, false, nil
	}
	if err != nil {
		return CharterUniversity{}, false, err
	}
	return university, true, nil
}

func (p *PostgresCharterImports) persistCharterRevision(
	ctx context.Context,
	tx pgx.Tx,
	actor string,
	revision CharterRevisionPlan,
	fileURI string,
) (string, string, error) {
	var charterID string
	var currentRevisionID *string
	err := tx.QueryRow(ctx, `
		INSERT INTO charter_identity (
			university_id, application_year, document_type
		) VALUES ($1, $2, 'charter')
		ON CONFLICT (university_id, application_year, document_type)
		DO UPDATE SET document_type = EXCLUDED.document_type
		RETURNING charter_id::text, current_revision_id::text`,
		revision.UniversityID,
		revision.ApplicationYear,
	).Scan(&charterID, &currentRevisionID)
	if err != nil {
		return "", "", err
	}
	if revision.CharterID != "" && revision.CharterID != charterID {
		return "", "", fmt.Errorf("CHARTER_ID_MISMATCH")
	}
	var currentHash, currentTitle, currentSourceURI, currentStatus string
	var currentProvinces, currentCategories, currentBatches []string
	if currentRevisionID != nil {
		err = tx.QueryRow(ctx, `
			SELECT file_sha256, title, COALESCE(source_uri, ''),
			       provinces, categories, batches, status
			FROM charter_revision
			WHERE revision_id = $1::uuid`,
			*currentRevisionID,
		).Scan(
			&currentHash,
			&currentTitle,
			&currentSourceURI,
			&currentProvinces,
			&currentCategories,
			&currentBatches,
			&currentStatus,
		)
		if err != nil {
			return "", "", err
		}
		if charterRevisionMatchesPlan(
			currentHash,
			currentTitle,
			currentSourceURI,
			currentProvinces,
			currentCategories,
			currentBatches,
			revision,
		) {
			return *currentRevisionID, revision.Status, nil
		}
		if revision.SupersedesRevisionID != *currentRevisionID {
			return "", "", fmt.Errorf("CHARTER_ALREADY_EXISTS")
		}
		if currentStatus == "PUBLISHED" {
			if err := revokePublishedCharterRevision(
				ctx,
				tx,
				*currentRevisionID,
				actor,
				"charter revision superseded",
			); err != nil {
				return "", "", err
			}
		}
		if _, err := tx.Exec(ctx, `
			UPDATE charter_revision
			SET status = 'SUPERSEDED'
			WHERE revision_id = $1::uuid`,
			*currentRevisionID,
		); err != nil {
			return "", "", err
		}
		if _, err := tx.Exec(ctx, `
			UPDATE charter_import_item
			SET status = 'SUPERSEDED'
			WHERE revision_id = $1::uuid`,
			*currentRevisionID,
		); err != nil {
			return "", "", err
		}
	}
	var revisionNumber int
	if err := tx.QueryRow(ctx, `
		SELECT COALESCE(MAX(revision_number), 0) + 1
		FROM charter_revision
		WHERE charter_id = $1::uuid`,
		charterID,
	).Scan(&revisionNumber); err != nil {
		return "", "", err
	}
	var revisionID string
	err = tx.QueryRow(ctx, `
		INSERT INTO charter_revision (
			charter_id, revision_number, supersedes_revision_id,
			university_id, school_id, application_year, document_type,
			title, provinces, categories, batches, source_uri,
			acquired_from_uri, source_uri_type,
			acquired_at, acquired_method, effective_from, effective_to,
			file_uri, file_sha256, file_size, media_type,
			provenance_status, status, created_by
		) VALUES (
			$1::uuid, $2, $3::uuid,
			$4, $5, $6, 'charter',
			$7, $8, $9, $10, $11,
			$12, $13, $14, $15, $16,
			$17, $18, $19, $20,
			$21, $22, $23, $24
		)
		RETURNING revision_id::text`,
		charterID,
		revisionNumber,
		nullableUUID(revision.SupersedesRevisionID),
		revision.UniversityID,
		revision.SchoolID,
		revision.ApplicationYear,
		revision.Title,
		revision.Provinces,
		revision.Categories,
		revision.Batches,
		nullableString(revision.SourceURI),
		nullableString(revision.AcquiredFromURI),
		nullableString(revision.SourceURIType),
		revision.AcquiredAt,
		revision.AcquiredMethod,
		revision.EffectiveFrom,
		revision.EffectiveTo,
		fileURI,
		revision.FileSHA256,
		revision.FileSize,
		revision.MediaType,
		revision.ProvenanceStatus,
		revision.Status,
		actor,
	).Scan(&revisionID)
	if err != nil {
		return "", "", err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_identity
		SET current_revision_id = $2::uuid
		WHERE charter_id = $1::uuid`,
		charterID,
		revisionID,
	); err != nil {
		return "", "", err
	}
	returnStatus := revision.Status
	if currentRevisionID != nil &&
		revision.Status == "STAGED" &&
		currentHash == revision.FileSHA256 &&
		(currentStatus == "PARSED" ||
			currentStatus == "REVIEW_READY" ||
			currentStatus == "REVIEWING" ||
			currentStatus == "PUBLISHED") {
		if _, err := tx.Exec(ctx, `
			UPDATE charter_revision
			SET status = 'PARSED'
			WHERE revision_id = $1::uuid`,
			revisionID,
		); err != nil {
			return "", "", err
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_processing_artifact (
				revision_id, artifact_kind, artifact_id,
				content_sha256, payload, text_content
			)
			SELECT $1::uuid, artifact_kind, artifact_id,
			       content_sha256, payload, text_content
			FROM charter_processing_artifact
			WHERE revision_id = $2::uuid
			  AND artifact_kind IN ('PARSED_TEXT', 'PARSED_STRUCTURE')
			ON CONFLICT DO NOTHING`,
			revisionID,
			*currentRevisionID,
		); err != nil {
			return "", "", err
		}
		returnStatus = "PARSED"
	}
	return revisionID, returnStatus, nil
}

func (p *PostgresCharterImports) GetCharterImport(
	ctx context.Context,
	importID string,
) (CharterImportBatch, error) {
	var batch CharterImportBatch
	err := p.pool.QueryRow(ctx, `
		SELECT import_id, source_channel, manifest_sha256,
		       status, created_by, created_at
		FROM charter_import_batch
		WHERE import_id = $1`,
		importID,
	).Scan(
		&batch.ImportID,
		&batch.SourceChannel,
		&batch.ManifestSHA,
		&batch.Status,
		&batch.CreatedBy,
		&batch.CreatedAt,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterImportBatch{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterImportBatch{}, err
	}
	rows, err := p.pool.Query(ctx, `
		SELECT item.item_index, COALESCE(item.revision_id::text, ''),
		       COALESCE(revision.charter_id::text, ''), item.file_name,
		       COALESCE(revision.title, ''),
		       COALESCE(revision.university_id, 0),
		       COALESCE(revision.school_id, ''),
		       COALESCE(revision.application_year, 0),
		       COALESCE(revision.source_uri, ''),
		       COALESCE(revision.acquired_from_uri, ''),
		       COALESCE(revision.source_uri_type, ''),
		       COALESCE(revision.provinces, ARRAY[]::text[]),
		       COALESCE(revision.categories, ARRAY[]::text[]),
		       COALESCE(revision.batches, ARRAY[]::text[]),
		       COALESCE(revision.effective_from::text, ''),
		       COALESCE(revision.effective_to::text, ''),
		       COALESCE(revision.acquired_method, ''),
		       COALESCE(revision.file_sha256, ''),
		       item.status, COALESCE(revision.provenance_status, 'UNVERIFIED_SOURCE'),
		       item.error_code, item.error_message,
		       COALESCE((
		           SELECT artifact.artifact_id
		           FROM charter_processing_artifact artifact
		           WHERE artifact.revision_id = item.revision_id
		             AND artifact.artifact_kind = 'RULE_EXTRACTION_BATCH'
		           ORDER BY artifact.created_at DESC, artifact.artifact_id DESC
		           LIMIT 1
		       ), ''),
		       COALESCE(revision.created_at, batch.created_at)
		FROM charter_import_item item
		JOIN charter_import_batch batch
		  ON batch.import_id = item.import_id
		LEFT JOIN charter_revision revision
		  ON revision.revision_id = item.revision_id
		WHERE item.import_id = $1
		ORDER BY item.item_index`,
		importID,
	)
	if err != nil {
		return CharterImportBatch{}, err
	}
	defer rows.Close()
	for rows.Next() {
		var item CharterImportItem
		if err := rows.Scan(
			&item.ItemIndex,
			&item.RevisionID,
			&item.CharterID,
			&item.FileName,
			&item.Title,
			&item.UniversityID,
			&item.SchoolID,
			&item.ApplicationYear,
			&item.SourceURI,
			&item.AcquiredFromURI,
			&item.SourceURIType,
			&item.Provinces,
			&item.Categories,
			&item.Batches,
			&item.EffectiveFrom,
			&item.EffectiveTo,
			&item.AcquiredMethod,
			&item.FileSHA256,
			&item.Status,
			&item.Provenance,
			&item.ErrorCode,
			&item.ErrorMessage,
			&item.RuleExtractionBatchID,
			&item.CreatedAt,
		); err != nil {
			return CharterImportBatch{}, err
		}
		batch.Items = append(batch.Items, item)
	}
	if err := rows.Err(); err != nil {
		return CharterImportBatch{}, err
	}
	if err := p.populateCharterExtractionProgress(
		ctx,
		importID,
		batch.Items,
	); err != nil {
		return CharterImportBatch{}, err
	}
	itemStatuses := make([]string, 0, len(batch.Items))
	for _, item := range batch.Items {
		itemStatuses = append(itemStatuses, item.Status)
	}
	batch.Status = effectiveCharterImportStatus(batch.Status, itemStatuses)
	return batch, nil
}

type charterExtractionProgressRow struct {
	ItemIndex           int
	BatchID             string
	BatchStatus         string
	RuntimeState        string
	RuntimeRetryable    bool
	RuntimeFailureCode  string
	TotalBatchCount     int
	TotalUnitCount      int
	CompletedBatchCount int
	ProcessedUnitCount  int
	ContentFailureCount int
	ContentFailureCode  string
}

func (p *PostgresCharterImports) populateCharterExtractionProgress(
	ctx context.Context,
	importID string,
	items []CharterImportItem,
) error {
	if len(items) == 0 {
		return nil
	}
	rows, err := p.pool.Query(ctx, `
		WITH resolved AS (
			SELECT item.item_index, item.revision_id, item.status,
			       item.error_code,
			       CASE
			           WHEN item.status = 'EXTRACTING' THEN
			               COALESCE(active_batch.batch_id, '')
			           ELSE COALESCE(
			               NULLIF(artifact.artifact_id, ''),
			               COALESCE(latest_batch.batch_id, '')
			           )
			       END AS batch_id
			FROM charter_import_item item
			LEFT JOIN LATERAL (
				SELECT artifact.artifact_id
				FROM charter_processing_artifact artifact
				WHERE artifact.revision_id = item.revision_id
				  AND artifact.artifact_kind = 'RULE_EXTRACTION_BATCH'
				ORDER BY artifact.created_at DESC,
				         artifact.artifact_id DESC
				LIMIT 1
			) artifact ON TRUE
			LEFT JOIN LATERAL (
				SELECT batch.batch_id::text AS batch_id
				FROM rule_extraction_batch_plan plan
				JOIN rule_extraction_batch batch
				  ON batch.batch_id = plan.batch_id
				WHERE plan.source_revision_id = item.revision_id
				ORDER BY batch.created_at DESC, batch.batch_id DESC
				LIMIT 1
			) latest_batch ON TRUE
			LEFT JOIN LATERAL (
				SELECT batch.batch_id::text AS batch_id
				FROM rule_extraction_batch_plan plan
				JOIN rule_extraction_batch batch
				  ON batch.batch_id = plan.batch_id
				WHERE plan.source_revision_id = item.revision_id
				  AND batch.status = 'EXTRACTING'
				ORDER BY batch.created_at DESC, batch.batch_id DESC
				LIMIT 1
			) active_batch ON TRUE
			WHERE item.import_id = $1
		)
		SELECT resolved.item_index, resolved.batch_id,
		       COALESCE(batch.status, ''),
		       COALESCE(progress.state, ''),
		       COALESCE(progress.retryable, FALSE),
		       COALESCE(progress.last_failure_code, ''),
		       COALESCE(plan.total_batches, 0),
		       COALESCE(plan.total_units, 0),
		       CASE
		           WHEN resolved.status = 'REVIEW_READY' THEN
		               COALESCE(plan.total_batches, 0)
		           ELSE COALESCE(checkpoint.completed_batches, 0)
		       END,
		       CASE
		           WHEN resolved.status = 'REVIEW_READY' THEN
		               COALESCE(plan.total_units, 0)
		           ELSE COALESCE(checkpoint.processed_units, 0)
		       END,
		       COALESCE(content_failure.content_failure_count, 0),
		       COALESCE(content_failure.content_failure_code, '')
		FROM resolved
		LEFT JOIN rule_extraction_batch batch
		  ON batch.batch_id::text = resolved.batch_id
		LEFT JOIN rule_extraction_batch_progress progress
		  ON progress.batch_id = batch.batch_id
		LEFT JOIN rule_extraction_batch_plan plan
		  ON plan.batch_id = batch.batch_id
		 AND plan.source_revision_id = resolved.revision_id
		LEFT JOIN LATERAL (
			SELECT COUNT(*)::int AS completed_batches,
			       COALESCE(
			           SUM(cardinality(checkpoint.unit_ids)),
			           0
			       )::int AS processed_units
			FROM rule_extraction_batch_checkpoint checkpoint
			WHERE checkpoint.batch_id = batch.batch_id
			  AND checkpoint.source_revision_id =
			      resolved.revision_id
		) checkpoint ON TRUE
		LEFT JOIN LATERAL (
			SELECT COUNT(*)::int AS content_failure_count,
			       COALESCE(
			           (array_agg(
			               disposition.failure_code
			               ORDER BY disposition.unit_id
			           ))[1],
			           ''
			       ) AS content_failure_code
			FROM rule_source_unit_disposition disposition
			JOIN rule_source_unit source_unit
			  ON source_unit.batch_id = disposition.batch_id
			 AND source_unit.unit_id = disposition.unit_id
			WHERE disposition.batch_id = batch.batch_id
			  AND source_unit.revision_id = resolved.revision_id::uuid
			  AND disposition.disposition = 'UNSUPPORTED'
			  AND COALESCE(disposition.failure_code, '') <> ''
		) content_failure ON batch.batch_id IS NOT NULL
		ORDER BY resolved.item_index`,
		importID,
	)
	if err != nil {
		return err
	}
	defer rows.Close()
	progressRows := make(map[int]charterExtractionProgressRow)
	for rows.Next() {
		var row charterExtractionProgressRow
		if err := rows.Scan(
			&row.ItemIndex,
			&row.BatchID,
			&row.BatchStatus,
			&row.RuntimeState,
			&row.RuntimeRetryable,
			&row.RuntimeFailureCode,
			&row.TotalBatchCount,
			&row.TotalUnitCount,
			&row.CompletedBatchCount,
			&row.ProcessedUnitCount,
			&row.ContentFailureCount,
			&row.ContentFailureCode,
		); err != nil {
			return err
		}
		progressRows[row.ItemIndex] = row
	}
	if err := rows.Err(); err != nil {
		return err
	}
	for index := range items {
		item := &items[index]
		row, ok := progressRows[item.ItemIndex]
		if !ok || !showsCharterExtractionProgress(*item, row) {
			continue
		}
		state := charterExtractionProgressState(*item, row)
		failureCode := charterExtractionFailureCode(*item, row)
		retryable := charterExtractionRetryable(*item, row)
		item.ExtractionProgress = &CharterExtractionProgress{
			BatchID:             row.BatchID,
			ProgressState:       state,
			CompletedBatchCount: row.CompletedBatchCount,
			TotalBatchCount:     row.TotalBatchCount,
			ProcessedUnitCount:  row.ProcessedUnitCount,
			TotalUnitCount:      row.TotalUnitCount,
			Retryable:           retryable,
			FailureCode:         failureCode,
		}
	}
	return nil
}

func showsCharterExtractionProgress(
	item CharterImportItem,
	row charterExtractionProgressRow,
) bool {
	switch item.Status {
	case "EXTRACTING":
		return true
	case "REVIEW_READY":
		return item.RuleExtractionBatchID != "" || row.BatchID != ""
	case "FAILED":
		return item.ErrorCode == "EXTRACTION_FAILED"
	default:
		return false
	}
}

func charterExtractionProgressState(
	item CharterImportItem,
	row charterExtractionProgressRow,
) string {
	switch item.Status {
	case "EXTRACTING":
		if row.BatchID == "" {
			return "WAITING"
		}
		if row.BatchStatus == "FAILED" {
			return "FAILED"
		}
		switch row.RuntimeState {
		case "INFRASTRUCTURE_FAILURE":
			return "INFRASTRUCTURE_FAILURE"
		case "RECOVERING":
			return "RECOVERING"
		default:
			return "RUNNING"
		}
	case "FAILED":
		return "FAILED"
	case "REVIEW_READY":
		if row.ContentFailureCount > 0 {
			return "CONTENT_FAILURE"
		}
		return "COMPLETED"
	default:
		return ""
	}
}

func charterExtractionFailureCode(
	item CharterImportItem,
	row charterExtractionProgressRow,
) string {
	if item.Status == "EXTRACTING" &&
		row.BatchStatus == "EXTRACTING" &&
		row.RuntimeFailureCode != "" {
		return row.RuntimeFailureCode
	}
	if item.Status == "FAILED" && item.ErrorCode != "" {
		return item.ErrorCode
	}
	return row.ContentFailureCode
}

func charterExtractionRetryable(
	item CharterImportItem,
	row charterExtractionProgressRow,
) bool {
	if item.Status == "FAILED" &&
		item.ErrorCode == "EXTRACTION_FAILED" {
		return true
	}
	return item.Status == "EXTRACTING" &&
		row.BatchStatus == "EXTRACTING" &&
		row.RuntimeRetryable
}

func (p *PostgresCharterImports) ListCharterImports(
	ctx context.Context,
	limit int,
) ([]CharterImportBatchSummary, error) {
	if limit <= 0 || limit > 200 {
		limit = 100
	}
	rows, err := p.pool.Query(ctx, `
		WITH ranked_revisions AS (
			SELECT item.import_id, item.item_index, item.revision_id,
			       ROW_NUMBER() OVER (
			           PARTITION BY item.revision_id
			           ORDER BY batch.created_at DESC, batch.import_id DESC
			       ) AS revision_rank
			FROM charter_import_item item
			JOIN charter_import_batch batch
			  ON batch.import_id = item.import_id
			WHERE item.revision_id IS NOT NULL
		),
		visible_batches AS (
			SELECT batch.import_id
			FROM charter_import_batch batch
			LEFT JOIN charter_import_item item
			  ON item.import_id = batch.import_id
			LEFT JOIN ranked_revisions ranked
			  ON ranked.import_id = item.import_id
			 AND ranked.item_index = item.item_index
			GROUP BY batch.import_id
			HAVING bool_and(
			    item.item_index IS NULL OR ranked.revision_rank = 1
			)
		)
		SELECT batch.import_id, batch.source_channel, batch.manifest_sha256,
		       batch.status, batch.created_by, batch.created_at,
		       COUNT(item.item_index)::int,
		       COALESCE(
		           array_agg(DISTINCT university.name)
		               FILTER (
		                   WHERE item.item_index IS NOT NULL
		                     AND university.name IS NOT NULL
		               ),
		           ARRAY[]::text[]
		       ),
		       COALESCE(
		           array_agg(DISTINCT revision.title)
		               FILTER (
		                   WHERE item.item_index IS NOT NULL
		                     AND revision.title IS NOT NULL
		               ),
		           ARRAY[]::text[]
		       ),
		       COALESCE(
		           array_agg(item.status ORDER BY item.item_index)
		               FILTER (WHERE item.item_index IS NOT NULL),
		           ARRAY[]::text[]
		       ),
		       COALESCE(
		           jsonb_agg(
		               jsonb_build_object(
		                   'charter_id', revision.charter_id::text,
		                   'revision_id', revision.revision_id::text,
		                   'file_name', item.file_name,
		                   'title', revision.title,
		                   'university_id', revision.university_id,
		                   'university_name', university.name,
		                   'application_year', revision.application_year,
		                   'status', item.status,
		                   'created_at', revision.created_at,
		                   'is_current',
		                       identity.current_revision_id = revision.revision_id
		               )
		               ORDER BY item.item_index
		           ) FILTER (WHERE item.item_index IS NOT NULL),
		           '[]'::jsonb
		       )
		FROM charter_import_batch batch
		JOIN visible_batches visible
		  ON visible.import_id = batch.import_id
		LEFT JOIN charter_import_item item
		  ON item.import_id = batch.import_id
		LEFT JOIN charter_revision revision
		  ON revision.revision_id = item.revision_id
		LEFT JOIN university
		  ON university.id = revision.university_id
		LEFT JOIN charter_identity identity
		  ON identity.charter_id = revision.charter_id
		GROUP BY batch.import_id
		ORDER BY batch.created_at DESC, batch.import_id
		LIMIT $1`,
		limit,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []CharterImportBatchSummary{}
	for rows.Next() {
		var item CharterImportBatchSummary
		var itemStatuses []string
		var materialsJSON []byte
		if err := rows.Scan(
			&item.ImportID,
			&item.SourceChannel,
			&item.ManifestSHA,
			&item.Status,
			&item.CreatedBy,
			&item.CreatedAt,
			&item.FileCount,
			&item.UniversityNames,
			&item.DocumentTitles,
			&itemStatuses,
			&materialsJSON,
		); err != nil {
			return nil, err
		}
		if err := json.Unmarshal(materialsJSON, &item.Materials); err != nil {
			return nil, err
		}
		item.Status = effectiveCharterImportStatus(item.Status, itemStatuses)
		result = append(result, item)
	}
	return result, rows.Err()
}

func (p *PostgresCharterImports) SearchUniversities(
	ctx context.Context,
	query string,
) ([]CharterUniversity, error) {
	query = strings.TrimSpace(query)
	rows, err := p.pool.Query(ctx, `
		SELECT DISTINCT ON (id) id, school_id, name, province
		FROM university
		WHERE $1 = ''
		   OR name ILIKE '%' || $1 || '%'
		   OR school_id = $1
		ORDER BY id, name
		LIMIT 30`,
		query,
	)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []CharterUniversity{}
	for rows.Next() {
		var university CharterUniversity
		if err := rows.Scan(
			&university.UniversityID,
			&university.SchoolID,
			&university.Name,
			&university.Province,
		); err != nil {
			return nil, err
		}
		result = append(result, university)
	}
	return result, rows.Err()
}

func (p *PostgresCharterImports) ParseCharterImport(
	ctx context.Context,
	actor string,
	importID string,
) (CharterImportBatch, error) {
	rows, err := p.pool.Query(ctx, `
		SELECT revision.revision_id::text, revision.file_uri,
		       revision.media_type, item.file_name
		FROM charter_import_item item
		JOIN charter_revision revision
		  ON revision.revision_id = item.revision_id
		WHERE item.import_id = $1
		  AND item.status = 'STAGED'
		ORDER BY item.item_index`,
		importID,
	)
	if err != nil {
		return CharterImportBatch{}, err
	}
	type parseItem struct {
		revisionID string
		fileURI    string
		mediaType  string
		fileName   string
	}
	items := []parseItem{}
	for rows.Next() {
		var item parseItem
		if err := rows.Scan(
			&item.revisionID,
			&item.fileURI,
			&item.mediaType,
			&item.fileName,
		); err != nil {
			rows.Close()
			return CharterImportBatch{}, err
		}
		items = append(items, item)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return CharterImportBatch{}, err
	}
	rows.Close()
	for _, item := range items {
		content, err := p.objects.Get(ctx, item.fileURI)
		if err != nil {
			return CharterImportBatch{}, err
		}
		result, err := p.parser.Parse(ctx, item.fileName, item.mediaType, content)
		if err != nil {
			_, updateErr := p.pool.Exec(ctx, `
				UPDATE charter_import_item
				SET status = 'FAILED', error_code = 'PARSE_FAILED',
				    error_message = $3
				WHERE import_id = $1 AND file_name = $2`,
				importID,
				item.fileName,
				err.Error(),
			)
			if updateErr != nil {
				return CharterImportBatch{}, updateErr
			}
			continue
		}
		if result.OCRPending {
			if err := p.updateCharterParsedState(
				ctx,
				importID,
				item.revisionID,
				"OCR_PENDING",
				result,
				actor,
			); err != nil {
				return CharterImportBatch{}, err
			}
			continue
		}
		if err := p.updateCharterParsedState(
			ctx,
			importID,
			item.revisionID,
			"PARSED",
			result,
			actor,
		); err != nil {
			return CharterImportBatch{}, err
		}
	}
	if err := p.refreshCharterImportBatchStatus(ctx, importID); err != nil {
		return CharterImportBatch{}, err
	}
	return p.GetCharterImport(ctx, importID)
}

func (p *PostgresCharterImports) updateCharterParsedState(
	ctx context.Context,
	importID string,
	revisionID string,
	status string,
	result CharterParseResult,
	actor string,
) error {
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `
		UPDATE charter_revision
		SET status = $2
		WHERE revision_id = $1::uuid`,
		revisionID,
		status,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_import_item
		SET status = $2, error_code = '', error_message = ''
		WHERE import_id = $1 AND revision_id = $3::uuid`,
		importID,
		status,
		revisionID,
	); err != nil {
		return err
	}
	eventKind := "PARSED"
	if status == "OCR_PENDING" {
		eventKind = "OCR_PENDING"
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_import_event (
			import_id, revision_id, event_kind, actor
		) VALUES ($1, $2::uuid, $3, $4)`,
		importID,
		revisionID,
		eventKind,
		actor,
	); err != nil {
		return err
	}
	if status == "PARSED" {
		if result.Structure == nil {
			return fmt.Errorf("PARSED_STRUCTURE_REQUIRED")
		}
		if result.Text != result.Structure.CanonicalText ||
			charterTextSHA256(result.Text) !=
				result.Structure.CanonicalTextSHA256 {
			return fmt.Errorf("PARSED_STRUCTURE_TEXT_MISMATCH")
		}
		digest := sha256.Sum256([]byte(result.Text))
		if _, err := tx.Exec(ctx, `
			INSERT INTO charter_processing_artifact (
				revision_id, artifact_kind, artifact_id,
				content_sha256, text_content
			) VALUES (
				$1::uuid, 'PARSED_TEXT', 'parsed-text-v1', $2, $3
			)
			ON CONFLICT (revision_id, artifact_kind, artifact_id)
			DO UPDATE SET
				content_sha256 = EXCLUDED.content_sha256,
				text_content = EXCLUDED.text_content`,
			revisionID,
			hex.EncodeToString(digest[:]),
			result.Text,
		); err != nil {
			return err
		}
		payload, structureSHA256, err := charterStructureArtifact(
			result.Structure,
		)
		if err != nil {
			return err
		}
		tag, err := tx.Exec(ctx, `
			INSERT INTO charter_processing_artifact (
				revision_id, artifact_kind, artifact_id,
				content_sha256, payload, text_content
			) VALUES (
				$1::uuid, 'PARSED_STRUCTURE', 'parsed-structure-v1',
				$2, $3::jsonb, $4
			)
			ON CONFLICT (revision_id, artifact_kind, artifact_id)
			DO NOTHING`,
			revisionID,
			structureSHA256,
			string(payload),
			result.Text,
		)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			var existingSHA256 string
			if err := tx.QueryRow(ctx, `
				SELECT content_sha256
				FROM charter_processing_artifact
				WHERE revision_id = $1::uuid
				  AND artifact_kind = 'PARSED_STRUCTURE'
				  AND artifact_id = 'parsed-structure-v1'`,
				revisionID,
			).Scan(&existingSHA256); err != nil {
				return err
			}
			if existingSHA256 != structureSHA256 {
				return fmt.Errorf("PARSED_STRUCTURE_CONFLICT")
			}
		}
	}
	return tx.Commit(ctx)
}

func (p *PostgresCharterImports) GetCharterParsedArtifacts(
	ctx context.Context,
	revisionID string,
) (CharterParsedArtifacts, error) {
	var artifacts CharterParsedArtifacts
	var payload string
	err := p.pool.QueryRow(ctx, `
		SELECT text.text_content, text.content_sha256,
		       COALESCE(structure.payload::text, ''),
		       COALESCE(structure.content_sha256, '')
		FROM charter_processing_artifact text
		LEFT JOIN charter_processing_artifact structure
		  ON structure.revision_id = text.revision_id
		 AND structure.artifact_kind = 'PARSED_STRUCTURE'
		 AND structure.artifact_id = 'parsed-structure-v1'
		WHERE text.revision_id = $1::uuid
		  AND text.artifact_kind = 'PARSED_TEXT'
		  AND text.artifact_id = 'parsed-text-v1'`,
		revisionID,
	).Scan(
		&artifacts.Text,
		&artifacts.TextSHA256,
		&payload,
		&artifacts.StructureSHA256,
	)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterParsedArtifacts{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterParsedArtifacts{}, err
	}
	if payload != "" {
		var structure CharterParsedStructure
		if err := json.Unmarshal([]byte(payload), &structure); err != nil {
			return CharterParsedArtifacts{}, err
		}
		artifacts.Structure = &structure
	}
	return artifacts, nil
}

func (p *PostgresCharterImports) refreshCharterImportBatchStatus(
	ctx context.Context,
	importID string,
) error {
	return refreshCharterImportBatchStatusWithQuerier(ctx, p.pool, importID)
}

func refreshCharterImportBatchStatusWithQuerier(
	ctx context.Context,
	q charterSnapshotQuerier,
	importID string,
) error {
	rows, err := q.Query(ctx, `
		SELECT status FROM charter_import_item
		WHERE import_id = $1
		ORDER BY item_index`,
		importID,
	)
	if err != nil {
		return err
	}
	statuses := []string{}
	for rows.Next() {
		var status string
		if err := rows.Scan(&status); err != nil {
			rows.Close()
			return err
		}
		statuses = append(statuses, status)
	}
	if err := rows.Err(); err != nil {
		rows.Close()
		return err
	}
	rows.Close()
	status := charterImportBatchStatus(statuses)
	if status == "SUPERSEDED" {
		return nil
	}
	_, err = q.Exec(ctx, `
		UPDATE charter_import_batch
		SET status = $2, updated_at = NOW()
		WHERE import_id = $1`,
		importID,
		status,
	)
	return err
}

func (p *PostgresCharterImports) VoidCharterRevision(
	ctx context.Context,
	actor string,
	revisionID string,
	reason string,
) error {
	reason = strings.TrimSpace(reason)
	if reason == "" {
		return fmt.Errorf("VOID_REASON_REQUIRED")
	}
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var charterID, importID, revisionStatus string
	err = tx.QueryRow(ctx, `
		SELECT revision.charter_id::text, item.import_id, revision.status
		FROM charter_revision revision
		JOIN charter_import_item item
		  ON item.revision_id = revision.revision_id
		WHERE revision.revision_id = $1::uuid
		ORDER BY item.item_index
		LIMIT 1`,
		revisionID,
	).Scan(&charterID, &importID, &revisionStatus)
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrAdminNotFound
	}
	if err != nil {
		return err
	}
	if revisionStatus == "PUBLISHED" {
		if err := revokePublishedCharterRevision(
			ctx,
			tx,
			revisionID,
			actor,
			reason,
		); err != nil {
			return err
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_revision
		SET status = 'VOIDED'
		WHERE revision_id = $1::uuid`,
		revisionID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_import_item
		SET status = 'VOIDED'
		WHERE revision_id = $1::uuid`,
		revisionID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_identity identity
		SET current_revision_id = (
			SELECT revision.revision_id
			FROM charter_revision revision
			WHERE revision.charter_id = identity.charter_id
			  AND revision.status NOT IN ('VOIDED', 'SUPERSEDED')
			ORDER BY revision.revision_number DESC
			LIMIT 1
		)
		WHERE identity.charter_id = $1::uuid
		  AND identity.current_revision_id = $2::uuid`,
		charterID,
		revisionID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_import_event (
			import_id, revision_id, event_kind, actor, reason
		) VALUES ($1, $2::uuid, 'VOIDED', $3, $4)`,
		importID,
		revisionID,
		actor,
		reason,
	); err != nil {
		return err
	}
	if err := tx.Commit(ctx); err != nil {
		return err
	}
	return p.refreshCharterImportBatchStatus(ctx, importID)
}

func revokePublishedCharterRevision(
	ctx context.Context,
	tx pgx.Tx,
	revisionID string,
	actor string,
	reason string,
) error {
	if _, err := tx.Exec(ctx, `
		WITH affected_releases AS (
			SELECT DISTINCT link.release_id
			FROM rule_extraction_batch_plan plan
			JOIN charter_rule_set ruleset
			  ON ruleset.batch_id = plan.batch_id
			 AND ruleset.doc_id = 'charter:' || $1::text
			JOIN release_charter_rule_set link
			  ON link.rule_set_id = ruleset.rule_set_id
			WHERE plan.source_revision_id = $1::uuid
		)
		UPDATE rule_version rule
		SET review_status = 'REVOKED',
		    revoked_by = $2,
		    revoked_at = clock_timestamp(),
		    revoke_reason = $3
		WHERE rule.review_status = 'PUBLISHED'
		  AND rule.release_id IN (
		      SELECT release_id FROM affected_releases
		  )`,
		revisionID,
		actor,
		reason,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		WITH affected_releases AS (
			SELECT DISTINCT link.release_id
			FROM rule_extraction_batch_plan plan
			JOIN charter_rule_set ruleset
			  ON ruleset.batch_id = plan.batch_id
			 AND ruleset.doc_id = 'charter:' || $1::text
			JOIN release_charter_rule_set link
			  ON link.rule_set_id = ruleset.rule_set_id
			WHERE plan.source_revision_id = $1::uuid
		)
		UPDATE release
		SET status = 'REVOKED',
		    revoked_at = COALESCE(revoked_at, clock_timestamp())
		WHERE release_id IN (
		    SELECT release_id FROM affected_releases
		)`,
		revisionID,
	); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE rule_review_plan plan
		SET status = 'STALE',
		    revision = revision + 1,
		    updated_at = clock_timestamp()
		WHERE plan.batch_id IN (
		    SELECT batch_id
		    FROM rule_extraction_batch_plan
		    WHERE source_revision_id = $1::uuid
		)`,
		revisionID,
	); err != nil {
		return err
	}
	return nil
}

func (p *PostgresCharterImports) StartCharterExtraction(
	ctx context.Context,
	actor string,
	importID string,
) (CharterImportBatch, error) {
	tx, err := p.pool.Begin(ctx)
	if err != nil {
		return CharterImportBatch{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	var status string
	err = tx.QueryRow(ctx, `
		SELECT status FROM charter_import_batch
		WHERE import_id = $1
		FOR UPDATE`,
		importID,
	).Scan(&status)
	if errors.Is(err, pgx.ErrNoRows) {
		return CharterImportBatch{}, ErrAdminNotFound
	}
	if err != nil {
		return CharterImportBatch{}, err
	}
	if status != "PARSED" &&
		status != "PARTIAL" &&
		status != "FAILED" {
		return CharterImportBatch{}, ErrAdminConflict
	}
	var parseBlocked int
	if err := tx.QueryRow(ctx, `
		SELECT COUNT(*)::int
		FROM charter_import_item item
		JOIN charter_processing_artifact artifact
		  ON artifact.revision_id = item.revision_id
		 AND artifact.artifact_kind = 'PARSED_STRUCTURE'
		 AND artifact.artifact_id = 'parsed-structure-v1'
		WHERE item.import_id = $1
		  AND jsonb_typeof(artifact.payload->'diagnostics') = 'array'
		  AND EXISTS (
		      SELECT 1
		      FROM jsonb_array_elements(
		          artifact.payload->'diagnostics'
		      ) diagnostic
		      WHERE diagnostic->>'code' = 'EMPTY_BODY'
		  )`,
		importID,
	).Scan(&parseBlocked); err != nil {
		return CharterImportBatch{}, err
	}
	if parseBlocked > 0 {
		return CharterImportBatch{}, ErrAdminConflict
	}
	if status == "PARSED" {
		var pending int
		if err := tx.QueryRow(ctx, `
			SELECT COUNT(*)::int
			FROM charter_import_item
			WHERE import_id = $1 AND status <> 'PARSED'`,
			importID,
		).Scan(&pending); err != nil {
			return CharterImportBatch{}, err
		}
		if pending > 0 {
			return CharterImportBatch{}, ErrAdminConflict
		}
	} else {
		var retryable, incompatible int
		if err := tx.QueryRow(ctx, `
			SELECT
				COUNT(*) FILTER (
					WHERE status = 'FAILED'
					  AND error_code = 'EXTRACTION_FAILED'
				)::int,
				COUNT(*) FILTER (
					WHERE status NOT IN ('REVIEW_READY', 'FAILED')
					   OR (
					        status = 'FAILED'
					        AND error_code <> 'EXTRACTION_FAILED'
					   )
				)::int
			FROM charter_import_item
			WHERE import_id = $1`,
			importID,
		).Scan(&retryable, &incompatible); err != nil {
			return CharterImportBatch{}, err
		}
		if retryable == 0 || incompatible > 0 {
			return CharterImportBatch{}, ErrAdminConflict
		}
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_revision revision
		SET status = 'EXTRACTING'
		FROM charter_import_item item
		WHERE item.import_id = $1
		  AND item.revision_id = revision.revision_id
		  AND (
		       item.status = 'PARSED'
		       OR (
		            item.status = 'FAILED'
		            AND item.error_code = 'EXTRACTION_FAILED'
		       )
		  )`,
		importID,
	); err != nil {
		return CharterImportBatch{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_import_item
		SET status = 'EXTRACTING',
		    error_code = '',
		    error_message = ''
		WHERE import_id = $1
		  AND (
		       status = 'PARSED'
		       OR (
		            status = 'FAILED'
		            AND error_code = 'EXTRACTION_FAILED'
		       )
		  )`,
		importID,
	); err != nil {
		return CharterImportBatch{}, err
	}
	if _, err := tx.Exec(ctx, `
		UPDATE charter_import_batch
		SET status = 'EXTRACTING', updated_at = NOW()
		WHERE import_id = $1`,
		importID,
	); err != nil {
		return CharterImportBatch{}, err
	}
	if _, err := tx.Exec(ctx, `
		INSERT INTO charter_import_event (
			import_id, event_kind, actor
		) VALUES ($1, 'EXTRACTION_STARTED', $2)`,
		importID,
		actor,
	); err != nil {
		return CharterImportBatch{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return CharterImportBatch{}, err
	}
	return p.GetCharterImport(ctx, importID)
}

func charterImportBatchStatus(statuses []string) string {
	if len(statuses) == 0 {
		return "FAILED"
	}
	hasUnverified := false
	hasStaged := false
	hasParsed := false
	allParsed := true
	allOcr := true
	hasFailed := false
	failedCount := 0
	allSuperseded := len(statuses) > 0
	allPublished := len(statuses) > 0
	allPublishedOrReviewReady := len(statuses) > 0
	for _, status := range statuses {
		if status != "PUBLISHED" {
			allPublished = false
		}
		if status != "PUBLISHED" && status != "REVIEW_READY" {
			allPublishedOrReviewReady = false
		}
		switch status {
		case "SUPERSEDED":
		case "REVIEW_READY":
			allParsed = false
			allOcr = false
			allSuperseded = false
		case "PUBLISHED":
			allParsed = false
			allOcr = false
			allSuperseded = false
		case "UNVERIFIED_SOURCE":
			hasUnverified = true
			allParsed = false
			allOcr = false
			allSuperseded = false
		case "STAGED":
			hasStaged = true
			allParsed = false
			allOcr = false
			allSuperseded = false
		case "PARSED":
			hasParsed = true
			allOcr = false
			allSuperseded = false
		case "OCR_PENDING":
			allParsed = false
			allSuperseded = false
		case "FAILED":
			hasFailed = true
			failedCount++
			allParsed = false
			allOcr = false
			allSuperseded = false
		default:
			allParsed = false
			allOcr = false
			allSuperseded = false
		}
	}
	if allSuperseded {
		return "SUPERSEDED"
	}
	if hasFailed {
		if failedCount == len(statuses) {
			return "FAILED"
		}
		return "PARTIAL"
	}
	if allPublished {
		return "PUBLISHED"
	}
	if allPublishedOrReviewReady {
		return "REVIEW_READY"
	}
	if allParsed {
		return "PARSED"
	}
	if allOcr {
		return "OCR_PENDING"
	}
	if hasUnverified && (hasStaged || hasParsed) {
		return "PARTIAL"
	}
	if hasUnverified {
		return "UNVERIFIED_SOURCE"
	}
	if hasStaged {
		return "STAGED"
	}
	return "PARTIAL"
}

func effectiveCharterImportStatus(
	persistedStatus string,
	itemStatuses []string,
) string {
	if charterImportBatchStatus(itemStatuses) == "SUPERSEDED" {
		return "SUPERSEDED"
	}
	return persistedStatus
}

func mustJSON(value any) string {
	encoded, _ := json.Marshal(value)
	return string(encoded)
}

func nullableString(value string) any {
	if strings.TrimSpace(value) == "" {
		return nil
	}
	return value
}

func nullableUUID(value string) any {
	if strings.TrimSpace(value) == "" {
		return nil
	}
	return value
}

func stringSlicesEqual(left []string, right []string) bool {
	if len(left) != len(right) {
		return false
	}
	for index := range left {
		if left[index] != right[index] {
			return false
		}
	}
	return true
}
