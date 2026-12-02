package gateway

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/url"
	"path/filepath"
	"sort"
	"strings"
	"time"
	"unicode/utf8"
)

const (
	charterSourceManualUpload = "MANUAL_UPLOAD"
	charterSourceBulkImport   = "BULK_IMPORT"

	charterRevisionStaged               = "STAGED"
	charterRevisionUnverified           = "UNVERIFIED_SOURCE"
	charterProvenanceDeclared           = "SOURCE_DECLARED"
	charterProvenanceUnverified         = "UNVERIFIED_SOURCE"
	charterDocumentTypeAdmissions       = "charter"
	charterMaxFileSize            int64 = 64 << 20
)

var charterAllowedExtensions = map[string]bool{
	".pdf":  true,
	".html": true,
	".htm":  true,
	".txt":  true,
	".json": true,
}

type CharterImportManifest struct {
	SchemaVersion int                       `json:"schema_version"`
	Documents     []CharterManifestDocument `json:"documents"`
}

type CharterManifestDocument struct {
	CharterID            string   `json:"charter_id,omitempty"`
	SupersedesRevisionID string   `json:"supersedes_revision_id,omitempty"`
	UniversityID         int64    `json:"university_id"`
	SchoolID             string   `json:"school_id"`
	ApplicationYear      int      `json:"application_year"`
	Title                string   `json:"title"`
	Provinces            []string `json:"provinces"`
	Categories           []string `json:"categories"`
	Batches              []string `json:"batches"`
	SourceURI            string   `json:"source_uri"`
	AcquiredFromURI      string   `json:"acquired_from_uri,omitempty"`
	SourceURIType        string   `json:"source_uri_type,omitempty"`
	AcquiredAt           string   `json:"acquired_at"`
	AcquiredMethod       string   `json:"acquired_method"`
	EffectiveFrom        string   `json:"effective_from"`
	EffectiveTo          string   `json:"effective_to,omitempty"`
	FileName             string   `json:"file_name"`
	FileSHA256           string   `json:"file_sha256,omitempty"`
}

type CharterSourceFile struct {
	MediaType string `json:"media_type"`
	Content   []byte `json:"-"`
}

type CharterImportRequest struct {
	SourceChannel string
	Actor         string
	Manifest      CharterImportManifest
	Files         map[string]CharterSourceFile
}

type CharterImportPlan struct {
	ImportID      string
	PlanSHA256    string
	SourceChannel string
	Actor         string
	Items         []CharterImportItemPlan
}

type CharterImportItemPlan struct {
	Index        int
	FileName     string
	Status       string
	ErrorCode    string
	ErrorMessage string
	Revision     CharterRevisionPlan
}

type CharterRevisionPlan struct {
	CharterID            string
	RevisionID           string
	RevisionNumber       int
	SupersedesRevisionID string
	UniversityID         int64
	SchoolID             string
	ApplicationYear      int
	DocumentType         string
	Title                string
	Provinces            []string
	Categories           []string
	Batches              []string
	SourceURI            string
	AcquiredFromURI      string
	SourceURIType        string
	AcquiredAt           time.Time
	AcquiredMethod       string
	EffectiveFrom        time.Time
	EffectiveTo          *time.Time
	FileName             string
	MediaType            string
	FileSize             int64
	FileSHA256           string
	ProvenanceStatus     string
	Status               string
}

type charterImportFingerprint struct {
	SourceChannel string                             `json:"source_channel"`
	Documents     []charterImportDocumentFingerprint `json:"documents"`
}

type charterImportDocumentFingerprint struct {
	CharterID            string `json:"charter_id,omitempty"`
	SupersedesRevisionID string `json:"supersedes_revision_id,omitempty"`
	UniversityID         int64  `json:"university_id"`
	ApplicationYear      int    `json:"application_year"`
	DocumentType         string `json:"document_type"`
	FileName             string `json:"file_name"`
	FileSHA256           string `json:"file_sha256"`
	SourceURI            string `json:"source_uri"`
	SourceURIType        string `json:"source_uri_type,omitempty"`
	ErrorCode            string `json:"error_code,omitempty"`
}

