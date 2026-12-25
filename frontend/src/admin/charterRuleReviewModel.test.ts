import { describe, expect, it } from "vitest";

import type {
  CharterMajorScopeCompilation,
  CharterRuleReviewFeedback,
  CharterRuleReviewSourceUnit,
} from "../api/types";
import {
  activationStatusLabel,
  advisoryScopeLabel,
  clauseRuleTextSegments,
  filterRuleSourceUnits,
  filterCandidatesByMajorScope,
  groupReviewBlockers,
  humanizeReviewMessage,
  majorScopeHybridStatusLabel,
  majorScopeStatusLabel,
  mapCandidatesToClauses,
  parseDiagnosticLabel,
  parseQualityNeedsAttention,
  policyClausePathLabel,
  readinessBlockingLabel,
  scopeDiagnosticLabel,
  ruleSetStatusLabel,
  sampleStatusLabel,
  selectRuleClauseExcerpt,
  summarizeMajorScope,
  summarizeFeedbackThread,
  splitCharterClauses,
  v1ScopeExcludedMajorNames,
  v1ScopeExclusionReasonLabel,
  visibleRuleCandidates,
} from "./charterRuleReviewModel";

describe("charter rule review model", () => {
  it("labels policy-scoped advisories without claiming all majors", () => {
    expect(advisoryScopeLabel("POLICY_SCOPED", [])).toBe(
      "适用范围：按相关政策条款核对拟报专业",
    );
    expect(advisoryScopeLabel("ALL_MAJORS_EXPLICIT", [])).toBe(
      "适用范围：全部专业",
    );
    expect(advisoryScopeLabel("NAMED_MAJORS", ["农学", "园艺"])).toBe(
      "适用范围：农学、园艺",
    );
  });

  it("labels V1 scope exclusions separately from rule scope", () => {
    const exclusions = [
      {
        major_names: ["美术学", "绘画"],
        reason_code: "ART_SPECIAL_ADMISSION_OUT_OF_V1",
        policy_version: "v1-admission-scope-v2",
      },
    ];
    expect(v1ScopeExcludedMajorNames(exclusions)).toEqual([
      "美术学",
      "绘画",
    ]);
    expect(
      v1ScopeExclusionReasonLabel(
        "ART_SPECIAL_ADMISSION_OUT_OF_V1",
      ),
    ).toBe("艺术类特殊招生，V1 暂不支持，不生成执行规则");
  });

  it("shows policy clause paths in reviewer-facing Chinese", () => {
    expect(policyClausePathLabel("article-1")).toBe("第一条");
    expect(policyClausePathLabel("article-3/item-5")).toBe("第三条第5项");
    expect(policyClausePathLabel("unexpected-path")).toBe("政策条款");
  });

  it("groups repeated blockers into one business-facing issue", () => {
    const blockers = ["u1", "u2", "u3"].map((unitID) => ({
      code: "COVERAGE_UNSUPPORTED_UNITS",
      message: "来源单元仍处于无法结构化的人工异常状态。",
      stage: "REVIEW_COMPLETION" as const,
      severity: "BLOCKER" as const,
      candidate_id: "",
      source_unit_id: unitID,
    }));

    expect(groupReviewBlockers(blockers)).toEqual([
      {
        code: "COVERAGE_UNSUPPORTED_UNITS",
        label: "仍有条款无法转成规则",
        message: "来源单元仍处于无法结构化的人工异常状态。",
        count: 3,
        sourceUnitIDs: ["u1", "u2", "u3"],
      },
    ]);
  });

  it("uses reviewer language instead of raw error enums", () => {
    expect(humanizeReviewMessage(
      "EXTRACTION_REVIEW_NOT_COMPLETED、COVERAGE_UNSUPPORTED_UNITS",
    )).toBe("请先完成抽取审核、仍有条款无法转成规则");
    expect(humanizeReviewMessage("ADMIN_STORE_UNAVAILABLE")).toBe(
      "后台存储暂时不可用，请稍后重试",
    );
    expect(humanizeReviewMessage("ADMIN_CONFLICT")).toBe(
      "当前规则集状态已变化，请刷新后重试",
    );
    expect(
      humanizeReviewMessage(
        "ACADEMIC_UNIT_STILL_OFFERED_IN_PROVINCE",
      ),
    ).toBe("当前省份招生计划仍包含该学院成员专业，不能确认未投放");
    expect(
      humanizeReviewMessage("ADVISORY_POLICY_REFERENCE_UNRESOLVED"),
    ).toBe("提醒引用的政策条款尚未完成绑定");
    expect(
      humanizeReviewMessage("ADVISORY_POLICY_REFERENCE_STALE"),
    ).toBe("共享政策文件已更新，提醒依据需要重新审核");
    expect(parseDiagnosticLabel("TABLE_RELATION_LOST")).toBe(
      "表格结构可能丢失",
    );
    expect(scopeDiagnosticLabel("AMBIGUOUS_GROUP_CONTEXT")).toBe(
      "专业组上下文不唯一",
    );
    expect(
      humanizeReviewMessage(
        "HYBRID_MAJOR_SCOPE_NEEDS_REVIEW; INHERITANCE_UNRESOLVED",
      ),
    ).toContain("专业范围证据存在冲突");
  });

  it("maps hybrid scope statuses to reviewer language", () => {
    expect(majorScopeHybridStatusLabel("EXACT_MATCH")).toBe(
      "模型与确定性范围一致",
    );
    expect(
      majorScopeHybridStatusLabel("HYBRID_ADDED_LLM"),
    ).toBe("已补入模型发现且有原文依据的范围条目");
    expect(majorScopeHybridStatusLabel("NEEDS_REVIEW")).toBe(
      "专业范围证据存在冲突，需要人工复核",
    );
  });

  it("summarizes a professional scope before showing every plan row", () => {
    const compilation = {
      scope_basis: "NAMED_MAJORS",
      source_major_names: ["金融学", "会计学", "电子信息工程", "林学"],
      compiled_scope_status: "COMPILED",
      compiled_offers: [
        offer("物理类", "（201）", "01"),
        offer("物理类", "（202）", "02"),
        offer("历史类", "（101）", "03"),
        offer("历史类", "（102）", "04"),
      ],
      missing_major_names: [],
      ambiguous_major_names: [],
      diagnostics: [],
      matches: [],
      adapter_version: "hunan-2025-v1",
      adapter_sha256: "a".repeat(64),
      plan_snapshot_sha256: "b".repeat(64),
      dependency_sha256: "c".repeat(64),
    } as CharterMajorScopeCompilation;

    expect(summarizeMajorScope(compilation)).toEqual({
      headline: "4 个原文专业 → 4 条执行计划",
      categoryBreakdown: "历史类 2 · 物理类 2",
      matchSummary: "全部原文专业已完成确定性映射",
    });
  });

  it("does not imply broad applicability for a non-applicable scope", () => {
    const compilation = {
      scope_basis: "NAMED_MAJORS",
      source_major_names: ["环境设计", "产品设计", "视觉传达设计"],
      compiled_scope_status: "NOT_APPLICABLE",
      compiled_offers: [],
      missing_major_names: [],
      ambiguous_major_names: [],
      diagnostics: [],
      matches: [],
      adapter_version: "hunan-2025-v1",
      adapter_sha256: "a".repeat(64),
      plan_snapshot_sha256: "b".repeat(64),
      dependency_sha256: "c".repeat(64),
    } as CharterMajorScopeCompilation;

    expect(summarizeMajorScope(compilation)).toEqual({
      headline: "原文点名 3 个专业，本省当前计划未招生",
      categoryBreakdown: "无执行计划",
      matchSummary: "规则不扩大为其他专业",
    });
  });

  it("filters ambiguous and unconfirmed all-major scopes", () => {
    const candidates = [
      {
        candidate_id: "ambiguous",
        scope_compilation: {
          scope_basis: "MAJOR_GROUP",
          compiled_scope_status: "AMBIGUOUS",
        },
      },
      {
        candidate_id: "all-majors",
        scope_compilation: {
          scope_basis: "ALL_MAJORS_EXPLICIT",
          compiled_scope_status: "NEEDS_REVIEW",
        },
      },
      {
        candidate_id: "compiled",
        scope_compilation: {
          scope_basis: "NAMED_MAJORS",
          compiled_scope_status: "COMPILED",
        },
      },
    ] as Parameters<typeof filterCandidatesByMajorScope>[0];

    expect(
      filterCandidatesByMajorScope(candidates, "scope_exception").map(
        (candidate) => candidate.candidate_id,
      ),
    ).toEqual(["ambiguous", "all-majors"]);
    expect(
      filterCandidatesByMajorScope(
        candidates,
        "all_majors_unconfirmed",
      ).map((candidate) => candidate.candidate_id),
    ).toEqual(["all-majors"]);
    expect(majorScopeStatusLabel("AMBIGUOUS")).toBe(
      "专业身份冲突，禁止发布",
    );
  });

  it("translates technical review states for reviewers", () => {
    expect(ruleSetStatusLabel("REVIEW_READY")).toBe("待发布");
    expect(ruleSetStatusLabel("PUBLISHED")).toBe("已发布");
    expect(activationStatusLabel("SUSPENDED")).toBe("已暂停");
    expect(sampleStatusLabel("PENDING")).toBe("待复核");
    expect(sampleStatusLabel("NOT_REQUIRED")).toBe("未抽检");
    expect(readinessBlockingLabel("SAMPLE_NOT_PASSED")).toBe(
      "抽样尚未全部通过",
    );
    expect(readinessBlockingLabel("PROJECTION_EXCEPTION")).toBe(
      "存在专业映射异常",
    );
  });

  it("treats missing legacy parse diagnostics as empty", () => {
    expect(
      parseQualityNeedsAttention({
        status: "LEGACY_UNAVAILABLE",
        blocking_for_extraction: false,
        blocking_for_completion: false,
        counts: { blocker: 0, warning: 0, info: 0 },
        diagnostics: null,
      }),
    ).toBe(true);
    expect(
      parseQualityNeedsAttention({
        status: "VALID",
        blocking_for_extraction: false,
        blocking_for_completion: false,
        counts: { blocker: 0, warning: 0, info: 0 },
        diagnostics: null,
      }),
    ).toBe(false);
  });

  it("filters unresolved source units, including zero-candidate units", () => {
    const units: CharterRuleReviewSourceUnit[] = [
      {
        unit_id: "resolved",
        clause_group_id: "group-1",
        source_section: "第一章 > 第一条",
        start: 0,
        end: 10,
        text: "第一条 规则。",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "RULE",
        candidate_ids: ["candidate-1"],
      },
      {
        unit_id: "zero-candidate",
        clause_group_id: "group-2",
        source_section: "第二章 > 第二条",
        start: 11,
        end: 22,
        text: "第二条 限制。",
        text_sha256: "b".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["LIMITED_ENROLLMENT"],
        disposition: "",
        candidate_ids: [],
      },
    ];

    expect(
      filterRuleSourceUnits(units, "unresolved").map(
        (unit) => unit.unit_id,
      ),
    ).toEqual(["zero-candidate"]);
    expect(
      filterRuleSourceUnits(units, "hard_cue").map(
        (unit) => unit.unit_id,
      ),
    ).toEqual(["zero-candidate"]);
    expect(
      filterRuleSourceUnits(units, "zero_candidate").map(
        (unit) => unit.unit_id,
      ),
    ).toEqual(["zero-candidate"]);
    expect(
      filterRuleSourceUnits(units, "evidence_invalid", [
        {
          code: "EVIDENCE_QUOTE_MISMATCH",
          message: "证据偏移不一致",
          stage: "REVIEW_COMPLETION",
          severity: "BLOCKER",
          candidate_id: "candidate-1",
          source_unit_id: "",
        },
      ]).map((unit) => unit.unit_id),
    ).toEqual(["resolved"]);
  });

  it("splits complete charter into clause blocks", () => {
    const text = [
      "第一章 总则",
      "第一条 为规范招生工作，制定本章程。",
      "第二章 录取规则",
      "第五条 报考英语专业的考生，本专业只招英语语种考生。",
    ].join("\n");

    const clauses = splitCharterClauses(text);

    expect(clauses.map((clause) => clause.label)).toContain("第一条");
    expect(clauses.map((clause) => clause.label)).toContain("第五条");
    expect(clauses.at(-1)?.sectionPath).toContain("第二章 录取规则");
  });

  it("maps one clause to multiple candidates", () => {
    const clauses = splitCharterClauses(
      "第一条 色盲和色弱考生不得报考农学。",
    );
    const mapped = mapCandidatesToClauses(clauses, [
      {
        candidate_id: "candidate-1",
        source_section: "第一章 > 第一条",
        source_text: "色盲和色弱考生不得报考农学。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: JSON.stringify({
          rule_type: "PHYSICAL_RESTRICTION",
          expression: {
            op: "EQ",
            field: "physical_exam.color_vision",
            value: "COLOR_BLIND",
          },
        }),
        compile_status: "VALID",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "",
      },
      {
        candidate_id: "candidate-2",
        source_section: "第一章 > 第一条",
        source_text: "色盲和色弱考生不得报考农学。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: JSON.stringify({
          rule_type: "PHYSICAL_RESTRICTION",
          expression: {
            op: "EQ",
            field: "physical_exam.color_vision",
            value: "COLOR_WEAK",
          },
        }),
        compile_status: "VALID",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "",
      },
    ]);

    expect(mapped[0].candidateIDs).toEqual(["candidate-1", "candidate-2"]);
  });

  it("does not put a language rule marker on a shared following clause", () => {
    const clauses = splitCharterClauses(
      "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。\n" +
        "第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。",
    );
    const mapped = mapCandidatesToClauses(clauses, [
      {
        candidate_id: "english",
        source_section: "第五章 > 第十七条~第十八条",
        source_text:
          "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。\n" +
          "第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: JSON.stringify({
          rule_type: "SUBJECT_REQUIREMENT",
          expression: {
            op: "NEQ",
            field: "foreign_language",
            value: "英语",
          },
        }),
        compile_status: "NEEDS_REVIEW",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-03T10:00:00Z",
      },
    ]);

    expect(
      mapped.find((clause) => clause.label === "第十七条")?.candidateIDs,
    ).toEqual(["english"]);
    expect(
      mapped.find((clause) => clause.label === "第十八条")?.candidateIDs,
    ).toEqual([]);
  });

  it("hides candidates without a normalized rule and renumbers visible rules implicitly", () => {
    const visible = visibleRuleCandidates([
      {
        candidate_id: "not-a-rule",
        source_section: "第一章 > 第一条",
        source_text: "这是一般说明。",
        clause_classification: "NOT_RELEVANT",
        normalized_rule_json: "",
        compile_status: "NEEDS_REVIEW",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-03T10:00:00Z",
      },
      {
        candidate_id: "real-rule",
        source_section: "第一章 > 第二条",
        source_text: "色弱考生不得报考农学。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: '{"rule_key":"color-weak"}',
        compile_status: "VALID",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-03T10:01:00Z",
      },
    ]);

    expect(visible.map((candidate) => candidate.candidate_id)).toEqual([
      "real-rule",
    ]);
  });

  it("hides a rule after the reviewer marks it as wrongly extracted", () => {
    const visible = visibleRuleCandidates([
      {
        candidate_id: "wrong-rule",
        source_section: "第二章 > 第二十四条",
        source_text: "建议考生慎重报考。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json:
          '{"rule_key":"advisory","rule_type":"OTHER_HARD","expression":{"op":"EQ","field":"gender","value":"MALE"}}',
        compile_status: "VALID",
        compile_reason: "",
        review_status: "REJECTED",
        reviewed_by: "reviewer",
        reviewed_at: "2026-12-04T10:00:00Z",
        created_at: "2026-12-03T10:00:00Z",
      },
    ]);

    expect(visible).toEqual([]);
  });

  it("shows only the replacement after a wrongly extracted rule is re-extracted", () => {
    const base = {
      source_section: "第二章 > 第二十四条",
      source_text: "色弱考生不得报考农学。",
      clause_classification: "HARD_REQUIREMENT",
      normalized_rule_json: JSON.stringify({
        rule_key: "color-weak",
        rule_type: "PHYSICAL_RESTRICTION",
        scope: { province: "湖南", application_year: 2025, category: "物理类" },
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_WEAK",
        },
      }),
      compile_status: "VALID",
      compile_reason: "",
      reviewed_by: "reviewer",
      reviewed_at: "2026-12-04T10:00:00Z",
    };
    const visible = visibleRuleCandidates([
      {
        ...base,
        candidate_id: "rejected-original",
        review_status: "REJECTED",
        created_at: "2026-12-03T10:00:00Z",
      },
      {
        ...base,
        candidate_id: "replacement",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-04T10:01:00Z",
      },
    ]);

    expect(visible.map((candidate) => candidate.candidate_id)).toEqual([
      "replacement",
    ]);
  });

  it("keeps the complete single-rule clause including heading and trailing scope", () => {
    const excerpt = selectRuleClauseExcerpt(
      "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。其他专业不限语种。",
      JSON.stringify({
        rule_type: "OTHER_HARD",
        required_profile_fields: ["foreign_language"],
        expression: {
          op: "NEQ",
          field: "foreign_language",
          value: "ENGLISH",
        },
      }),
    );

    expect(excerpt).toBe(
      "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。其他专业不限语种。",
    );
  });

  it("keeps only the matching numbered restriction inside a multi-item clause", () => {
    const clause =
      "1.轻度色觉异常不能录取的专业：农学、园林等专业。\n" +
      "2.色觉异常II度不能录取的专业：应用气象学等专业。";
    const excerpt = selectRuleClauseExcerpt(
      clause,
      JSON.stringify({
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_vision"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_WEAK",
        },
      }),
    );

    expect(excerpt).toContain("1.轻度色觉异常");
    expect(excerpt).not.toContain("2.色觉异常II度");
    expect(
      clauseRuleTextSegments(
        clause,
        JSON.stringify({
          rule_type: "PHYSICAL_RESTRICTION",
          expression: {
            op: "EQ",
            field: "physical_exam.color_vision",
            value: "COLOR_WEAK",
          },
        }),
      ).filter((segment) => segment.highlighted),
    ).toHaveLength(1);
  });

  it("includes explicitly referenced prior items without including later items", () => {
    const clause =
      "1.轻度色觉异常(俗称色弱)不能录取的专业：农学、园林等专业。\n" +
      "2.色觉异常II度(俗称色盲)不能录取的专业，除同轻度色觉异常外，还包括应用气象学等专业。\n" +
      "3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、几何图形者不能录取的专业：除同轻度色觉异常、色觉异常II度两类列出专业外，还包括土地资源管理等专业。";
    const colorWeak = selectRuleClauseExcerpt(
      clause,
      JSON.stringify({
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_vision"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_WEAK",
        },
      }),
    );
    const colorBlind = selectRuleClauseExcerpt(
      clause,
      JSON.stringify({
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_vision"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_BLIND",
        },
      }),
    );
    const colorDiscrimination = selectRuleClauseExcerpt(
      clause,
      JSON.stringify({
        rule_type: "PHYSICAL_RESTRICTION",
        required_profile_fields: ["physical_exam.color_discrimination"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_discrimination",
          value: "IMPAIRED",
        },
      }),
    );

    expect(colorWeak).toContain("1.轻度色觉异常");
    expect(colorWeak).not.toContain("2.色觉异常II度");
    expect(colorBlind).toContain("1.轻度色觉异常");
    expect(colorBlind).toContain("2.色觉异常II度");
    expect(colorBlind).not.toContain("3.不能准确识别");
    expect(colorDiscrimination).toContain("1.轻度色觉异常");
    expect(colorDiscrimination).toContain("2.色觉异常II度");
    expect(colorDiscrimination).toContain("3.不能准确识别");
  });

  it("locates graduate-status evidence in the second clause instead of falling back to language requirements", () => {
    const languageClause =
      "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。其他专业不限语种。";
    const graduateClause =
      "第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。";
    const rule = JSON.stringify({
      rule_type: "OTHER_HARD",
      required_profile_fields: ["graduate_status"],
      expression: {
        op: "NEQ",
        field: "graduate_status",
        value: "FRESH",
      },
    });

    expect(selectRuleClauseExcerpt(languageClause, rule)).toBe("");
    expect(selectRuleClauseExcerpt(graduateClause, rule)).toContain("第十八条");
  });

  it("hides a limited special-plan rule when its professional scope is unresolved", () => {
    const visible = visibleRuleCandidates([
      {
        candidate_id: "r5",
        source_section: "第五章 > 第十七条~第十八条",
        source_text:
          "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: JSON.stringify({
          rule_type: "OTHER_HARD",
          scope: {
            province: "湖南",
            university_id: 2578,
            application_year: 2025,
            batch: "本科批",
          },
          required_profile_fields: ["graduate_status"],
          expression: {
            op: "NEQ",
            field: "graduate_status",
            value: "FRESH",
          },
        }),
        compile_status: "NEEDS_REVIEW",
        compile_reason: "OMISSION_AUDIT_AMBIGUOUS_MAPPING",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-03T10:00:00Z",
      },
    ]);

    expect(visible).toEqual([]);
  });

  it("keeps an English rule with resolved major scope when the shared chunk also contains an unresolved special plan", () => {
    const source =
      "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。\n第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。";
    const candidate = (
      id: string,
      rule: Record<string, unknown>,
    ) => ({
      candidate_id: id,
      source_section: "第五章 > 第十七条~第十八条",
      source_text: source,
      clause_classification: "HARD_REQUIREMENT",
      normalized_rule_json: JSON.stringify(rule),
      compile_status: "NEEDS_REVIEW",
      compile_reason: "OMISSION_AUDIT_AMBIGUOUS_MAPPING",
      review_status: "PENDING",
      reviewed_by: "",
      reviewed_at: "",
      created_at: "2026-12-03T10:00:00Z",
    });
    const visible = visibleRuleCandidates([
      candidate("english", {
        rule_type: "SUBJECT_REQUIREMENT",
        scope: {
          province: "湖南",
          university_id: 2578,
          application_year: 2025,
          category: "历史类",
          batch: "本科批",
          major_group: "（101）",
          major_code: "11",
        },
        expression: {
          op: "NEQ",
          field: "foreign_language",
          value: "英语",
        },
      }),
      candidate("orientation", {
        rule_type: "OTHER_HARD",
        scope: {
          province: "湖南",
          university_id: 2578,
          application_year: 2025,
          batch: "本科批",
        },
        expression: {
          op: "NEQ",
          field: "graduate_status",
          value: "FRESH",
        },
      }),
    ]);

    expect(visible.map((item) => item.candidate_id)).toEqual(["english"]);
  });

  it("keeps different compiled professional scopes even when the condition matches", () => {
    const source =
      "3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、几何图形者不能录取的专业：农学、园林等专业。";
    const candidate = (
      id: string,
      category: string,
      codes: string[],
      createdAt: string,
    ) => ({
      candidate_id: id,
      source_section: "第五章 > 第二十四条",
      source_text: source,
      clause_classification: "HARD_REQUIREMENT",
      normalized_rule_json: JSON.stringify({
        rule_type: "PHYSICAL_RESTRICTION",
        scope: {
          province: "湖南",
          university_id: 2578,
          application_year: 2025,
          category,
          batch: "本科批",
          major_codes: codes,
        },
        required_profile_fields: ["physical_exam.color_discrimination"],
        expression: {
          op: "EQ",
          field: "physical_exam.color_discrimination",
          value: "IMPAIRED",
        },
      }),
      compile_status: "PENDING",
      compile_reason: "",
      review_status: "PENDING",
      reviewed_by: "",
      reviewed_at: "",
      created_at: createdAt,
    });
    const visible = visibleRuleCandidates([
      candidate(
        "physical",
        "物理类",
        ["16", "17", "18"],
        "2026-12-03T10:00:00Z",
      ),
      candidate(
        "history",
        "历史类",
        ["7", "12"],
        "2026-12-03T10:01:00Z",
      ),
    ]);

    expect(visible.map((item) => item.candidate_id)).toEqual([
      "physical",
      "history",
    ]);
  });

  it("keeps only the newest feedback as the active thread entry", () => {
    const thread = summarizeFeedbackThread([
      {
        feedback_id: "feedback-older",
        created_at: "2026-12-16T22:18:37+08:00",
      } as CharterRuleReviewFeedback,
      {
        feedback_id: "feedback-newer",
        created_at: "2026-12-16T23:04:27+08:00",
      } as CharterRuleReviewFeedback,
    ]);

    expect(thread?.latest.feedback_id).toBe("feedback-newer");
    expect(thread?.all.map((feedback) => feedback.feedback_id)).toEqual([
      "feedback-newer",
      "feedback-older",
    ]);
  });
});

function offer(category: string, majorGroup: string, majorCode: string) {
  return {
    province: "湖南",
    application_year: 2025,
    category,
    batch: "本科批",
    major_group: majorGroup,
    major_code: majorCode,
    major_name: `专业${majorCode}`,
  };
}
