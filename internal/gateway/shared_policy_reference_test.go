package gateway

import (
	"fmt"
	"slices"
	"strings"
	"testing"
)

func sharedPolicyTestCatalog() []sharedPolicyClauseCatalogItem {
	base := sharedPolicyClauseCatalogItem{
		PolicyIdentityID: "national_physical_exam_guidance_2003",
		PolicyTitle:      "普通高等学校招生体检工作指导意见",
		DocumentNumber:   "教学〔2003〕3号",
		Issuers:          []string{"教育部", "卫生部", "中国残疾人联合会"},
		Aliases:          []string{"指导意见", "教学〔2003〕3号"},
		RevisionID:       "policy_revision_physical_exam",
		RevisionLabel:    "moe-2026-12-12",
		OfficialURL:      "http://www.moe.gov.cn/example",
		UserFacingURL:    "https://yz.chsi.com.cn/example",
		BackupURL:        "https://www.sceea.cn/example",
		RevisionSHA256:   strings.Repeat("a", 64),
	}
	first := base
	first.ClauseID = "policy_clause_article_1"
	first.ClausePath = "article-1"
	first.ClauseHeading = "一、患有下列疾病者，学校可以不予录取"
	first.ClauseText = first.ClauseHeading + "\n1、严重心脏病。"
	first.ClauseSHA256 = strings.Repeat("b", 64)
	thirdItem := base
	thirdItem.ClauseID = "policy_clause_article_3_item_5"
	thirdItem.ClausePath = "article-3/item-5"
	thirdItem.ClauseText = "5、任何一眼矫正到4.8镜片度数大于800度的。"
	thirdItem.ClauseSHA256 = strings.Repeat("c", 64)
	return []sharedPolicyClauseCatalogItem{first, thirdItem}
}

func TestSharedPolicyReferenceMatchesFirstArticle(t *testing.T) {
	match := matchSharedPolicyReference(
		"第十六条 考生患有《指导意见》第一条中列出的六大类疾病。",
		sharedPolicyTestCatalog(),
	)

	if match.ErrorCode != "" || match.Reference == nil {
		t.Fatalf("match = %#v", match)
	}
	if match.Reference.ClausePath != "article-1" ||
		match.Reference.MatchMethod != "DETERMINISTIC_ALIAS" ||
		match.Reference.UserFacingURL !=
			"https://yz.chsi.com.cn/example" {
		t.Fatalf("reference = %#v", match.Reference)
	}
}

func TestSharedPolicyReferenceMatchesNestedClauseNumber(t *testing.T) {
	match := matchSharedPolicyReference(
		"第三十条 按教学〔2003〕3号第三条第5项执行。",
		sharedPolicyTestCatalog(),
	)

	if match.ErrorCode != "" || match.Reference == nil {
		t.Fatalf("match = %#v", match)
	}
	if match.Reference.ClausePath != "article-3/item-5" {
		t.Fatalf("reference = %#v", match.Reference)
	}
}

func TestSharedPolicyReferenceMatchesKnownBareAlias(t *testing.T) {
	match := matchSharedPolicyReference(
		"第三十条 按指导意见第三条第5项执行。",
		sharedPolicyTestCatalog(),
	)

	if match.ErrorCode != "" || match.Reference == nil {
		t.Fatalf("match = %#v", match)
	}
	if match.Reference.ClausePath != "article-3/item-5" {
		t.Fatalf("reference = %#v", match.Reference)
	}
}

func TestSharedPolicyReferenceMatchesMultipleExplicitClauses(t *testing.T) {
	catalog := sharedPolicyTestCatalog()[0:1]
	base := catalog[0]
	for item := 1; item <= 8; item++ {
		reference := base
		reference.ClauseID = fmt.Sprintf("policy_clause_article_3_item_%d", item)
		reference.ClausePath = fmt.Sprintf("article-3/item-%d", item)
		reference.ClauseText = fmt.Sprintf("%d、相关疾病。", item)
		reference.ClauseSHA256 = strings.Repeat(
			fmt.Sprintf("%d", item),
			64,
		)
		catalog = append(catalog, reference)
	}

	match := matchSharedPolicyReference(
		"第三十条 考生患有《指导意见》第一条中列出的六大类疾病、"+
			"第三条第1、2、3、4、5、6、7、8中列出相关疾病或问题，"+
			"谨慎填报相关专业。",
		catalog,
	)

	if match.ErrorCode != "" || len(match.References) != 9 {
		t.Fatalf("match = %#v", match)
	}
	paths := make([]string, 0, len(match.References))
	for _, reference := range match.References {
		paths = append(paths, reference.ClausePath)
	}
	want := []string{
		"article-1",
		"article-3/item-1",
		"article-3/item-2",
		"article-3/item-3",
		"article-3/item-4",
		"article-3/item-5",
		"article-3/item-6",
		"article-3/item-7",
		"article-3/item-8",
	}
	if !slices.Equal(paths, want) {
		t.Fatalf("paths = %#v", paths)
	}
}