func buildCharterImportPlan(
	request CharterImportRequest,
) (CharterImportPlan, error) {
	request.SourceChannel = strings.TrimSpace(request.SourceChannel)
	request.Actor = strings.TrimSpace(request.Actor)
	if request.SourceChannel != charterSourceManualUpload &&
		request.SourceChannel != charterSourceBulkImport {
		return CharterImportPlan{}, fmt.Errorf("INVALID_SOURCE_CHANNEL")
	}
	if request.Actor == "" {
		return CharterImportPlan{}, fmt.Errorf("ACTOR_REQUIRED")
	}
	if request.Manifest.SchemaVersion != 1 {
		return CharterImportPlan{}, fmt.Errorf("UNSUPPORTED_MANIFEST_VERSION")
	}
	if len(request.Manifest.Documents) == 0 {
		return CharterImportPlan{}, fmt.Errorf("MANIFEST_DOCUMENTS_REQUIRED")
	}
	plan := CharterImportPlan{
		SourceChannel: request.SourceChannel,
		Actor:         request.Actor,
		Items:         make([]CharterImportItemPlan, 0, len(request.Manifest.Documents)),
	}
	seenFiles := map[string]bool{}
	fingerprints := make([]charterImportDocumentFingerprint, 0, len(request.Manifest.Documents))
	failItem := func(
		index int,
		document CharterManifestDocument,
		code string,
		message string,
	) {
		plan.Items = append(plan.Items, CharterImportItemPlan{
			Index:        index,
			FileName:     document.FileName,
			Status:       "FAILED",
			ErrorCode:    code,
			ErrorMessage: message,
		})
		fingerprints = append(fingerprints, charterImportDocumentFingerprint{
			UniversityID:    document.UniversityID,
			ApplicationYear: document.ApplicationYear,
			DocumentType:    charterDocumentTypeAdmissions,
			FileName:        document.FileName,
			SourceURI:       strings.TrimSpace(document.SourceURI),
			ErrorCode:       code,
		})
	}
	for index, document := range request.Manifest.Documents {
		document.FileName = strings.TrimSpace(document.FileName)
		if document.FileName == "" ||
			filepath.Base(document.FileName) != document.FileName ||
			seenFiles[document.FileName] {
			return CharterImportPlan{}, fmt.Errorf("INVALID_OR_DUPLICATE_FILE_NAME")
		}
		seenFiles[document.FileName] = true
		file, ok := request.Files[document.FileName]
		if !ok {
			failItem(
				index,
				document,
				"FILE_MISSING",
				"file missing: "+document.FileName,
			)
			continue
		}
		extension := strings.ToLower(filepath.Ext(document.FileName))
		if !charterAllowedExtensions[extension] {
			failItem(
				index,
				document,
				"UNSUPPORTED_FILE_TYPE",
				"unsupported file type: "+extension,
			)
			continue
		}
		if len(file.Content) == 0 {
			failItem(
				index,
				document,
				"FILE_EMPTY",
				"file empty: "+document.FileName,
			)
			continue
		}
		if int64(len(file.Content)) > charterMaxFileSize {
			failItem(
				index,
				document,
				"FILE_TOO_LARGE",
				"file too large: "+document.FileName,
			)
			continue
		}
		if extension == ".pdf" &&
			!bytes.HasPrefix(file.Content, []byte("%PDF")) {
			failItem(
				index,
				document,
				"FILE_TYPE_MISMATCH",
				"pdf file signature mismatch",
			)
			continue
		}
		if extension != ".pdf" && !utf8.Valid(file.Content) {
			failItem(
				index,
				document,
				"FILE_ENCODING_INVALID",
				"text file must be UTF-8",
			)
			continue
		}
		if document.UniversityID <= 0 ||
			strings.TrimSpace(document.SchoolID) == "" ||
			document.ApplicationYear <= 0 ||
			strings.TrimSpace(document.Title) == "" ||
			len(document.Provinces) == 0 ||
			len(document.Categories) == 0 ||
			len(document.Batches) == 0 ||
			strings.TrimSpace(document.AcquiredMethod) == "" {
			return CharterImportPlan{}, fmt.Errorf(
				"CHARTER_METADATA_INCOMPLETE:%s",
				document.FileName,
			)
		}
		acquiredAt, err := time.Parse(time.RFC3339, document.AcquiredAt)
		if err != nil {
			return CharterImportPlan{}, fmt.Errorf(
				"ACQUIRED_AT_INVALID:%s",
				document.FileName,
			)
		}
		effectiveFrom, err := time.Parse("2006-01-02", document.EffectiveFrom)
		if err != nil {
			return CharterImportPlan{}, fmt.Errorf(
				"EFFECTIVE_FROM_INVALID:%s",
				document.FileName,
			)
		}
		var effectiveTo *time.Time
		if strings.TrimSpace(document.EffectiveTo) != "" {
			value, err := time.Parse("2006-01-02", document.EffectiveTo)
			if err != nil || value.Before(effectiveFrom) {
				return CharterImportPlan{}, fmt.Errorf(
					"EFFECTIVE_TO_INVALID:%s",
					document.FileName,
				)
			}
			effectiveTo = &value
		}
		sourceURI := strings.TrimSpace(document.SourceURI)
		sourceURIType := strings.TrimSpace(document.SourceURIType)
		provenanceStatus := charterProvenanceUnverified
		revisionStatus := charterRevisionUnverified
		if sourceURI != "" {
			parsed, err := url.ParseRequestURI(sourceURI)
			if err != nil ||
				(parsed.Scheme != "http" && parsed.Scheme != "https") ||
				parsed.Host == "" {
				return CharterImportPlan{}, fmt.Errorf(
					"SOURCE_URI_INVALID:%s",
					document.FileName,
				)
			}
			sourceURIType = normalizedSourceURIType(sourceURI, sourceURIType)
			provenanceStatus = charterProvenanceDeclared
			revisionStatus = charterRevisionStaged
		}
		fileHash := sha256.Sum256(file.Content)
		fileSHA256 := hex.EncodeToString(fileHash[:])
		if document.FileSHA256 != "" &&
			!strings.EqualFold(document.FileSHA256, fileSHA256) {
			return CharterImportPlan{}, fmt.Errorf(
				"FILE_SHA256_MISMATCH:%s",
				document.FileName,
			)
		}
		revision := CharterRevisionPlan{
			CharterID:            strings.TrimSpace(document.CharterID),
			SupersedesRevisionID: strings.TrimSpace(document.SupersedesRevisionID),
			RevisionNumber:       1,
			UniversityID:         document.UniversityID,
			SchoolID:             strings.TrimSpace(document.SchoolID),
			ApplicationYear:      document.ApplicationYear,
			DocumentType:         charterDocumentTypeAdmissions,
			Title:                strings.TrimSpace(document.Title),
			Provinces:            normalizedStrings(document.Provinces),
			Categories:           normalizedStrings(document.Categories),
			Batches:              normalizedStrings(document.Batches),
			SourceURI:            sourceURI,
			AcquiredFromURI:      strings.TrimSpace(document.AcquiredFromURI),
			SourceURIType:        sourceURIType,
			AcquiredAt:           acquiredAt.UTC(),
			AcquiredMethod:       strings.TrimSpace(document.AcquiredMethod),
			EffectiveFrom:        effectiveFrom.UTC(),
			EffectiveTo:          utcDatePointer(effectiveTo),
			FileName:             document.FileName,
			MediaType:            normalizedMediaType(file.MediaType, extension),
			FileSize:             int64(len(file.Content)),
			FileSHA256:           fileSHA256,
			ProvenanceStatus:     provenanceStatus,
			Status:               revisionStatus,
		}
		if revision.RevisionNumber < 1 {
			return CharterImportPlan{}, fmt.Errorf("INVALID_REVISION_NUMBER")
		}
		plan.Items = append(plan.Items, CharterImportItemPlan{
			Index:    index,
			FileName: document.FileName,
			Status:   revision.Status,
			Revision: revision,
		})
		fingerprints = append(fingerprints, charterImportDocumentFingerprint{
			CharterID:            revision.CharterID,
			SupersedesRevisionID: revision.SupersedesRevisionID,
			UniversityID:         revision.UniversityID,
			ApplicationYear:      revision.ApplicationYear,
			DocumentType:         revision.DocumentType,
			FileName:             revision.FileName,
			FileSHA256:           revision.FileSHA256,
			SourceURI:            revision.SourceURI,
		})
	}
	sort.Slice(fingerprints, func(i, j int) bool {
		return fingerprints[i].FileName < fingerprints[j].FileName
	})
	encoded, err := json.Marshal(charterImportFingerprint{
		SourceChannel: request.SourceChannel,
		Documents:     fingerprints,
	})
	if err != nil {
		return CharterImportPlan{}, err
	}
	sum := sha256.Sum256(encoded)
	plan.PlanSHA256 = hex.EncodeToString(sum[:])
	plan.ImportID = "charter_import_" + plan.PlanSHA256[:16]
	return plan, nil
}

