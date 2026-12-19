package gateway

import (
	"strings"
	"testing"
)

func TestOfficialDirectorySourceValidation(t *testing.T) {
	for _, tc := range []struct {
		name     string
		source   string
		website  string
		wantCode string
	}{
		{
			name:    "university admissions subdomain",
			source:  "https://admissions.bjut.edu.cn/2025/plan.html",
			website: "https://www.bjut.edu.cn/",
		},
		{
			name:    "ministry of education",
			source:  "https://www.moe.gov.cn/srcsite/plan.pdf",
			website: "https://www.bjut.edu.cn/",
		},
		{
			name:    "provincial exam authority",
			source:  "https://www.hneeb.cn/2025/directory.html",
			website: "https://www.bjut.edu.cn/",
		},
		{
			name:     "third party site",
			source:   "https://www.gaokao.com/e/2025/plan.html",
			website:  "https://www.bjut.edu.cn/",
			wantCode: "DIRECTORY_SOURCE_NOT_OFFICIAL",
		},
		{
			name:     "another university site",
			source:   "https://admissions.pku.edu.cn/plan.html",
			website:  "https://www.bjut.edu.cn/",
			wantCode: "DIRECTORY_SOURCE_NOT_OFFICIAL",
		},
		{
			name:     "insecure scheme",
			source:   "http://www.moe.gov.cn/plan.html",
			website:  "https://www.bjut.edu.cn/",
			wantCode: "DIRECTORY_SOURCE_NOT_HTTPS",
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			err := validateSchoolMajorDirectorySource(
				tc.source,
				tc.website,
			)
			if tc.wantCode == "" {
				if err != nil {
					t.Fatalf("validation failed: %v", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tc.wantCode) {
				t.Fatalf("error = %v, want %s", err, tc.wantCode)
			}
		})
	}
}

func TestSchoolMajorDirectoryHTMLTableExtraction(t *testing.T) {
	content := []byte(`<!doctype html><html><body>
<table>
  <thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
  <tbody>
    <tr><td>材料类</td><td>材料科学与工程、材料物理</td></tr>
  </tbody>
</table>
</body></html>`)
	result, err := parseSchoolMajorDirectorySnapshot(
		content,
		"directory.html",
		"text/html",
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Status != "PARSED" {
		t.Fatalf("status = %s issues = %#v", result.Status, result.Issues)
	}
	if len(result.Candidates) != 1 {
		t.Fatalf("candidates = %#v", result.Candidates)
	}
	candidate := result.Candidates[0]
	if candidate.NormalizedClassName != "材料类" ||
		!candidate.Complete ||
		len(candidate.Members) != 2 ||
		candidate.Members[0].SchoolMajorName != "材料科学与工程" {
		t.Fatalf("candidate = %#v", candidate)
	}
	if len(candidate.Evidence) == 0 {
		t.Fatalf("evidence missing: %#v", candidate)
	}
	quote := candidate.Evidence[0]
	if quote.Quote == "" ||
		quote.Quote != result.ParsedText[quote.StartOffset:quote.EndOffset] {
		t.Fatalf(
			"quote = %#v parsed = %q",
			quote,
			result.ParsedText,
		)
	}
}

func TestSchoolMajorDirectoryAcceptsSevenDigitNationalMajorCode(
	t *testing.T,
) {
	content := []byte(`<!doctype html><html><body>
<table>
  <thead><tr><th>专业类</th><th>包含专业</th></tr></thead>
  <tbody>
    <tr>
      <td>外国语言文学类</td>
      <td>0502100T 语言学、0502104TK 区域国别学</td>
    </tr>
  </tbody>
</table>
</body></html>`)
	result, err := parseSchoolMajorDirectorySnapshot(
		content,
		"directory.html",
		"text/html",
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Candidates) != 1 ||
		len(result.Candidates[0].Members) != 2 ||
		result.Candidates[0].Members[0].NationalMajorCode !=
			"0502100T" ||
		result.Candidates[0].Members[1].NationalMajorCode !=
			"0502104TK" {
		t.Fatalf("candidates = %#v", result.Candidates)
	}
}

func TestSchoolMajorDirectoryRejectsEmptyAndInvalidEncoding(t *testing.T) {
	if _, err := parseSchoolMajorDirectorySnapshot(
		[]byte("   \n"),
		"directory.html",
		"text/html",
	); err == nil || !strings.Contains(
		err.Error(),
		"DIRECTORY_SNAPSHOT_EMPTY",
	) {
		t.Fatalf("empty error = %v", err)
	}
	if _, err := parseSchoolMajorDirectorySnapshot(
		[]byte{0xff, 0xfe, 0xfd},
		"directory.html",
		"text/html",
	); err == nil || !strings.Contains(
		err.Error(),
		"DIRECTORY_TEXT_ENCODING_INVALID",
	) {
		t.Fatalf("encoding error = %v", err)
	}
}

func TestSchoolMajorDirectoryParsesPDFAndValidatesSignature(t *testing.T) {
	pdf := testCharterPDF(
		[]string{pdfTextAt(72, 700, "2025 Official Major Directory")},
		[]string{
			pdfTextAt(72, 700, "Material Science and Engineering"),
		},
	)
	result, err := parseSchoolMajorDirectorySnapshot(
		pdf,
		"directory.pdf",
		"application/pdf",
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Status != SchoolMajorDirectoryStatusNeedsReview ||
		!hasDirectoryIssue(result.Issues, "NO_CLASS_MEMBERS_FOUND") {
		t.Fatalf("pdf result = %#v", result)
	}
	if _, err := parseSchoolMajorDirectorySnapshot(
		[]byte("not a pdf"),
		"directory.pdf",
		"application/pdf",
	); err == nil || !strings.Contains(
		err.Error(),
		"DIRECTORY_PDF_SIGNATURE_INVALID",
	) {
		t.Fatalf("signature error = %v", err)
	}
}

func TestSchoolMajorDirectoryRejectsIncompleteAndLocalNotes(t *testing.T) {
	content := []byte(
		"材料类：包含专业：材料科学与工程、材料物理等专业\n" +
			"工科试验班（含某双学位项目）\n",
	)
	result, err := parseSchoolMajorDirectorySnapshot(
		content,
		"directory.txt",
		"text/plain",
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Status != "NEEDS_REVIEW" {
		t.Fatalf("status = %s", result.Status)
	}
	if len(result.Candidates) != 1 ||
		result.Candidates[0].Complete {
		t.Fatalf("candidates = %#v", result.Candidates)
	}
	if !hasDirectoryIssue(result.Issues, "INCOMPLETE_MEMBER_LIST") {
		t.Fatalf("issues = %#v", result.Issues)
	}
	if !hasDirectoryIssue(result.Issues, "NON_COMPLETE_MEMBER_NOTE") {
		t.Fatalf("local note issue missing: %#v", result.Issues)
	}
}

func TestSchoolMajorDirectoryMergesDuplicateIncompleteEvidenceConservatively(
	t *testing.T,
) {
	content := []byte(
		"材料类：包含专业：材料科学与工程、材料物理\n" +
			"材料类：包含专业：材料科学与工程、材料物理等专业\n",
	)
	result, err := parseSchoolMajorDirectorySnapshot(
		content,
		"directory.txt",
		"text/plain",
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(result.Candidates) != 1 ||
		result.Candidates[0].Complete ||
		result.Status != SchoolMajorDirectoryStatusNeedsReview {
		t.Fatalf("result = %#v", result)
	}
}

func TestSchoolMajorDirectoryReportsFilesWithoutMembers(t *testing.T) {
	result, err := parseSchoolMajorDirectorySnapshot(
		[]byte("2025年招生专业目录\n本页仅包含专业介绍和办学地点。"),
		"directory.txt",
		"text/plain",
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Status != "NEEDS_REVIEW" ||
		len(result.Candidates) != 0 ||
		!hasDirectoryIssue(result.Issues, "NO_CLASS_MEMBERS_FOUND") {
		t.Fatalf("result = %#v", result)
	}
}

func TestModelDirectoryCandidatesMustQuoteStoredSource(t *testing.T) {
	parsedText := "材料类：包含专业：材料科学与工程、材料物理"
	input := []SchoolMajorDirectoryModelCandidate{
		{
			ClassName: "材料类",
			MemberMajorNames: []string{
				"材料科学与工程",
				"材料物理",
			},
			Complete: true,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote: "材料类：包含专业：材料科学与工程、材料物理",
			}},
		},
		{
			ClassName:        "工科试验班",
			MemberMajorNames: []string{"计算机科学与技术"},
			Complete:         true,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote: "工科试验班：包含专业：计算机科学与技术",
			}},
		},
	}

	result := validateSchoolMajorDirectoryModelCandidates(
		parsedText,
		input,
	)
	if len(result.Candidates) != 1 ||
		result.Candidates[0].NormalizedClassName != "材料类" {
		t.Fatalf("candidates = %#v", result.Candidates)
	}
	rejected := result.Issues
	if !hasDirectoryIssue(rejected, "MODEL_EVIDENCE_NOT_IN_SOURCE") {
		t.Fatalf("issues = %#v", rejected)
	}
}

func TestModelDirectoryCandidateMemberMustExistInsideQuote(t *testing.T) {
	result := validateSchoolMajorDirectoryModelCandidates(
		"材料类：包含专业：材料科学与工程、材料物理",
		[]SchoolMajorDirectoryModelCandidate{{
			ClassName:        "材料类",
			MemberMajorNames: []string{"材料科学与工程", "材料化学"},
			Complete:         true,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote: "材料类：包含专业：材料科学与工程、材料物理",
			}},
		}},
	)
	if len(result.Candidates) != 0 ||
		!hasDirectoryIssue(result.Issues, "MODEL_MEMBER_NOT_IN_SOURCE") {
		t.Fatalf("result = %#v", result)
	}
}

