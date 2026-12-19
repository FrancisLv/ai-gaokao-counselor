package gateway

import (
	"context"
	"strings"
	"time"
)

type NationalMajorCatalogVersion struct {
	CatalogVersion            string    `json:"catalog_version"`
	EffectiveYear             int       `json:"effective_year"`
	SourceURI                 string    `json:"source_uri"`
	ContentSHA256             string    `json:"content_sha256"`
	CoverageStatus            string    `json:"coverage_status"`
	IsSealed                  bool      `json:"is_sealed"`
	CreatedAt                 time.Time `json:"created_at"`
	ClassCount                int       `json:"class_count"`
	MajorCount                int       `json:"major_count"`
	BasicMajorCount           int       `json:"basic_major_count"`
	SpecialMajorCount         int       `json:"special_major_count"`
	StateControlledMajorCount int       `json:"state_controlled_major_count"`
}

type NationalMajorCatalogMajor struct {
	MajorCode   string `json:"major_code"`
	MajorName   string `json:"major_name"`
	MajorType   string `json:"major_type"`
	MemberOrder int    `json:"member_order"`
}

type NationalMajorCatalogClass struct {
	ClassCode  string                      `json:"class_code"`
	ClassName  string                      `json:"class_name"`
	ClassOrder int                         `json:"class_order"`
	MajorCount int                         `json:"major_count"`
	Majors     []NationalMajorCatalogMajor `json:"majors"`
}

type NationalMajorCatalogView struct {
	Versions       []NationalMajorCatalogVersion `json:"versions"`
	CatalogVersion string                        `json:"catalog_version"`
	Classes        []NationalMajorCatalogClass   `json:"classes"`
}

type NationalMajorCatalogStore interface {
	GetNationalMajorCatalog(
		context.Context,
		string,
		string,
	) (NationalMajorCatalogView, error)
}

func (p *PostgresAdmin) GetNationalMajorCatalog(
	ctx context.Context,
	accountID string,
	requestedVersion string,
) (NationalMajorCatalogView, error) {
	if err := p.requireAnyRole(
		ctx,
		accountID,
		"DATA_GOVERNANCE",
		"RULE_REVIEWER",
	); err != nil {
		return NationalMajorCatalogView{}, err
	}
	versionRows, err := p.pool.Query(ctx, `
		WITH class_counts AS (
		    SELECT catalog_version, COUNT(*)::int AS class_count
		    FROM major_catalog_class
		    GROUP BY catalog_version
		),
		major_counts AS (
		    SELECT catalog_version,
		           COUNT(*)::int AS major_count,
		           COUNT(*) FILTER (
		               WHERE major_type = 'BASIC'
		           )::int AS basic_major_count,
		           COUNT(*) FILTER (
		               WHERE major_type = 'SPECIAL'
		           )::int AS special_major_count,
		           COUNT(*) FILTER (
		               WHERE major_type = 'STATE_CONTROLLED'
		           )::int AS state_controlled_major_count
		    FROM major_catalog_major
		    GROUP BY catalog_version
		)
		SELECT version.catalog_version,
		       version.effective_year,
		       version.source_uri,
		       version.content_sha256::text,
		       version.coverage_status,
		       version.is_sealed,
		       version.created_at,
		       COALESCE(class_count.class_count, 0),
		       COALESCE(major_count.major_count, 0),
		       COALESCE(major_count.basic_major_count, 0),
		       COALESCE(major_count.special_major_count, 0),
		       COALESCE(
		           major_count.state_controlled_major_count,
		           0
		       )
		FROM major_catalog_version version
		LEFT JOIN class_counts class_count
		  ON class_count.catalog_version =
		     version.catalog_version
		LEFT JOIN major_counts major_count
		  ON major_count.catalog_version =
		     version.catalog_version
		ORDER BY version.effective_year DESC,
		         CASE version.coverage_status
		             WHEN 'COMPLETE' THEN 0
		             ELSE 1
		         END,
		         version.created_at DESC,
		         version.catalog_version DESC`,
	)
	if err != nil {
		return NationalMajorCatalogView{}, err
	}
	defer versionRows.Close()
	result := NationalMajorCatalogView{
		Versions: []NationalMajorCatalogVersion{},
		Classes:  []NationalMajorCatalogClass{},
	}
	for versionRows.Next() {
		var item NationalMajorCatalogVersion
		if err := versionRows.Scan(
			&item.CatalogVersion,
			&item.EffectiveYear,
			&item.SourceURI,
			&item.ContentSHA256,
			&item.CoverageStatus,
			&item.IsSealed,
			&item.CreatedAt,
			&item.ClassCount,
			&item.MajorCount,
			&item.BasicMajorCount,
			&item.SpecialMajorCount,
			&item.StateControlledMajorCount,
		); err != nil {
			return NationalMajorCatalogView{}, err
		}
		result.Versions = append(result.Versions, item)
	}
	if err := versionRows.Err(); err != nil {
		return NationalMajorCatalogView{}, err
	}
	if len(result.Versions) == 0 {
		return result, nil
	}
	requestedVersion = strings.TrimSpace(requestedVersion)
	selectedVersion := result.Versions[0].CatalogVersion
	if requestedVersion != "" {
		found := false
		for _, version := range result.Versions {
			if version.CatalogVersion == requestedVersion {
				selectedVersion = requestedVersion
				found = true
				break
			}
		}
		if !found {
			return NationalMajorCatalogView{}, ErrAdminNotFound
		}
	}
	result.CatalogVersion = selectedVersion

	classRows, err := p.pool.Query(ctx, `
		SELECT class.class_code::text,
		       class.class_name,
		       class.class_order,
		       COALESCE(major.major_code::text, ''),
		       COALESCE(major.major_name, ''),
		       COALESCE(major.major_type, ''),
		       COALESCE(major.member_order, 0)
		FROM major_catalog_class class
		LEFT JOIN major_catalog_major major
		  ON major.catalog_version = class.catalog_version
		 AND major.class_code = class.class_code
		WHERE class.catalog_version = $1
		ORDER BY class.class_order,
		         major.member_order`,
		selectedVersion,
	)
	if err != nil {
		return NationalMajorCatalogView{}, err
	}
	defer classRows.Close()
	classIndexes := map[string]int{}
	for classRows.Next() {
		var classCode, className string
		var classOrder int
		var major NationalMajorCatalogMajor
		if err := classRows.Scan(
			&classCode,
			&className,
			&classOrder,
			&major.MajorCode,
			&major.MajorName,
			&major.MajorType,
			&major.MemberOrder,
		); err != nil {
			return NationalMajorCatalogView{}, err
		}
		index, exists := classIndexes[classCode]
		if !exists {
			index = len(result.Classes)
			classIndexes[classCode] = index
			result.Classes = append(
				result.Classes,
				NationalMajorCatalogClass{
					ClassCode:  classCode,
					ClassName:  className,
					ClassOrder: classOrder,
					Majors:     []NationalMajorCatalogMajor{},
				},
			)
		}
		if major.MajorCode == "" {
			continue
		}
		result.Classes[index].Majors = append(
			result.Classes[index].Majors,
			major,
		)
	}
	if err := classRows.Err(); err != nil {
		return NationalMajorCatalogView{}, err
	}
	for index := range result.Classes {
		result.Classes[index].MajorCount =
			len(result.Classes[index].Majors)
	}
	return result, nil
}