func normalizedStrings(values []string) []string {
	seen := map[string]bool{}
	result := []string{}
	for _, value := range values {
		value = strings.TrimSpace(value)
		if value == "" || seen[value] {
			continue
		}
		seen[value] = true
		result = append(result, value)
	}
	sort.Strings(result)
	return result
}

func normalizedMediaType(mediaType string, extension string) string {
	mediaType = strings.TrimSpace(strings.ToLower(mediaType))
	if mediaType != "" {
		return mediaType
	}
	switch extension {
	case ".pdf":
		return "application/pdf"
	case ".html", ".htm":
		return "text/html"
	case ".json":
		return "application/json"
	default:
		return "text/plain"
	}
}

func utcDatePointer(value *time.Time) *time.Time {
	if value == nil {
		return nil
	}
	utc := value.UTC()
	return &utc
}

func normalizedSourceURIType(uri string, sourceType string) string {
	switch strings.TrimSpace(sourceType) {
	case "DOCUMENT_PAGE", "ADMISSIONS_SITE", "SCHOOL_SITE":
		return sourceType
	}
	parsed, err := url.Parse(uri)
	if err != nil {
		return "DOCUMENT_PAGE"
	}
	lowered := strings.ToLower(parsed.Host + parsed.Path)
	if strings.Contains(lowered, "zs") ||
		strings.Contains(lowered, "admi") ||
		strings.Contains(lowered, "zhaosheng") {
		return "ADMISSIONS_SITE"
	}
	if parsed.Path == "" || parsed.Path == "/" {
		return "SCHOOL_SITE"
	}
	return "DOCUMENT_PAGE"
}
