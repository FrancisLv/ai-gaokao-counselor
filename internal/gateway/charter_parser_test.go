package gateway

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"strings"
	"testing"
)

func TestDefaultCharterTextParserExtractsHTMLAndJSONText(t *testing.T) {
	parser := DefaultCharterTextParser{}
	htmlResult, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte("<html><body><h1>招生章程</h1><p>英语不低于120分。</p></body></html>"),
	)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(htmlResult.Text, "招生章程") ||
		!strings.Contains(htmlResult.Text, "英语不低于120分") {
		t.Fatalf("html text = %q", htmlResult.Text)
	}
	jsonResult, err := parser.Parse(
		context.Background(),
		"charter.json",
		"application/json",
		[]byte(`{"title":"招生章程","full_text":"体检要求以章程为准。"}`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if jsonResult.Text != "体检要求以章程为准。" {
		t.Fatalf("json text = %q", jsonResult.Text)
	}
}

func TestDefaultCharterTextParserKeepsInlineHTMLInOneParagraph(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte(`<html><body><main>
			<p>第一条 <strong>英语</strong><span>不低于120分</span>。</p>
		</main></body></html>`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	blocks := result.Structure.Blocks
	if len(blocks) != 1 {
		t.Fatalf("blocks = %#v", blocks)
	}
	block := blocks[0]
	if block.Kind != CharterBlockParagraph ||
		block.Text != "第一条 英语不低于120分。" {
		t.Fatalf("block = %#v", block)
	}
	body := result.Structure.CanonicalText
	if body[block.StartUTF8:block.EndUTF8] != block.Text {
		t.Fatalf("span = %d:%d, body = %q", block.StartUTF8, block.EndUTF8, body)
	}
	sum := sha256.Sum256([]byte(block.Text))
	if block.TextSHA256 != hex.EncodeToString(sum[:]) {
		t.Fatalf("text hash = %q", block.TextSHA256)
	}
}

func TestDefaultCharterTextParserPreservesHTMLListHierarchy(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte(`<html><body><main><ol>
			<li>第一项 <em>甲</em></li>
			<li>第二项<ul><li>子项</li></ul></li>
		</ol></main></body></html>`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	items := []CharterStructureBlock{}
	for _, block := range result.Structure.Blocks {
		if block.Kind == CharterBlockListItem {
			items = append(items, block)
		}
	}
	if len(items) != 3 {
		t.Fatalf("list items = %#v", items)
	}
	if items[0].Text != "第一项 甲" ||
		items[1].Text != "第二项" ||
		items[2].Text != "子项" {
		t.Fatalf("list item texts = %#v", items)
	}
	if items[0].List == nil || items[0].List.ItemIndex != 1 ||
		items[0].List.Depth != 0 ||
		items[1].List == nil || items[1].List.ItemIndex != 2 ||
		items[1].List.Depth != 0 ||
		items[2].List == nil || items[2].List.ItemIndex != 1 ||
		items[2].List.Depth != 1 {
		t.Fatalf("list metadata = %#v", items)
	}
	if items[0].List.ListID != items[1].List.ListID ||
		items[0].List.ListID == items[2].List.ListID {
		t.Fatalf("list ids = %#v", items)
	}
}

func TestDefaultCharterTextParserPreservesHTMLTableRelations(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte(`<html><body><main><table>
			<thead><tr><th colspan="2">招生要求</th></tr></thead>
			<tbody>
				<tr><td rowspan="2">专业A</td><td>色盲限报</td></tr>
				<tr><td>色弱限报</td></tr>
			</tbody>
		</table></main></body></html>`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	rows := []CharterStructureBlock{}
	for _, block := range result.Structure.Blocks {
		if block.Kind == CharterBlockTableRow {
			rows = append(rows, block)
		}
	}
	if len(rows) != 3 {
		t.Fatalf("table rows = %#v", rows)
	}
	if rows[0].Text != "招生要求" || rows[0].Table == nil ||
		!rows[0].Table.Header || len(rows[0].Table.Cells) != 1 ||
		rows[0].Table.Cells[0].ColumnSpan != 2 {
		t.Fatalf("header row = %#v", rows[0])
	}
	if rows[1].Text != "专业A | 色盲限报" ||
		rows[1].Table == nil || len(rows[1].Table.Cells) != 2 ||
		rows[1].Table.Cells[0].ColumnIndex != 0 ||
		rows[1].Table.Cells[0].RowSpan != 2 ||
		rows[1].Table.Cells[1].ColumnIndex != 1 {
		t.Fatalf("first body row = %#v", rows[1])
	}
	if rows[2].Text != "色弱限报" ||
		rows[2].Table == nil || len(rows[2].Table.Cells) != 1 ||
		rows[2].Table.Cells[0].ColumnIndex != 1 {
		t.Fatalf("second body row = %#v", rows[2])
	}
}

func TestDefaultCharterTextParserAnnotatesChapterArticleAndContextRoles(
	t *testing.T,
) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte(`<html><body><main>
			<h2>第二章 录取规则</h2>
			<p>本章规则适用于后续条款。</p>
			<p>第十七条 外语语种</p>
			<p>英语专业限招英语语种考生。</p>
			<ul><li>商务英语专业同样适用。</li></ul>
			<p>第十八条 体检要求</p>
			<p>色弱考生不得报考农学专业。</p>
		</main></body></html>`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	blocks := result.Structure.Blocks
	if len(blocks) != 7 {
		t.Fatalf("blocks = %#v", blocks)
	}
	if blocks[1].Role != "CONTEXT" ||
		blocks[1].ArticleLabel != "" ||
		len(blocks[1].SectionPath) != 1 ||
		blocks[1].SectionPath[0] != "第二章 录取规则" {
		t.Fatalf("chapter introduction = %#v", blocks[1])
	}
	for _, index := range []int{3, 4} {
		block := blocks[index]
		if block.Role != "BODY" ||
			block.ArticleLabel != "第十七条 外语语种" ||
			len(block.SectionPath) != 2 ||
			block.SectionPath[0] != "第二章 录取规则" ||
			block.SectionPath[1] != "第十七条 外语语种" {
			t.Fatalf("article block %d = %#v", index, block)
		}
	}
	if blocks[2].Role != "CONTEXT" ||
		blocks[2].ArticleLabel != "第十七条 外语语种" {
		t.Fatalf("article heading = %#v", blocks[2])
	}
	if blocks[5].Role != "CONTEXT" ||
		blocks[6].Role != "BODY" ||
		blocks[6].ArticleLabel != "第十八条 体检要求" {
		t.Fatalf("second article = %#v", blocks[5:])
	}
}

func TestDefaultCharterTextParserAnnotatesPlainTextArticles(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"第一章 录取规则\n"+
				"本章说明。\n"+
				"第十七条 外语语种\n"+
				"英语专业限招英语语种考生。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	var body *CharterStructureBlock
	for index := range result.Structure.Blocks {
		block := &result.Structure.Blocks[index]
		if block.Text == "英语专业限招英语语种考生。" {
			body = block
		}
	}
	if body == nil ||
		body.Role != "BODY" ||
		body.ArticleLabel != "第十七条 外语语种" ||
		fmt.Sprint(body.SectionPath) !=
			fmt.Sprint([]string{"第一章 录取规则", "第十七条 外语语种"}) {
		t.Fatalf("body = %#v", body)
	}
}

func TestDefaultCharterTextParserAnnotatesConventionalNumberingHierarchy(
	t *testing.T,
) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"一、学校名称：保定学院\n"+
				"九、录取原则、规则及要求\n"+
				"1.学校严格执行教育部和河北省招生规定，坚持公平公正公开原则。\n"+
				"高考改革省份按当地规定执行。\n"+
				"4.普通类专业录取规则\n"+
				"（1）对于实行高考综合改革的省份，按投档成绩排序录取。\n"+
				"（2）对于未实行高考综合改革的省份，按专业志愿优先录取。\n"+
				"12.舞蹈学本科专业报考条件\n"+
				"舞蹈学专业要求：考生身体健康，无色盲色弱。\n"+
				"13.航空服务艺术与管理专业报考条件\n"+
				"（1）男生身高不低于175厘米。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	blocks := result.Structure.Blocks
	if len(blocks) != 11 {
		t.Fatalf("blocks = %#v", blocks)
	}
	expected := []struct {
		text     string
		role     string
		article  string
		sectionP []string
	}{
		{
			text:     "一、学校名称：保定学院",
			role:     "BODY",
			article:  "",
			sectionP: []string{"一、学校名称"},
		},
		{
			text:     "九、录取原则、规则及要求",
			role:     "CONTEXT",
			article:  "",
			sectionP: []string{"九、录取原则、规则及要求"},
		},
		{
			text:    "1.学校严格执行教育部和河北省招生规定，坚持公平公正公开原则。",
			role:    "BODY",
			article: "1.",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"1.",
			},
		},
		{
			text:    "高考改革省份按当地规定执行。",
			role:    "BODY",
			article: "1.",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"1.",
			},
		},
		{
			text:    "4.普通类专业录取规则",
			role:    "BODY",
			article: "4. 普通类专业录取规则",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"4. 普通类专业录取规则",
			},
		},
		{
			text:    "（1）对于实行高考综合改革的省份，按投档成绩排序录取。",
			role:    "BODY",
			article: "4. 普通类专业录取规则",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"4. 普通类专业录取规则",
			},
		},
		{
			text:    "（2）对于未实行高考综合改革的省份，按专业志愿优先录取。",
			role:    "BODY",
			article: "4. 普通类专业录取规则",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"4. 普通类专业录取规则",
			},
		},
		{
			text:    "12.舞蹈学本科专业报考条件",
			role:    "BODY",
			article: "12. 舞蹈学本科专业报考条件",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"12. 舞蹈学本科专业报考条件",
			},
		},
		{
			text:    "舞蹈学专业要求：考生身体健康，无色盲色弱。",
			role:    "BODY",
			article: "12. 舞蹈学本科专业报考条件",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"12. 舞蹈学本科专业报考条件",
			},
		},
		{
			text:    "13.航空服务艺术与管理专业报考条件",
			role:    "BODY",
			article: "13. 航空服务艺术与管理专业报考条件",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"13. 航空服务艺术与管理专业报考条件",
			},
		},
		{
			text:    "（1）男生身高不低于175厘米。",
			role:    "BODY",
			article: "13. 航空服务艺术与管理专业报考条件",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"13. 航空服务艺术与管理专业报考条件",
			},
		},
	}
	for index, want := range expected {
		block := blocks[index]
		if block.Text != want.text ||
			block.Role != want.role ||
			block.ArticleLabel != want.article ||
			fmt.Sprint(block.SectionPath) != fmt.Sprint(want.sectionP) {
			t.Fatalf("block %d = %#v, want %#v", index, block, want)
		}
	}
}