func TestModelDirectoryRejectsAmbiguousQuoteWithoutOffsets(t *testing.T) {
	parsedText := "材料类：包含专业：材料科学与工程\n" +
		"材料类：包含专业：材料科学与工程\n"
	result := validateSchoolMajorDirectoryModelCandidates(
		parsedText,
		[]SchoolMajorDirectoryModelCandidate{{
			ClassName:        "材料类",
			MemberMajorNames: []string{"材料科学与工程"},
			Complete:         true,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote: "材料类：包含专业：材料科学与工程",
			}},
		}},
	)
	if len(result.Candidates) != 0 ||
		!hasDirectoryIssue(result.Issues, "MODEL_EVIDENCE_AMBIGUOUS") {
		t.Fatalf("result = %#v", result)
	}
}

func TestModelDirectoryRejectsPartialOffsets(t *testing.T) {
	start := 0
	result := validateSchoolMajorDirectoryModelCandidates(
		"材料类：包含专业：材料科学与工程",
		[]SchoolMajorDirectoryModelCandidate{{
			ClassName:        "材料类",
			MemberMajorNames: []string{"材料科学与工程"},
			Complete:         true,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote:       "材料类：包含专业：材料科学与工程",
				StartOffset: &start,
			}},
		}},
	)
	if len(result.Candidates) != 0 ||
		!hasDirectoryIssue(
			result.Issues,
			"MODEL_EVIDENCE_OFFSET_MISMATCH",
		) {
		t.Fatalf("result = %#v", result)
	}
}

