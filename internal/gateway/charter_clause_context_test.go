package gateway

import (
	"encoding/json"
	"fmt"
	"os"
	"reflect"
	"strings"
	"testing"
	"unicode/utf8"
)

const charterClauseContextParityFixturePath = "../../scripts/testdata/charter_clause_context_parity.json"

type charterClauseContextFixtureUnit struct {
	unitID        string
	clauseGroupID string
	sourceSection string
	unitType      string
	text          string
}

func charterClauseContextFixtureUnits(
	t *testing.T,
	fullText string,
	specs []charterClauseContextFixtureUnit,
) []CharterRuleReviewSourceUnit {
	t.Helper()
	units := make([]CharterRuleReviewSourceUnit, 0, len(specs))
	byteCursor := 0
	for _, spec := range specs {
		relative := strings.Index(fullText[byteCursor:], spec.text)
		if relative < 0 {
			t.Fatalf("fixture text %q not found after byte %d", spec.text, byteCursor)
		}
		byteStart := byteCursor + relative
		byteEnd := byteStart + len(spec.text)
		start := utf8.RuneCountInString(fullText[:byteStart])
		end := start + utf8.RuneCountInString(spec.text)
		units = append(units, CharterRuleReviewSourceUnit{
			DocID:         "charter:00000000-0000-0000-0000-000000000001",
			UnitID:        spec.unitID,
			ClauseGroupID: spec.clauseGroupID,
			SourceSection: spec.sourceSection,
			Start:         start,
			End:           end,
			Text:          spec.text,
			TextSHA256:    charterTextSHA256(spec.text),
			UnitType:      spec.unitType,
			UnitRole:      "BODY",
		})
		byteCursor = byteEnd
	}
	return units
}

