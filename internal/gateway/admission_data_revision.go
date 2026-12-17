package gateway

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"
)

func currentAdmissionDataRevision(
	ctx context.Context,
	q charterSnapshotQuerier,
	province string,
	applicationYear int,
	category string,
	batch string,
) (string, error) {
	var revisionID string
	err := q.QueryRow(ctx, `
		SELECT revision_id
		FROM admission_data_current_revision
		WHERE province = $1
		  AND application_year = $2
		  AND category = $3
		  AND batch = $4`,
		province,
		applicationYear,
		category,
		batch,
	).Scan(&revisionID)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", ErrAdminConflict
	}
	if err != nil {
		return "", err
	}
	return revisionID, nil
}

func currentAdmissionDataRevisionSetID(
	ctx context.Context,
	q charterSnapshotQuerier,
	province string,
	applicationYear int,
	category string,
	batch string,
) (string, error) {
	var revisionSetID string
	if err := q.QueryRow(ctx, `
		SELECT admission_data_revision_set_id($1, $2, $3, $4)`,
		province,
		applicationYear,
		category,
		batch,
	).Scan(&revisionSetID); err != nil {
		return "", err
	}
	if revisionSetID == "" {
		return "", ErrAdminConflict
	}
	return revisionSetID, nil
}

func currentAdmissionProvinceRevisionSetID(
	ctx context.Context,
	q charterSnapshotQuerier,
	province string,
	applicationYear int,
) (string, error) {
	var revisionSetID string
	if err := q.QueryRow(ctx, `
		SELECT admission_data_province_revision_set_id($1, $2)`,
		province,
		applicationYear,
	).Scan(&revisionSetID); err != nil {
		return "", err
	}
	if revisionSetID == "" {
		return "", ErrAdminConflict
	}
	return revisionSetID, nil
}

func ensureCurrentAdmissionDataRevision(
	ctx context.Context,
	q charterSnapshotQuerier,
	province string,
	applicationYear int,
	category string,
	batch string,
	sourceImportID string,
) (string, error) {
	var revisionID string
	if err := q.QueryRow(ctx, `
		SELECT ensure_admission_data_revision($1, $2, $3, $4, $5)`,
		province,
		applicationYear,
		category,
		batch,
		sourceImportID,
	).Scan(&revisionID); err != nil {
		return "", err
	}
	return revisionID, nil
}
