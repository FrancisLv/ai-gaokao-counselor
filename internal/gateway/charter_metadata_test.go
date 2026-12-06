package gateway

import (
	"context"
	"strings"
	"testing"
)

func TestInferCharterMetadataCandidateFromText(t *testing.T) {
	result := charterParseText(`
标题: 湖南大学2025年普通本科招生章程
学校: 湖南大学
来源: https://www.gaokao.cn/school/1/newsdetail/1
============================================================
湖南大学2025年普通本科招生章程
第一条 本章程适用于学校2025年普通本科招生工作。
学校2025年面向湖南、广东、河南招生，录取批次为本科提前批。
在“3+1+2”高考模式下，招生科类包括物理类和历史类。
招生网址：https://admi.hnu.edu.cn/zhaosheng
`)

	candidate := inferCharterMetadataCandidate(
		"湖南大学2025年普通本科招生章程.txt",
		result,
	)

	if candidate.Title != "湖南大学2025年普通本科招生章程" {
		t.Fatalf("title = %q", candidate.Title)
	}
	if candidate.SchoolName != "湖南大学" {
		t.Fatalf("school = %q", candidate.SchoolName)
	}
	if candidate.ApplicationYear != 2025 {
		t.Fatalf("year = %d", candidate.ApplicationYear)
	}
	if got := strings.Join(candidate.Provinces, ","); got != "湖南,广东,河南" {
		t.Fatalf("provinces = %q", got)
	}
	if got := strings.Join(candidate.Categories, ","); got != "物理类,历史类" {
		t.Fatalf("categories = %q", got)
	}
	if got := strings.Join(candidate.Batches, ","); got != "本科提前批" {
		t.Fatalf("batches = %q", got)
	}
	if candidate.SourceURI != "https://admi.hnu.edu.cn/zhaosheng" {
		t.Fatalf("source = %q", candidate.SourceURI)
	}
	if candidate.AcquiredFromURI !=
		"https://www.gaokao.cn/school/1/newsdetail/1" {
		t.Fatalf("acquired from = %q", candidate.AcquiredFromURI)
	}
}

func TestInferCharterMetadataCandidateUsesJSONHints(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.json",
		"application/json",
		[]byte(`{
			"title": "香港科技大学（广州）2025年夏季高考招生章程",
			"school_name": "香港科技大学（广州）",
			"school_id": "3674",
			"year": 2025,
			"url": "https://www.gaokao.cn/school/3674/news/1",
			"content": "学校2025年面向湖南招生。选考科目实行3+1+2模式，设物理类和历史类。录取批次为本科提前批。"
		}`),
	)
	if err != nil {
		t.Fatal(err)
	}

	candidate := inferCharterMetadataCandidate("charter.json", result)
	if candidate.SchoolID != "3674" ||
		candidate.ApplicationYear != 2025 ||
		candidate.SchoolName != "香港科技大学（广州）" {
		t.Fatalf("candidate = %#v", candidate)
	}
	if len(candidate.Provinces) != 1 || candidate.Provinces[0] != "湖南" {
		t.Fatalf("provinces = %#v", candidate.Provinces)
	}
	if len(candidate.Categories) != 2 {
		t.Fatalf("categories = %#v", candidate.Categories)
	}
	if len(candidate.Batches) != 1 ||
		candidate.Batches[0] != "本科提前批" {
		t.Fatalf("batches = %#v", candidate.Batches)
	}
}

func TestCharterMetadataMissingFieldsAreExplicit(t *testing.T) {
	missing := charterMetadataMissingFields(
		charterMetadataCandidate{},
		false,
	)
	if got := strings.Join(missing, ","); got !=
		"章程标题,学校,报考年,适用省份,科类,批次" {
		t.Fatalf("missing = %q", got)
	}
}