func TestDefaultCharterTextParserUsesConciseConventionalSectionLabels(
	t *testing.T,
) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"七、学历证书：学生在学校规定期限内达到所在专业毕业要求的，"+
				"由保定学院具印颁发本科毕业证书。\n"+
				"八、学校基本情况\n"+
				"保定学院是经教育部批准设立的公办全日制普通高等学校。\n"+
				"九、录取原则、规则及要求\n"+
				"1.学校严格执行教育部和河北省招生规定。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	blocks := result.Structure.Blocks
	if len(blocks) != 5 {
		t.Fatalf("blocks = %#v", blocks)
	}
	expected := []struct {
		text     string
		role     string
		sectionP []string
	}{
		{
			text: "七、学历证书：学生在学校规定期限内达到所在专业" +
				"毕业要求的，由保定学院具印颁发本科毕业证书。",
			role:     "BODY",
			sectionP: []string{"七、学历证书"},
		},
		{
			text:     "八、学校基本情况",
			role:     "CONTEXT",
			sectionP: []string{"八、学校基本情况"},
		},
		{
			text:     "保定学院是经教育部批准设立的公办全日制普通高等学校。",
			role:     "BODY",
			sectionP: []string{"八、学校基本情况"},
		},
		{
			text:     "九、录取原则、规则及要求",
			role:     "CONTEXT",
			sectionP: []string{"九、录取原则、规则及要求"},
		},
		{
			text: "1.学校严格执行教育部和河北省招生规定。",
			role: "BODY",
			sectionP: []string{
				"九、录取原则、规则及要求",
				"1.",
			},
		},
	}
	for index, want := range expected {
		block := blocks[index]
		if block.Text != want.text ||
			block.Role != want.role ||
			fmt.Sprint(block.SectionPath) != fmt.Sprint(want.sectionP) {
			t.Fatalf("block %d = %#v, want %#v", index, block, want)
		}
	}
}