func TestBuildCharterClauseContextsMatchesSharedCrossLanguageFixtures(
	t *testing.T,
) {
	raw, err := os.ReadFile(charterClauseContextParityFixturePath)
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Cases []struct {
			Name       string `json:"name"`
			RevisionID string `json:"revision_id"`
			FullText   string `json:"full_text"`
			Units      []struct {
				UnitID        string `json:"unit_id"`
				ClauseGroupID string `json:"clause_group_id"`
				SourceSection string `json:"source_section"`
				UnitType      string `json:"unit_type"`
				Text          string `json:"text"`
			} `json:"units"`
			Contexts []struct {
				ContextID     string   `json:"context_id"`
				GroupingBasis string   `json:"grouping_basis"`
				LeadUnitID    string   `json:"lead_unit_id"`
				Start         int      `json:"start"`
				End           int      `json:"end"`
				MemberIDs     []string `json:"member_ids"`
			} `json:"contexts"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	for _, testCase := range fixture.Cases {
		t.Run(testCase.Name, func(t *testing.T) {
			specs := make(
				[]charterClauseContextFixtureUnit,
				0,
				len(testCase.Units),
			)
			for _, unit := range testCase.Units {
				specs = append(specs, charterClauseContextFixtureUnit{
					unitID:        unit.UnitID,
					clauseGroupID: unit.ClauseGroupID,
					sourceSection: unit.SourceSection,
					unitType:      unit.UnitType,
					text:          unit.Text,
				})
			}
			units := charterClauseContextFixtureUnits(
				t,
				testCase.FullText,
				specs,
			)
			contexts, err := buildCharterClauseContexts(
				testCase.RevisionID,
				testCase.FullText,
				units,
			)
			if err != nil {
				t.Fatal(err)
			}
			if len(contexts) != len(testCase.Contexts) {
				t.Fatalf("contexts = %#v", contexts)
			}
			for index, want := range testCase.Contexts {
				context := contexts[index]
				memberIDs := make([]string, 0, len(context.Members))
				for _, member := range context.Members {
					memberIDs = append(memberIDs, member.UnitID)
				}
				if context.ContextID != want.ContextID ||
					context.GroupingBasis != want.GroupingBasis ||
					context.LeadUnitID != want.LeadUnitID ||
					context.Start != want.Start ||
					context.End != want.End ||
					fmt.Sprint(memberIDs) != fmt.Sprint(want.MemberIDs) {
					t.Fatalf(
						"context %d = %#v, want %#v",
						index,
						context,
						want,
					)
				}
			}
		})
	}
}

func TestBuildCharterClauseContextsGroupsBaodingClauseThirteen(t *testing.T) {
	fullText := strings.Join([]string{
		"13.航空服务艺术与管理专业报考条件",
		"航空服务艺术与管理为校企合作专业，考生身体要求以当年高考体检表为准，相关要求如下：",
		"（1）男生身高175厘米～185厘米；女生身高163厘米～175厘米；",
		"（2）视力：眼球大小适中，对称，无色弱、色盲；",
		"（3）五官端正、身材匀称、肤色健康，无“X”形腿、“O”形腿，无骨关节疾病或畸形；",
		"（4）身体裸露部位无明显疤痕；全身无纹身、无烟疤、无自残型疤痕；",
		"（5）无精神病史，肝功能正常，无各类慢性疾病；",
		"（6）其它身体条件按照国家普通高考招生体检指导意见中有关艺术类专业条件要求执行。",
		"补充说明：上述要求以入学体检结论为准。",
		"14.新生入学后公共外语教学统一采用英语，请小语种考生慎重报考。",
	}, "\n")
	const section = "九、录取原则、规则及要求 > 13. 航空服务艺术与管理专业报考条件"
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_title", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ARTICLE", text: "13.航空服务艺术与管理专业报考条件"},
			{unitID: "rsu_lead", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ARTICLE", text: "航空服务艺术与管理为校企合作专业，考生身体要求以当年高考体检表为准，相关要求如下："},
			{unitID: "rsu_item_1", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ITEM", text: "（1）男生身高175厘米～185厘米；女生身高163厘米～175厘米；"},
			{unitID: "rsu_item_2", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ITEM", text: "（2）视力：眼球大小适中，对称，无色弱、色盲；"},
			{unitID: "rsu_item_3", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ITEM", text: "（3）五官端正、身材匀称、肤色健康，无“X”形腿、“O”形腿，无骨关节疾病或畸形；"},
			{unitID: "rsu_item_4", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ITEM", text: "（4）身体裸露部位无明显疤痕；全身无纹身、无烟疤、无自残型疤痕；"},
			{unitID: "rsu_item_5", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ITEM", text: "（5）无精神病史，肝功能正常，无各类慢性疾病；"},
			{unitID: "rsu_item_6", clauseGroupID: "rsg_13", sourceSection: section, unitType: "ITEM", text: "（6）其它身体条件按照国家普通高考招生体检指导意见中有关艺术类专业条件要求执行。"},
			{unitID: "rsu_continuation", clauseGroupID: "rsg_13", sourceSection: section, unitType: "PARAGRAPH", text: "补充说明：上述要求以入学体检结论为准。"},
			{unitID: "rsu_clause_14", clauseGroupID: "rsg_14", sourceSection: "九、录取原则、规则及要求 > 14. 新生入学后公共外语教学统一采用英语，请小语种考生慎重报考。", unitType: "ARTICLE", text: "14.新生入学后公共外语教学统一采用英语，请小语种考生慎重报考。"},
		},
	)
	before := append([]CharterRuleReviewSourceUnit(nil), units...)

	contexts, err := buildCharterClauseContexts(
		"revision-1",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(contexts) != 2 {
		t.Fatalf("contexts = %#v", contexts)
	}
	clause := contexts[0]
	if clause.GroupingVersion != CharterClauseContextGroupingVersion ||
		clause.GroupingBasis != CharterClauseContextBasisClauseGroup ||
		clause.LeadUnitID != "rsu_title" ||
		len(clause.Members) != 9 {
		t.Fatalf("clause 13 = %#v", clause)
	}
	if clause.Start != units[0].Start ||
		clause.End != units[8].End {
		t.Fatalf("context range = %d:%d", clause.Start, clause.End)
	}
	wantText := string([]rune(fullText)[clause.Start:clause.End])
	if clause.Text != wantText {
		t.Fatalf("context text = %q, want %q", clause.Text, wantText)
	}
	if clause.TextSHA256 != charterTextSHA256(wantText) {
		t.Fatalf("context text sha = %q", clause.TextSHA256)
	}
	for index, member := range clause.Members {
		unit := units[index]
		if member.UnitID != unit.UnitID ||
			member.Start != unit.Start ||
			member.End != unit.End ||
			member.RelativeStart != unit.Start-clause.Start ||
			member.RelativeEnd != unit.End-clause.Start {
			t.Fatalf("member %d = %#v", index, member)
		}
	}
	if contexts[1].LeadUnitID != "rsu_clause_14" ||
		len(contexts[1].Members) != 1 ||
		contexts[1].GroupingBasis != CharterClauseContextBasisSingleton {
		t.Fatalf("clause 14 = %#v", contexts[1])
	}
	if !reflect.DeepEqual(units, before) {
		t.Fatalf("source units mutated = %#v", units)
	}
}

func TestBuildCharterClauseContextsGroupsLeadInAndNumberedItems(
	t *testing.T,
) {
	fullText := strings.Join([]string{
		"航空服务艺术与管理专业要求如下：",
		"以下条件同时适用。",
		"（1）男生身高不低于175厘米；",
		"身体条件以当年高考体检表为准。",
		"（2）视力无色盲、色弱；",
		"其他说明段落。",
	}, "\n")
	const section = "九、录取原则、规则及要求 > 航空服务艺术与管理专业要求"
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_lead", clauseGroupID: "rsg_lead", sourceSection: section, unitType: "ARTICLE", text: "航空服务艺术与管理专业要求如下："},
			{unitID: "rsu_intro", clauseGroupID: "rsg_intro", sourceSection: section, unitType: "PARAGRAPH", text: "以下条件同时适用。"},
			{unitID: "rsu_item_1", clauseGroupID: "rsg_item_1", sourceSection: section, unitType: "ITEM", text: "（1）男生身高不低于175厘米；"},
			{unitID: "rsu_continuation", clauseGroupID: "rsg_continuation", sourceSection: section, unitType: "PARAGRAPH", text: "身体条件以当年高考体检表为准。"},
			{unitID: "rsu_item_2", clauseGroupID: "rsg_item_2", sourceSection: section, unitType: "ITEM", text: "（2）视力无色盲、色弱；"},
			{unitID: "rsu_other", clauseGroupID: "rsg_other", sourceSection: section, unitType: "PARAGRAPH", text: "其他说明段落。"},
		},
	)

	contexts, err := buildCharterClauseContexts(
		"revision-1",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(contexts) != 2 {
		t.Fatalf("contexts = %#v", contexts)
	}
	clause := contexts[0]
	if clause.GroupingBasis != CharterClauseContextBasisLeadInItems ||
		clause.LeadUnitID != "rsu_lead" ||
		len(clause.Members) != 5 {
		t.Fatalf("lead-in clause = %#v", clause)
	}
	for index, want := range []string{
		"rsu_lead",
		"rsu_intro",
		"rsu_item_1",
		"rsu_continuation",
		"rsu_item_2",
	} {
		if clause.Members[index].UnitID != want {
			t.Fatalf("member %d = %#v", index, clause.Members[index])
		}
	}
	if contexts[1].LeadUnitID != "rsu_other" ||
		len(contexts[1].Members) != 1 {
		t.Fatalf("ordinary paragraph = %#v", contexts[1])
	}
}

func TestBuildCharterClauseContextsUsesUnicodeCodePointOffsets(
	t *testing.T,
) {
	fullText := "😀专业要求如下：\n（1）色盲慎报。"
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_lead", clauseGroupID: "rsg_lead", sourceSection: "九、录取原则", unitType: "ARTICLE", text: "😀专业要求如下："},
			{unitID: "rsu_item_1", clauseGroupID: "rsg_item_1", sourceSection: "九、录取原则", unitType: "ITEM", text: "（1）色盲慎报。"},
		},
	)

	contexts, err := buildCharterClauseContexts(
		"revision-code-point",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(contexts) != 1 {
		t.Fatalf("contexts = %#v", contexts)
	}
	context := contexts[0]
	if context.Start != 0 ||
		context.End != 17 ||
		len(context.Members) != 2 ||
		context.Members[1].Start != 9 ||
		context.Members[1].RelativeStart != 9 {
		t.Fatalf("code point offsets = %#v", context)
	}
}

func TestBuildCharterClauseContextsGroupsLegacyBaodingClauseThirteen(
	t *testing.T,
) {
	fullText := strings.Join([]string{
		"12.舞蹈学本科专业报考条件",
		"舞蹈学专业要求：男生身高不低于173厘米，女生身高不低于163厘米。",
		"13.航空服务艺术与管理专业报考条件航空服务艺术与管理为校企合作专业，考生身体要求以当年高考体检表为准，相关要求如下：",
		"（1）男生身高175厘米～185厘米；女生身高163厘米～175厘米；",
		"（2）视力：眼球大小适中，对称，无色弱、色盲；",
		"（3）五官端正、身材匀称、肤色健康，无“X”形腿、“O”形腿，无骨关节疾病或畸形；",
		"（4）身体裸露部位无明显疤痕；全身无纹身、无烟疤、无自残型疤痕；",
		"（5）无精神病史，肝功能正常，无各类慢性疾病；",
		"（6）其它身体条件按照国家普通高考招生体检指导意见中有关艺术类专业条件要求执行。",
		"14.新生入学后公共外语教学统一采用英语，请小语种考生慎重报考。",
	}, "\n")
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_12_title", clauseGroupID: "rsg_legacy_12_title", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "12.舞蹈学本科专业报考条件"},
			{unitID: "rsu_12_body", clauseGroupID: "rsg_legacy_12_body", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "舞蹈学专业要求：男生身高不低于173厘米，女生身高不低于163厘米。"},
			{unitID: "rsu_13_lead", clauseGroupID: "rsg_legacy_13_lead", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "13.航空服务艺术与管理专业报考条件航空服务艺术与管理为校企合作专业，考生身体要求以当年高考体检表为准，相关要求如下："},
			{unitID: "rsu_13_item_1", clauseGroupID: "rsg_legacy_13_item_1", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "（1）男生身高175厘米～185厘米；女生身高163厘米～175厘米；"},
			{unitID: "rsu_13_item_2", clauseGroupID: "rsg_legacy_13_item_2", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "（2）视力：眼球大小适中，对称，无色弱、色盲；"},
			{unitID: "rsu_13_item_3", clauseGroupID: "rsg_legacy_13_item_3", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "（3）五官端正、身材匀称、肤色健康，无“X”形腿、“O”形腿，无骨关节疾病或畸形；"},
			{unitID: "rsu_13_item_4", clauseGroupID: "rsg_legacy_13_item_4", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "（4）身体裸露部位无明显疤痕；全身无纹身、无烟疤、无自残型疤痕；"},
			{unitID: "rsu_13_item_5", clauseGroupID: "rsg_legacy_13_item_5", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "（5）无精神病史，肝功能正常，无各类慢性疾病；"},
			{unitID: "rsu_13_item_6", clauseGroupID: "rsg_legacy_13_item_6", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "（6）其它身体条件按照国家普通高考招生体检指导意见中有关艺术类专业条件要求执行。"},
			{unitID: "rsu_14", clauseGroupID: "rsg_legacy_14", sourceSection: "招生章程", unitType: "PARAGRAPH", text: "14.新生入学后公共外语教学统一采用英语，请小语种考生慎重报考。"},
		},
	)

	contexts, err := buildCharterClauseContexts(
		"revision-baoding-legacy",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	var clauseThirteen *CharterClauseContext
	for index := range contexts {
		if contexts[index].LeadUnitID == "rsu_13_lead" {
			clauseThirteen = &contexts[index]
			break
		}
	}
	if clauseThirteen == nil ||
		clauseThirteen.GroupingBasis !=
			CharterClauseContextBasisLeadInItems ||
		len(clauseThirteen.Members) != 7 {
		t.Fatalf("clause thirteen contexts = %#v", contexts)
	}
	for index, want := range []string{
		"rsu_13_lead",
		"rsu_13_item_1",
		"rsu_13_item_2",
		"rsu_13_item_3",
		"rsu_13_item_4",
		"rsu_13_item_5",
		"rsu_13_item_6",
	} {
		if clauseThirteen.Members[index].UnitID != want {
			t.Fatalf("member %d = %#v", index, clauseThirteen.Members[index])
		}
	}
	if !strings.HasPrefix(clauseThirteen.Text, "13.航空服务艺术与管理") ||
		!strings.HasSuffix(clauseThirteen.Text, "有关艺术类专业条件要求执行。") {
		t.Fatalf("clause thirteen text = %q", clauseThirteen.Text)
	}
}

func TestBuildCharterClauseContextsKeepsSectionsAndTableRowsSeparate(
	t *testing.T,
) {
	fullText := strings.Join([]string{
		"一、总则",
		"1.学校坚持公平原则。",
		"二、录取规则",
		"1.学校按成绩录取。",
		"专业 | 体检",
		"英语 | 色盲限报",
		"商务英语 | 色弱限报",
	}, "\n")
	const tableSection = "第四章 录取规则 > 第十三条 招生专业表"
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_section_1", clauseGroupID: "rsg_section_1", sourceSection: "一、总则", unitType: "PARAGRAPH", text: "一、总则"},
			{unitID: "rsu_rule_1", clauseGroupID: "rsg_duplicate_1", sourceSection: "一、总则 > 1.", unitType: "ARTICLE", text: "1.学校坚持公平原则。"},
			{unitID: "rsu_section_2", clauseGroupID: "rsg_section_2", sourceSection: "二、录取规则", unitType: "PARAGRAPH", text: "二、录取规则"},
			{unitID: "rsu_rule_2", clauseGroupID: "rsg_duplicate_1", sourceSection: "二、录取规则 > 1.", unitType: "ARTICLE", text: "1.学校按成绩录取。"},
			{unitID: "rsu_table_1", clauseGroupID: "rsg_table", sourceSection: tableSection, unitType: "TABLE_ROW", text: "专业 | 体检"},
			{unitID: "rsu_table_2", clauseGroupID: "rsg_table", sourceSection: tableSection, unitType: "TABLE_ROW", text: "英语 | 色盲限报"},
			{unitID: "rsu_table_3", clauseGroupID: "rsg_table", sourceSection: tableSection, unitType: "TABLE_ROW", text: "商务英语 | 色弱限报"},
		},
	)
	before := append([]CharterRuleReviewSourceUnit(nil), units...)

	contexts, err := buildCharterClauseContexts(
		"revision-1",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(contexts) != len(units) {
		t.Fatalf("contexts = %#v", contexts)
	}
	byLead := make(map[string]CharterClauseContext, len(contexts))
	for _, context := range contexts {
		byLead[context.LeadUnitID] = context
	}
	if first := byLead["rsu_rule_1"]; first.SourceSection != "一、总则 > 1." ||
		len(first.Members) != 1 ||
		first.Members[0].UnitID != "rsu_rule_1" {
		t.Fatalf("first numbered clause = %#v", first)
	}
	if second := byLead["rsu_rule_2"]; second.SourceSection != "二、录取规则 > 1." ||
		len(second.Members) != 1 ||
		second.Members[0].UnitID != "rsu_rule_2" {
		t.Fatalf("second numbered clause = %#v", second)
	}
	if byLead["rsu_rule_1"].ContextID == byLead["rsu_rule_2"].ContextID {
		t.Fatal("duplicate numbered clauses share one context")
	}
	for _, unitID := range []string{
		"rsu_table_1",
		"rsu_table_2",
		"rsu_table_3",
	} {
		context := byLead[unitID]
		if context.GroupingBasis != CharterClauseContextBasisTableRow ||
			len(context.Members) != 1 ||
			context.Members[0].UnitID != unitID {
			t.Fatalf("table context %s = %#v", unitID, context)
		}
	}
	replayed, err := buildCharterClauseContexts(
		"revision-1",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	for index := range contexts {
		if replayed[index].ContextID != contexts[index].ContextID {
			t.Fatalf("replayed contexts = %#v", replayed)
		}
	}
	if !reflect.DeepEqual(units, before) {
		t.Fatalf("source units mutated = %#v", units)
	}
}

func TestBuildCharterClauseContextsSupportsLeadInAndNumberingVariants(
	t *testing.T,
) {
	for _, testCase := range []struct {
		name string
		text string
	}{
		{
			name: "如下 with Chinese parenthesized items",
			text: "专业身体要求如下\n（一）身高符合规定。\n（二）视力符合规定。",
		},
		{
			name: "以下 with Arabic items",
			text: "专业身体要求以下\n1.身高符合规定。\n2.视力符合规定。",
		},
		{
			name: "下列 with Arabic parenthesized items",
			text: "专业身体要求下列\n（1）身高符合规定。\n（2）视力符合规定。",
		},
		{
			name: "colon with Chinese ordinal items",
			text: "专业身体要求：\n一、身高符合规定。\n二、视力符合规定。",
		},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			lines := strings.Split(testCase.text, "\n")
			units := make([]CharterRuleReviewSourceUnit, 0, len(lines))
			for index, text := range lines {
				units = append(units, CharterRuleReviewSourceUnit{
					DocID:         "charter:00000000-0000-0000-0000-000000000001",
					UnitID:        "rsu_" + string(rune('a'+index)),
					ClauseGroupID: "rsg_unique_" + string(rune('a'+index)),
					SourceSection: "九、录取原则、规则及要求",
					Start:         len([]rune(strings.Join(lines[:index], "\n"))) + 1,
					End:           len([]rune(strings.Join(lines[:index+1], "\n"))),
					Text:          text,
					TextSHA256:    charterTextSHA256(text),
					UnitType:      "PARAGRAPH",
					UnitRole:      "BODY",
				})
			}
			if len(lines) > 0 {
				units[0].Start = 0
			}
			contexts, err := buildCharterClauseContexts(
				"revision-variants",
				testCase.text,
				units,
			)
			if err != nil {
				t.Fatal(err)
			}
			if len(contexts) != 1 ||
				contexts[0].GroupingBasis !=
					CharterClauseContextBasisLeadInItems ||
				len(contexts[0].Members) != len(lines) {
				t.Fatalf("contexts = %#v", contexts)
			}
		})
	}
}

func TestBuildCharterClauseContextsAcceptsNumberedItemsStartingAboveOne(
	t *testing.T,
) {
	fullText := strings.Join([]string{
		"航空服务艺术与管理专业要求如下：",
		"（2）视力无色盲、色弱；",
		"（3）身体条件以当年高考体检表为准。",
	}, "\n")
	const section = "九、录取原则、规则及要求 > 航空服务艺术与管理专业要求"
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_lead", clauseGroupID: "rsg_lead", sourceSection: section, unitType: "ARTICLE", text: "航空服务艺术与管理专业要求如下："},
			{unitID: "rsu_item_2", clauseGroupID: "rsg_item_2", sourceSection: section, unitType: "ITEM", text: "（2）视力无色盲、色弱；"},
			{unitID: "rsu_item_3", clauseGroupID: "rsg_item_3", sourceSection: section, unitType: "ITEM", text: "（3）身体条件以当年高考体检表为准。"},
		},
	)

	contexts, err := buildCharterClauseContexts(
		"revision-leading-number",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(contexts) != 1 ||
		contexts[0].GroupingBasis != CharterClauseContextBasisLeadInItems ||
		len(contexts[0].Members) != 3 {
		t.Fatalf("contexts = %#v", contexts)
	}
}

func TestBuildCharterClauseContextsCanonicalizesMemberOrder(t *testing.T) {
	fullText := "专业要求如下：\n（1）身高符合规定。\n（2）视力符合规定。"
	units := charterClauseContextFixtureUnits(
		t,
		fullText,
		[]charterClauseContextFixtureUnit{
			{unitID: "rsu_lead", clauseGroupID: "rsg_lead", sourceSection: "九、录取原则", unitType: "ARTICLE", text: "专业要求如下："},
			{unitID: "rsu_item_1", clauseGroupID: "rsg_item_1", sourceSection: "九、录取原则", unitType: "ITEM", text: "（1）身高符合规定。"},
			{unitID: "rsu_item_2", clauseGroupID: "rsg_item_2", sourceSection: "九、录取原则", unitType: "ITEM", text: "（2）视力符合规定。"},
		},
	)
	ordered, err := buildCharterClauseContexts(
		"revision-order",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	reversedUnits := []CharterRuleReviewSourceUnit{
		units[2],
		units[1],
		units[0],
	}
	reordered, err := buildCharterClauseContexts(
		"revision-order",
		fullText,
		reversedUnits,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(ordered) != 1 ||
		len(reordered) != 1 ||
		ordered[0].ContextID != reordered[0].ContextID {
		t.Fatalf("ordered = %#v, reordered = %#v", ordered, reordered)
	}
	for index, member := range reordered[0].Members {
		if member.UnitID != units[index].UnitID {
			t.Fatalf("reordered members = %#v", reordered[0].Members)
		}
	}
}

func TestBuildCharterClauseContextsMatchesPythonContextIdentityParity(
	t *testing.T,
) {
	lines := []string{
		"航空服务艺术与管理专业要求如下：",
		"（1）身体健康；",
		"（2）无色盲色弱。",
	}
	fullText := strings.Join(lines, "\n")
	start := 0
	units := make([]CharterRuleReviewSourceUnit, 0, len(lines))
	for index, line := range lines {
		unitType := "ITEM"
		if index == 0 {
			unitType = "ARTICLE"
		}
		units = append(units, CharterRuleReviewSourceUnit{
			UnitID:        fmt.Sprintf("rsu_u%d", index+1),
			ClauseGroupID: fmt.Sprintf("rsg_unique_%d", index+1),
			SourceSection: "九、录取原则、规则及要求",
			Start:         start,
			End:           start + utf8.RuneCountInString(line),
			Text:          line,
			TextSHA256:    charterTextSHA256(line),
			UnitType:      unitType,
			UnitRole:      "BODY",
		})
		start += utf8.RuneCountInString(line) + 1
	}

	contexts, err := buildCharterClauseContexts(
		"revision-parity",
		fullText,
		units,
	)
	if err != nil {
		t.Fatal(err)
	}
	if len(contexts) != 1 ||
		contexts[0].ContextID != "rcc_c04257059528abaf0d82376f" {
		t.Fatalf("contexts = %#v", contexts)
	}
}

func TestBuildCharterClauseContextsGroupsLeafSectionParagraphs(
	t *testing.T,
) {
	t.Run("leaf section paragraphs", func(t *testing.T) {
		lines := []string{
			"通讯地址：河北省保定市莲池区七一东路3027号",
			"邮政编码：071000",
			"咨询电话：0312-5972065（招生办）",
		}
		fullText := strings.Join(lines, "\n")
		specs := make([]charterClauseContextFixtureUnit, 0, len(lines))
		for index, line := range lines {
			specs = append(specs, charterClauseContextFixtureUnit{
				unitID:        fmt.Sprintf("rsu_contact_%d", index+1),
				clauseGroupID: fmt.Sprintf("rsg_contact_%d", index+1),
				sourceSection: "十三、联系方式",
				unitType:      "PARAGRAPH",
				text:          line,
			})
		}
		units := charterClauseContextFixtureUnits(t, fullText, specs)
		contexts, err := buildCharterClauseContexts(
			"revision-contact",
			fullText,
			units,
		)
		if err != nil {
			t.Fatal(err)
		}
		if len(contexts) != 1 {
			t.Fatalf("contexts = %#v", contexts)
		}
		context := contexts[0]
		if context.GroupingVersion !=
			CharterClauseContextGroupingVersion ||
			context.GroupingBasis !=
				CharterClauseContextBasisSectionGroup ||
			context.SourceSection != "十三、联系方式" ||
			context.Text != fullText ||
			len(context.Members) != len(lines) {
			t.Fatalf("context = %#v", context)
		}
	})

	t.Run("parent with child sections stays separate", func(t *testing.T) {
		lines := []string{
			"十、考生体检要求",
			"录取考生体检要求要符合有关补充规定。",
			"补充说明。",
			"1.严重心脏病。",
		}
		fullText := strings.Join(lines, "\n")
		units := charterClauseContextFixtureUnits(
			t,
			fullText,
			[]charterClauseContextFixtureUnit{
				{
					unitID:        "rsu_parent_1",
					clauseGroupID: "rsg_parent_1",
					sourceSection: "十、考生体检要求",
					unitType:      "PARAGRAPH",
					text:          lines[1],
				},
				{
					unitID:        "rsu_parent_2",
					clauseGroupID: "rsg_parent_2",
					sourceSection: "十、考生体检要求",
					unitType:      "PARAGRAPH",
					text:          lines[2],
				},
				{
					unitID:        "rsu_child",
					clauseGroupID: "rsg_child",
					sourceSection: "十、考生体检要求 > 1.",
					unitType:      "ARTICLE",
					text:          lines[3],
				},
			},
		)
		contexts, err := buildCharterClauseContexts(
			"revision-parent-with-children",
			fullText,
			units,
		)
		if err != nil {
			t.Fatal(err)
		}
		if len(contexts) != 3 {
			t.Fatalf("contexts = %#v", contexts)
		}
		for _, context := range contexts {
			if context.GroupingBasis ==
				CharterClauseContextBasisSectionGroup {
				t.Fatalf("unexpected section group = %#v", context)
			}
		}
	})
}