func TestCharterMetadataNationalScopeMapsToHunan(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"2025年测试大学招生章程.txt",
		CharterParseResult{
			Text: `
2025年测试大学招生章程
学校2025年面向全国31个省（自治区、直辖市）招生。
招生科类为物理类、历史类。
录取批次为本科批。
`,
		},
	)
	if len(candidate.Provinces) != 1 || candidate.Provinces[0] != "湖南" {
		t.Fatalf("provinces = %#v", candidate.Provinces)
	}
}

func TestCharterMetadataDoesNotTreatExcludedProvinceAsScope(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"中南林业科技大学2025年普通本科招生章程.txt",
		CharterParseResult{
			Text: `
中南林业科技大学2025年普通本科招生章程
第十一条 学校2025年面向除上海、港澳台地区外的全国30个省份招生。
招生科类为物理类、历史类。
录取批次为本科批。
`,
		},
	)
	if len(candidate.Provinces) != 1 || candidate.Provinces[0] != "湖南" {
		t.Fatalf("provinces = %#v", candidate.Provinces)
	}
}

func TestCharterMetadataDoesNotAddHunanWhenExplicitlyExcluded(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"测试大学2025年普通本科招生章程.txt",
		CharterParseResult{
			Text: `
测试大学2025年普通本科招生章程
学校2025年面向除湖南外的全国省份招生。
招生科类为物理类、历史类。
录取批次为本科批。
`,
		},
	)
	if len(candidate.Provinces) != 0 {
		t.Fatalf("provinces = %#v", candidate.Provinces)
	}
}

func TestCharterMetadataDoesNotTreatSchoolAddressAsProvinceScope(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"测试大学2025年招生章程.txt",
		CharterParseResult{
			Text: `
测试大学2025年招生章程
学校位于湖南省长沙市，2025年面向广东招生。
招生科类为物理类，录取批次为本科批。
`,
		},
	)
	if len(candidate.Provinces) != 1 || candidate.Provinces[0] != "广东" {
		t.Fatalf("provinces = %#v", candidate.Provinces)
	}
}

func TestCharterMetadataSeparatesEnrollmentCodeFromSchoolID(t *testing.T) {
	result := charterParseText(`
标题: 测试大学2025年招生章程
学校: 测试大学
院校标识码: 4144012345
`)
	candidate := inferCharterMetadataCandidate("charter.txt", result)
	if candidate.SchoolID != "" {
		t.Fatalf("school_id = %q", candidate.SchoolID)
	}
	if candidate.EnrollmentCode != "4144012345" {
		t.Fatalf("enrollment_code = %q", candidate.EnrollmentCode)
	}
}

func TestCharterMetadataNormalizesOrdinaryUndergraduateScope(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"普通本科章程.txt",
		CharterParseResult{
			Text: `
测试大学2025年普通本科招生章程
学校2025年招生计划以省级招生主管部门公布为准。
`,
		},
	)
	if len(candidate.Provinces) != 1 || candidate.Provinces[0] != "湖南" {
		t.Fatalf("provinces = %#v", candidate.Provinces)
	}
	if got := strings.Join(candidate.Categories, ","); got != "物理类,历史类" {
		t.Fatalf("categories = %q", got)
	}
	if got := strings.Join(candidate.Batches, ","); got != "本科批" {
		t.Fatalf("batches = %q", got)
	}
}

func TestCharterMetadataNormalizesVocationalBatch(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"专科章程.txt",
		CharterParseResult{
			Text: `
测试职业技术学院2025年专科招生章程
`,
		},
	)
	if got := strings.Join(candidate.Batches, ","); got != "专科批" {
		t.Fatalf("batches = %q", got)
	}
}

func TestCharterMetadataReadsAdmissionsInformationURL(t *testing.T) {
	candidate := inferCharterMetadataCandidate(
		"安徽大学.txt",
		CharterParseResult{
			Text: `
安徽大学2025年本科招生章程
招生科类为物理类、历史类，录取批次为本科批。
招生信息网址：http://zsb.ahu.edu.cn
`,
		},
	)
	if candidate.SourceURI != "http://zsb.ahu.edu.cn" {
		t.Fatalf("source = %q", candidate.SourceURI)
	}
}