func TestSharedPolicyReferenceRequiresKnownPolicy(t *testing.T) {
	match := matchSharedPolicyReference(
		"考生患有《指导意见》第一条中列出的疾病。",
		nil,
	)

	if match.Reference != nil ||
		match.ErrorCode != sharedPolicyReferenceRequiredCode {
		t.Fatalf("match = %#v", match)
	}
}

func TestSharedPolicyReferenceIgnoresReminderWithoutExternalPolicy(t *testing.T) {
	match := matchSharedPolicyReference(
		"色盲、色弱考生请谨慎填报。",
		sharedPolicyTestCatalog(),
	)

	if match.Reference != nil || match.ErrorCode != "" {
		t.Fatalf("match = %#v", match)
	}
}

func TestSharedPolicyReferenceRejectsMissingClause(t *testing.T) {
	match := matchSharedPolicyReference(
		"按《指导意见》第八条执行。",
		sharedPolicyTestCatalog(),
	)

	if match.Reference != nil ||
		match.ErrorCode != sharedPolicyClauseMissingCode {
		t.Fatalf("match = %#v", match)
	}
}

func TestSharedPolicyReferenceRejectsMultiplePolicyIdentities(t *testing.T) {
	catalog := sharedPolicyTestCatalog()
	other := catalog[0]
	other.PolicyIdentityID = "other_guidance"
	other.PolicyTitle = "另一份指导意见"
	other.Aliases = []string{"指导意见"}
	catalog = append(catalog, other)

	match := matchSharedPolicyReference(
		"按《指导意见》第一条执行。",
		catalog,
	)

	if match.Reference != nil ||
		match.ErrorCode != sharedPolicyReferenceAmbiguousCode {
		t.Fatalf("match = %#v", match)
	}
}

func TestSharedPolicyReferenceMatchesMultipleWholePolicies(t *testing.T) {
	catalog := sharedPolicyTestCatalog()
	notice := sharedPolicyClauseCatalogItem{
		PolicyIdentityID: "hepatitis_b_test_notice_2010",
		PolicyTitle:      "关于普通高等学校招生学生入学身体检查取消乙肝项目检测有关问题的通知",
		DocumentNumber:   "教学厅〔2010〕2号",
		Issuers:          []string{"教育部办公厅", "卫生部办公厅"},
		Aliases:          []string{"取消乙肝项目检测有关问题的通知", "教学厅〔2010〕2号"},
		RevisionID:       "policy_revision_hepatitis_b_test_notice",
		RevisionLabel:    "moe-2026-12-12",
		OfficialURL:      "https://www.moe.gov.cn/example",
		UserFacingURL:    "https://yz.chsi.com.cn/example",
		BackupURL:        "https://www.sceea.cn/example",
		RevisionSHA256:   strings.Repeat("d", 64),
		ClauseID:         "policy_clause_notice_article_1",
		ClausePath:       "article-1",
		ClauseHeading:    "一、取消普通高等学校招生学生入学身体检查乙肝项目检测",
		ClauseText:       "一、取消普通高等学校招生学生入学身体检查乙肝项目检测。",
		ClauseSHA256:     strings.Repeat("e", 64),
	}
	catalog = append(catalog, notice)

	match := matchSharedPolicyReference(
		"专业体检要求按照《普通高等学校招生体检工作指导意见》"+
			"（教学〔2003〕3号）和《关于普通高等学校招生学生入学"+
			"身体检查取消乙肝项目检测有关问题的通知》"+
			"（教学厅〔2010〕2号）规定执行。",
		catalog,
	)

	if match.ErrorCode != "" {
		t.Fatalf("match = %#v", match)
	}
	if len(match.References) != 2 {
		t.Fatalf("references = %#v", match.References)
	}
	identities := map[string]bool{}
	for _, reference := range match.References {
		identities[reference.PolicyIdentityID] = true
	}
	if !identities["national_physical_exam_guidance_2003"] ||
		!identities["hepatitis_b_test_notice_2010"] {
		t.Fatalf("references = %#v", match.References)
	}
}

func TestSharedPolicyClauseNumberParsesChineseNumbers(t *testing.T) {
	for value, expected := range map[string]int{
		"一":    1,
		"十":    10,
		"十二":   12,
		"二十":   20,
		"三十五":  35,
		"一百零五": 105,
	} {
		actual, ok := parsePolicyClauseNumber(value)
		if !ok || actual != expected {
			t.Fatalf("%s = %d, %v", value, actual, ok)
		}
	}
}

func TestApprovedPolicyReferenceBecomesStaleAfterRevisionChanges(t *testing.T) {
	references := []CharterEligibilityPolicyReference{{
		ReviewStatus:   "APPROVED",
		RevisionStatus: "SUPERSEDED",
	}}
	if !hasStaleApprovedPolicyReference(references) {
		t.Fatal("expected approved policy reference to be stale")
	}
	references[0].RevisionStatus = "ACTIVE"
	if hasStaleApprovedPolicyReference(references) {
		t.Fatal("active policy reference must not be stale")
	}
}