func TestDefaultCharterTextParserScopesParenthesizedConventionalSubsections(
	t *testing.T,
) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"十、考生体检要求\n"+
				"录取考生体检要求要符合教育部有关指导意见。\n"+
				"（一）患有下列疾病者，学校不予录取\n"+
				"1.严重心脏病、心肌病、高血压病。\n"+
				"6.结核病除下列情况外不予录取。\n"+
				"（1）原发型肺结核已硬结稳定。\n"+
				"（二）患有下列疾病者，学校有关专业不予录取\n"+
				"1.轻度色觉异常（俗称色弱）不能录取。\n"+
				"2.色觉异常II度（俗称色盲）不能录取。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	blocks := result.Structure.Blocks
	if len(blocks) != 9 {
		t.Fatalf("blocks = %#v", blocks)
	}
	expected := []struct {
		text     string
		role     string
		article  string
		sectionP []string
	}{
		{
			text:     "十、考生体检要求",
			role:     "CONTEXT",
			sectionP: []string{"十、考生体检要求"},
		},
		{
			text:     "录取考生体检要求要符合教育部有关指导意见。",
			role:     "BODY",
			sectionP: []string{"十、考生体检要求"},
		},
		{
			text: "（一）患有下列疾病者，学校不予录取",
			role: "CONTEXT",
			sectionP: []string{
				"十、考生体检要求",
				"（一）患有下列疾病者，学校不予录取",
			},
		},
		{
			text:    "1.严重心脏病、心肌病、高血压病。",
			role:    "BODY",
			article: "1.",
			sectionP: []string{
				"十、考生体检要求",
				"（一）患有下列疾病者，学校不予录取",
				"1.",
			},
		},
		{
			text:    "6.结核病除下列情况外不予录取。",
			role:    "BODY",
			article: "6.",
			sectionP: []string{
				"十、考生体检要求",
				"（一）患有下列疾病者，学校不予录取",
				"6.",
			},
		},
		{
			text:    "（1）原发型肺结核已硬结稳定。",
			role:    "BODY",
			article: "6.",
			sectionP: []string{
				"十、考生体检要求",
				"（一）患有下列疾病者，学校不予录取",
				"6.",
			},
		},
		{
			text: "（二）患有下列疾病者，学校有关专业不予录取",
			role: "CONTEXT",
			sectionP: []string{
				"十、考生体检要求",
				"（二）患有下列疾病者，学校有关专业不予录取",
			},
		},
		{
			text:    "1.轻度色觉异常（俗称色弱）不能录取。",
			role:    "BODY",
			article: "1.",
			sectionP: []string{
				"十、考生体检要求",
				"（二）患有下列疾病者，学校有关专业不予录取",
				"1.",
			},
		},
		{
			text:    "2.色觉异常II度（俗称色盲）不能录取。",
			role:    "BODY",
			article: "2.",
			sectionP: []string{
				"十、考生体检要求",
				"（二）患有下列疾病者，学校有关专业不予录取",
				"2.",
			},
		},
	}
	for index, want := range expected {
		block := blocks[index]
		if block.Text != want.text ||
			block.Role != want.role ||
			block.ArticleLabel != want.article ||
			fmt.Sprint(block.SectionPath) != fmt.Sprint(want.sectionP) {
			t.Fatalf("block %d = %#v, want %#v", index, block, want)
		}
	}
}