func TestModelDirectoryMemberCannotBeOnlyASourceSubstring(t *testing.T) {
	result := validateSchoolMajorDirectoryModelCandidates(
		"材料类：包含专业：材料科学与工程、材料物理",
		[]SchoolMajorDirectoryModelCandidate{{
			ClassName:        "材料类",
			MemberMajorNames: []string{"材料科学"},
			Complete:         false,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote: "材料类：包含专业：材料科学与工程、材料物理",
			}},
		}},
	)
	if len(result.Candidates) != 0 ||
		!hasDirectoryIssue(result.Issues, "MODEL_MEMBER_NOT_IN_SOURCE") {
		t.Fatalf("result = %#v", result)
	}
}

func TestModelDirectoryCannotClaimCompletenessWhenSourceMembersAreOmitted(
	t *testing.T,
) {
	result := validateSchoolMajorDirectoryModelCandidates(
		"材料类：包含专业：材料科学与工程、材料物理",
		[]SchoolMajorDirectoryModelCandidate{{
			ClassName:        "材料类",
			MemberMajorNames: []string{"材料科学与工程"},
			Complete:         true,
			Evidence: []SchoolMajorDirectoryModelEvidence{{
				Quote: "材料类：包含专业：材料科学与工程、材料物理",
			}},
		}},
	)
	if len(result.Candidates) != 1 ||
		result.Candidates[0].Complete ||
		!hasDirectoryIssue(
			result.Issues,
			"MODEL_COMPLETE_LIST_MISMATCH",
		) {
		t.Fatalf("result = %#v", result)
	}
}