func TestDefaultCharterTextParserKeepsInlineArticleBodyOutOfContext(
	t *testing.T,
) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"第一章 录取规则\n"+
				"第二十四条 艺术类、体育类专业分档时，"+
				"采用分数优先的录取原则。\n"+
				"其中播音与主持艺术专业在广东省招生要求"+
				"术科成绩不低于230分。\n"+
				"第二十七条 学校公共外语必修课为英语，"+
				"新生入学后修读的外语仅限英语，请非英语语种考生慎重报考。\n"+
				"第三十条 学校录取考生的体检标准按照有关规定执行。\n"+
				"学校招生专业对考生身体素质的具体要求详见生源省（\n"+
				"区、市）招生办公室公布的招生专业目录。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	var art, artContinuation, language, physical *CharterStructureBlock
	for index := range result.Structure.Blocks {
		block := &result.Structure.Blocks[index]
		if strings.Contains(block.Text, "第二十四条") {
			art = block
		}
		if strings.Contains(block.Text, "其中播音与主持艺术") {
			artContinuation = block
		}
		if strings.Contains(block.Text, "第二十七条") {
			language = block
		}
		if strings.Contains(block.Text, "具体要求详见") {
			physical = block
		}
	}
	if art == nil ||
		art.Role != "BODY" ||
		art.ArticleLabel != "第二十四条" ||
		artContinuation == nil ||
		artContinuation.Role != "BODY" ||
		artContinuation.ArticleLabel != "第二十四条" {
		t.Fatalf(
			"multi-paragraph article = %#v / %#v",
			art,
			artContinuation,
		)
	}
	if language == nil ||
		language.Role != "BODY" ||
		language.ArticleLabel != "第二十七条" {
		t.Fatalf("inline language article = %#v", language)
	}
	if physical == nil ||
		physical.Role != "BODY" ||
		physical.ArticleLabel != "第三十条" ||
		!strings.Contains(physical.Text, "生源省（区、市）") {
		t.Fatalf("continued physical article = %#v", physical)
	}
}

func TestDefaultCharterTextParserInfersPlainTextMajorTable(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"第七章 联系方式\n"+
				"第三十五条 学校招生联系方式\n"+
				"招生咨询电话：0000-00000000\n"+
				"湖南科技大学2025年普通本科招生专业一览表\n"+
				"序号\n"+
				"专业名称\n"+
				"学制（年）\n"+
				"学费标准（元/年）\n"+
				"高考改革省份选考科目要求\n"+
				"非改革省份文理科要求\n"+
				"1\n"+
				"采矿工程\n"+
				"4\n"+
				"3600\n"+
				"物理，化学（2门科目考生均须选考方可报考）\n"+
				"理工\n"+
				"2\n"+
				"安全工程\n"+
				"4\n"+
				"5900\n"+
				"物理，化学（2门科目考生均须选考方可报考）\n"+
				"理工\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	rows := []CharterStructureBlock{}
	hasTableHeading := false
	for _, block := range result.Structure.Blocks {
		if block.Kind == CharterBlockTableRow {
			rows = append(rows, block)
		}
		if block.Kind == CharterBlockHeading &&
			block.Text == "湖南科技大学2025年普通本科招生专业一览表" {
			hasTableHeading = true
		}
	}
	if !hasTableHeading {
		t.Fatalf("blocks = %#v", result.Structure.Blocks)
	}
	if len(rows) != 3 {
		t.Fatalf("table rows = %#v", rows)
	}
	if !rows[0].Table.Header ||
		rows[0].Text !=
			"序号 | 专业名称 | 学制（年） | 学费标准（元/年） | 高考改革省份选考科目要求 | 非改革省份文理科要求" {
		t.Fatalf("header row = %#v", rows[0])
	}
	if rows[1].Table.Header ||
		rows[1].Text !=
			"1 | 采矿工程 | 4 | 3600 | 物理，化学（2门科目考生均须选考方可报考） | 理工" ||
		rows[1].Table.RowIndex != 1 {
		t.Fatalf("first data row = %#v", rows[1])
	}
	if len(rows[1].Table.Cells) != 6 ||
		rows[1].Table.Cells[1].Text != "采矿工程" ||
		rows[1].Table.Cells[4].Text !=
			"物理，化学（2门科目考生均须选考方可报考）" {
		t.Fatalf("first data cells = %#v", rows[1].Table.Cells)
	}
	if strings.Contains(rows[1].SectionPath[len(rows[1].SectionPath)-1],
		"第三十五条") {
		t.Fatalf("table row section = %#v", rows[1].SectionPath)
	}
}

func TestDefaultCharterTextParserInfersAttachmentTableWithoutNumberColumn(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"第七章 联系方式\n"+
				"第三十三条 学校招生联系方式\n"+
				"招生咨询电话：0000-00000000\n"+
				"附件\n"+
				"专业\n"+
				"高考综合改革省市的选科要求\n"+
				"非高考改革省市的文理科要求等\n"+
				"学制（年）\n"+
				"学费标准（元）\n"+
				"备注\n"+
				"动物科学\n"+
				"物理+化学\n"+
				"理科\n"+
				"4\n"+
				"3600\n"+
				"\n"+
				"动物科学\n"+
				"职高对口\n"+
				"养殖类\n"+
				"4\n"+
				"3600\n"+
				"只招湖南考生\n"+
				"职高对口\n"+
				"电子电工类\n"+
				"4\n"+
				"3600\n"+
				"只招湖南考生\n"+
				"学校按照相关部门核定的标准收取学费。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	rows := []CharterStructureBlock{}
	hasAttachmentHeading := false
	for _, block := range result.Structure.Blocks {
		if block.Kind == CharterBlockTableRow {
			rows = append(rows, block)
		}
		if block.Kind == CharterBlockHeading && block.Text == "附件" {
			hasAttachmentHeading = true
		}
	}
	if !hasAttachmentHeading {
		t.Fatalf("blocks = %#v", result.Structure.Blocks)
	}
	if len(rows) != 4 {
		t.Fatalf("table rows = %#v", rows)
	}
	if !rows[0].Table.Header ||
		rows[0].Text !=
			"专业 | 高考综合改革省市的选科要求 | 非高考改革省市的文理科要求等 | 学制（年） | 学费标准（元） | 备注" {
		t.Fatalf("header row = %#v", rows[0])
	}
	if rows[2].Text !=
		"动物科学 | 职高对口 | 养殖类 | 4 | 3600 | 只招湖南考生" {
		t.Fatalf("vocational row = %#v", rows[2])
	}
	if rows[3].Text !=
		"职高对口 | 电子电工类 | 4 | 3600 | 只招湖南考生" {
		t.Fatalf("vocational continuation row = %#v", rows[3])
	}
	if strings.Contains(rows[2].SectionPath[len(rows[2].SectionPath)-1],
		"第三十三条") {
		t.Fatalf("attachment row section = %#v", rows[2].SectionPath)
	}
}

func TestDefaultCharterTextParserKeepsNarrativeAttachmentRulesAsBody(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte(
			"第七章 联系方式\n"+
				"第三十一条 学校招生联系方式\n"+
				"招生咨询电话：0000-00000000\n"+
				"附件2：\n"+
				"因患部分疾病学校可不予录取、有关专业可不予录取和不宜就读的专业一览表\n"+
				"二、患有下列疾病者，学校以下专业可不予录取\n"+
				"1.轻度色觉异常（俗称色弱）不能录取的专业：化学、应用化学。\n"+
				"2.色觉异常Ⅱ度（俗称色盲）不能录取的专业：除色弱专业外，还包括动画。\n"+
				"3.不能准确识别红、黄、绿、蓝、紫各种颜色者不能录取的专业：除上述专业外，还包括会计学。\n"+
				"三、患有下列疾病不宜就读的专业\n"+
				"1.任何一眼矫正到4.8镜片度数大于400度的，不宜就读测控技术与仪器专业。\n",
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	var weak, blind, discrimination, advisory *CharterStructureBlock
	for index := range result.Structure.Blocks {
		block := &result.Structure.Blocks[index]
		switch {
		case strings.Contains(block.Text, "俗称色弱"):
			weak = block
		case strings.Contains(block.Text, "俗称色盲"):
			blind = block
		case strings.Contains(block.Text, "不能准确识别红、黄、绿、蓝、紫"):
			discrimination = block
		case strings.Contains(block.Text, "不宜就读测控技术与仪器"):
			advisory = block
		}
	}
	for name, block := range map[string]*CharterStructureBlock{
		"color weak":           weak,
		"color blind":          blind,
		"color discrimination": discrimination,
		"advisory":             advisory,
	} {
		if block == nil {
			t.Fatalf("%s block not found: %#v", name, result.Structure.Blocks)
		}
		if block.Role != "BODY" {
			t.Fatalf("%s role = %q block = %#v", name, block.Role, block)
		}
		if !strings.Contains(strings.Join(block.SectionPath, " > "), "附件2") {
			t.Fatalf("%s section = %#v", name, block.SectionPath)
		}
	}
}

func TestDefaultCharterTextParserDiagnosesIncompleteHTMLTable(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte(`<html><body><main><table>
			<tr><th>专业</th><th>要求</th></tr>
			<tr><td>英语</td></tr>
		</table></main></body></html>`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	if result.Structure.QualityStatus != CharterParseQualityWarning {
		t.Fatalf("quality status = %q", result.Structure.QualityStatus)
	}
	var diagnostic *CharterParseDiagnostic
	for index := range result.Structure.Diagnostics {
		if result.Structure.Diagnostics[index].Code ==
			CharterDiagnosticTableRelationLost {
			diagnostic = &result.Structure.Diagnostics[index]
			break
		}
	}
	if diagnostic == nil {
		t.Fatalf("diagnostics = %#v", result.Structure.Diagnostics)
	}
	if diagnostic.Severity != "WARNING" ||
		diagnostic.Details["reason"] != "ROW_INCOMPLETE" ||
		diagnostic.Details["expected_columns"] != 2 ||
		diagnostic.Details["actual_columns"] != 1 {
		t.Fatalf("diagnostic = %#v", diagnostic)
	}
}

func TestDefaultCharterTextParserSeparatesHTMLFurniture(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte(`<html><body>
			<header>测试大学2025年招生章程</header>
			<nav>首页 | 招生动态 | 联系我们</nav>
			<main><p>第一条 学校坚持公平招生。</p></main>
			<footer>版权所有 © 测试大学</footer>
		</body></html>`),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	if len(result.Structure.Blocks) != 1 ||
		result.Structure.Blocks[0].Text != "第一条 学校坚持公平招生。" {
		t.Fatalf("blocks = %#v", result.Structure.Blocks)
	}
	kinds := map[string]string{}
	for _, furniture := range result.Structure.Furniture {
		kinds[furniture.Text] = furniture.Kind
	}
	if kinds["测试大学2025年招生章程"] != "PAGE_HEADER" ||
		kinds["首页 | 招生动态 | 联系我们"] != "NAVIGATION" ||
		kinds["版权所有 © 测试大学"] != "PAGE_FOOTER" {
		t.Fatalf("furniture = %#v", result.Structure.Furniture)
	}
}

func TestDefaultCharterTextParserDiagnosesInferredHTMLContentRoot(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.html",
		"text/html",
		[]byte("<html><body><p>第一条 学校坚持公平招生。</p></body></html>"),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	found := false
	for _, diagnostic := range result.Structure.Diagnostics {
		if diagnostic.Code == CharterDiagnosticHTMLContentRootInferred &&
			diagnostic.Severity == "INFO" {
			found = true
		}
	}
	if !found {
		t.Fatalf("diagnostics = %#v", result.Structure.Diagnostics)
	}
}

func TestDefaultCharterTextParserOrdersPDFPagesAndLinesVisually(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.pdf",
		"application/pdf",
		testCharterPDF(
			[]string{
				pdfTextAt(72, 700, "First body line"),
				pdfTextAt(72, 670, "Second body line"),
			},
			[]string{
				pdfTextAt(72, 670, "Fourth body line"),
				pdfTextAt(72, 700, "Third body line"),
			},
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	var texts []string
	var pages []int
	for _, block := range result.Structure.Blocks {
		texts = append(texts, block.Text)
		pages = append(pages, block.Locator.Page)
	}
	want := []string{
		"First body line",
		"Second body line",
		"Third body line",
		"Fourth body line",
	}
	if fmt.Sprint(texts) != fmt.Sprint(want) ||
		fmt.Sprint(pages) != fmt.Sprint([]int{1, 1, 2, 2}) {
		t.Fatalf("texts = %#v, pages = %#v", texts, pages)
	}
}

func TestDefaultCharterTextParserSeparatesPDFFurnitureAndTOC(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.pdf",
		"application/pdf",
		testCharterPDF(
			[]string{
				pdfTextAt(72, 780, "Test University 2025 Charter"),
				pdfTextAt(72, 730, "Contents"),
				pdfTextAt(72, 700, "Article One ........ 1"),
				pdfTextAt(72, 650, "First body paragraph"),
				pdfTextAt(72, 40, "Test University Footer"),
			},
			[]string{
				pdfTextAt(72, 780, "Test University 2025 Charter"),
				pdfTextAt(72, 700, "Second body paragraph"),
				pdfTextAt(72, 40, "Test University Footer"),
			},
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	var texts []string
	for _, block := range result.Structure.Blocks {
		texts = append(texts, block.Text)
	}
	if fmt.Sprint(texts) != fmt.Sprint([]string{
		"First body paragraph",
		"Second body paragraph",
	}) {
		t.Fatalf("body blocks = %#v", texts)
	}
	kinds := map[string]string{}
	for _, furniture := range result.Structure.Furniture {
		kinds[furniture.Text] = furniture.Kind
	}
	if kinds["Test University 2025 Charter"] != "PAGE_HEADER" ||
		kinds["Test University Footer"] != "PAGE_FOOTER" {
		t.Fatalf("furniture = %#v", result.Structure.Furniture)
	}
	toc := false
	for _, furniture := range result.Structure.Furniture {
		if furniture.Kind == "TOC" {
			toc = true
		}
	}
	if !toc {
		t.Fatalf("TOC furniture = %#v", result.Structure.Furniture)
	}
	codes := map[string]bool{}
	for _, diagnostic := range result.Structure.Diagnostics {
		codes[diagnostic.Code] = true
	}
	for _, code := range []string{
		"PDF_PAGE_HEADER_REPEATED",
		"PDF_PAGE_FOOTER_REPEATED",
		"TOC_DETECTED",
	} {
		if !codes[code] {
			t.Fatalf("missing diagnostic %s: %#v", code, result.Structure.Diagnostics)
		}
	}
}

func TestDefaultCharterTextParserDiagnosesDuplicatePDFTOC(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.pdf",
		"application/pdf",
		testCharterPDF(
			[]string{
				pdfTextAt(72, 730, "Contents"),
				pdfTextAt(72, 700, "Article One ........ 1"),
				pdfTextAt(72, 650, "First body paragraph"),
			},
			[]string{
				pdfTextAt(72, 730, "Contents"),
				pdfTextAt(72, 700, "Article One ........ 2"),
				pdfTextAt(72, 650, "Second body paragraph"),
			},
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	found := false
	for _, diagnostic := range result.Structure.Diagnostics {
		if diagnostic.Code == CharterDiagnosticDuplicateTOC {
			found = true
		}
	}
	if !found {
		t.Fatalf("diagnostics = %#v", result.Structure.Diagnostics)
	}
}

func TestDefaultCharterTextParserBlocksPDFWithOnlyFurniture(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.pdf",
		"application/pdf",
		testCharterPDF(
			[]string{
				pdfTextAt(72, 780, "Test University 2025 Charter"),
			},
			[]string{
				pdfTextAt(72, 780, "Test University 2025 Charter"),
			},
		),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.OCRPending {
		t.Fatal("a PDF with a text layer must not be treated as OCR pending")
	}
	if result.Structure == nil ||
		result.Structure.QualityStatus != CharterParseQualityBlocked {
		t.Fatalf("structure = %#v", result.Structure)
	}
	found := false
	for _, diagnostic := range result.Structure.Diagnostics {
		if diagnostic.Code == CharterDiagnosticEmptyBody &&
			diagnostic.Severity == "BLOCKER" {
			found = true
		}
	}
	if !found {
		t.Fatalf("diagnostics = %#v", result.Structure.Diagnostics)
	}
}

func TestDefaultCharterTextParserProducesStructureForTXTAndJSON(t *testing.T) {
	parser := DefaultCharterTextParser{}
	for _, input := range []struct {
		name      string
		mediaType string
		content   []byte
	}{
		{
			name:      "charter.txt",
			mediaType: "text/plain",
			content:   []byte("第一条 学校坚持公平招生。\n第二条 学校依法办学。"),
		},
		{
			name:      "charter.json",
			mediaType: "application/json",
			content:   []byte(`{"full_text":"第一条 学校坚持公平招生。"}`),
		},
	} {
		result, err := parser.Parse(
			context.Background(),
			input.name,
			input.mediaType,
			input.content,
		)
		if err != nil {
			t.Fatal(err)
		}
		if result.Structure == nil ||
			result.Structure.SchemaVersion != ParsedStructureSchemaVersion ||
			len(result.Structure.Blocks) == 0 ||
			result.Structure.CanonicalText != result.Text {
			t.Fatalf("%s structure = %#v", input.name, result.Structure)
		}
	}
}

func TestDefaultCharterTextParserDiagnosesBrokenArticleSequence(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte("第一条 学校依据教育部规定开展本科招生工作，坚持公平公正公开原则。\n"+
			"第三条 学校成立招生委员会负责招生录取工作。"),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	var sequence *CharterParseDiagnostic
	for index := range result.Structure.Diagnostics {
		if result.Structure.Diagnostics[index].Code ==
			CharterDiagnosticArticleSequenceBroken {
			sequence = &result.Structure.Diagnostics[index]
			break
		}
	}
	if sequence == nil || sequence.Severity != "WARNING" ||
		sequence.Details["reason"] != "MISSING" ||
		sequence.Details["previous_article"] != 1 ||
		sequence.Details["current_article"] != 3 {
		t.Fatalf("diagnostics = %#v", result.Structure.Diagnostics)
	}
}

func TestDefaultCharterTextParserDiagnosesAbnormalBodyLength(t *testing.T) {
	parser := DefaultCharterTextParser{}
	result, err := parser.Parse(
		context.Background(),
		"charter.txt",
		"text/plain",
		[]byte("章程"),
	)
	if err != nil {
		t.Fatal(err)
	}
	if result.Structure == nil {
		t.Fatal("parsed structure is required")
	}
	found := false
	for _, diagnostic := range result.Structure.Diagnostics {
		if diagnostic.Code == CharterDiagnosticBodyLengthAbnormal &&
			diagnostic.Details["bound"] == "TOO_SHORT" &&
			diagnostic.Details["actual"] == 2 &&
			diagnostic.Details["threshold"] == 20 {
			found = true
		}
	}
	if !found {
		t.Fatalf("diagnostics = %#v", result.Structure.Diagnostics)
	}
}

func pdfTextAt(x, y int, text string) string {
	return fmt.Sprintf(
		"BT /F1 12 Tf %d %d Td (%s) Tj ET",
		x,
		y,
		text,
	)
}

func testCharterPDF(firstPage, secondPage []string) []byte {
	objects := []string{
		"",
		"<< /Type /Catalog /Pages 2 0 R >>",
		"<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>",
		"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 4 0 R >>",
		pdfContentObject(strings.Join(firstPage, "\n")),
		"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 7 0 R >> >> /Contents 6 0 R >>",
		pdfContentObject(strings.Join(secondPage, "\n")),
		"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica " +
			"/FirstChar 32 /LastChar 126 /Widths [" +
			strings.Repeat("600 ", 95) + "] >>",
	}
	var output bytes.Buffer
	output.WriteString("%PDF-1.4\n")
	offsets := make([]int, len(objects))
	for index := 1; index < len(objects); index++ {
		offsets[index] = output.Len()
		fmt.Fprintf(&output, "%d 0 obj\n%s\nendobj\n", index, objects[index])
	}
	xrefOffset := output.Len()
	fmt.Fprintf(&output, "xref\n0 %d\n", len(objects))
	output.WriteString("0000000000 65535 f \n")
	for index := 1; index < len(objects); index++ {
		fmt.Fprintf(&output, "%010d 00000 n \n", offsets[index])
	}
	fmt.Fprintf(
		&output,
		"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n",
		len(objects),
		xrefOffset,
	)
	return output.Bytes()
}

func pdfContentObject(content string) string {
	return fmt.Sprintf(
		"<< /Length %d >>\nstream\n%s\nendstream",
		len(content),
		content,
	)
}
