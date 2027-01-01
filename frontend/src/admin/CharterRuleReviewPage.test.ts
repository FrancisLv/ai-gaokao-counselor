import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import CharterRuleReviewPage from "./CharterRuleReviewPage.vue";

const approvedAdvisoryReviewNote =
  "审核员已确认提醒条件、专业范围及政策依据与当前审核快照一致。";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function batchPayload(input: {
  batchId: string;
  status: string;
  createdAt?: string;
  schoolName?: string;
  releaseId?: string;
  sourceSnapshotSha256?: string;
}) {
  return {
    batchId: input.batchId,
    releaseId: input.releaseId ?? "release-1",
    status: input.status,
    sourceSnapshotSha256:
      input.sourceSnapshotSha256 ?? "a".repeat(64),
    promptTemplateKey: "extract",
    promptTemplateVersion: "v8",
    responseSchemaKey: "schema",
    responseSchemaVersion: "v7",
    modelId: "model",
    createdBy: "reviewer",
    createdAt: input.createdAt ?? "2026-12-03T10:00:00Z",
    candidateCount: 1,
    pendingCount: 1,
    approvedCount: 0,
    rejectedCount: 0,
    schoolNames: [input.schoolName ?? "测试大学"],
    applicationYears: [2025],
    completedBatchCount: 0,
    totalBatchCount: 0,
    processedUnitCount: 0,
    totalUnitCount: 0,
    elapsedSeconds: 0,
  };
}

function reviewPayload() {
  return {
    batch: {
      batch_id: "batch-1",
      release_id: "release-1",
      status: "REVIEW_READY",
      candidate_count: 1,
      extraction_contract_version: "LEGACY_CHUNK_V1",
    },
    documents: [
      {
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        title: "测试大学2025年招生章程",
        university_name: "测试大学",
        application_year: 2025,
        candidate_count: 1,
        parse_quality_status: "LEGACY_UNAVAILABLE",
        parse_quality_warning_count: 0,
        parse_quality_blocker_count: 0,
        artifact_version: "parsed-text-v1",
      },
    ],
    selected_document: {
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      title: "测试大学2025年招生章程",
      university_name: "测试大学",
      application_year: 2025,
      candidate_count: 1,
      parse_quality_status: "LEGACY_UNAVAILABLE",
      parse_quality_warning_count: 0,
      parse_quality_blocker_count: 0,
      artifact_version: "parsed-text-v1",
    },
    revision_id: "00000000-0000-0000-0000-000000000001",
    full_text:
      "第一章 总则\n第一条 为规范招生工作，制定本章程。\n第二章 录取规则\n第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。其他专业不限语种。\n第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。",
    parse_quality: {
      artifact_id: "parsed-text-v1",
      artifact_sha256: "a".repeat(64),
      schema_version: "",
      parser_name: "",
      parser_version: "",
      quality_policy_version: "",
      status: "LEGACY_UNAVAILABLE",
      blocking_for_extraction: false,
      blocking_for_completion: false,
      counts: { blocker: 0, warning: 0, info: 0 },
      diagnostics: [],
    },
    candidates: [
      {
        candidate_id: "candidate-1",
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        source_section: "第二章 录取规则 > 第十七条~第十八条",
        source_text:
          "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。其他专业不限语种。\n第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json:
          '{"rule_key":"english","rule_type":"SUBJECT_REQUIREMENT","major_names":["英语","翻译"],"scope":{"province":"湖南","application_year":2025,"category":"历史类","batch":"本科批","university_id":1},"required_profile_fields":["foreign_language"],"expression":{"op":"NEQ","field":"foreign_language","value":"英语"},"reason_code":"ENGLISH_ONLY"}',
        rule_template_semantic: {
          template_id: "rule_template_english",
          applicability_mode: "ALL_PLAN_PROVINCES",
          applicable_provinces: [],
          excluded_provinces: [],
          source_scope_basis: "NAMED_MAJORS",
          source_major_names: ["英语", "翻译"],
          all_majors_explicit: false,
        },
        scope_compilation: {
          scope_basis: "NAMED_MAJORS",
          source_major_names: ["英语"],
          compiled_scope_status: "COMPILED",
          compiled_offers: [
            {
              province: "湖南",
              application_year: 2025,
              category: "历史类",
              batch: "本科批",
              major_group: "（01）",
              major_code: "11",
              major_name: "英语",
            },
            {
              province: "湖南",
              application_year: 2025,
              category: "物理类",
              batch: "本科批",
              major_group: "（02）",
              major_code: "12",
              major_name: "英语",
            },
          ],
          matches: [],
          missing_major_names: [],
          ambiguous_major_names: [],
          diagnostics: [],
          adapter_version: "hunan-2025-v1",
          adapter_sha256: "b".repeat(64),
          plan_snapshot_sha256: "c".repeat(64),
          dependency_sha256: "d".repeat(64),
        },
        scope_confirmation: null,
        compile_status: "VALID",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-03T10:00:00Z",
        evidence: [],
        evidence_set_sha256: "",
      },
      {
        candidate_id: "candidate-not-a-rule",
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        source_section: "第一章 总则 > 第一条",
        source_text: "为规范招生工作，制定本章程。",
        clause_classification: "NOT_RELEVANT",
        normalized_rule_json: "",
        compile_status: "NEEDS_REVIEW",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-03T10:01:00Z",
        evidence: [],
        evidence_set_sha256: "",
      },
      {
        candidate_id: "candidate-rejected",
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        source_section: "第二章 录取规则 > 第十七条",
        source_text: "报考英语专业的考生，外语语种要求为英语。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json:
          '{"rule_key":"rejected-language","rule_type":"OTHER_HARD","expression":{"op":"NEQ","field":"foreign_language","value":"英语"}}',
        compile_status: "VALID",
        compile_reason: "",
        review_status: "REJECTED",
        reviewed_by: "reviewer",
        reviewed_at: "2026-12-03T10:02:00Z",
        created_at: "2026-12-03T10:02:00Z",
        evidence: [],
        evidence_set_sha256: "",
      },
    ],
    source_units: [],
    coverage: null,
    feedbacks: [],
    jobs: [],
    experiences: [],
    published_skill: {
      skill_version_id: "rule_skill_1",
      parent_version_id: "",
      status: "PUBLISHED",
      content: "Skill v1",
      content_sha256: "a".repeat(64),
      created_by: "system",
      created_at: "",
      published_by: "system",
      published_at: "",
    },
    latest_draft_skill: null,
    document_review_status: "IN_REVIEW",
    review_completed_by: "",
    review_completed_at: "",
    review_validity: "LEGACY",
    review_blockers: [],
    readiness: {
      contract_version: "LEGACY_CHUNK_V1",
      legacy: true,
      revision_id: "00000000-0000-0000-0000-000000000001",
      can_complete_review: false,
      can_approve_rule_set: false,
      review_snapshot: "",
      coverage: null,
      blockers: [
        {
          code: "EXTRACTION_LEGACY_READ_ONLY",
          message: "历史抽取批次只读。",
          stage: "REVIEW_COMPLETION",
          severity: "BLOCKER",
          candidate_id: "",
          source_unit_id: "",
        },
      ],
    },
    feedback_reason_options: [
      {
        kind: "MISSING_RULE",
        code: "MISSING_HARD_REQUIREMENT",
        label: "漏掉了硬性资格要求",
        description: "原文明确存在不得录取、限报或退档条件。",
      },
      {
        kind: "MISSING_ADVISORY",
        code: "ADVISORY_NOT_EXTRACTED",
        label: "漏掉了资格风险提醒",
        description:
          "原文只是建议、慎重或提醒类表述，应保留为资格风险提醒。",
      },
      {
        kind: "MISSING_ADVISORY",
        code: "ADVISORY_SCOPE_INCOMPLETE",
        label: "提醒的专业范围不完整",
        description: "提醒存在，但适用专业或条件没有完整抽取。",
      },
    ],
  };
}

function eligibilityAdvisoryReviewPayload() {
  const payload = reviewPayload() as any;
  payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
  payload.review_validity = "VALID";
  payload.review_blockers = [];
  const advisorySourceText =
    "第十七条 体检提醒\n色盲、色弱谨慎填报的专业：农学、园艺。";
  const advisoryRelatedText =
    "第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。";
  payload.source_units = [
    {
      unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
      clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
      source_section: "第二章 录取规则 > 第十七条 外语语种",
      start: 0,
      end: advisorySourceText.length,
      text: advisorySourceText,
      text_sha256: "f".repeat(64),
      unit_type: "ARTICLE",
      unit_role: "BODY",
      hard_cue: true,
      hard_cue_kinds: ["PHYSICAL_EXAM"],
      disposition: "ADVISORY",
      candidate_ids: [],
    },
    {
      unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
      clause_group_id: "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
      source_section: "第二章 录取规则 > 第十八条 定向就业生",
      start: payload.full_text.indexOf("第十八条"),
      end:
        payload.full_text.indexOf("第十八条") +
        advisoryRelatedText.length,
      text: advisoryRelatedText,
      text_sha256: "e".repeat(64),
      unit_type: "ARTICLE",
      unit_role: "BODY",
      hard_cue: true,
      hard_cue_kinds: ["PHYSICAL_EXAM"],
      disposition: "ADVISORY",
      candidate_ids: [],
    },
  ];
  payload.advisories = [
    {
      advisory_id: "advisory-1",
      advisory_key: "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
      kind: "HEALTH",
      condition_text: "色盲、色弱",
      message: "色盲、色弱考生请谨慎填报。",
      severity: "CAUTION",
      scope_basis: "NAMED_MAJORS",
      major_names: ["农学", "园艺"],
      audience_field: "physical_exam.color_vision",
      audience_values: ["COLOR_WEAK", "COLOR_BLIND"],
      review_status: "PENDING",
      reviewed_by: "",
      reviewed_at: "",
      review_note: "",
      content_sha256: "a".repeat(64),
      evidence: [
        {
          evidence_id: "advisory-evidence-1",
          source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
          quote: "色盲、色弱谨慎填报的专业：农学、园艺。",
          start: 0,
          end: 22,
          quote_sha256: "b".repeat(64),
          source_unit_sha256: "c".repeat(64),
          role: "CONDITION",
        },
        {
          evidence_id: "advisory-evidence-2",
          source_unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
          quote: "学校只录取填报定向就业专业志愿的应届高中毕业考生。",
          start: 0,
          end: 26,
          quote_sha256: "f".repeat(64),
          source_unit_sha256: "e".repeat(64),
          role: "SUPPORT",
        },
      ],
      policy_references: [
        {
          policy_reference_id: "00000000-0000-0000-0000-000000000010",
          policy_identity_id: "national_physical_exam_guidance_2003",
          policy_title: "普通高等学校招生体检工作指导意见",
          document_number: "教学〔2003〕3号",
          issuers: ["教育部", "卫生部", "中国残疾人联合会"],
          revision_id: "policy_revision_physical_exam",
          revision_label: "moe-2026-12-12",
          clause_id: "policy_clause_article_1",
          clause_path: "article-1",
          clause_heading: "一、患有下列疾病者，学校可以不予录取",
          clause_text:
            "1、严重心脏病（规定例外除外）、心肌病、高血压病。",
          official_url: "http://www.moe.gov.cn/example",
          user_facing_url: "https://yz.chsi.com.cn/example",
          backup_url: "https://www.sceea.cn/example",
          match_method: "DETERMINISTIC_ALIAS",
          review_status: "APPROVED",
          reviewed_by: "reviewer",
          reviewed_at: "2026-12-12T10:00:00Z",
          revision_sha256: "d".repeat(64),
          clause_sha256: "e".repeat(64),
        },
      ],
    },
  ];
  return payload;
}

function globalHealthPrerequisiteReviewPayload() {
  const payload = reviewPayload() as any;
  const sourceText =
    "第一条 健康要求\n患有下列疾病者，学校可以不予录取：" +
    "1、严重心脏病、心肌病、高血压病。";
  payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
  payload.candidates = [];
  payload.advisories = [];
  payload.review_validity = "VALID";
  payload.review_blockers = [];
  payload.full_text = sourceText;
  payload.source_units = [
    {
      unit_id: "rsu_globalhealth0000000001",
      clause_group_id: "rsg_globalhealth0000000001",
      source_section: "第一条 健康要求",
      start: 0,
      end: sourceText.length,
      text: sourceText,
      text_sha256: "f".repeat(64),
      unit_type: "ARTICLE",
      unit_role: "BODY",
      hard_cue: true,
      hard_cue_kinds: ["PHYSICAL_EXAM"],
      disposition: "GLOBAL_HEALTH_PREREQUISITE",
      candidate_ids: [],
    },
  ];
  payload.coverage = {
    extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
    unitization_version: "source-units-v5",
    hard_cue_inventory_version: "hard-cues-v4",
    source_snapshot_sha256: "a".repeat(64),
    unit_snapshot_sha256: "b".repeat(64),
    ledger_sha256: "c".repeat(64),
    total_units: 1,
    hard_cue_units: 1,
    disposed_units: 1,
    unresolved_units: 0,
    unresolved_zero_candidate_units: 0,
    rule_units: 0,
    advisory_units: 0,
    not_relevant_units: 0,
    out_of_v1_scope_units: 0,
    unsupported_units: 0,
    no_rule_explained_units: 0,
    manual_exclusion_units: 0,
    global_health_prerequisite_units: 1,
    candidate_count: 0,
  };
  payload.global_health_prerequisites = [
    {
      prerequisite_id: "00000000-0000-0000-0000-000000000110",
      prerequisite_key: "ghp_aaaaaaaaaaaaaaaaaaaaaaaa",
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      source_unit_id: "rsu_globalhealth0000000001",
      source_unit_ids: ["rsu_globalhealth0000000001"],
      source_text: sourceText,
      source_text_sha256: "f".repeat(64),
      policy_identity_id: "national_physical_exam_guidance_2003",
      policy_title: "普通高等学校招生体检工作指导意见",
      document_number: "教学〔2003〕3号",
      issuers: ["教育部", "卫生部", "中国残疾人联合会"],
      policy_revision_id: "policy_revision_physical_exam",
      revision_label: "moe-2026-12-12",
      revision_status: "ACTIVE",
      policy_clause_id: "policy_clause_article_1_item_1",
      clause_path: "article-1/item-1",
      clause_heading: "",
      clause_text:
        "1、严重心脏病（规定例外除外）、心肌病、高血压病。",
      official_url: "http://www.moe.gov.cn/example",
      user_facing_url: "https://yz.chsi.com.cn/example",
      backup_url: "https://www.sceea.cn/example",
      revision_sha256: "d".repeat(64),
      clause_sha256: "e".repeat(64),
      match_method: "DETERMINISTIC_EXACT_CLAUSE_TEXT",
      match_error_code: "",
      match_error_message: "",
      review_status: "VERIFIED",
      reviewed_by: "deterministic-policy-match",
      reviewed_at: "2026-12-21T10:00:00Z",
      evidence: [
        {
          evidence_id: "global-health-evidence-1",
          source_unit_id: "rsu_globalhealth0000000001",
          quote: sourceText,
          start: 0,
          end: sourceText.length,
          quote_sha256: "f".repeat(64),
          source_unit_sha256: "f".repeat(64),
          role: "SOURCE_UNIT",
        },
      ],
    },
  ];
  return payload;
}

function unsupportedSourceUnitReviewPayload() {
  const payload = reviewPayload() as any;
  const text = "第十九条 特殊条件\n婚姻状况须符合特殊要求。";
  payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
  payload.batch.candidate_count = 0;
  payload.review_validity = "STALE";
  payload.review_blockers = [];
  payload.candidates = [];
  payload.full_text = text;
  payload.documents[0].candidate_count = 0;
  payload.selected_document.candidate_count = 0;
  payload.source_units = [
    {
      unit_id: "rsu_eeeeeeeeeeeeeeeeeeeeeeee",
      clause_group_id: "rsg_eeeeeeeeeeeeeeeeeeeeeeee",
      source_section: "第二章 录取规则 > 第十九条 特殊条件",
      start: 0,
      end: text.length,
      text,
      text_sha256: "a".repeat(64),
      unit_type: "ARTICLE",
      unit_role: "BODY",
      hard_cue: false,
      hard_cue_kinds: [],
      disposition: "UNSUPPORTED",
      failure_code: "RULE_MODEL_SCHEMA_REJECTED",
      failure_message: "供应商输出不符合已注册 response schema",
      candidate_ids: [],
    },
  ];
  payload.coverage = {
    extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
    unitization_version: "source-units-v5",
    hard_cue_inventory_version: "hard-cues-v4",
    source_snapshot_sha256: "c".repeat(64),
    unit_snapshot_sha256: "d".repeat(64),
    ledger_sha256: "e".repeat(64),
    total_units: 1,
    hard_cue_units: 0,
    disposed_units: 0,
    unresolved_units: 1,
    unresolved_zero_candidate_units: 0,
    rule_units: 0,
    advisory_units: 0,
    not_relevant_units: 0,
    out_of_v1_scope_units: 0,
    unsupported_units: 1,
    no_rule_explained_units: 0,
    manual_exclusion_units: 0,
    candidate_count: 0,
  };
  return payload;
}

function stubExceptionReviewFetch(
  payload: any,
  disposedRequests: Record<string, unknown>[],
) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/v1/admin/auth/session") {
        return jsonResponse({ roles: ["RULE_REVIEWER"] });
      }
      if (url.pathname === "/v1/admin/rule-extraction-batches") {
        return jsonResponse({
          batches: [
            batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
          ],
        });
      }
      if (
        url.pathname ===
        "/v1/admin/charter-rule-sets/available-provinces"
      ) {
        return jsonResponse({ provinces: ["湖南"] });
      }
      if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
        return jsonResponse({ rule_set: null });
      }
      if (
        url.pathname === "/v1/admin/charter-rule-reviews/batch-1" &&
        (!init?.method || init.method === "GET")
      ) {
        return jsonResponse(payload);
      }
      if (
        url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/source-units/rsu_eeeeeeeeeeeeeeeeeeeeeeee:dispose" &&
        init?.method === "POST"
      ) {
        const body = JSON.parse(String(init.body || "{}"));
        disposedRequests.push(body);
        const unit = payload.source_units[0];
        unit.disposition = body.disposition;
        unit.disposition_source = "MANUAL_REVIEW";
        unit.disposition_rationale = body.rationale;
        unit.failure_code = "";
        unit.failure_message = "";
        if (body.disposition === "MANUAL_EXCLUSION") {
          unit.exception_reason_code = body.reason_code;
          unit.affected_major_names = body.affected_major_names ?? [];
        }
        payload.coverage.disposed_units = 1;
        payload.coverage.unresolved_units = 0;
        payload.coverage.unsupported_units = 0;
        payload.coverage.no_rule_explained_units =
          body.disposition === "NO_RULE_EXPLAINED" ? 1 : 0;
        payload.coverage.out_of_v1_scope_units =
          body.disposition === "OUT_OF_V1_SCOPE" ? 1 : 0;
        payload.coverage.manual_exclusion_units =
          body.disposition === "MANUAL_EXCLUSION" ? 1 : 0;
        return jsonResponse(payload);
      }
      throw new Error(`unexpected request: ${url.toString()}`);
    }),
  );
}

function stubCharterRuleReviewFetch(payload: unknown): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname === "/v1/admin/auth/session") {
        return jsonResponse({ roles: ["RULE_REVIEWER"] });
      }
      if (url.pathname === "/v1/admin/rule-extraction-batches") {
        return jsonResponse({
          batches: [
            batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
          ],
        });
      }
      if (
        url.pathname ===
        "/v1/admin/charter-rule-sets/available-provinces"
      ) {
        return jsonResponse({ provinces: ["湖南"] });
      }
      if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
        return jsonResponse({ rule_set: null });
      }
      if (
        url.pathname ===
        "/v1/admin/charter-rule-reviews/batch-1"
      ) {
        return jsonResponse(payload);
      }
      throw new Error(`unexpected request: ${url}`);
    }),
  );
}

function prefilterEfficiencyMetric(
  summary: Element,
  label: string,
): string | undefined {
  const term = Array.from(summary.querySelectorAll("dt")).find(
    (item) => item.textContent?.trim() === label,
  );
  return term?.nextElementSibling?.textContent?.trim();
}

describe("charter rule review page", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    history.replaceState({}, "", "/admin/charter-rule-review.html");
  });

  it("renders the complete charter with rule markers and Chinese feedback reasons", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          const status = new URL(url, "http://localhost").searchParams.get(
            "status",
          );
          return jsonResponse({
            batches:
              status === "REVIEW_READY"
                ? [batchPayload({ batchId: "batch-1", status })]
                : [],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/available-provinces?")) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/latest?")) {
          return jsonResponse({ rule_set: null });
        }
        if (url === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(reviewPayload());
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    expect(wrapper.text()).toContain("第一章 总则");
    expect(wrapper.text()).toContain("第十七条");
    expect(wrapper.text()).toContain("R1");
    expect(wrapper.text()).toContain("外语语种要求为英语");
    expect(wrapper.text()).toContain("其他专业不限语种");
    expect(wrapper.text()).not.toContain("专业范围已唯一编译");
    expect(wrapper.text()).not.toContain("专业组 （01） / 代码 11 / 英语");
    expect(wrapper.find(".charter-rule-conditions").exists()).toBe(false);
    expect(wrapper.find(".charter-rule-major-scope").exists()).toBe(false);
    const evidence = wrapper.get(".charter-rule-evidence-disclosure");
    expect(evidence.text()).toContain("规则条件原文");
    expect(evidence.text()).toContain("报考英语专业的考生，");
    expect(evidence.text()).toContain("外语语种要求为英语。");
    expect(evidence.text()).not.toContain("定向就业生");
    expect(
      evidence.findAll("mark").map((mark) => mark.text()),
    ).toContain("外语语种要求为英语。");
    const statement = wrapper.get(".charter-rule-statement");
    expect(
      statement
        .findAll(".charter-rule-field > span")
        .map((label) => label.text()),
    ).toEqual(["适用范围", "判断逻辑"]);
    expect(
      statement.get('[data-kind="scope"] p').text(),
    ).toBe("仅限英语、翻译专业");
    expect(
      statement.get('[data-kind="logic"] p').text(),
    ).toBe("当高考外语语种不等于英语时，判定为不符合。");
    expect(
      statement.find(".charter-rule-scope-summary").exists(),
    ).toBe(false);
    expect(statement.text()).not.toContain("执行范围：");
    expect(statement.text()).not.toContain("历史类");
    expect(statement.text()).not.toContain("物理类");
    expect(statement.find('[data-kind="detail"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain("查看规则解释");
    expect(
      Boolean(
        evidence.element.compareDocumentPosition(statement.element) &
          Node.DOCUMENT_POSITION_FOLLOWING,
      ),
    ).toBe(true);
    expect(wrapper.get(".charter-clause-text mark").text()).toContain(
      "报考英语专业的考生",
    );
    expect(wrapper.findAll(".charter-rule-card")).toHaveLength(1);
    expect(wrapper.text()).toContain("当前有效规则");
    expect(wrapper.text()).toContain("1 条");
    expect(wrapper.findAll(".charter-clause .rule-marker")).toHaveLength(1);
    expect(
      wrapper
        .findAll(".charter-rules-panel .rule-marker")
        .map((marker) => marker.text()),
    ).toEqual(["R1"]);
    const charterScrollSpy = vi.fn();
    const rulesScrollSpy = vi.fn();
    wrapper.get(".charter-source-panel").element.scrollTo =
      charterScrollSpy;
    wrapper.get(".charter-rules-panel").element.scrollTo =
      rulesScrollSpy;
    await wrapper.get(".charter-clause .rule-marker").trigger("click");
    expect(rulesScrollSpy).toHaveBeenCalledWith(
      expect.objectContaining({ behavior: "smooth" }),
    );
    expect(wrapper.get(".charter-rule-card").classes()).toContain("active");
    await wrapper.get(".charter-rule-card").trigger("click");
    expect(charterScrollSpy).toHaveBeenCalledWith(
      expect.objectContaining({ behavior: "smooth" }),
    );
    const missing = wrapper
      .findAll("button")
      .find((button) => button.text() === "反馈漏抽");
    expect(missing).toBeTruthy();
    await missing!.trigger("click");

    expect(wrapper.text()).toContain("漏掉了硬性资格要求");
    expect(wrapper.text()).toContain(
      "原文明确存在不得录取、限报或退档条件",
    );
    expect(wrapper.text()).not.toContain("MISSING_HARD_REQUIREMENT");
    wrapper.unmount();
  });

  it("shows final rule inheritance by referenced rule and majors", async () => {
    const payload = reviewPayload() as any;
    const weakQuote =
      "1、轻度色觉异常（俗称色弱）不能录取的专业：化学。";
    const blindQuote =
      "2、色觉异常Ⅱ度（俗称色盲）不能录取的专业，除同轻度色觉异常外，还包括：美术学、地理科学。";
    const discriminationQuote =
      "3、不能准确识别各种颜色者不能录取的专业；除同轻度色觉异常、色觉异常Ⅱ度两类列出专业外，还包括：计算机科学与技术专业。";
    const weakRuleKey = "charter_color_weak_2423_2025";
    const weakResolvedRuleKey =
      "charter_color_weak_2423_2025_165d80a3";
    const blindRuleKey = "charter_color_blind_2423_2025";
    const blindResolvedRuleKey =
      "charter_color_blind_2423_2025_165d80a3";
    const discriminationRuleKey =
      "charter_color_discrimination_2423_2025";
    const evidence = (evidenceID: string, quote: string) => ({
      evidence_id: evidenceID,
      source_unit_id: `rsu_${evidenceID}`,
      quote,
      start: 0,
      end: 0,
      quote_sha256: "a".repeat(64),
      source_unit_sha256: "b".repeat(64),
      role: "CONDITION" as const,
    });
    const candidate = (
      candidateID: string,
      createdAt: string,
      ruleKey: string,
      reasonCode: string,
      majorNames: string[],
      majorScopeItems: unknown[],
      primaryQuote: string,
      mergedEvidence: unknown[] = [],
    ) => ({
      ...payload.candidates[0],
      candidate_id: candidateID,
      source_section: "第五章 录取说明 > 第十一条",
      source_text: primaryQuote,
      normalized_rule_json: JSON.stringify({
        rule_key: ruleKey,
        rule_type: "PHYSICAL_RESTRICTION",
        major_names: majorNames,
        reason_code: reasonCode,
        major_scope_items: majorScopeItems,
      }),
      rule_template_semantic: null,
      scope_compilation: null,
      evidence: [
        evidence(`${candidateID}-primary`, primaryQuote),
        ...mergedEvidence,
      ],
      primary_evidence: [
        evidence(`${candidateID}-primary`, primaryQuote),
      ],
      created_at: createdAt,
    });
    const inherited = (
      sourceName: string,
      ruleKey: string,
      inheritsFrom: string,
    ) => ({
      relation: "INHERITED",
      source_name: sourceName,
      inherits_from: inheritsFrom,
      resolved_rule_keys: [ruleKey],
    });
    const direct = (sourceName: string) => ({
      relation: "DIRECT",
      source_name: sourceName,
    });
    const weakCandidate = candidate(
      "candidate-1",
      "2026-12-03T10:00:00Z",
      weakRuleKey,
      "COLOR_WEAK_RESTRICTED_MAJOR",
      ["化学", "应用化学"],
      [direct("化学"), direct("应用化学")],
      weakQuote,
      [evidence("merged-blind", blindQuote)],
    );
    const blindCandidate = candidate(
      "candidate-2",
      "2026-12-03T10:01:00Z",
      blindRuleKey,
      "COLOR_BLIND_RESTRICTED_MAJOR",
      ["化学", "应用化学", "美术学", "地理科学"],
      [
        inherited("化学", weakResolvedRuleKey, "同轻度色觉异常"),
        inherited(
          "应用化学",
          weakResolvedRuleKey,
          "同轻度色觉异常",
        ),
        direct("美术学"),
        direct("地理科学"),
      ],
      blindQuote,
    );
    const englishCandidate = {
      ...payload.candidates[0],
      candidate_id: "candidate-3",
      created_at: "2026-12-03T10:02:00Z",
    };
    const discriminationCandidate = candidate(
      "candidate-4",
      "2026-12-03T10:03:00Z",
      discriminationRuleKey,
      "COLOR_DISCRIMINATION_RESTRICTED_MAJOR",
      [
        "化学",
        "应用化学",
        "美术学",
        "地理科学",
        "计算机科学与技术",
      ],
      [
        inherited(
          "化学",
          weakResolvedRuleKey,
          "同轻度色觉异常、色觉异常Ⅱ度两类列出专业",
        ),
        inherited(
          "应用化学",
          weakResolvedRuleKey,
          "同轻度色觉异常、色觉异常Ⅱ度两类列出专业",
        ),
        inherited(
          "美术学",
          blindResolvedRuleKey,
          "同轻度色觉异常、色觉异常Ⅱ度两类列出专业",
        ),
        inherited(
          "地理科学",
          blindResolvedRuleKey,
          "同轻度色觉异常、色觉异常Ⅱ度两类列出专业",
        ),
        direct("计算机科学与技术"),
      ],
      discriminationQuote,
    );
    payload.candidates = [
      weakCandidate,
      blindCandidate,
      englishCandidate,
      discriminationCandidate,
    ];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/available-provinces?")) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/latest?")) {
          return jsonResponse({ rule_set: null });
        }
        if (url === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const cards = wrapper.findAll(".charter-rule-card");
    expect(cards).toHaveLength(4);
    expect(wrapper.text()).not.toContain("合并 / 继承依据");

    const weakCard = cards[0];
    const primary = weakCard.get(".charter-rule-evidence-disclosure");
    expect(primary.text()).toContain("规则条件原文");
    expect(primary.text()).toContain("轻度色觉异常（俗称色弱）");
    expect(primary.text()).not.toContain("色盲");
    expect(weakCard.find(".charter-rule-scope-groups").exists()).toBe(false);
    expect(weakCard.text()).not.toContain("继承自");

    const blindGroups = cards[1].get(".charter-rule-scope-groups");
    expect(blindGroups.text()).toContain("直接列出");
    expect(blindGroups.text()).toContain("美术学、地理科学");
    expect(blindGroups.text()).toContain("继承自 R1（色弱规则）");
    expect(blindGroups.text()).toContain("化学、应用化学");
    expect(blindGroups.text()).toContain("原文引用：同轻度色觉异常");
    expect(blindGroups.text()).not.toContain("未解析规则");

    const discriminationGroups = cards[3].get(
      ".charter-rule-scope-groups",
    );
    expect(discriminationGroups.text()).toContain("直接列出");
    expect(discriminationGroups.text()).toContain("计算机科学与技术");
    expect(discriminationGroups.text()).toContain("继承自 R1（色弱规则）");
    expect(discriminationGroups.text()).toContain("化学、应用化学");
    expect(discriminationGroups.text()).toContain("继承自 R2（色盲规则）");
    expect(discriminationGroups.text()).toContain("美术学、地理科学");
    expect(discriminationGroups.text()).toContain(
      "原文引用：同轻度色觉异常、色觉异常Ⅱ度两类列出专业",
    );
    expect(discriminationGroups.text()).not.toContain("未解析规则");

    const weakReference = cards[3]
      .findAll(".charter-rule-scope-reference")
      .find((button) => button.text().includes("R1"));
    expect(weakReference).toBeTruthy();
    await weakReference!.trigger("click");
    expect(cards[0].classes()).toContain("active");
    wrapper.unmount();
  });

  it("shows the special plan and province applicability instead of unconstrained majors", async () => {
    const payload = reviewPayload() as any;
    payload.candidates[0].rule_template_semantic = {
      template_id: "rule_template_special_plan",
      applicability_mode: "LISTED_PROVINCES",
      applicable_provinces: ["北京"],
      excluded_provinces: [],
      source_scope_basis: "SPECIAL_PLAN",
      source_major_names: [],
      special_plan_names: ["外培计划"],
      all_majors_explicit: false,
    };
    payload.candidates[0].normalized_rule_json = JSON.stringify({
      rule_key: "special-plan-foreign-score",
      rule_type: "SINGLE_SUBJECT_MIN",
      scope_basis: "SPECIAL_PLAN",
      major_names: [],
      special_plan_names: ["外培计划"],
      applicable_provinces: ["北京"],
      applicability_mode: "LISTED_PROVINCES",
      required_profile_fields: ["single_subject_scores.外语"],
      expression: {
        op: "NOT",
        child: {
          op: "GTE",
          field: "single_subject_scores.外语",
          value: 120,
        },
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [batchPayload({ batchId: "batch-1", status: "REVIEW_READY" })],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/available-provinces?")) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/latest?")) {
          return jsonResponse({ rule_set: null });
        }
        if (url === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const statement = wrapper.get(".charter-rule-statement");
    expect(statement.get('[data-kind="scope"] p').text()).toBe(
      "仅限北京市招生的外培计划专业",
    );
    expect(statement.text()).not.toContain("当前规则未限定具体专业");
    wrapper.unmount();
  });

  it("marks majors outside V1 support separately from executable scope", async () => {
    const payload = reviewPayload() as any;
    payload.candidates[0].rule_template_semantic = {
      template_id: "rule_template_color_blind",
      applicability_mode: "ALL_PLAN_PROVINCES",
      applicable_provinces: [],
      excluded_provinces: [],
      source_scope_basis: "NAMED_MAJORS",
      source_major_names: ["地理科学"],
      v1_scope_exclusions: [
        {
          major_names: ["美术学", "绘画"],
          reason_code: "ART_SPECIAL_ADMISSION_OUT_OF_V1",
          policy_version: "v1-admission-scope-v2",
          art_special_major_roster_version:
            "art-special-majors-2025-12-v2",
        },
      ],
      all_majors_explicit: false,
    };
    payload.candidates[0].normalized_rule_json = JSON.stringify({
      rule_key: "color-blind",
      rule_type: "PHYSICAL_RESTRICTION",
      scope_basis: "NAMED_MAJORS",
      major_names: ["地理科学"],
      excluded_major_names: [],
      v1_scope_exclusions: [
        {
          major_names: ["美术学", "绘画"],
          reason_code: "ART_SPECIAL_ADMISSION_OUT_OF_V1",
          policy_version: "v1-admission-scope-v2",
          art_special_major_roster_version:
            "art-special-majors-2025-12-v2",
        },
      ],
      required_profile_fields: ["physical_exam.color_vision"],
      expression: {
        op: "EQ",
        field: "physical_exam.color_vision",
        value: "COLOR_BLIND",
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
              }),
            ],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/available-provinces?")) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/latest?")) {
          return jsonResponse({ rule_set: null });
        }
        if (url === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const exclusion = wrapper.get(
      ".charter-rule-v1-exclusions",
    );
    expect(exclusion.text()).toContain("V1 暂不支持");
    expect(exclusion.text()).toContain("美术学、绘画");
    expect(exclusion.text()).toContain("艺术类特殊招生");
    expect(
      wrapper.get('[data-kind="scope"]').text(),
    ).toContain("V1 暂不支持");
    wrapper.unmount();
  });

  it("shows the academic unit scope instead of unconstrained majors", async () => {
    const payload = reviewPayload() as any;
    payload.candidates[0].rule_template_semantic = {
      template_id: "rule_template_academic_unit",
      applicability_mode: "ALL_PLAN_PROVINCES",
      applicable_provinces: [],
      excluded_provinces: [],
      source_scope_basis: "NAMED_ACADEMIC_UNITS",
      source_major_names: [],
      academic_unit_names: ["北京工业大学北京-都柏林国际学院"],
      special_plan_names: [],
      all_majors_explicit: false,
    };
    payload.candidates[0].normalized_rule_json = JSON.stringify({
      rule_key: "dublin-college-foreign-score",
      rule_type: "SINGLE_SUBJECT_MIN",
      scope_basis: "NAMED_ACADEMIC_UNITS",
      major_names: [],
      academic_unit_names: ["北京工业大学北京-都柏林国际学院"],
      applicable_provinces: [],
      required_profile_fields: ["single_subject_scores.外语"],
      expression: {
        op: "NOT",
        child: {
          op: "GTE",
          field: "single_subject_scores.外语",
          value: 110,
        },
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
              }),
            ],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/available-provinces?")) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/latest?")) {
          return jsonResponse({ rule_set: null });
        }
        if (url === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const statement = wrapper.get(".charter-rule-statement");
    expect(statement.get('[data-kind="scope"] p').text()).toBe(
      "仅限北京工业大学北京-都柏林国际学院专业",
    );
    expect(statement.text()).not.toContain("当前规则未限定具体专业");
    wrapper.unmount();
  });

  it("renders missing-expression requirements in Chinese instead of raw compilation errors", async () => {
    const payload = reviewPayload() as any;
    const sourceText =
      "第二十四条 对考生身体健康状况的补充规定\n2.色觉异常II度（俗称色盲）不能录取的专业：计算机科学与技术。";
    payload.full_text = sourceText;
    payload.documents = [
      {
        ...payload.documents[0],
        title: "中国农业大学2025年本科招生章程",
        university_name: "中国农业大学",
      },
    ];
    payload.selected_document = { ...payload.documents[0] };
    payload.candidates = [
      {
        ...payload.candidates[0],
        candidate_id: "candidate-cau-color-blind",
        source_section: "第五章 录取规则 > 第二十四条",
        source_text: sourceText,
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: JSON.stringify({
          scope: {
            university_id: 2578,
            application_year: 2025,
          },
          rule_type: "PHYSICAL_RESTRICTION",
          major_names: ["计算机科学与技术"],
          scope_basis: "NAMED_MAJORS",
          requirement: {
            kind: "FORBIDDEN_VALUES",
            field: "physical_exam.color_vision",
            values: ["COLOR_BLIND"],
          },
          requirement_compilation: {
            errors: [
              "physical_exam.color_vision: value 'COLOR_BLIND' is not present in evidence",
            ],
            status: "NEEDS_REVIEW",
          },
        }),
        compile_status: "NEEDS_REVIEW",
        compile_reason:
          "ADMISSION_REQUIREMENT_INVALID: physical_exam.color_vision: value 'COLOR_BLIND' is not present in evidence; expression: expression must be an object; required_profile_fields must exactly match expression fields",
        review_status: "PENDING",
        created_at: "2026-12-15T20:55:00Z",
        evidence: [],
        semantic_representative: true,
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          const status = new URL(url, "http://localhost").searchParams.get(
            "status",
          );
          return jsonResponse({
            batches:
              status === "REVIEW_READY"
                ? [
                    batchPayload({
                      batchId: "batch-1",
                      status,
                      schoolName: "中国农业大学",
                    }),
                  ]
                : [],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/available-provinces?")) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.startsWith("/v1/admin/charter-rule-sets/latest?")) {
          return jsonResponse({ rule_set: null });
        }
        if (url === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const logic = wrapper
      .get('.charter-rule-statement [data-kind="logic"] p')
      .text();
    expect(logic).toContain("色盲");
    expect(logic).toContain("模型拟判断");
    expect(logic).toContain("条件证据不支持该取值");
    expect(logic).toContain("人工复核");
    expect(logic).not.toContain("ADMISSION_REQUIREMENT_INVALID");
    expect(logic).not.toContain("expression");
    expect(logic).not.toContain("required_profile_fields");
    wrapper.unmount();
  });

  it("shows checkpoint progress for an extracting batch without exposing partial candidates", async () => {
    vi.useFakeTimers();
    let reviewRequests = 0;
    const extractingBatch = {
      ...batchPayload({
        batchId: "batch-extracting",
        status: "EXTRACTING",
        schoolName: "长沙理工大学",
      }),
      completedBatchCount: 3,
      totalBatchCount: 64,
      processedUnitCount: 36,
      totalUnitCount: 764,
      elapsedSeconds: 125,
      progressState: "RECOVERING",
      recoveryCount: 2,
      activeCallCount: 2,
      retryable: false,
      lastFailureCode: "RULE_MODEL_SCHEMA_REJECTED",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          const status = new URL(
            url,
            "http://localhost",
          ).searchParams.get("status");
          return jsonResponse({
            batches:
              status === "EXTRACTING"
                ? [extractingBatch]
                : [],
          });
        }
        if (
          url === "/v1/admin/rule-extraction-batches/batch-extracting"
        ) {
          return jsonResponse({
            batch: {
              ...extractingBatch,
              completedBatchCount: 4,
              processedUnitCount: 48,
              elapsedSeconds: 130,
            },
            candidates: [],
          });
        }
        if (url.startsWith("/v1/admin/charter-rule-reviews/")) {
          reviewRequests += 1;
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    expect(wrapper.text()).toContain("规则抽取进度");
    expect(wrapper.text()).toContain("正在恢复抽取");
    expect(wrapper.text()).toContain("已完成 3 / 64 批");
    expect(wrapper.text()).toContain("36 / 764");
    expect(wrapper.text()).toContain("2 分 5 秒");
    expect(wrapper.text()).toContain("恢复次数");
    expect(wrapper.text()).toContain("2");
    expect(wrapper.text()).toContain("在途调用");
    const activeCallLabel = wrapper
      .findAll("dt")
      .find((item) => item.text() === "在途调用");
    expect(
      activeCallLabel?.element.nextElementSibling?.textContent?.trim(),
    ).toBe("2");
    expect(wrapper.text()).toContain("model");
    expect(wrapper.text()).toContain("当前不会展示半成品规则");
    expect(reviewRequests).toBe(0);
    await vi.advanceTimersByTimeAsync(2000);
    await flushPromises();
    expect(wrapper.text()).toContain("已完成 4 / 64 批");
    expect(wrapper.text()).toContain("48 / 764");
    expect(wrapper.text()).toContain("2 分 10 秒");
    wrapper.unmount();
  });

  it("shows retryable infrastructure failure with recovery metadata", async () => {
    vi.useFakeTimers();
    const infrastructureBatch = {
      ...batchPayload({
        batchId: "batch-infrastructure",
        status: "EXTRACTING",
        schoolName: "长沙理工大学",
      }),
      completedBatchCount: 7,
      totalBatchCount: 64,
      processedUnitCount: 84,
      totalUnitCount: 764,
      elapsedSeconds: 90,
      progressState: "INFRASTRUCTURE_FAILURE",
      recoveryCount: 1,
      retryable: true,
      lastFailureCode: "RULE_MODEL_UNAVAILABLE",
      contentFailureCount: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          const status = new URL(
            url,
            "http://localhost",
          ).searchParams.get("status");
          return jsonResponse({
            batches:
              status === "EXTRACTING"
                ? [infrastructureBatch]
                : [],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-infrastructure"
        ) {
          return jsonResponse({
            batch: infrastructureBatch,
            candidates: [],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    expect(wrapper.text()).toContain("抽取暂时中断，可继续重试");
    expect(wrapper.text()).toContain(
      "基础设施暂时不可用，批次仍保持抽取中",
    );
    expect(wrapper.text()).toContain("可继续重试");
    expect(wrapper.text()).toContain("模型服务暂时不可用");
    expect(wrapper.text()).toContain("恢复次数");
    expect(wrapper.text()).toContain("1");
    wrapper.unmount();
  });

  it("shows content-level failures after an extraction batch completes", async () => {
    const contentFailureBatch = {
      ...batchPayload({
        batchId: "batch-content-failure",
        status: "REVIEW_READY",
        schoolName: "长沙理工大学",
      }),
      completedBatchCount: 64,
      totalBatchCount: 64,
      processedUnitCount: 764,
      totalUnitCount: 764,
      elapsedSeconds: 654,
      progressState: "CONTENT_FAILURE",
      recoveryCount: 4,
      retryable: false,
      lastFailureCode: "RULE_MODEL_SCHEMA_REJECTED",
      contentFailureCount: 2,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches:
              url.searchParams.get("status") === "REVIEW_READY"
                ? [contentFailureBatch]
                : [],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/rule-extraction-batches/batch-content-failure"
        ) {
          return jsonResponse({
            batch: contentFailureBatch,
            candidates: [],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-content-failure"
        ) {
          return jsonResponse(reviewPayload());
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    expect(wrapper.text()).toContain("抽取完成，但有内容级失败");
    expect(wrapper.text()).toContain(
      "已有 2 个来源单元形成内容级失败",
    );
    expect(wrapper.text()).toContain("内容级失败已经进入覆盖账本");
    expect(wrapper.text()).not.toContain("正在抽取");
    wrapper.unmount();
  });

  it("reviews eligibility advisories without treating them as rules", async () => {
    const payload = eligibilityAdvisoryReviewPayload();
    let submitted: Record<string, unknown> = {};
    let reviewLoads = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/advisories/advisory-1:review"
        ) {
          submitted = JSON.parse(String(init?.body ?? "{}"));
          const reviewNote =
            String(submitted.review_note ?? "").trim() ||
            approvedAdvisoryReviewNote;
          payload.advisories[0].review_status = "APPROVED";
          payload.advisories[0].review_note = reviewNote;
          return jsonResponse({
            advisory_id: "advisory-1",
            review_status: "APPROVED",
            reviewed_by: "reviewer",
            reviewed_at: "2026-12-12T10:05:00Z",
            review_note: reviewNote,
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          reviewLoads += 1;
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const panel = wrapper.get(".charter-advisory-panel");
    const rulesPanel = wrapper.get(".charter-rules-panel");
    expect(rulesPanel.find("#charter-advisories").exists()).toBe(true);
    expect(
      wrapper.find(".charter-review-columns > .charter-advisory-panel").exists(),
    ).toBe(false);
    const advisoryJump = wrapper.get(
      '.charter-rule-set-summary a[href="#charter-advisories"]',
    );
    expect(advisoryJump.text()).toContain("资格风险提醒");
    expect(advisoryJump.text()).toContain("1 条");
    expect(panel.text()).toContain("色盲、色弱");
    expect(panel.text()).toContain("适用范围：农学、园艺");
    expect(panel.text()).toContain("不参与资格判定");
    expect(panel.text()).toContain("政策依据");
    expect(panel.text()).toContain("教学〔2003〕3号");
    expect(panel.text()).not.toContain("article-1");
    expect(panel.text()).toContain("一、患有下列疾病者");
    expect(
      panel
        .findAll("a")
        .some(
          (link) =>
            link.text() === "查看官方全文" &&
            link.attributes("href") ===
              "https://yz.chsi.com.cn/example",
        ),
    ).toBe(true);
    const sourceClause = wrapper
      .findAll(".charter-clause.source-unit")
      .find((clause) => clause.text().includes("外语语种"))!;
    const scrollSpy = vi.fn();
    wrapper.get(".charter-source-panel").element.scrollTo = scrollSpy;
    await panel.get(".advisory-locate-button").trigger("click");
    expect(scrollSpy).toHaveBeenCalledWith(
      expect.objectContaining({ behavior: "smooth" }),
    );
    expect(sourceClause.classes()).toContain("advisory-target");
    expect(wrapper.findAll(".charter-clause.advisory-target")).toHaveLength(
      2,
    );
    const confirmButton = panel
      .findAll("button")
      .find((button) => button.text() === "确认提醒")!;
    const rejectButton = panel
      .findAll("button")
      .find((button) => button.text() === "标记错误")!;
    expect(confirmButton.classes()).toContain(
      "advisory-confirm-button",
    );
    expect(rejectButton.classes()).toContain(
      "advisory-reject-button",
    );
    await confirmButton.trigger("click");
    let modal = wrapper.get(".advisory-review-dialog");
    const close = modal.get("header .advisory-review-close");
    expect(close.attributes("aria-label")).toBe("关闭审核弹窗");
    expect(modal.find(".advisory-review-note").exists()).toBe(false);
    expect(modal.text()).toContain(
      "无需填写审核说明",
    );
    await modal.get(".advisory-review-close").trigger("click");
    expect(wrapper.find(".advisory-review-dialog").exists()).toBe(false);
    await rejectButton.trigger("click");
    modal = wrapper.get(".advisory-review-dialog");
    expect(modal.text()).toContain("标记这条提醒为错误？");
    const rejectSubmit = modal
      .findAll("button")
      .find((button) => button.text() === "确认标记错误")!;
    expect(rejectSubmit.classes()).toContain("is-reject");
    const note = modal.get(".advisory-review-note textarea");
    expect(note.attributes("maxlength")).toBe("500");
    expect(modal.get(".advisory-review-note").text()).toContain(
      "0 / 500",
    );
    await modal.get(".advisory-review-close").trigger("click");
    await confirmButton.trigger("click");
    modal = wrapper.get(".advisory-review-dialog");
    await modal
      .findAll("button")
      .find((button) => button.text() === "确认提醒")!
      .trigger("click");
    await flushPromises();

    expect(submitted).toMatchObject({
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      decision: "APPROVED",
      review_note: "",
    });
    expect(wrapper.find(".advisory-review-dialog").exists()).toBe(false);
    const result = wrapper.get(".advisory-result-dialog");
    expect(result.get("h2").text()).toBe("资格风险提醒已确认");
    expect(result.text()).toContain("审核结果已保存");
    expect(reviewLoads).toBe(2);
    vi.useFakeTimers();
    await result
      .findAll("button")
      .find((button) => button.text() === "知道了")!
      .trigger("click");
    await vi.advanceTimersByTimeAsync(350);
    await flushPromises();
    expect(wrapper.find(".advisory-result-dialog").exists()).toBe(false);
    expect(reviewLoads).toBe(2);
    expect(wrapper.get(".charter-advisory-card").attributes("data-status")).toBe(
      "approved",
    );
    expect(wrapper.get(".charter-advisory-card").text()).toContain("已确认");
    expect(wrapper.get(".charter-advisory-card").text()).not.toContain(
      "审核说明：",
    );
    wrapper.unmount();
  });

  it("shows global health prerequisites in an independent review panel", async () => {
    const payload = globalHealthPrerequisiteReviewPayload();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname === "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const panel = wrapper.get("#charter-global-health-prerequisites");
    expect(panel.text()).toContain("全局健康前置条款");
    expect(panel.text()).toContain("学校原文证据");
    expect(panel.text()).toContain("严重心脏病");
    expect(panel.text()).toContain("普通高等学校招生体检工作指导意见");
    expect(panel.text()).toContain("教学〔2003〕3号");
    expect(panel.text()).toContain("第一条第1项");
    expect(panel.text()).toContain("已精确核验");
    expect(panel.text()).not.toContain("article-1");
    expect(panel.text()).not.toContain("提交数据治理");
    expect(panel.text()).not.toContain("忽略提醒");
    expect(panel.text()).not.toContain("标记错误");
    expect(
      wrapper
        .get('a[href="#charter-global-health-prerequisites"]')
        .text(),
    ).toContain("全局健康前置");
    expect(wrapper.find("#charter-advisories").exists()).toBe(false);
    expect(wrapper.find(".charter-rule-list").text()).not.toContain(
      "严重心脏病",
    );
    wrapper.unmount();
  });

  it("reviews merged school-specific global health prerequisites with an audit rationale", async () => {
    const payload = globalHealthPrerequisiteReviewPayload() as any;
    const prerequisite = payload.global_health_prerequisites[0];
    prerequisite.source_unit_ids = [
      "rsu_globalhealth0000000001",
      "rsu_globalhealth0000000002",
    ];
    prerequisite.evidence.push({
      ...prerequisite.evidence[0],
      evidence_id: "global-health-evidence-2",
      source_unit_id: "rsu_globalhealth0000000002",
      quote: "2、本校自行认定的其他严重疾病。",
      start_offset: 0,
      end_offset: 17,
    });
    prerequisite.review_status = "PENDING_REVIEW";
    prerequisite.scope_kind = "SCHOOL_SPECIFIC";
    prerequisite.match_method = "UNRESOLVED";
    prerequisite.match_error_code =
      "GLOBAL_HEALTH_POLICY_SCHOOL_SPECIFIC";
    prerequisite.match_error_message =
      "学校条款在共享政策范围之外增加了自定义疾病，需要人工复核。";
    prerequisite.dependency_status = "CURRENT";
    let submitted: Record<string, unknown> = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/global-health-prerequisites/" +
            "00000000-0000-0000-0000-000000000110:review"
        ) {
          submitted = JSON.parse(String(init?.body ?? "{}"));
          prerequisite.review_status = "APPROVED_SCHOOL_SPECIFIC";
          prerequisite.review_rationale = String(
            submitted.rationale ?? "",
          );
          return jsonResponse({
            prerequisite_id: prerequisite.prerequisite_id,
            review_status: "APPROVED_SCHOOL_SPECIFIC",
            scope_kind: "SCHOOL_SPECIFIC",
            reviewed_by: "reviewer",
            reviewed_at: "2026-12-21T10:00:00Z",
            review_rationale: prerequisite.review_rationale,
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const panel = wrapper.get("#charter-global-health-prerequisites");
    expect(panel.text()).toContain("合并 2 个来源单元");
    expect(panel.text()).toContain("2、本校自行认定的其他严重疾病");
    const reviewButton = panel
      .findAll("button")
      .find((button) => button.text().includes("按学校范围通过"));
    expect(reviewButton).toBeTruthy();
    await reviewButton!.trigger("click");
    await flushPromises();

    const dialog = wrapper.get('[role="dialog"]');
    expect(dialog.text()).toContain("学校级健康前置条款");
    await dialog.get("textarea").setValue(
      "学校自定义疾病仅作为本校健康前置，不加入全国统一基线。",
    );
    await dialog
      .findAll("button")
      .find((button) => button.text().includes("确认学校级结论"))!
      .trigger("click");
    await flushPromises();

    expect(submitted).toEqual({
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      decision: "APPROVED_SCHOOL_SPECIFIC",
      rationale:
        "学校自定义疾病仅作为本校健康前置，不加入全国统一基线。",
      idempotency_key: expect.any(String),
    });
    expect(panel.text()).toContain("已批准为学校级条款");
    expect(panel.text()).toContain(
      "学校自定义疾病仅作为本校健康前置，不加入全国统一基线。",
    );
    wrapper.unmount();
  });

  it("marks a stale shared policy revision as requiring revalidation", async () => {
    const payload = globalHealthPrerequisiteReviewPayload() as any;
    const prerequisite = payload.global_health_prerequisites[0];
    prerequisite.dependency_status = "STALE";
    prerequisite.revision_status = "SUPERSEDED";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const panel = wrapper.get("#charter-global-health-prerequisites");
    expect(panel.text()).toContain("1 条待复核");
    expect(panel.text()).toContain("依赖已经失效");
    expect(panel.text()).toContain("新发布前必须重新核验");
    expect(panel.text()).not.toContain("全部已处理");
    wrapper.unmount();
  });

  it("keeps charter attachments separate from numbered articles", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    const article =
      "第三十一条 学校招生联系方式\n通信地址：湖南省湘潭市湘潭大学。";
    const attachment =
      "附件2：\n" +
      "二、患有下列疾病者，学校以下专业可不予录取\n" +
      "1.轻度色觉异常（俗称色弱）不能录取的专业：化学、应用化学。\n" +
      "2.色觉异常Ⅱ度（俗称色盲）不能录取的专业：动画。\n" +
      "3.不能准确识别颜色者不能录取的专业：会计学。";
    payload.full_text = `第七章 联系方式\n${article}\n${attachment}`;
    const articleStart = payload.full_text.indexOf(article);
    const attachmentStart = payload.full_text.indexOf(attachment);
    const unit = (
      unitID: string,
      groupID: string,
      start: number,
      text: string,
      disposition: string,
    ) => ({
      unit_id: unitID,
      clause_group_id: groupID,
      source_section:
        disposition === "RULE"
          ? "第七章 联系方式 > 湘潭大学2025年普通本科招生专业一览表"
          : "第七章 联系方式 > 第三十一条 学校招生联系方式",
      start,
      end: start + text.length,
      text,
      text_sha256: "a".repeat(64),
      unit_type: "ARTICLE",
      unit_role: "BODY",
      hard_cue: disposition === "RULE",
      hard_cue_kinds:
        disposition === "RULE" ? ["PROHIBITION", "PHYSICAL_EXAM"] : [],
      disposition,
      candidate_ids: [],
    });
    payload.source_units = [
      unit(
        "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        articleStart,
        article,
        "NOT_RELEVANT",
      ),
      unit(
        "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
        attachmentStart,
        attachment,
        "RULE",
      ),
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const clauseLabels = wrapper
      .findAll(".charter-clause .clause-label")
      .map((label) => label.text());
    expect(
      clauseLabels.filter((label) => label.includes("普通本科招生专业一览表")),
    ).toHaveLength(0);
    expect(
      clauseLabels.filter((label) => label === "附件2"),
    ).toHaveLength(1);
    const articleClause = wrapper
      .findAll(".charter-clause")
      .find(
        (clause) =>
          clause.get(".clause-label").text() === "第三十一条",
      )!;
    expect(articleClause.text()).toContain("通信地址");
    expect(articleClause.text()).not.toContain("俗称色弱");
    const attachmentClause = wrapper
      .findAll(".charter-clause")
      .find(
        (clause) => clause.get(".clause-label").text() === "附件2",
      )!;
    expect(attachmentClause.text()).toContain("俗称色弱");
    expect(attachmentClause.text()).toContain("不能准确识别颜色");
    wrapper.unmount();
  });

  it("opens the next advisory review after confirming another reminder", async () => {
    const payload = eligibilityAdvisoryReviewPayload() as any;
    const second = structuredClone(payload.advisories[0]);
    second.advisory_id = "advisory-2";
    second.advisory_key = "advisory_bbbbbbbbbbbbbbbbbbbbbbbb";
    second.condition_text = "乙型肝炎表面抗原携带者";
    second.message = "请谨慎填报。";
    payload.advisories.push(second);
    const reviewed: string[] = [];
    let reviewLoads = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        const reviewMatch = url.pathname.match(
          /\/advisories\/([^/:]+):review$/,
        );
        if (reviewMatch) {
          const advisoryID = reviewMatch[1];
          reviewed.push(advisoryID);
          const advisory = payload.advisories.find(
            (item: { advisory_id: string }) =>
              item.advisory_id === advisoryID,
          );
          advisory.review_status = "APPROVED";
          advisory.review_note = approvedAdvisoryReviewNote;
          return jsonResponse({
            advisory_id: advisoryID,
            review_status: "APPROVED",
            reviewed_by: "reviewer",
            reviewed_at: "2026-12-13T10:05:00Z",
            review_note: approvedAdvisoryReviewNote,
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          reviewLoads += 1;
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const confirmButtons = () =>
      wrapper
        .get(".charter-advisory-panel")
        .findAll("button")
        .filter((button) => button.text() === "确认提醒");

    await confirmButtons()[0].trigger("click");
    let dialog = wrapper.get(".advisory-review-dialog");
    await dialog
      .findAll("button")
      .find((button) => button.text() === "确认提醒")!
      .trigger("click");
    await flushPromises();
    vi.useFakeTimers();
    await wrapper
      .get(".advisory-result-dialog")
      .findAll("button")
      .find((button) => button.text() === "知道了")!
      .trigger("click");
    expect(reviewLoads).toBe(2);

    await confirmButtons()[1].trigger("click");
    await vi.advanceTimersByTimeAsync(350);
    expect(reviewLoads).toBe(2);
    dialog = wrapper.get(".advisory-review-dialog");
    expect(dialog.text()).toContain("乙型肝炎表面抗原携带者");
    await dialog
      .findAll("button")
      .find((button) => button.text() === "确认提醒")!
      .trigger("click");
    await flushPromises();

    expect(reviewed).toEqual(["advisory-1", "advisory-2"]);
    wrapper.unmount();
  });

  it("restores advisory review controls when the review request times out", async () => {
    const payload = eligibilityAdvisoryReviewPayload();
    let reviewAttempt = 0;
    const reviewKeys: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return Promise.resolve(jsonResponse({ roles: ["RULE_REVIEWER"] }));
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return Promise.resolve(
            jsonResponse({
              batches: [
                batchPayload({
                  batchId: "batch-1",
                  status: "REVIEW_READY",
                }),
              ],
            }),
          );
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return Promise.resolve(jsonResponse({ provinces: ["湖南"] }));
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return Promise.resolve(jsonResponse({ rule_set: null }));
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/advisories/advisory-1:review"
        ) {
          reviewAttempt += 1;
          const submitted = JSON.parse(String(init?.body ?? "{}"));
          reviewKeys.push(submitted.idempotency_key);
          payload.advisories[0].review_status = "APPROVED";
          payload.advisories[0].review_note = submitted.review_note;
          return new Promise<Response>((_resolve, reject) => {
            init?.signal?.addEventListener("abort", () => {
              reject(
                new DOMException("The operation was aborted.", "AbortError"),
              );
            });
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return Promise.resolve(jsonResponse(payload));
        }
        return Promise.reject(new Error(`unexpected request: ${url}`));
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const panel = wrapper.get(".charter-advisory-panel");
    await panel
      .findAll("button")
      .find((button) => button.text() === "确认提醒")!
      .trigger("click");
    const modal = wrapper.get(".advisory-review-dialog");

    vi.useFakeTimers();
    await modal
      .findAll("button")
      .find((button) => button.text() === "确认提醒")!
      .trigger("click");
    expect(modal.text()).toContain("正在提交");

    await vi.advanceTimersByTimeAsync(15_000);
    await flushPromises();

    expect(reviewKeys).toHaveLength(1);
    expect(wrapper.find(".advisory-review-dialog").exists()).toBe(false);
    const result = wrapper.get(".advisory-result-dialog");
    expect(result.get("h2").text()).toBe("资格风险提醒已确认");
    expect(result.text()).toContain("审核结果已保存");
    await result
      .findAll("button")
      .find((button) => button.text() === "知道了")!
      .trigger("click");
    wrapper.unmount();
  });

  it("blocks advisory approval when its external policy clause is unresolved", async () => {
    const payload = reviewPayload() as any;
    payload.readiness.legacy = false;
    payload.readiness.can_complete_review = false;
    payload.readiness.blockers = [
      {
        code: "ADVISORY_REVIEW_PENDING",
        message: "资格风险提醒尚未完成审核，不能完成抽取审核。",
        stage: "REVIEW_COMPLETION",
        severity: "BLOCKER",
        candidate_id: "",
        source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
      },
    ];
    payload.advisories = [
      {
        advisory_id: "advisory-policy-missing",
        advisory_key: "advisory_bbbbbbbbbbbbbbbbbbbbbbbb",
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        kind: "HEALTH",
        condition_text:
          "考生患有《指导意见》第八条中列出的疾病。",
        message: "请谨慎填报。",
        severity: "CAUTION",
        scope_basis: "POLICY_SCOPED",
        major_names: [],
        audience_field: "",
        audience_values: [],
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        review_note: "",
        content_sha256: "a".repeat(64),
        evidence: [],
        policy_references: [],
        policy_reference_error_code: "POLICY_CLAUSE_MISSING",
        policy_reference_error:
          "该提醒引用的政策条款尚未收录或不唯一，需补充政策资料。",
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/advisories/advisory-policy-missing:review"
        ) {
          const submitted = JSON.parse(String(init?.body ?? "{}"));
          payload.advisories[0].review_status = submitted.decision;
          payload.advisories[0].review_note = submitted.review_note;
          payload.readiness.can_complete_review = true;
          payload.readiness.blockers = [];
          return jsonResponse({
            advisory_id: "advisory-policy-missing",
            review_status: submitted.decision,
            reviewed_by: "reviewer",
            reviewed_at: "2026-12-13T11:00:00Z",
            review_note: submitted.review_note,
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const panel = wrapper.get(".charter-advisory-panel");
    expect(panel.text()).toContain(
      "适用范围：按相关政策条款核对拟报专业",
    );
    expect(panel.text()).toContain("政策条款尚未收录");
    expect(panel.text()).toContain("请联系数据治理补充政策资料");
    const approve = panel
      .findAll("button")
      .find((button) => button.text() === "提交数据治理");
    expect(approve).toBeTruthy();
    expect(approve!.attributes("disabled")).toBeUndefined();
    const reject = panel
      .findAll("button")
      .find((button) => button.text() === "标记错误");
    expect(reject?.attributes("disabled")).toBeDefined();
    const ignore = panel
      .findAll("button")
      .find((button) => button.text() === "忽略提醒");
    expect(ignore).toBeTruthy();
    expect(ignore!.attributes("disabled")).toBeUndefined();
    await ignore!.trigger("click");
    const dialog = wrapper.get(".advisory-review-dialog");
    expect(dialog.get("h2").text()).toBe("忽略这条提醒？");
    await dialog
      .findAll("button")
      .find((button) => button.text() === "确认忽略提醒")!
      .trigger("click");
    expect(dialog.text()).toContain("请填写审核说明");
    await dialog.get("textarea").setValue(
      "本次不发布该提醒，但保留原文和审核记录。",
    );
    await dialog
      .findAll("button")
      .find((button) => button.text() === "确认忽略提醒")!
      .trigger("click");
    await flushPromises();
    expect(wrapper.get(".advisory-result-dialog h2").text()).toBe(
      "资格风险提醒已忽略",
    );
    expect(wrapper.find(".charter-next-step").text()).toContain(
      "选择适用省份并确认审核",
    );
    expect(
      wrapper
        .findAll("button")
        .some((button) => button.text() === "完成抽取审核"),
    ).toBe(false);
    await wrapper
      .get(".advisory-result-dialog")
      .findAll("button")
      .find((button) => button.text() === "知道了")!
      .trigger("click");
    await flushPromises();
    expect(wrapper.find(".charter-next-step").text()).toContain(
      "选择适用省份并确认审核",
    );
    wrapper.unmount();
  });

  it("creates and processes advisory resolution cases", async () => {
    const payload = eligibilityAdvisoryReviewPayload() as any;
    payload.advisories[0].policy_reference_error_code =
      "POLICY_REFERENCE_REQUIRED";
    payload.advisories[0].policy_reference_error =
      "该提醒引用的政策条款尚未收录。";
    payload.resolution_cases = [
      {
        case_id: "case-1",
        batch_id: "batch-1",
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        case_kind: "POLICY_GOVERNANCE",
        status: "OPEN",
        reason_code: "POLICY_REFERENCE_MISSING_OR_AMBIGUOUS",
        rationale: "需要补充政策条款。",
        advisory_ids: ["advisory-1"],
        source_unit_ids: ["rsu_aaaaaaaaaaaaaaaaaaaaaaaa"],
        dependency_sha256: "a".repeat(64),
        created_by: "reviewer",
        created_at: "2026-12-13T10:00:00Z",
        updated_at: "2026-12-13T10:00:00Z",
        events: [],
      },
    ];
    let created: Record<string, unknown> = {};
    let transitioned: Record<string, unknown> = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["RULE_REVIEWER", "DATA_GOVERNANCE"],
          });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/advisory-resolution-cases/case-1:transition"
        ) {
          transitioned = JSON.parse(String(init?.body ?? "{}"));
          const currentCase = payload.resolution_cases[0];
          payload.resolution_cases = [];
          return jsonResponse({
            ...currentCase,
            status: "IN_PROGRESS",
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/advisories/advisory-1/resolution-cases"
        ) {
          created = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...payload.resolution_cases[0],
            case_id: "case-2",
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const start = wrapper
      .findAll("button")
      .find((button) => button.text() === "开始处理")!;
    await start.trigger("click");
    let dialog = wrapper.get(".advisory-resolution-dialog");
    await dialog
      .findAll("button")
      .find((button) => button.text() === "确认提交")!
      .trigger("click");
    await flushPromises();
    expect(transitioned).toMatchObject({
      action: "START",
      expected_dependency_sha256: "a".repeat(64),
    });

    const createCaseButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "提交数据治理")!;
    await createCaseButton.trigger("click");
    dialog = wrapper.get(".advisory-resolution-dialog");
    await dialog
      .get(".advisory-review-note textarea")
      .setValue("请补充《指导意见》第一条。");
    await dialog
      .findAll("button")
      .find((button) => button.text() === "确认提交")!
      .trigger("click");
    await flushPromises();
    expect(created).toMatchObject({
      case_kind: "POLICY_GOVERNANCE",
      reason_code: "POLICY_REFERENCE_MISSING_OR_AMBIGUOUS",
      rationale: "请补充《指导意见》第一条。",
    });
    wrapper.unmount();
  });

  it("reclassifies an approved unbound broad advisory as ignored", async () => {
    const payload = eligibilityAdvisoryReviewPayload() as any;
    payload.advisories[0].review_status = "APPROVED";
    payload.advisories[0].major_names = ["医学类专业"];
    payload.advisories[0].reviewed_by = "reviewer";
    payload.advisories[0].reviewed_at = "2026-12-24T23:38:00+08:00";
    payload.advisories[0].review_note =
      "审核员已确认提醒条件、专业范围及政策依据与当前审核快照一致。";
    payload.resolution_cases = [
      {
        case_id: "case-plan-binding",
        batch_id: "batch-1",
        doc_id: "charter:00000000-0000-0000-0000-000000000001",
        case_kind: "PLAN_BINDING_RESOLUTION",
        status: "OPEN",
        reason_code: "PLAN_BINDING_UNRESOLVED",
        rationale: "医学类目前没有办法映射，需要补充映射关系",
        advisory_ids: ["advisory-1"],
        source_unit_ids: ["rsu_aaaaaaaaaaaaaaaaaaaaaaaa"],
        dependency_sha256: "a".repeat(64),
        created_by: "reviewer",
        created_at: "2026-12-24T23:39:59+08:00",
        updated_at: "2026-12-24T23:39:59+08:00",
        events: [],
      },
    ];
    payload.readiness.can_complete_review = false;
    payload.readiness.blockers = [
      {
        code: "ADVISORY_BINDING_UNRESOLVED",
        message:
          "资格风险提醒“医学类专业”是宽泛专业类别，无法唯一绑定当前招生计划专业，请确认适用范围或忽略该提醒。",
        stage: "REVIEW_COMPLETION",
        severity: "BLOCKER",
        candidate_id: "",
        source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
      },
      {
        code: "ADVISORY_RESOLUTION_INCOMPLETE",
        message: "仍有资格提醒处置事项未完成或尚未复核。",
        stage: "REVIEW_COMPLETION",
        severity: "BLOCKER",
        candidate_id: "",
        source_unit_id: "",
      },
    ];
    let reviewed: Record<string, unknown> = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1/advisories/advisory-1:review"
        ) {
          reviewed = JSON.parse(String(init?.body ?? "{}"));
          payload.advisories[0].review_status = "IGNORED";
          payload.advisories[0].review_note =
            reviewed.review_note ?? "";
          payload.resolution_cases = [];
          payload.readiness.can_complete_review = true;
          payload.readiness.blockers = [];
          return jsonResponse({
            advisory_id: "advisory-1",
            review_status: "IGNORED",
            reviewed_by: "reviewer",
            reviewed_at: "2026-12-24T23:42:00+08:00",
            review_note: reviewed.review_note,
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const panel = wrapper.get(".charter-advisory-panel");
    const reclassify = panel
      .findAll("button")
      .find((button) => button.text() === "改为忽略提醒");
    expect(reclassify).toBeTruthy();
    expect(reclassify!.attributes("disabled")).toBeUndefined();
    await reclassify!.trigger("click");

    const dialog = wrapper.get(".advisory-review-dialog");
    expect(dialog.get("h2").text()).toBe("改为忽略这条提醒？");
    await dialog.get("textarea").setValue(
      "医学类是大类表述，无法精确映射当前招生计划，按非阻断提醒忽略。",
    );
    const submit = dialog
      .findAll("button")
      .find((button) => button.text() === "确认改为忽略")!;
    expect(submit).toBeTruthy();
    await submit.trigger("click");
    await flushPromises();

    expect(reviewed).toMatchObject({
      decision: "IGNORED",
      review_note:
        "医学类是大类表述，无法精确映射当前招生计划，按非阻断提醒忽略。",
    });
    expect(wrapper.get(".advisory-result-dialog h2").text()).toBe(
      "资格风险提醒已忽略",
    );
    expect(wrapper.find(".advisory-resolution-card").exists()).toBe(false);
    wrapper.unmount();
  });

  it("opens the batch and document requested by the materials page", async () => {
    history.replaceState(
      {},
      "",
      "/admin/charter-rule-review.html?batch_id=batch-2&doc_id=" +
        encodeURIComponent(
          "charter:00000000-0000-0000-0000-000000000002",
        ),
    );
    const target = reviewPayload() as any;
    target.batch.batch_id = "batch-2";
    target.batch.release_id = "release-2";
    target.documents[0].doc_id =
      "charter:00000000-0000-0000-0000-000000000002";
    target.documents[0].title = "目标大学2025年招生章程";
    target.documents[0].university_name = "目标大学";
    target.selected_document = target.documents[0];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
                createdAt: "2026-12-03T10:00:00Z",
                schoolName: "其他大学",
              }),
              batchPayload({
                batchId: "batch-2",
                status: "REVIEW_READY",
                createdAt: "2026-12-03T09:00:00Z",
                schoolName: "目标大学",
                releaseId: "release-2",
                sourceSnapshotSha256: "b".repeat(64),
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-2") {
          return jsonResponse(target);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.text()).toContain("目标大学2025年招生章程");
    expect(wrapper.get("select").element.value).toBe("batch-2");
    expect(wrapper.find(".charter-rule-review-shell").text()).not.toContain(
      "其他大学2025年招生章程",
    );
    wrapper.unmount();
  });

  it("switches from Hunan University of Science and Technology to Changsha University of Science and Technology", async () => {
    history.replaceState({}, "", "/admin/charter-rule-review.html");
    const hunan = reviewPayload() as any;
    hunan.batch.batch_id = "batch-hnust";
    hunan.batch.release_id = "release-hnust";
    hunan.documents[0].doc_id = "charter:hnust";
    hunan.documents[0].title = "湖南科技大学2025年普通本科招生章程";
    hunan.documents[0].university_name = "湖南科技大学";
    hunan.selected_document = hunan.documents[0];
    const changsha = structuredClone(hunan);
    changsha.batch.batch_id = "batch-csust";
    changsha.batch.release_id = "release-csust";
    changsha.documents[0].doc_id = "charter:csust";
    changsha.documents[0].title = "长沙理工大学2025年普通本科招生章程";
    changsha.documents[0].university_name = "长沙理工大学";
    changsha.selected_document = changsha.documents[0];

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-hnust",
                status: "REVIEW_READY",
                createdAt: "2026-12-14T10:00:00Z",
                schoolName: "湖南科技大学",
                releaseId: "release-hnust",
                sourceSnapshotSha256: "a".repeat(64),
              }),
              batchPayload({
                batchId: "batch-csust",
                status: "REVIEW_READY",
                createdAt: "2026-12-13T10:00:00Z",
                schoolName: "长沙理工大学",
                releaseId: "release-csust",
                sourceSnapshotSha256: "b".repeat(64),
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-hnust"
        ) {
          return jsonResponse(hunan);
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-csust"
        ) {
          return jsonResponse(changsha);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    expect(wrapper.text()).toContain("湖南科技大学2025年普通本科招生章程");

    await wrapper.get(".charter-review-picker select").setValue("batch-csust");
    await flushPromises();

    expect(
      (wrapper.get(".charter-review-picker select")
        .element as HTMLSelectElement).value,
    ).toBe("batch-csust");
    expect(wrapper.text()).toContain("长沙理工大学2025年普通本科招生章程");
    expect(wrapper.text()).not.toContain(
      "湖南科技大学2025年普通本科招生章程",
    );
    wrapper.unmount();
  });

  it("keeps Changsha selected when the earlier Hunan University of Science and Technology request finishes late", async () => {
    history.replaceState({}, "", "/admin/charter-rule-review.html");
    const hunan = reviewPayload() as any;
    hunan.batch.batch_id = "batch-hnust";
    hunan.batch.release_id = "release-hnust";
    hunan.documents[0].doc_id = "charter:hnust";
    hunan.documents[0].title = "湖南科技大学2025年普通本科招生章程";
    hunan.documents[0].university_name = "湖南科技大学";
    hunan.selected_document = hunan.documents[0];
    const changsha = structuredClone(hunan);
    changsha.batch.batch_id = "batch-csust";
    changsha.batch.release_id = "release-csust";
    changsha.documents[0].doc_id = "charter:csust";
    changsha.documents[0].title = "长沙理工大学2025年普通本科招生章程";
    changsha.documents[0].university_name = "长沙理工大学";
    changsha.selected_document = changsha.documents[0];
    let resolveHunan: ((response: Response) => void) | null = null;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-hnust",
                status: "REVIEW_READY",
                createdAt: "2026-12-14T10:00:00Z",
                schoolName: "湖南科技大学",
                releaseId: "release-hnust",
                sourceSnapshotSha256: "a".repeat(64),
              }),
              batchPayload({
                batchId: "batch-csust",
                status: "REVIEW_READY",
                createdAt: "2026-12-13T10:00:00Z",
                schoolName: "长沙理工大学",
                releaseId: "release-csust",
                sourceSnapshotSha256: "b".repeat(64),
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-hnust"
        ) {
          return new Promise<Response>((resolve) => {
            resolveHunan = resolve;
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-csust"
        ) {
          return jsonResponse(changsha);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    expect(resolveHunan).toBeTruthy();

    await wrapper.get(".charter-review-picker select").setValue("batch-csust");
    await flushPromises();
    expect(wrapper.text()).toContain("长沙理工大学2025年普通本科招生章程");

    resolveHunan!(jsonResponse(hunan));
    await flushPromises();

    expect(
      (wrapper.get(".charter-review-picker select")
        .element as HTMLSelectElement).value,
    ).toBe("batch-csust");
    expect(wrapper.text()).toContain("长沙理工大学2025年普通本科招生章程");
    expect(wrapper.text()).not.toContain(
      "湖南科技大学2025年普通本科招生章程",
    );
    wrapper.unmount();
  });

  it("switches to a legacy batch whose parse diagnostics are null", async () => {
    history.replaceState({}, "", "/admin/charter-rule-review.html");
    const changsha = reviewPayload() as any;
    changsha.batch.batch_id = "batch-csust";
    changsha.batch.release_id = "release-csust";
    changsha.documents[0].doc_id = "charter:csust";
    changsha.documents[0].title = "长沙理工大学2025年普通本科招生章程";
    changsha.documents[0].university_name = "长沙理工大学";
    changsha.selected_document = changsha.documents[0];
    const hunan = structuredClone(changsha);
    hunan.batch.batch_id = "batch-hnust";
    hunan.batch.release_id = "release-hnust";
    hunan.documents[0].doc_id = "charter:hnust";
    hunan.documents[0].title =
      "湖南科技大学2025年全日制普通本科招生章程";
    hunan.documents[0].university_name = "湖南科技大学";
    hunan.selected_document = hunan.documents[0];
    hunan.parse_quality.diagnostics = null;
    hunan.publication_suspension = null;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-csust",
                status: "REVIEW_READY",
                createdAt: "2026-12-14T10:00:00Z",
                schoolName: "长沙理工大学",
                releaseId: "release-csust",
              }),
              batchPayload({
                batchId: "batch-hnust",
                status: "REVIEW_READY",
                createdAt: "2026-12-13T10:00:00Z",
                schoolName: "湖南科技大学",
                releaseId: "release-hnust",
                sourceSnapshotSha256: "b".repeat(64),
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-csust"
        ) {
          return jsonResponse(changsha);
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-hnust"
        ) {
          return jsonResponse(hunan);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    await wrapper
      .get(".charter-review-picker select")
      .setValue("batch-hnust");
    await flushPromises();

    expect(wrapper.text()).toContain(
      "湖南科技大学2025年全日制普通本科招生章程",
    );
    expect(wrapper.text()).not.toContain(
      "长沙理工大学2025年普通本科招生章程",
    );
    wrapper.unmount();
  });

  it("does not silently open another batch when the requested batch is unavailable", async () => {
    history.replaceState(
      {},
      "",
      "/admin/charter-rule-review.html?batch_id=batch-missing&doc_id=" +
        encodeURIComponent(
          "charter:00000000-0000-0000-0000-000000000002",
        ),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
                schoolName: "其他大学",
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.get("select").element.value).toBe("");
    expect(
      document.body
        .querySelector('[role="alertdialog"]')
        ?.querySelector("#operation-error-message")?.textContent,
    ).toContain("未找到这份章程对应的待审核抽取批次");
    expect(wrapper.text()).not.toContain("其他大学2025年招生章程");
    wrapper.unmount();
  });

  it("combines review sign-off and charter approval in one next-step action", async () => {
    const payload = reviewPayload() as any;
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.readiness.legacy = false;
    payload.readiness.can_complete_review = true;
    payload.readiness.can_approve_rule_set = false;
    payload.readiness.blockers = [
      {
        code: "EXTRACTION_REVIEW_NOT_COMPLETED",
        message: "抽取审核尚未完成具名签署。",
        stage: "RULE_SET_APPROVAL",
        severity: "BLOCKER",
        candidate_id: "",
        source_unit_id: "",
      },
      {
        code: "EVIDENCE_REVIEW_NOT_ATTESTED",
        message: "抽取审核尚未形成当前证据快照的具名签署。",
        stage: "RULE_SET_APPROVAL",
        severity: "BLOCKER",
        candidate_id: "",
        source_unit_id: "",
      },
    ];
    let approved = false;
    let ruleSet: Record<string, unknown> | null = null;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: ruleSet });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/rule-set-1/readiness"
        ) {
          return jsonResponse({
            rule_set_id: "rule-set-1",
            status: "PROJECTING",
            legacy: false,
            publish_ready: false,
            approval_valid: true,
            approval_snapshot_sha256: "f".repeat(64),
            blocking_reasons: ["PROJECTION_IN_PROGRESS"],
            provinces: [],
            view_confirmed: false,
            view_confirmed_by: "",
            view_confirmed_at: null,
          });
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-sets:approve" &&
          init?.method === "POST"
        ) {
          approved = true;
          payload.document_review_status = "COMPLETED";
          payload.review_completed_by = "审核员";
          payload.readiness.blockers = [];
          payload.readiness.can_approve_rule_set = true;
          ruleSet = {
            rule_set_id: "rule-set-1",
            batch_id: "batch-1",
            doc_id: payload.selected_document.doc_id,
            revision: 1,
            status: "PROJECTING",
            selected_provinces: ["湖南"],
            rule_count: 1,
            advisory_count: 0,
            rules_sha256: "e".repeat(64),
            approved_by: "审核员",
            approved_at: "2026-12-13T11:00:00Z",
            error_message: "",
          };
          return jsonResponse(ruleSet);
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-reviews/batch-1:complete"
        ) {
          throw new Error("separate completion should not be called");
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse({
            ...payload,
            readiness: payload.readiness,
          });
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.get(".charter-next-step").text()).toContain(
      "选择适用省份并确认审核",
    );
    expect(
      wrapper
        .findAll("button")
        .some((button) => button.text() === "完成抽取审核"),
    ).toBe(false);
    await wrapper
      .get(".charter-province-option input")
      .trigger("change");
    expect(wrapper.get(".charter-next-step").text()).toContain(
      "确认审核并批准整份章程",
    );
    const action = wrapper.get(
      ".charter-next-step .rule-set-next-step-action",
    );
    await action.trigger("click");
    await flushPromises();

    expect(approved).toBe(true);
    expect(wrapper.text()).toContain(
      "已确认审核并批准整份章程，正在生成所选省份的规则投影",
    );
    expect(wrapper.get(".charter-next-step").text()).toContain(
      "正在生成省份规则投影",
    );
    wrapper.unmount();
  });

  it("uses the next-step workbench to jump to the first blocking rule", async () => {
    const payload = reviewPayload() as any;
    payload.readiness.legacy = false;
    payload.readiness.can_complete_review = false;
    payload.readiness.blockers = [
      {
        code: "RULE_NOT_COMPILABLE",
        message: "待批准硬规则尚未通过确定性编译。",
        stage: "REVIEW_COMPLETION",
        severity: "BLOCKER",
        candidate_id: "candidate-1",
        source_unit_id: "",
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const workbench = wrapper.get(".charter-next-step");
    expect(workbench.text()).toContain("处理剩余审核问题");
    await workbench
      .get(".rule-set-next-step-action")
      .trigger("click");
    await flushPromises();
    expect(wrapper.get("#rule-candidate-1").classes()).toContain("active");
    wrapper.unmount();
  });

  it("moves a successful missing-rule feedback dialog to a success result", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(reviewPayload());
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-reviews/batch-1/feedback" &&
          init?.method === "POST"
        ) {
          return jsonResponse(reviewPayload());
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const missing = wrapper
      .findAll("button")
      .find((button) => button.text() === "反馈漏抽");
    expect(missing).toBeTruthy();
    await missing!.trigger("click");

    const modal = wrapper.get(".charter-feedback-modal");
    await modal.get('input[type="radio"]').setValue();
    const submit = modal
      .findAll("button")
      .find((button) => button.text() === "提交并重新抽取");
    expect(submit).toBeTruthy();
    await submit!.trigger("click");
    await flushPromises();

    expect(modal.get(".feedback-note-field").classes()).toContain(
      "has-error",
    );
    expect(modal.text()).toContain("请选择审核原因，并填写至少一句审核说明");

    await modal
      .get("textarea")
      .setValue("第十三条的选科要求没有形成规则。");
    await submit!.trigger("click");
    await flushPromises();

    const result = wrapper.get(".charter-feedback-result");
    expect(result.attributes("data-status")).toBe("success");
    expect(result.text()).toContain("提交成功");
    expect(result.text()).toContain("已进入重新抽取队列");
    expect(wrapper.find(".charter-feedback-modal textarea").exists()).toBe(
      false,
    );
    wrapper.unmount();
  });

  it("shows related source rows before one readable rule statement", async () => {
    const payload = reviewPayload() as any;
    const candidate = payload.candidates[0];
    candidate.rule_template_semantic = {
      template_id: "rule_template_test",
      applicability_mode: "ALL_PLAN_PROVINCES",
      applicable_provinces: [],
      excluded_provinces: [],
      source_scope_basis: "NAMED_MAJORS",
      source_major_names: ["风景园林", "建筑学", "城乡规划"],
      all_majors_explicit: false,
    };
    candidate.normalized_rule_json = JSON.stringify({
      rule_key: "subject-requirement-physics",
      rule_type: "SUBJECT_REQUIREMENT",
      expression: {
        op: "NOT",
        child: {
          op: "SUBJECT_MATCH",
          subject_req: "首选物理，再选不限",
        },
      },
    });
    candidate.scope_compilation.source_major_names = [
      "不应展示的省份计划专业",
    ];
    candidate.evidence = [
      "| 18 | 风景园林学院 | 风景园林 | 4年 | 5900 | 物理 | 理工 |",
      "| 20 | 风景园林学院 | 建筑学 | 5年 | 5900 | 物理 | 理工 |",
      "| 21 | 风景园林学院 | 城乡规划 | 5年 | 5900 | 物理 | 理工 |",
    ].map((quote, index) => ({
      evidence_id: `ev_${index}`,
      source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
      quote,
      start: 0,
      end: quote.length,
      quote_sha256: "a".repeat(64),
      source_unit_sha256: "b".repeat(64),
      role: "MAJOR_SCOPE",
    }));

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.find(".charter-rule-conditions").exists()).toBe(false);
    expect(wrapper.find(".charter-rule-major-scope").exists()).toBe(false);
    const evidence = wrapper.get(".charter-rule-evidence-disclosure");
    expect(
      evidence.findAll("mark").map((mark) => mark.text()),
    ).toEqual([
      "| 18 | 风景园林学院 | 风景园林 | 4年 | 5900 | 物理 | 理工 |",
      "| 20 | 风景园林学院 | 建筑学 | 5年 | 5900 | 物理 | 理工 |",
      "| 21 | 风景园林学院 | 城乡规划 | 5年 | 5900 | 物理 | 理工 |",
    ]);
    const statement = wrapper.get(".charter-rule-statement");
    expect(statement.get('[data-kind="scope"] p').text()).toBe(
      "仅限风景园林、建筑学、城乡规划专业",
    );
    expect(statement.get('[data-kind="logic"] p').text()).toBe(
      "当考生不满足选考要求“首选物理，再选不限”时，判定为不符合。",
    );
    expect(statement.find('[data-kind="detail"]').exists()).toBe(false);
    expect(statement.text()).not.toContain(
      "不应展示的省份计划专业",
    );
    expect(wrapper.find(".charter-rule-explanation").exists()).toBe(false);
    expect(wrapper.find(".charter-rule-scope-summary").exists()).toBe(false);
    expect(statement.text()).not.toContain("执行范围：");
    expect(wrapper.text()).not.toContain("查看专业映射明细");
    const ruleCard = wrapper.get(".charter-rule-card");
    await wrapper.get(".clause-evidence-disclosure header").trigger("click");
    expect(ruleCard.classes()).not.toContain("active");
    await wrapper.get(".charter-rule-field").trigger("click");
    expect(ruleCard.classes()).not.toContain("active");
    wrapper.unmount();
  });

  it("shows a failure result and preserves the note for retry", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(reviewPayload());
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-reviews/batch-1/feedback" &&
          init?.method === "POST"
        ) {
          return new Response(
            JSON.stringify({ message: "后台暂时不可用，请稍后重试" }),
            {
              status: 503,
              headers: { "Content-Type": "application/json" },
            },
          );
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const missing = wrapper
      .findAll("button")
      .find((button) => button.text() === "反馈漏抽");
    await missing!.trigger("click");
    const modal = wrapper.get(".charter-feedback-modal");
    await modal.get('input[type="radio"]').setValue();
    const note = "第十三条选科要求没有生成规则。";
    await modal.get("textarea").setValue(note);

    expect(modal.get(".feedback-note-field").text()).toContain(
      "说明会绑定当前审核人和规则快照",
    );
    expect(modal.get(".feedback-note-field").text()).toContain(
      `${note.length} / 1000`,
    );

    const submit = modal
      .findAll("button")
      .find((button) => button.text() === "提交并重新抽取");
    await submit!.trigger("click");
    await flushPromises();

    const result = wrapper.get(".charter-feedback-result");
    expect(result.attributes("data-status")).toBe("failure");
    expect(result.text()).toContain("提交失败");
    expect(result.text()).toContain("后台暂时不可用，请稍后重试");
    expect(result.text()).toContain("审核说明仍保留");

    const back = wrapper
      .get(".charter-feedback-modal")
      .findAll("button")
      .find((button) => button.text() === "返回修改");
    expect(back).toBeTruthy();
    await back!.trigger("click");

    expect(wrapper.get(".charter-feedback-modal textarea").element).toHaveProperty(
      "value",
      note,
    );
    wrapper.unmount();
  });

  it("blocks whole-charter approval when hard rules still need review", async () => {
    const payload = reviewPayload();
    payload.readiness.blockers = [
      {
        code: "RULE_NOT_COMPILABLE",
        message: "仍有 1 条硬规则需要人工处理（上海）。",
        stage: "RULE_SET_APPROVAL",
        severity: "BLOCKER",
        candidate_id: "candidate-needs-review",
        source_unit_id: "",
      },
    ];
    payload.batch.candidate_count = 2;
    payload.documents[0].candidate_count = 2;
    payload.selected_document.candidate_count = 2;
    payload.candidates.push({
      candidate_id: "candidate-needs-review",
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      source_section: "第六章 附则 > 第二十四条",
      source_text: "色盲不能录取环境设计专业。",
      clause_classification: "HARD_REQUIREMENT",
      normalized_rule_json:
        '{"scope":{"province":"上海","application_year":2025,"category":"物理类","batch":"本科批","university_id":1}}',
      compile_status: "NEEDS_REVIEW",
      compile_reason: "scope.province is unsupported",
      review_status: "PENDING",
      reviewed_by: "",
      reviewed_at: "",
      created_at: "2026-12-06T20:50:00Z",
      evidence: [],
      evidence_set_sha256: "",
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    expect(wrapper.text()).toContain("请先选择适用省份");
    await wrapper.get(".charter-province-option input").trigger("change");

    expect(wrapper.text()).toContain("暂不能批准整份章程");
    expect(wrapper.text()).toContain("硬规则需要人工处理");
    expect(wrapper.text()).toContain("上海");
    const approve = wrapper
      .findAll("button")
      .find((button) => button.text() === "确认审核并批准整份章程");
    expect(approve?.attributes("disabled")).toBeDefined();
    wrapper.unmount();
  });

  it("collapses normal technical panels and secondary review actions", async () => {
    const payload = reviewPayload() as any;
    payload.parse_quality = {
      ...payload.parse_quality,
      status: "PASS",
      blocking_for_extraction: false,
      blocking_for_completion: false,
      counts: { blocker: 0, warning: 0, info: 0 },
      diagnostics: [],
    };
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v1",
      hard_cue_inventory_version: "hard-cues-v1",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: 3,
      hard_cue_units: 0,
      disposed_units: 3,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 1,
      advisory_units: 0,
      not_relevant_units: 2,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      candidate_count: 1,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    for (const selector of [
      ".charter-parse-quality-panel",
      ".charter-coverage-summary",
      ".charter-rule-set-panel",
    ]) {
      const panel = wrapper.get(selector);
      expect(panel.element.tagName).toBe("DETAILS");
      expect(panel.attributes("open")).toBeUndefined();
    }
    expect(wrapper.find(".admin-page-more-actions").exists()).toBe(true);
    expect(wrapper.text()).not.toContain("规则原文证据");
    expect(wrapper.text()).not.toContain("查看规则结构");
    wrapper.unmount();
  });

  it("renders persisted evidence spans independently across source units", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.source_units = [
      {
        doc_id: payload.selected_document.doc_id,
        unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "第二章 > 第十七条 外语语种",
        start: 0,
        end: 10,
        text: "外语语种要求为英语。",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["LIMITED_ENROLLMENT"],
        disposition: "RULE",
        candidate_ids: ["candidate-1"],
      },
      {
        doc_id: payload.selected_document.doc_id,
        unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        clause_group_id: "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
        source_section: "第二章 > 第十八条 定向就业生",
        start: 11,
        end: 20,
        text: "应届高中毕业考生。",
        text_sha256: "b".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["GRADUATE_STATUS"],
        disposition: "NOT_RELEVANT",
        candidate_ids: ["candidate-1"],
      },
    ];
    payload.candidates[0].evidence = [
      {
        evidence_id: "ev_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        source_unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        quote: "外语语种要求为英语。",
        start: 0,
        end: 10,
        quote_sha256: "c".repeat(64),
        source_unit_sha256: "a".repeat(64),
        role: "CONDITION",
      },
      {
        evidence_id: "ev_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        source_unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        quote: "应届高中毕业考生。",
        start: 0,
        end: 9,
        quote_sha256: "d".repeat(64),
        source_unit_sha256: "b".repeat(64),
        role: "SUPPORT",
      },
    ];
    payload.candidates[0].semantic_rule_id =
      "rsr_aaaaaaaaaaaaaaaaaaaaaaaa";
    payload.candidates[0].merged_candidate_ids = [
      "candidate-1",
      "candidate-duplicate",
    ];
    payload.candidates[0].merged_candidate_count = 2;
    payload.candidates[0].merged_evidence_count = 2;
    payload.candidates[0].semantic_representative = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(
      wrapper.findAll(".charter-clause-text mark").map((mark) => mark.text()),
    ).toEqual(["外语语种要求为英语。", "应届高中毕业考生。"]);
    const excerpts = wrapper.findAll(
      ".charter-rules-panel .clause-evidence-disclosure",
    );
    expect(excerpts).toHaveLength(2);
    expect(excerpts[0].text()).toContain("第十七条");
    expect(excerpts[0].get("mark").text()).toBe("外语语种要求为英语。");
    expect(excerpts[0].text()).not.toContain("限制条件");
    expect(excerpts[1].text()).toContain("第十八条");
    expect(excerpts[1].get("mark").text()).toBe("应届高中毕业考生。");
    expect(excerpts[1].text()).not.toContain("补充依据");
    expect(
      wrapper.find(".charter-rules-panel").text(),
    ).not.toContain("已合并 2 条候选");
    wrapper.unmount();
  });

  it("shows coverage and filters unresolved zero-candidate units", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "STALE";
    payload.source_units = [
      {
        unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "第二章 录取规则 > 第十七条 外语语种",
        start: 40,
        end: 80,
        text: "第十七条 外语语种\n报考英语专业的考生，外语语种要求为英语。",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["LIMITED_ENROLLMENT"],
        disposition: "RULE",
        candidate_ids: ["candidate-1"],
      },
      {
        unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        clause_group_id: "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
        source_section: "第二章 录取规则 > 第十八条 定向就业生",
        start: 81,
        end: 130,
        text:
          "第十八条 定向就业生\n学校只录取填报定向就业专业志愿的应届高中毕业考生。",
        text_sha256: "b".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["SPECIAL_PLAN", "GRADUATE_STATUS"],
        disposition: "",
        candidate_ids: [],
      },
      {
        unit_id: "rsu_cccccccccccccccccccccccc",
        clause_group_id: "rsg_cccccccccccccccccccccccc",
        source_section: "第二章 录取规则 > 第十九条 特殊条件",
        start: 131,
        end: 170,
        text: "第十九条 特殊条件\n婚姻状况须符合特殊要求。",
        text_sha256: "c".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "UNSUPPORTED",
        failure_code: "RULE_MODEL_SCHEMA_REJECTED",
        failure_message:
          "供应商输出不符合已注册 response schema " +
          "[validation_path=$.units[0].required_profile_fields; issue=minItems]",
        attempt_count: 3,
        split_depth: 2,
        candidate_ids: ["candidate-exception"],
      },
    ];
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v1",
      hard_cue_inventory_version: "hard-cues-v1",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: 3,
      hard_cue_units: 2,
      disposed_units: 2,
      unresolved_units: 1,
      unresolved_zero_candidate_units: 1,
      rule_units: 1,
      advisory_units: 0,
      not_relevant_units: 0,
      unsupported_units: 1,
      no_rule_explained_units: 0,
      candidate_count: 2,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-reviews/batch-1/source-units/rsu_cccccccccccccccccccccccc:dispose" &&
          init?.method === "POST"
        ) {
          const unit = payload.source_units.find(
            (item: any) =>
              item.unit_id === "rsu_cccccccccccccccccccccccc",
          );
          unit.disposition = "MANUAL_EXCLUSION";
          unit.exception_reason_code = "PROFILE_FIELD_UNSUPPORTED";
          unit.affected_major_names = ["特殊专业"];
          unit.failure_code = "";
          unit.failure_message = "";
          payload.coverage.disposed_units = 3;
          payload.coverage.unresolved_units = 0;
          payload.coverage.unresolved_zero_candidate_units = 0;
          payload.coverage.unsupported_units = 0;
          payload.coverage.manual_exclusion_units = 1;
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(
      wrapper.get(".charter-coverage-summary").attributes("open"),
    ).toBeDefined();
    expect(wrapper.get(".charter-coverage-summary").text()).toContain(
      "条款完整性核对",
    );
    expect(wrapper.get(".charter-coverage-summary").text()).toContain(
      "未完成 1",
    );
    expect(wrapper.text()).toContain("无规则且未说明 1");
    expect(wrapper.findAll(".charter-clause.source-unit")).toHaveLength(3);
    expect(wrapper.findAll(".charter-clause-text mark")).toHaveLength(0);

    await wrapper
      .get('[data-unit-filter="unresolved"]')
      .trigger("click");
    const units = wrapper.findAll(".charter-clause.source-unit");
    expect(units).toHaveLength(1);
    expect(units[0].text()).toContain("第十八条 定向就业生");
    expect(units[0].findAll(".admin-chip")).toHaveLength(0);
    expect(units[0].text()).toContain("反馈漏抽");
    expect(
      units[0].get(".charter-missing-rule-button").classes(),
    ).not.toContain("prominent");

    await wrapper
      .get('[data-unit-filter="exceptions"]')
      .trigger("click");
    const exceptionUnits = wrapper.findAll(".charter-clause.source-unit");
    expect(exceptionUnits).toHaveLength(1);
    expect(exceptionUnits[0].text()).toContain("第十九条 特殊条件");
    expect(exceptionUnits[0].findAll(".admin-chip")).toHaveLength(0);
    expect(exceptionUnits[0].text()).toContain(
      "自动抽取已执行，但这条内容无法结构化",
    );
    expect(exceptionUnits[0].text()).not.toContain(
      "尚未完成自动抽取",
    );
    expect(exceptionUnits[0].text()).toContain(
      "供应商输出不符合已注册 response schema",
    );
    expect(
      exceptionUnits[0]
        .get(".charter-source-unit-failure-summary")
        .text(),
    ).toBe(
      "模型输出未通过结构校验：" +
        "$.units[0].required_profile_fields（数量少于下限）",
    );
    expect(exceptionUnits[0].text()).not.toContain("第 3 次尝试");
    expect(exceptionUnits[0].text()).not.toContain("拆分深度 2");
    const resolve = exceptionUnits[0]
      .findAll("button")
      .find((button) => button.text() === "处理异常");
    expect(resolve).toBeTruthy();
    await resolve!.trigger("click");
    const modal = wrapper.get(".charter-feedback-modal");
    expect(modal.text()).toContain("请先选择处置类型");
    expect(modal.findAll("textarea")).toHaveLength(0);
    await modal
      .get('input[type="radio"][value="MANUAL_EXCLUSION"]')
      .setValue();
    expect(
      modal.find('option[value="OUT_OF_V1_SCOPE"]').exists(),
    ).toBe(false);
    expect(modal.text()).not.toContain("不属于当前 V1 可执行范围");
    await modal
      .findAll("textarea")[0]
      .setValue("特殊专业");
    await modal
      .findAll("textarea")[1]
      .setValue("当前画像没有可执行字段，确认排除。");
    await modal
      .findAll("button")
      .find((button) => button.text() === "确认人工排除")!
      .trigger("click");
    await flushPromises();
    expect(wrapper.get(".charter-feedback-result").text()).toContain(
      "人工排除已记录",
    );
    expect(wrapper.get(".charter-feedback-result").text()).toContain(
      "特殊专业",
    );
    wrapper.unmount();
  });

  it("records no-rule explained without affected majors", async () => {
    const payload = unsupportedSourceUnitReviewPayload();
    const requests: Record<string, unknown>[] = [];
    stubExceptionReviewFetch(payload, requests);

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    const resolve = wrapper
      .findAll("button")
      .find((button) => button.text() === "处理异常");
    expect(resolve).toBeTruthy();
    await resolve!.trigger("click");

    const modal = wrapper.get(".charter-feedback-modal");
    expect(modal.text()).toContain("无需规则");
    expect(modal.text()).toContain("超出 V1 范围");
    expect(modal.text()).toContain("人工排除");
    expect(modal.findAll("textarea")).toHaveLength(0);

    await modal
      .get('input[type="radio"][value="MANUAL_EXCLUSION"]')
      .setValue();
    await modal
      .findAll("textarea")[0]
      .setValue("临时填写的专业");
    await modal
      .get('input[type="radio"][value="NO_RULE_EXPLAINED"]')
      .setValue();

    expect(modal.text()).not.toContain("受影响专业");
    expect(modal.findAll("textarea")).toHaveLength(1);
    await modal
      .get("textarea")
      .setValue("该条不构成报考资格要求。");
    await modal
      .findAll("button")
      .find((button) => button.text() === "确认无需规则")!
      .trigger("click");
    await flushPromises();

    expect(requests).toHaveLength(1);
    expect(requests[0].disposition).toBe("NO_RULE_EXPLAINED");
    expect(requests[0].rationale).toBe(
      "该条不构成报考资格要求。",
    );
    expect(requests[0].reason_code).toBeUndefined();
    expect(requests[0].affected_major_names).toBeUndefined();
    expect(wrapper.get(".charter-feedback-result").text()).toContain(
      "无需规则已记录",
    );
    expect(wrapper.get(".charter-feedback-result").text()).toContain(
      "不会排除任何专业",
    );
    wrapper.unmount();
  });

  it("records out-of-v1 scope without affected majors", async () => {
    const payload = unsupportedSourceUnitReviewPayload();
    const requests: Record<string, unknown>[] = [];
    stubExceptionReviewFetch(payload, requests);

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "处理异常")!
      .trigger("click");
    const modal = wrapper.get(".charter-feedback-modal");
    await modal
      .get('input[type="radio"][value="OUT_OF_V1_SCOPE"]')
      .setValue();
    expect(modal.text()).not.toContain("受影响专业");
    expect(modal.findAll("textarea")).toHaveLength(1);
    await modal
      .get("textarea")
      .setValue("艺术类招生不属于 V1 普通本科范围。");
    await modal
      .findAll("button")
      .find((button) => button.text() === "确认 V1 范围外")!
      .trigger("click");
    await flushPromises();

    expect(requests[0].disposition).toBe("OUT_OF_V1_SCOPE");
    expect(requests[0].reason_code).toBeUndefined();
    expect(requests[0].affected_major_names).toBeUndefined();
    expect(wrapper.get(".charter-feedback-result").text()).toContain(
      "已标记为超出 V1 范围",
    );
    expect(wrapper.get(".charter-feedback-result").text()).toContain(
      "不会生成规则",
    );
    wrapper.unmount();
  });

  it("shows out-of-scope admission types without rule feedback actions", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    payload.source_units = [
      {
        unit_id: "rsu_art_scope",
        clause_group_id: "rsg_art_scope",
        source_section: "第五章 录取规则 > 第二十一条 艺术类招生",
        start: 0,
        end: 55,
        text:
          "第二十一条 凡报考学校艺术类专业的考生，需参加生源省艺术类专业联考及高考。",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["SPECIAL_PLAN"],
        disposition: "OUT_OF_V1_SCOPE",
        disposition_rationale:
          "艺术类特殊类型招生不在 V1 普通本科招生范围内，不形成资格规则。",
        candidate_ids: [],
      },
    ];
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v4",
      hard_cue_inventory_version: "hard-cues-v3",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: 1,
      hard_cue_units: 1,
      disposed_units: 1,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 0,
      advisory_units: 0,
      not_relevant_units: 0,
      out_of_v1_scope_units: 1,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      manual_exclusion_units: 0,
      candidate_count: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const clause = wrapper
      .findAll(".charter-clause")
      .find((item) => item.text().includes("第二十一条"));
    expect(clause).toBeDefined();
    expect(clause!.text()).toContain("超出当前支持范围");
    expect(clause!.text()).not.toContain("反馈漏抽");
    expect(clause!.text()).not.toContain("处理异常");
    expect(clause!.text()).not.toContain("R0");
    expect(wrapper.text()).toContain("超出 V1 范围");
    wrapper.unmount();
  });

  it("reextracts only the selected advisory source unit with a dedicated feedback kind", async () => {
    const payload = unsupportedSourceUnitReviewPayload();
    const reminderText =
      "2、色盲、色弱谨慎填报的专业：生物工程、动物科学。";
    const fallbackText =
      "学校原则上不予录取健康状况不符合相关专业录取要求的考生。";
    const fullText = `第十六条 体检要求\n${reminderText}\n${fallbackText}`;
    payload.full_text = fullText;
    payload.source_units = [
      {
        unit_id: "rsu_advisory_target",
        clause_group_id: "rsg_health_advisory",
        source_section: "第二章 录取规则 > 第十六条 体检要求",
        start: fullText.indexOf(reminderText),
        end: fullText.indexOf(reminderText) + reminderText.length,
        text: reminderText,
        text_sha256: "a".repeat(64),
        unit_type: "ITEM",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["PHYSICAL_EXAM"],
        disposition: "UNSUPPORTED",
        disposition_source: "MODEL_SOURCE_UNIT_V1",
        failure_code: "RULE_MODEL_OUTPUT_MALFORMED",
        failure_message: "提醒证据结构不完整",
        candidate_ids: [],
      },
      {
        unit_id: "rsu_health_fallback",
        clause_group_id: "rsg_health_advisory",
        source_section: "第二章 录取规则 > 第十六条 体检要求",
        start: fullText.indexOf(fallbackText),
        end: fullText.indexOf(fallbackText) + fallbackText.length,
        text: fallbackText,
        text_sha256: "b".repeat(64),
        unit_type: "PARAGRAPH",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["PHYSICAL_EXAM"],
        disposition: "UNSUPPORTED",
        disposition_source:
          "DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT",
        failure_code: "RULE_MODEL_UNSUPPORTED",
        failure_message:
          "原文未明确可执行条件与专业范围，需要人工处理。",
        candidate_ids: [],
      },
    ];
    payload.coverage = {
      ...payload.coverage,
      total_units: 2,
      hard_cue_units: 2,
      unresolved_units: 2,
      unsupported_units: 2,
    };
    let postedFeedback: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-reviews/batch-1/feedback" &&
          init?.method === "POST"
        ) {
          postedFeedback = JSON.parse(String(init.body));
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    const clause = wrapper
      .findAll(".charter-clause")
      .find((item) => item.text().includes("第十六条"));
    expect(clause).toBeDefined();
    const reextract = clause!
      .findAll("button")
      .find((button) => button.text() === "重新抽取提醒");
    expect(reextract).toBeTruthy();
    await reextract!.trigger("click");

    const modal = wrapper.get(".charter-feedback-modal");
    expect(modal.text()).toContain("重新抽取资格风险提醒");
    expect(modal.get("blockquote").text()).toContain(reminderText);
    expect(modal.get("blockquote").text()).not.toContain(fallbackText);
    expect(
      (
        modal.get(
          'input[type="radio"][value="ADVISORY_NOT_EXTRACTED"]',
        ).element as HTMLInputElement
      ).checked,
    ).toBe(true);
    await modal
      .get("textarea")
      .setValue("该句是谨慎填报提醒，应恢复为资格风险提醒。");
    await modal
      .findAll("button")
      .find((button) => button.text() === "提交并重新抽取")!
      .trigger("click");
    await flushPromises();

    expect(postedFeedback).toMatchObject({
      feedback_kind: "MISSING_ADVISORY",
      reason_code: "ADVISORY_NOT_EXTRACTED",
      source_unit_ids: ["rsu_advisory_target"],
      target_contract_version: "SOURCE_UNIT_FEEDBACK_V1",
    });
    expect(postedFeedback).not.toHaveProperty("candidate_id");
    wrapper.unmount();
  });

  it("does not offer reextraction for the deterministic unscoped health fallback", async () => {
    const payload = unsupportedSourceUnitReviewPayload();
    payload.source_units[0].disposition_source =
      "DETERMINISTIC_UNSCOPED_HEALTH_ENFORCEMENT";
    payload.source_units[0].failure_code = "RULE_MODEL_UNSUPPORTED";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    expect(wrapper.text()).toContain("处理异常");
    expect(wrapper.text()).not.toContain("重新抽取提醒");
    wrapper.unmount();
  });

  it("collapses duplicate failed feedback history and hides obsolete retry actions", async () => {
    const payload = unsupportedSourceUnitReviewPayload();
    const advisoryText =
      "第十九条 特殊条件\n色盲、色弱考生应慎重填报。";
    payload.full_text = advisoryText;
    payload.source_units[0].text = advisoryText;
    payload.source_units[0].start = 0;
    payload.source_units[0].end = advisoryText.length;
    payload.feedbacks = [
      {
        feedback_id: "feedback-newer",
        doc_id: payload.selected_document.doc_id,
        candidate_id: "",
        feedback_kind: "MISSING_RULE",
        reason_code: "OTHER",
        reason_label: "其他漏抽原因",
        review_note: "重新抽取",
        clause_id: payload.source_units[0].unit_id,
        clause_section: payload.source_units[0].source_section,
        clause_start: 0,
        clause_end: payload.source_units[0].text.length,
        clause_text: advisoryText,
        clause_sha256: "a".repeat(64),
        semantic_rule_id: "",
        source_unit_ids: [payload.source_units[0].unit_id],
        clause_group_id: payload.source_units[0].clause_group_id,
        evidence_ids: [],
        target_contract_version: "SOURCE_UNIT_FEEDBACK_V1",
        reviewed_by: "reviewer",
        created_at: "2026-12-16T23:04:27+08:00",
        reextraction_job_id: "job-newer",
        reextraction_status: "FAILED",
      },
      {
        feedback_id: "feedback-older",
        doc_id: payload.selected_document.doc_id,
        candidate_id: "",
        feedback_kind: "MISSING_RULE",
        reason_code: "OTHER",
        reason_label: "其他漏抽原因",
        review_note: "这是一条提醒规则",
        clause_id: payload.source_units[0].unit_id,
        clause_section: payload.source_units[0].source_section,
        clause_start: 0,
        clause_end: payload.source_units[0].text.length,
        clause_text: advisoryText,
        clause_sha256: "a".repeat(64),
        semantic_rule_id: "",
        source_unit_ids: [payload.source_units[0].unit_id],
        clause_group_id: payload.source_units[0].clause_group_id,
        evidence_ids: [],
        target_contract_version: "SOURCE_UNIT_FEEDBACK_V1",
        reviewed_by: "reviewer",
        created_at: "2026-12-16T22:18:37+08:00",
        reextraction_job_id: "job-older",
        reextraction_status: "FAILED",
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();
    const clause = wrapper
      .findAll(".charter-clause")
      .find((item) => item.text().includes("第十九条"));
    expect(clause).toBeDefined();

    const statuses = clause!.findAll(".feedback-status");
    expect(statuses).toHaveLength(1);
    expect(statuses[0].text()).toContain("最近重抽");
    expect(statuses[0].text()).not.toContain("其他漏抽原因");
    expect(
      clause!
        .findAll("button")
        .filter((button) => button.text().includes("重试")),
    ).toHaveLength(0);

    const history = clause!.get(".feedback-history-details");
    expect(history.text()).toContain("查看历史记录（2）");
    expect(history.findAll("li")).toHaveLength(2);
    wrapper.unmount();
  });

  it("marks gated prefilter safe skips with traceable prefilter identity", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    payload.full_text =
      "第一章 总则\n第一条 学校地址\n学校地址位于长沙市。";
    payload.source_units = [
      {
        unit_id: "rsu_prefilter_safe_skip",
        clause_group_id: "rsg_prefilter_safe_skip",
        source_section: "第一章 总则 > 第一条 学校地址",
        start: 0,
        end: 18,
        text: "学校地址位于长沙市。",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        disposition_source: "PREFILTER_SAFE_SKIP_V1",
        disposition_rationale: "预筛安全跳过：NO_ELIGIBILITY_CONTENT",
        prefilter_mode: "ENABLED",
        prefilter_policy_version: "policy-prefilter-enabled",
        prefilter_version:
          "m8_rule_prefilter_units@v1/m8_rule_prefilter_units_v1@v1/rule-prefilter-deepseek-flash-v1",
        prefilter_attestation_id: "chre_prefilter_abc123",
        prefilter_proposed_route: "SAFE_SKIP",
        prefilter_effective_route: "SAFE_SKIP",
        prefilter_confidence: 0.99,
        prefilter_reason_code: "NO_ELIGIBILITY_CONTENT",
        prefilter_safe_skip_eligible: true,
        prefilter_effective_reason: "",
        candidate_ids: [],
      },
    ];
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v5",
      hard_cue_inventory_version: "hard-cues-v4",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: 1,
      hard_cue_units: 0,
      disposed_units: 1,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 0,
      advisory_units: 0,
      not_relevant_units: 1,
      out_of_v1_scope_units: 0,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      manual_exclusion_units: 0,
      candidate_count: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-reviews/batch-1"
        ) {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const clause = wrapper
      .findAll(".charter-clause")
      .find((item) => item.text().includes("学校地址位于长沙市"));
    expect(clause).toBeDefined();
    const marker = clause!
      .findAll("span")
      .find((item) => item.text() === "预筛安全跳过");
    expect(marker).toBeDefined();
    expect(marker!.attributes("title")).toContain(
      "m8_rule_prefilter_units@v1",
    );
    expect(marker!.attributes("title")).toContain(
      "chre_prefilter_abc123",
    );
    wrapper.unmount();
  });

  it("collapses extraction run statistics by default and expands them on demand", async () => {
    const payload = reviewPayload() as any;
    payload.prefilter_efficiency = {
      prefilter_mode: "ENABLED",
      source_unit_count: 29,
      prefilter_stage_count: 28,
      blocking_gate_count: 12,
      safe_skip_count: 11,
      main_model_processed_count: 17,
      main_model_batch_count: 2,
      baseline_batch_count: 3,
      prefilter_actual_cost_micro_cny: 12000,
      main_model_actual_cost_micro_cny: 45000,
      estimated_no_prefilter_main_cost_micro_cny: 68000,
      estimated_net_saving_micro_cny: 11000,
      estimate_status: "AVAILABLE",
      estimate_unavailable_reason: "",
    };
    stubCharterRuleReviewFetch(payload);

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const summary = wrapper.find('[data-testid="prefilter-efficiency"]');
    expect(summary.exists()).toBe(true);
    expect(summary.text()).toContain("抽取运行统计");
    expect(summary.text()).toContain("预筛已启用");
    expect(summary.text()).toContain("估算可用");
    const toggle = summary.get(
      '[data-testid="prefilter-efficiency-toggle"]',
    );
    expect(toggle.attributes("aria-expanded")).toBe("false");
    expect(toggle.text()).toBe("展开");
    expect(
      summary
        .find('[data-testid="prefilter-efficiency-details"]')
        .exists(),
    ).toBe(false);

    await toggle.trigger("click");

    expect(toggle.attributes("aria-expanded")).toBe("true");
    expect(toggle.text()).toBe("收起");
    const details = summary.get(
      '[data-testid="prefilter-efficiency-details"]',
    );
    expect(details.text()).toContain(
      "用于排查抽取调用与费用，不影响规则审核判断。",
    );
    const detailsElement = details.element;
    expect(
      prefilterEfficiencyMetric(detailsElement, "来源单元总数"),
    ).toBe("29");
    expect(
      prefilterEfficiencyMetric(detailsElement, "进入预筛阶段"),
    ).toBe("28");
    expect(
      prefilterEfficiencyMetric(detailsElement, "必须进主模型"),
    ).toBe("12");
    expect(
      prefilterEfficiencyMetric(detailsElement, "可安全跳过"),
    ).toBe("11");
    expect(
      prefilterEfficiencyMetric(detailsElement, "主模型处理"),
    ).toBe("17");
    expect(
      prefilterEfficiencyMetric(detailsElement, "主模型调用批次"),
    ).toBe("2");
    expect(
      prefilterEfficiencyMetric(detailsElement, "不启用预筛时批次"),
    ).toBe("3");
    expect(
      prefilterEfficiencyMetric(detailsElement, "预筛实际费用"),
    ).toBe("¥0.0120");
    expect(
      prefilterEfficiencyMetric(detailsElement, "主模型实际费用"),
    ).toBe("¥0.0450");
    expect(
      prefilterEfficiencyMetric(
        detailsElement,
        "不启用预筛时预计费用",
      ),
    ).toBe("¥0.0680");
    expect(
      prefilterEfficiencyMetric(detailsElement, "预计节省"),
    ).toBe("¥0.0110");
    wrapper.unmount();
  });

  it("shows complete clause context and source unit prefilter counts", async () => {
    const payload = reviewPayload() as any;
    payload.prefilter_efficiency = {
      prefilter_mode: "ENABLED",
      source_unit_count: 29,
      prefilter_stage_count: 25,
      prefilter_stage_context_count: 6,
      blocking_gate_count: 8,
      blocking_gate_context_count: 3,
      safe_skip_count: 4,
      safe_skip_context_count: 2,
      main_model_processed_count: 21,
      main_model_processed_context_count: 4,
      main_model_batch_count: 2,
      prefilter_call_count: 5,
      main_model_call_count: 7,
      baseline_batch_count: 3,
      prefilter_actual_cost_micro_cny: 12000,
      main_model_actual_cost_micro_cny: 45000,
      estimated_no_prefilter_main_cost_micro_cny: 68000,
      estimated_net_saving_micro_cny: 11000,
      estimate_status: "AVAILABLE",
      estimate_unavailable_reason: "",
    };
    stubCharterRuleReviewFetch(payload);

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    await wrapper
      .get('[data-testid="prefilter-efficiency-toggle"]')
      .trigger("click");
    const details = wrapper.get(
      '[data-testid="prefilter-efficiency-details"]',
    ).element;

    expect(
      prefilterEfficiencyMetric(details, "进入预筛阶段"),
    ).toBe("6 条上下文 / 25 个来源单元");
    expect(
      prefilterEfficiencyMetric(details, "必须进主模型"),
    ).toBe("3 条上下文 / 8 个来源单元");
    expect(
      prefilterEfficiencyMetric(details, "可安全跳过"),
    ).toBe("2 条上下文 / 4 个来源单元");
    expect(
      prefilterEfficiencyMetric(details, "主模型处理"),
    ).toBe("4 条上下文 / 21 个来源单元");
    expect(
      prefilterEfficiencyMetric(details, "预筛调用次数"),
    ).toBe("5");
    expect(
      prefilterEfficiencyMetric(details, "主模型调用次数"),
    ).toBe("7");
    wrapper.unmount();
  });

  it("collapses extraction run statistics again when switching batches", async () => {
    const first = reviewPayload() as any;
    first.prefilter_efficiency = {
      prefilter_mode: "ENABLED",
      source_unit_count: 29,
      prefilter_stage_count: 28,
      blocking_gate_count: 12,
      safe_skip_count: 11,
      main_model_processed_count: 17,
      main_model_batch_count: 2,
      baseline_batch_count: 3,
      prefilter_actual_cost_micro_cny: 12000,
      main_model_actual_cost_micro_cny: 45000,
      estimated_no_prefilter_main_cost_micro_cny: 68000,
      estimated_net_saving_micro_cny: 11000,
      estimate_status: "AVAILABLE",
      estimate_unavailable_reason: "",
    };
    const second = structuredClone(first);
    second.batch.batch_id = "batch-2";
    second.batch.release_id = "release-2";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({
                batchId: "batch-1",
                status: "REVIEW_READY",
                releaseId: "release-1",
                sourceSnapshotSha256: "a".repeat(64),
              }),
              batchPayload({
                batchId: "batch-2",
                status: "REVIEW_READY",
                createdAt: "2026-12-02T10:00:00Z",
                releaseId: "release-2",
                sourceSnapshotSha256: "b".repeat(64),
              }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(first);
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-2") {
          return jsonResponse(second);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const firstPanel = wrapper.get('[data-testid="prefilter-efficiency"]');
    await firstPanel
      .get('[data-testid="prefilter-efficiency-toggle"]')
      .trigger("click");
    expect(
      firstPanel
        .get('[data-testid="prefilter-efficiency-toggle"]')
        .attributes("aria-expanded"),
    ).toBe("true");

    await wrapper
      .get(".charter-review-picker select")
      .setValue("batch-2");
    await flushPromises();

    const secondPanel = wrapper.get('[data-testid="prefilter-efficiency"]');
    expect(
      secondPanel
        .get('[data-testid="prefilter-efficiency-toggle"]')
        .attributes("aria-expanded"),
    ).toBe("false");
    expect(
      secondPanel
        .find('[data-testid="prefilter-efficiency-details"]')
        .exists(),
    ).toBe(false);
    wrapper.unmount();
  });

  it("explains unavailable prefilter efficiency estimates for disabled batches", async () => {
    const payload = reviewPayload() as any;
    payload.prefilter_efficiency = {
      prefilter_mode: "DISABLED",
      source_unit_count: 12,
      prefilter_stage_count: 0,
      blocking_gate_count: 0,
      safe_skip_count: 0,
      main_model_processed_count: 9,
      main_model_batch_count: 1,
      baseline_batch_count: 1,
      prefilter_actual_cost_micro_cny: 0,
      main_model_actual_cost_micro_cny: 250000,
      estimated_no_prefilter_main_cost_micro_cny: null,
      estimated_net_saving_micro_cny: null,
      estimate_status: "UNAVAILABLE",
      estimate_unavailable_reason: "PREFILTER_DISABLED",
    };
    stubCharterRuleReviewFetch(payload);

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const summary = wrapper.find('[data-testid="prefilter-efficiency"]');
    expect(summary.exists()).toBe(true);
    expect(summary.text()).toContain("预筛未启用");
    expect(summary.text()).toContain("估算不可用");
    await summary
      .get('[data-testid="prefilter-efficiency-toggle"]')
      .trigger("click");
    const details = summary.get(
      '[data-testid="prefilter-efficiency-details"]',
    );
    expect(details.text()).toContain(
      "该批次未启用预筛，不计算相对节省。",
    );
    const detailsElement = details.element;
    expect(
      prefilterEfficiencyMetric(detailsElement, "预筛实际费用"),
    ).toBe("¥0.0000");
    expect(
      prefilterEfficiencyMetric(detailsElement, "主模型实际费用"),
    ).toBe("¥0.2500");
    expect(
      prefilterEfficiencyMetric(
        detailsElement,
        "不启用预筛时预计费用",
      ),
    ).toBe("不可用");
    expect(
      prefilterEfficiencyMetric(detailsElement, "预计节省"),
    ).toBe("不可用");
    wrapper.unmount();
  });

  it("shows an unavailable baseline when prefilter observations are missing", async () => {
    const payload = reviewPayload() as any;
    payload.prefilter_efficiency = {
      prefilter_mode: "ENABLED",
      source_unit_count: 12,
      prefilter_stage_count: 0,
      blocking_gate_count: 0,
      safe_skip_count: 0,
      main_model_processed_count: 2,
      main_model_batch_count: 1,
      baseline_batch_count: null,
      prefilter_actual_cost_micro_cny: null,
      main_model_actual_cost_micro_cny: null,
      estimated_no_prefilter_main_cost_micro_cny: null,
      estimated_net_saving_micro_cny: null,
      estimate_status: "UNAVAILABLE",
      estimate_unavailable_reason: "PREFILTER_OBSERVATIONS_MISSING",
    };
    stubCharterRuleReviewFetch(payload);

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const summary = wrapper.find('[data-testid="prefilter-efficiency"]');
    expect(summary.exists()).toBe(true);
    await summary
      .get('[data-testid="prefilter-efficiency-toggle"]')
      .trigger("click");
    const details = summary.get(
      '[data-testid="prefilter-efficiency-details"]',
    );
    expect(details.text()).toContain(
      "历史批次缺少预筛观察记录，无法计算无预筛基线批次与成本估算。",
    );
    expect(
      prefilterEfficiencyMetric(details.element, "不启用预筛时批次"),
    ).toBe("不可用");
    wrapper.unmount();
  });

  it("collapses repeated source units from the same clause group", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    payload.source_units = [
      {
        unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "第四章 > 第十三条 招生专业表",
        start: 0,
        end: 2,
        text: "序号",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      },
      {
        unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "第四章 > 第十三条 招生专业表",
        start: 3,
        end: 6,
        text: "林学院",
        text_sha256: "b".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      },
    ];
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v1",
      hard_cue_inventory_version: "hard-cues-v1",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: 2,
      hard_cue_units: 0,
      disposed_units: 2,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 0,
      advisory_units: 0,
      not_relevant_units: 2,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      candidate_count: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const allClauses = wrapper.findAll(".charter-clause");
    expect(allClauses).toHaveLength(5);
    expect(wrapper.text()).toContain("第一条 为规范招生工作");
    expect(wrapper.text()).toContain("第十七条 外语语种");
    expect(wrapper.text()).toContain("第十八条 定向就业生");

    const sourceUnitClauses = wrapper.findAll(".charter-clause.source-unit");
    expect(sourceUnitClauses).toHaveLength(1);
    expect(sourceUnitClauses[0].text()).toContain("第十三条");
    expect(sourceUnitClauses[0].text()).toContain("序号");
    expect(sourceUnitClauses[0].text()).toContain("林学院");
    wrapper.unmount();
  });

  it("groups conventional numbered source units without repeating the whole charter", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    payload.full_text = [
      "一、学校名称：保定学院",
      "九、录取原则、规则及要求",
      "1.学校严格执行教育部和河北省招生规定，坚持公平公正公开原则。",
      "高考改革省份按当地规定执行。",
      "4.普通类专业录取规则",
      "（1）对于实行高考综合改革的省份，按投档成绩排序录取。",
      "（2）对于未实行高考综合改革的省份，按专业志愿优先录取。",
    ].join("\n");
    const clauseOne =
      "1.学校严格执行教育部和河北省招生规定，坚持公平公正公开原则。";
    const clauseOneContinuation = "高考改革省份按当地规定执行。";
    const clauseFour = "4.普通类专业录取规则";
    const clauseFourItemOne =
      "（1）对于实行高考综合改革的省份，按投档成绩排序录取。";
    const clauseFourItemTwo =
      "（2）对于未实行高考综合改革的省份，按专业志愿优先录取。";
    const sourceUnit = (
      unitID: string,
      groupID: string,
      section: string,
      text: string,
    ) => {
      const start = payload.full_text.indexOf(text);
      return {
        unit_id: unitID,
        clause_group_id: groupID,
        source_section: section,
        start,
        end: start + text.length,
        text,
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      };
    };
    payload.source_units = [
      sourceUnit(
        "rsu_clause_one",
        "rsg_clause_one",
        "九、录取原则、规则及要求 > 1.",
        clauseOne,
      ),
      sourceUnit(
        "rsu_clause_one_continuation",
        "rsg_clause_one",
        "九、录取原则、规则及要求 > 1.",
        clauseOneContinuation,
      ),
      sourceUnit(
        "rsu_clause_four",
        "rsg_clause_four",
        "九、录取原则、规则及要求 > 4. 普通类专业录取规则",
        clauseFour,
      ),
      sourceUnit(
        "rsu_clause_four_item_one",
        "rsg_clause_four",
        "九、录取原则、规则及要求 > 4. 普通类专业录取规则",
        clauseFourItemOne,
      ),
      sourceUnit(
        "rsu_clause_four_item_two",
        "rsg_clause_four",
        "九、录取原则、规则及要求 > 4. 普通类专业录取规则",
        clauseFourItemTwo,
      ),
    ];
    payload.coverage = {
      ...payload.coverage,
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v5",
      hard_cue_inventory_version: "hard-cues-v5",
      total_units: 5,
      hard_cue_units: 0,
      disposed_units: 5,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 0,
      advisory_units: 0,
      not_relevant_units: 5,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      manual_exclusion_units: 0,
      candidate_count: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const clauseLabels = wrapper
      .findAll(".charter-clause .clause-label")
      .map((label) => label.text());
    expect(clauseLabels).toEqual([
      "九、录取原则、规则及要求 > 1.",
      "4. 普通类专业录取规则",
    ]);
    expect(clauseLabels).not.toContain("完整章程");
    expect(wrapper.findAll(".charter-clause")).toHaveLength(2);
    const firstClause = wrapper
      .findAll(".charter-clause")
      .find((clause) => clause.text().includes(clauseOne))!;
    expect(firstClause.find(".clause-label").text()).toBe(
      "九、录取原则、规则及要求 > 1.",
    );
    expect(firstClause.find(".charter-clause > header small").exists()).toBe(
      false,
    );
    const groupedClause = wrapper
      .findAll(".charter-clause")
      .find((clause) =>
        clause.text().includes("4. 普通类专业录取规则"),
      )!;
    expect(groupedClause.text()).toContain(clauseFourItemOne);
    expect(groupedClause.text()).toContain(clauseFourItemTwo);
    wrapper.unmount();
  });

  it("hides redundant clause headings while preserving contextual section titles", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    const department = "六、主管部门：河北省教育厅";
    const seventh =
      "七、学历证书：学生在学校规定期限内达到所在专业毕业要求的，由保定学院具印颁发本科毕业证书。";
    const eighth =
      "八、学校基本情况保定学院是经教育部批准设立的公办全日制普通高等学校。";
    const intro =
      "保定学院是经教育部批准设立的公办全日制普通高等学校。";
    const numbered = "1.学校严格执行教育部规定。";
    const definitions = [
      {
        unitId: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        groupId: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        section: "六、主管部门",
        text: department,
        hash: "a",
      },
      {
        unitId: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        groupId: "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
        section: seventh,
        text: seventh,
        hash: "b",
      },
      {
        unitId: "rsu_cccccccccccccccccccccccc",
        groupId: "rsg_cccccccccccccccccccccccc",
        section: eighth,
        text: eighth,
        hash: "c",
      },
      {
        unitId: "rsu_dddddddddddddddddddddddd",
        groupId: "rsg_dddddddddddddddddddddddd",
        section: "八、学校基本情况",
        text: intro,
        hash: "d",
      },
      {
        unitId: "rsu_eeeeeeeeeeeeeeeeeeeeeeee",
        groupId: "rsg_eeeeeeeeeeeeeeeeeeeeeeee",
        section: "九、录取原则、规则及要求 > 1.",
        text: numbered,
        hash: "e",
      },
    ];
    const fullTextParts: string[] = [];
    let cursor = 0;
    payload.source_units = definitions.map((definition) => {
      const start = cursor;
      const end = start + definition.text.length;
      fullTextParts.push(definition.text);
      cursor = end + 2;
      return {
        unit_id: definition.unitId,
        clause_group_id: definition.groupId,
        source_section: definition.section,
        start,
        end,
        text: definition.text,
        text_sha256: definition.hash.repeat(64),
        unit_type: "PARAGRAPH",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      };
    });
    payload.full_text = fullTextParts.join("\n\n");
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v5",
      hard_cue_inventory_version: "hard-cues-v5",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: definitions.length,
      hard_cue_units: 0,
      disposed_units: definitions.length,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 0,
      advisory_units: 0,
      not_relevant_units: definitions.length,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      candidate_count: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const sourceClauses = wrapper.findAll(".charter-clause.source-unit");
    expect(sourceClauses).toHaveLength(definitions.length);
    sourceClauses.forEach((clause, index) => {
      expect(
        clause.text().split(definitions[index].text).length - 1,
      ).toBe(1);
    });
    expect(sourceClauses[0].find(".clause-label").exists()).toBe(false);
    expect(sourceClauses[1].find(".clause-label").exists()).toBe(false);
    expect(sourceClauses[2].find(".clause-label").exists()).toBe(false);
    expect(sourceClauses[3].get(".clause-label").text()).toBe(
      "八、学校基本情况",
    );
    expect(sourceClauses[4].get(".clause-label").text()).toBe(
      "九、录取原则、规则及要求 > 1.",
    );
    expect(
      sourceClauses[4].find(".charter-clause > header small").exists(),
    ).toBe(false);
    wrapper.unmount();
  });

  it("shows a v3 parent-child context as one expandable complete-clause card", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    const parentHeading =
      "（二）患有下列疾病者，学校有关专业不予录取";
    const parentSection = `十、考生体检要求 > ${parentHeading}`;
    const texts = [
      parentHeading,
      "1.轻度色觉异常（俗称色弱）不能录取的专业：化学类、生物科学类；应用心理学、学前教育、特殊教育、体育教育等专业。",
      "2.色觉异常II度（俗称色盲）不能录取的专业：除同轻度色觉异常列出专业外，还包括美术学、绘画、地理科学等专业。",
      "3.不能准确识别红、黄、绿、蓝、紫各种颜色中任何一种颜色的导线、按键、信号灯、几何图形者不能录取的专业：除同轻度色觉异常、色觉异常II度两类列出专业外，还包括投资学等专业。",
      "4.不能准确在显示器上识别红、黄、绿、蓝、紫各颜色中任何一种颜色的数码、字母者不能录取到计算机科学与技术等专业。",
    ];
    const sections = [
      parentSection,
      `${parentSection} > 1.`,
      `${parentSection} > 2.`,
      `${parentSection} > 3.`,
      `${parentSection} > 4.`,
    ];
    const unitIDs = [
      "rsu_v3_parent",
      "rsu_v3_1",
      "rsu_v3_2",
      "rsu_v3_3",
      "rsu_v3_4",
    ];
    const dispositions = [
      "NOT_RELEVANT",
      "RULE",
      "RULE",
      "RULE",
      "UNSUPPORTED",
    ];
    const candidateIDs = [
      [],
      ["candidate-v3-1"],
      ["candidate-v3-2"],
      ["candidate-v3-3"],
      [],
    ];
    const fullText = texts.join("\n");
    let cursor = 0;
    const members = texts.map((text, index) => {
      const start = cursor;
      const end = start + text.length;
      cursor = end + 1;
      return {
        unit_id: unitIDs[index],
        start,
        end,
        relative_start: start,
        relative_end: end,
        unit_type: index === 0 ? "PARAGRAPH" : "ARTICLE",
        unit_role: "BODY",
        text_sha256: `${index + 1}`.repeat(64),
      };
    });
    payload.full_text = fullText;
    payload.source_units = members.map((member, index) => ({
      unit_id: member.unit_id,
      clause_group_id: `rsg_v3_${index}`,
      source_section: sections[index],
      start: member.start,
      end: member.end,
      text: texts[index],
      text_sha256: member.text_sha256,
      unit_type: member.unit_type,
      unit_role: "BODY",
      hard_cue: index > 0,
      hard_cue_kinds: index > 0 ? ["PHYSICAL"] : [],
      disposition: dispositions[index],
      failure_code:
        index === 4 ? "RULE_MODEL_UNSUPPORTED" : "",
      failure_message:
        index === 4
          ? "模型未能抽出颜色识别限制。"
          : "",
      candidate_ids: candidateIDs[index],
    }));
    payload.clause_contexts = [
      {
        context_id: "rcc_v3_parent_child",
        grouping_version: "complete-clause-context-v3",
        grouping_basis: "PARENT_CHILD_ITEMS",
        doc_id: payload.selected_document.doc_id,
        source_section: parentSection,
        start: 0,
        end: fullText.length,
        text: fullText,
        text_sha256: "a".repeat(64),
        lead_unit_id: unitIDs[0],
        members,
      },
    ];
    const evidence = (
      candidateID: string,
      unitID: string,
      quote: string,
    ) => ({
      evidence_id: `${candidateID}-evidence`,
      source_unit_id: unitID,
      quote,
      start: 0,
      end: quote.length,
      quote_sha256: "b".repeat(64),
      source_unit_sha256: "c".repeat(64),
      role: "CONDITION" as const,
    });
    const candidate = (
      candidateID: string,
      unitIndex: number,
      createdAt: string,
      ruleKey: string,
      reasonCode: string,
      majorScopeItems: unknown[],
    ) => ({
      ...payload.candidates[0],
      candidate_id: candidateID,
      source_section: sections[unitIndex],
      source_text: texts[unitIndex],
      normalized_rule_json: JSON.stringify({
        rule_key: ruleKey,
        rule_type: "PHYSICAL_RESTRICTION",
        reason_code: reasonCode,
        major_scope_items: majorScopeItems,
        major_names: majorScopeItems
          .filter(
            (item: any) =>
              item.relation === "DIRECT" ||
              item.relation === "INHERITED",
          )
          .map((item: any) => item.source_name),
      }),
      created_at: createdAt,
      review_status: "PENDING",
      evidence: [
        evidence(
          candidateID,
          unitIDs[unitIndex],
          texts[unitIndex],
        ),
      ],
      primary_evidence: [
        evidence(
          candidateID,
          unitIDs[unitIndex],
          texts[unitIndex],
        ),
      ],
    });
    payload.candidates = [
      candidate(
        "candidate-v3-1",
        1,
        "2026-12-03T10:00:00Z",
        "v3-color-weak",
        "COLOR_WEAK_RESTRICTED_MAJOR",
        [
          { relation: "DIRECT", source_name: "化学类" },
          { relation: "DIRECT", source_name: "生物科学类" },
        ],
      ),
      candidate(
        "candidate-v3-2",
        2,
        "2026-12-03T10:01:00Z",
        "v3-color-blind",
        "COLOR_BLIND_RESTRICTED_MAJOR",
        [
          {
            relation: "INHERITED",
            source_name: "化学类",
            inherits_from: "同轻度色觉异常列出专业",
            resolved_rule_keys: ["v3-color-weak"],
          },
          { relation: "DIRECT", source_name: "地理科学" },
        ],
      ),
      candidate(
        "candidate-v3-3",
        3,
        "2026-12-03T10:02:00Z",
        "v3-color-discrimination",
        "COLOR_DISCRIMINATION_RESTRICTED_MAJOR",
        [
          {
            relation: "INHERITED",
            source_name: "化学类",
            inherits_from: "同轻度色觉异常、色觉异常II度两类列出专业",
            resolved_rule_keys: ["v3-color-weak"],
          },
          {
            relation: "INHERITED",
            source_name: "地理科学",
            inherits_from: "同轻度色觉异常、色觉异常II度两类列出专业",
            resolved_rule_keys: ["v3-color-blind"],
          },
          { relation: "DIRECT", source_name: "投资学" },
        ],
      ),
    ];
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v5",
      hard_cue_inventory_version: "hard-cues-v5",
      source_snapshot_sha256: "a".repeat(64),
      unit_snapshot_sha256: "b".repeat(64),
      ledger_sha256: "c".repeat(64),
      total_units: 5,
      hard_cue_units: 4,
      disposed_units: 5,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 3,
      advisory_units: 0,
      not_relevant_units: 1,
      unsupported_units: 1,
      no_rule_explained_units: 0,
      manual_exclusion_units: 0,
      candidate_count: 3,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage, {
      attachTo: document.body,
    });
    await flushPromises();

    const contextCards = wrapper.findAll(
      ".charter-clause.parent-child-context",
    );
    expect(contextCards).toHaveLength(1);
    const card = contextCards[0];
    expect(card.get(".clause-label").text()).toBe(parentHeading);
    expect(card.get(".charter-clause > header small").text()).toContain(
      "十、考生体检要求",
    );
    const details = card.get("details.charter-context-members");
    expect(details.attributes("open")).toBeDefined();
    expect(details.get("summary").text()).toContain(
      "5 个来源单元",
    );
    const memberRows = details.findAll(".charter-context-member");
    expect(memberRows).toHaveLength(5);

    const parentMember = details.find(
      '[data-unit-id="rsu_v3_parent"]',
    );
    expect(parentMember.text()).toContain(parentHeading);
    expect(
      parentMember.get(".charter-context-member-disposition").text(),
    ).toContain("无需规则");

    const firstChild = details.find('[data-unit-id="rsu_v3_1"]');
    expect(firstChild.text()).toContain("1.轻度色觉异常");
    expect(firstChild.text()).toContain(`${parentSection} > 1.`);
    expect(firstChild.get(".rule-marker").text()).toBe("R1");
    expect(
      firstChild.get(".charter-context-member-disposition").text(),
    ).toContain("已形成规则");
    const evidenceEntry = firstChild.get(
      ".charter-context-member-evidence",
    );
    expect(evidenceEntry.element.tagName).toBe("DETAILS");
    expect(evidenceEntry.text()).toContain("查看原文证据");
    expect(evidenceEntry.text()).toContain("轻度色觉异常");

    const failedChild = details.find('[data-unit-id="rsu_v3_4"]');
    expect(
      failedChild
        .findAll("button")
        .some((button) =>
          button.text().includes("重新抽取第 4 点规则"),
        ),
    ).toBe(true);

    const discriminationRule = wrapper
      .findAll(".charter-rule-card")
      .find((rule) => rule.text().includes("投资学"))!;
    expect(
      discriminationRule.get(".charter-rule-scope-groups").text(),
    ).toContain("继承自 R1（色弱规则）");
    expect(
      discriminationRule.get(".charter-rule-scope-groups").text(),
    ).toContain("继承自 R2（色盲规则）");
    wrapper.unmount();
  });

  it("keeps different v3 parent-child contexts isolated", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    const contextSpecs = [
      {
        id: "rcc_v3_parent_a",
        parent: "（二）患有下列疾病者，学校有关专业不予录取",
        section: "十、考生体检要求 > （二）患有下列疾病者，学校有关专业不予录取",
        child: "1.不能准确识别颜色者不能录取投资学专业。",
      },
      {
        id: "rcc_v3_parent_b",
        parent: "（三）患有下列疾病者，其他专业不予录取",
        section: "十、考生体检要求 > （三）患有下列疾病者，其他专业不予录取",
        child: "1.不能准确识别颜色者不能录取软件工程专业。",
      },
    ];
    const rows: Array<{
      unitID: string;
      text: string;
      section: string;
      start: number;
      end: number;
      contextID: string;
      lead: boolean;
    }> = [];
    let cursor = 0;
    for (const spec of contextSpecs) {
      for (const [lead, text, section] of [
        [true, spec.parent, spec.section],
        [false, spec.child, `${spec.section} > 1.`],
      ] as const) {
        const start = cursor;
        const end = start + text.length;
        cursor = end + 1;
        rows.push({
          unitID: `${spec.id}-${lead ? "parent" : "child"}`,
          text,
          section,
          start,
          end,
          contextID: spec.id,
          lead,
        });
      }
    }
    payload.full_text = rows.map((row) => row.text).join("\n");
    payload.source_units = rows.map((row, index) => ({
      unit_id: row.unitID,
      clause_group_id: `rsg_v3_isolated_${index}`,
      source_section: row.section,
      start: row.start,
      end: row.end,
      text: row.text,
      text_sha256: `${index + 1}`.repeat(64),
      unit_type: row.lead ? "PARAGRAPH" : "ARTICLE",
      unit_role: "BODY",
      hard_cue: false,
      hard_cue_kinds: [],
      disposition: "NOT_RELEVANT",
      candidate_ids: [],
    }));
    payload.clause_contexts = contextSpecs.map((spec) => {
      const contextRows = rows.filter(
        (row) => row.contextID === spec.id,
      );
      const start = contextRows[0].start;
      return {
        context_id: spec.id,
        grouping_version: "complete-clause-context-v3",
        grouping_basis: "PARENT_CHILD_ITEMS",
        doc_id: payload.selected_document.doc_id,
        source_section: spec.section,
        start,
        end: contextRows.at(-1)!.end,
        text: payload.full_text.slice(
          start,
          contextRows.at(-1)!.end,
        ),
        text_sha256: "a".repeat(64),
        lead_unit_id: contextRows[0].unitID,
        members: contextRows.map((row) => ({
          unit_id: row.unitID,
          start: row.start,
          end: row.end,
          relative_start: row.start - start,
          relative_end: row.end - start,
          unit_type: row.lead ? "PARAGRAPH" : "ARTICLE",
          unit_role: "BODY",
          text_sha256: `${row.start + 1}`.repeat(64),
        })),
      };
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const cards = wrapper.findAll(
      ".charter-clause.parent-child-context",
    );
    expect(cards).toHaveLength(2);
    expect(cards[0].text()).toContain(contextSpecs[0].parent);
    expect(cards[0].text()).not.toContain(contextSpecs[1].parent);
    expect(cards[1].text()).toContain(contextSpecs[1].parent);
    expect(cards[1].text()).not.toContain(contextSpecs[0].parent);
    expect(
      cards.map(
        (card) =>
          card.findAll(".charter-context-member").length,
      ),
    ).toEqual([2, 2]);
    wrapper.unmount();
  });

  it("keeps v2 contexts in their original non-expandable card presentation", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    const texts = [
      "1.轻度色觉异常（俗称色弱）不能录取化学专业。",
      "2.色觉异常II度（俗称色盲）不能录取化学专业。",
    ];
    const fullText = texts.join("\n");
    let cursor = 0;
    payload.source_units = texts.map((text, index) => {
      const start = cursor;
      const end = start + text.length;
      cursor = end + 1;
      return {
        unit_id: `rsu_v2_${index + 1}`,
        clause_group_id: `rsg_v2_${index + 1}`,
        source_section: `十、考生体检要求 > ${index + 1}.`,
        start,
        end,
        text,
        text_sha256: `${index + 1}`.repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["PHYSICAL"],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      };
    });
    payload.full_text = fullText;
    payload.clause_contexts = payload.source_units.map(
      (unit: any) => ({
        context_id: `rcc_v2_${unit.unit_id}`,
        grouping_version: "complete-clause-context-v2",
        grouping_basis: "SINGLETON",
        doc_id: payload.selected_document.doc_id,
        source_section: unit.source_section,
        start: unit.start,
        end: unit.end,
        text: unit.text,
        text_sha256: unit.text_sha256,
        lead_unit_id: unit.unit_id,
        members: [
          {
            unit_id: unit.unit_id,
            start: unit.start,
            end: unit.end,
            relative_start: 0,
            relative_end: unit.text.length,
            unit_type: "ARTICLE",
            unit_role: "BODY",
            text_sha256: unit.text_sha256,
          },
        ],
      }),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const cards = wrapper.findAll(".charter-clause.source-unit");
    expect(cards).toHaveLength(2);
    expect(
      wrapper.find(".charter-clause.parent-child-context").exists(),
    ).toBe(false);
    expect(
      wrapper.find("details.charter-context-members").exists(),
    ).toBe(false);
    expect(cards[0].find("p.charter-clause-text").exists()).toBe(true);
    wrapper.unmount();
  });

  it("groups unnumbered leaf section paragraphs into one source card", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.candidates = [];
    const lines = [
      "通讯地址：河北省保定市莲池区七一东路3027号",
      "邮政编码：071000",
      "咨询电话：0312-5972065（招生办）",
    ];
    payload.full_text = lines.join("\n");
    let cursor = 0;
    payload.source_units = lines.map((line, index) => {
      const start = cursor;
      const end = start + line.length;
      cursor = end + 1;
      return {
        unit_id: `rsu_${String(index + 1).repeat(24 - 1)}`,
        clause_group_id: `rsg_${String(index + 1).repeat(24 - 1)}`,
        source_section: "十三、联系方式",
        start,
        end,
        text: line,
        text_sha256: `${index + 1}`.repeat(64).slice(0, 64),
        unit_type: "PARAGRAPH",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      };
    });
    let memberCursor = 0;
    payload.clause_contexts = [
      {
        context_id: "rcc_cccccccccccccccccccccccc",
        grouping_version: "complete-clause-context-v2",
        grouping_basis: "SECTION_GROUP",
        doc_id: payload.selected_document.doc_id,
        source_section: "十三、联系方式",
        start: 0,
        end: payload.full_text.length,
        text: payload.full_text,
        text_sha256: "f".repeat(64),
        lead_unit_id: payload.source_units[0].unit_id,
        members: payload.source_units.map((unit: any) => {
          const relativeStart = memberCursor;
          const relativeEnd = relativeStart + unit.text.length;
          memberCursor = relativeEnd + 1;
          return {
            unit_id: unit.unit_id,
            start: unit.start,
            end: unit.end,
            relative_start: relativeStart,
            relative_end: relativeEnd,
            unit_type: "PARAGRAPH",
            unit_role: "BODY",
            text_sha256: unit.text_sha256,
          };
        }),
      },
    ];
    payload.coverage = {
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
      unitization_version: "source-units-v5",
      hard_cue_inventory_version: "hard-cues-v5",
      source_snapshot_sha256: "c".repeat(64),
      unit_snapshot_sha256: "d".repeat(64),
      ledger_sha256: "e".repeat(64),
      total_units: 3,
      hard_cue_units: 0,
      disposed_units: 3,
      unresolved_units: 0,
      unresolved_zero_candidate_units: 0,
      rule_units: 0,
      advisory_units: 0,
      not_relevant_units: 3,
      unsupported_units: 0,
      no_rule_explained_units: 0,
      candidate_count: 0,
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const sourceClauses = wrapper.findAll(".charter-clause.source-unit");
    expect(sourceClauses).toHaveLength(1);
    expect(sourceClauses[0].get(".clause-label").text()).toBe(
      "十三、联系方式",
    );
    for (const line of lines) {
      expect(sourceClauses[0].text()).toContain(line);
    }
    wrapper.unmount();
  });

  it("labels a standalone major table and shows its aggregated subject rule", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "VALID";
    payload.review_blockers = [];
    payload.full_text =
      "第七章 联系方式\n" +
      "第三十五条 学校招生联系方式\n" +
      "招生咨询电话：0000-00000000\n" +
      "湖南科技大学2025年普通本科招生专业一览表\n" +
      "序号\n专业名称\n选考科目要求\n" +
      "1\n采矿工程\n物理，化学（2门科目考生均须选考方可报考）\n";
    payload.candidates = [
      {
        ...payload.candidates[0],
        candidate_id: "candidate-subject",
        source_section: "湖南科技大学2025年普通本科招生专业一览表",
        source_text: "1\n采矿工程\n物理，化学（2门科目考生均须选考方可报考）",
        normalized_rule_json: JSON.stringify({
          rule_key: "subject_requirement_physics_chemistry",
          rule_type: "SUBJECT_REQUIREMENT",
          scope_basis: "NAMED_MAJORS",
          major_names: ["采矿工程"],
          required_profile_fields: ["subjects", "category"],
          expression: {
            op: "NOT",
            child: {
              op: "SUBJECT_MATCH",
              subject_req: "首选物理，再选化学",
            },
          },
          reason_code: "SUBJECT_REQUIREMENT_MISMATCH",
        }),
        evidence: [],
      },
    ];
    payload.source_units = [
      {
        unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "湖南科技大学2025年普通本科招生专业一览表",
        start: 60,
        end: 90,
        text: "序号\n专业名称\n选考科目要求",
        text_sha256: "a".repeat(64),
        unit_type: "TABLE_ROW",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["SUBJECT_REQUIREMENT"],
        disposition: "RULE",
        candidate_ids: ["candidate-subject"],
      },
      {
        unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "湖南科技大学2025年普通本科招生专业一览表",
        start: 91,
        end: 150,
        text: "1\n采矿工程\n物理，化学（2门科目考生均须选考方可报考）",
        text_sha256: "b".repeat(64),
        unit_type: "TABLE_ROW",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["SUBJECT_REQUIREMENT"],
        disposition: "RULE",
        candidate_ids: ["candidate-subject"],
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const tableClause = wrapper.get(".charter-clause.source-unit");
    expect(tableClause.get(".clause-label").text()).toBe(
      "湖南科技大学2025年普通本科招生专业一览表",
    );
    expect(tableClause.text()).toContain("R1");
    const rules = wrapper.get(".charter-rules-panel");
    expect(rules.text()).toContain("首选物理，再选化学");
    expect(rules.text()).toContain("采矿工程");
    wrapper.unmount();
  });

  it("keeps clause cards action-focused without internal source labels", async () => {
    const payload = reviewPayload() as any;
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.source_units = [
      {
        unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "第一章 总则 > 第一条 学校地址",
        start: 0,
        end: 18,
        text: "第一条 学校地址在长沙。",
        text_sha256: "a".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NOT_RELEVANT",
        candidate_ids: [],
      },
      {
        unit_id: "rsu_bbbbbbbbbbbbbbbbbbbbbbbb",
        clause_group_id: "rsg_bbbbbbbbbbbbbbbbbbbbbbbb",
        source_section: "第一章 总则 > 第二条 联系方式",
        start: 19,
        end: 40,
        text: "第二条 联系方式见招生网。",
        text_sha256: "b".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: false,
        hard_cue_kinds: [],
        disposition: "NO_RULE_EXPLAINED",
        disposition_rationale: "审核员确认联系方式不构成资格规则。",
        candidate_ids: [],
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.find(".charter-source-unit-badges").exists()).toBe(false);
    expect(wrapper.findAll(".charter-clause .admin-chip")).toHaveLength(0);
    expect(wrapper.text()).not.toContain("确认无需规则");
    expect(wrapper.text()).not.toContain("机器判断为无关内容");
    expect(wrapper.text()).not.toContain("审核员已说明无需规则");
    expect(
      wrapper
        .findAll(".charter-clause button")
        .filter((button) => button.text() === "反馈漏抽").length,
    ).toBeGreaterThan(0);
    wrapper.unmount();
  });

  it("shows parse quality diagnostics and blocks completion without candidates", async () => {
    const payload = reviewPayload() as any;
    payload.batch.candidate_count = 0;
    payload.documents[0].candidate_count = 0;
    payload.documents[0].parse_quality_status = "WARNING";
    payload.documents[0].parse_quality_warning_count = 1;
    payload.documents[0].artifact_version = "parsed-structure-v1";
    payload.selected_document = payload.documents[0];
    payload.candidates = [];
    payload.parse_quality = {
      artifact_id: "parsed-structure-v1",
      artifact_sha256: "b".repeat(64),
      schema_version: "parsed-structure-v1",
      parser_name: "charter-html",
      parser_version: "2",
      quality_policy_version: "charter-parse-quality-v1",
      status: "WARNING",
      blocking_for_extraction: false,
      blocking_for_completion: true,
      counts: { blocker: 0, warning: 1, info: 0 },
      diagnostics: [
        {
          diagnostic_id: "diag_aaaaaaaaaaaaaaaaaaaaaaaa",
          code: "TABLE_RELATION_LOST",
          severity: "WARNING",
          policy_version: "charter-parse-quality-v1",
          details: {
            reason: "ROW_INCOMPLETE",
            table_id: "table_1",
            expected_columns: 3,
          },
          locators: [{ page: 3, x: 72, y: 700 }],
          quote: "英语专业 | 视力要求",
          start_utf8: 20,
          end_utf8: 41,
        },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.get(".charter-parse-quality-badge").text()).toContain(
      "解析需处理",
    );
    const panel = wrapper.get(".charter-parse-quality-panel");
    expect(panel.attributes("open")).toBeDefined();
    expect(panel.text()).toContain("TABLE_RELATION_LOST");
    expect(panel.text()).toContain("第 3 页");
    expect(panel.text()).toContain("英语专业 | 视力要求");
    expect(wrapper.text()).toContain("解析质量问题阻止完成审核");
    expect(wrapper.text()).toContain("无候选不等于无规则");
    expect(wrapper.text()).not.toContain("当前文档没有需要核对的规则候选");
    expect(
      wrapper.find('[data-parse-diagnostic-filter="warning"]').exists(),
    ).toBe(true);
    wrapper.unmount();
  });

  it("shows complete clause contexts as read-only extraction diagnostics", async () => {
    const payload = reviewPayload() as any;
    const contextText =
      "13.航空服务艺术与管理专业报考条件\n（1）男生身高175厘米～185厘米；";
    payload.clause_contexts = [
      {
        context_id: "rcc_aaaaaaaaaaaaaaaaaaaaaaaa",
        grouping_version: "complete-clause-context-v2",
        grouping_basis: "CLAUSE_GROUP",
        doc_id: payload.selected_document.doc_id,
        source_section:
          "九、录取原则、规则及要求 > 13. 航空服务艺术与管理专业报考条件",
        start: 10,
        end: 80,
        text: contextText,
        text_sha256: "a".repeat(64),
        lead_unit_id: "rsu_title",
        members: [
          {
            unit_id: "rsu_title",
            start: 10,
            end: 34,
            relative_start: 0,
            relative_end: 24,
            unit_type: "ARTICLE",
            unit_role: "BODY",
            text_sha256: "b".repeat(64),
          },
          {
            unit_id: "rsu_item_1",
            start: 35,
            end: 80,
            relative_start: 25,
            relative_end: 70,
            unit_type: "ITEM",
            unit_role: "BODY",
            text_sha256: "c".repeat(64),
          },
        ],
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const panel = wrapper.get(
      '[data-testid="charter-clause-context-panel"]',
    );
    expect(panel.text()).toContain("完整条款上下文");
    expect(panel.text()).toContain("1 个上下文");
    expect(panel.text()).toContain("complete-clause-context-v2");
    expect(panel.text()).toContain("只读");
    expect(panel.findAll("button")).toHaveLength(0);

    const item = panel.get(
      '[data-testid="charter-clause-context-item"]',
    );
    expect(item.text()).toContain(
      "九、录取原则、规则及要求 > 13. 航空服务艺术与管理专业报考条件",
    );
    expect(item.text()).toContain("显式条款结构");
    expect(item.text()).toContain(contextText);
    expect(item.text()).toContain("2 个来源单元");

    const members = item.findAll(
      '[data-testid="charter-clause-context-member"]',
    );
    expect(members).toHaveLength(2);
    expect(members[0].text()).toContain("rsu_title");
    expect(members[0].text()).toContain(
      "原文位置（Unicode 字符） 10–34",
    );
    expect(members[0].text()).toContain("上下文内 0–24");
    expect(members[1].text()).toContain("rsu_item_1");
    expect(members[1].text()).toContain(
      "原文位置（Unicode 字符） 35–80",
    );
    expect(members[1].text()).toContain("上下文内 25–70");
    wrapper.unmount();
  });

  it("lists extracting, review-ready and reviewing batches", async () => {
    const requestedStatuses: string[] = [];
    const batches = [
      batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
      batchPayload({
        batchId: "batch-2",
        status: "REVIEWING",
        createdAt: "2026-12-03T09:00:00Z",
        releaseId: "release-reviewing",
        sourceSnapshotSha256: "b".repeat(64),
      }),
      batchPayload({
        batchId: "batch-extracting",
        status: "EXTRACTING",
        createdAt: "2026-12-03T11:00:00Z",
        releaseId: "release-extracting",
        sourceSnapshotSha256: "c".repeat(64),
      }),
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          const status = url.searchParams.get("status") ?? "";
          requestedStatuses.push(status);
          return jsonResponse({
            batches: batches.filter((batch) => batch.status === status),
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/available-provinces") {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(reviewPayload());
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(requestedStatuses.sort()).toEqual([
      "EXTRACTING",
      "REVIEWING",
      "REVIEW_READY",
    ]);
    const batchValues = wrapper
      .get(".charter-review-picker select")
      .findAll("option")
      .map((option) => option.attributes("value"));
    expect(batchValues).toEqual([
      "",
      "batch-extracting",
      "batch-1",
      "batch-2",
    ]);
    wrapper.unmount();
  });

  it("shows non-applicable counts without the binding exception panel", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: [
              "RULE_REVIEWER",
              "RULE_PUBLISHER",
              "DATA_GOVERNANCE",
            ],
          });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          const status = url.searchParams.get("status");
          return jsonResponse({
            batches:
              status === "REVIEW_READY"
                ? [batchPayload({ batchId: "batch-1", status })]
                : [],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({
            rule_set: {
              rule_set_id: "rule-set-1",
              batch_id: "batch-1",
              doc_id: "charter:00000000-0000-0000-0000-000000000001",
              revision: 1,
              status: "REVIEW_READY",
              selected_provinces: ["湖南"],
              rule_count: 5,
              rules_sha256: "a".repeat(64),
              approved_by: "reviewer",
              approved_at: "2026-12-04T10:00:00Z",
              error_message: "",
            },
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/rule-set-1/readiness"
        ) {
          return jsonResponse({
            rule_set_id: "rule-set-1",
            status: "REVIEW_READY",
            publish_ready: false,
            blocking_reasons: ["PROVINCE_PROJECTION_NOT_READY"],
            view_confirmed: false,
            view_confirmed_by: "",
            view_confirmed_at: null,
            provinces: [
              {
                province: "湖南",
                application_year: 2025,
                projection_count: 1,
                not_applicable_count: 4,
                clean_count: 1,
                high_risk_count: 0,
                exception_count: 0,
                pending_count: 0,
                stale_count: 0,
                sample_passed_count: 0,
                sample_pending_count: 1,
                sample_failed_count: 0,
                activation_status: "PENDING",
                adapter_version: "hunan-2025-v1",
                adapter_sha256: "b".repeat(64),
                plan_snapshot_sha256: "c".repeat(64),
                ready_for_publish: true,
                ready_for_activation: true,
                blocking_reasons: [],
              },
            ],
          });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(reviewPayload());
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );
    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(wrapper.text()).toContain("本省不招生");
    expect(wrapper.text()).not.toContain("省份绑定异常处置");
    expect(
      wrapper
        .get('a[href="/admin/rule-set-view.html?rule_set_id=rule-set-1"]')
        .text(),
    ).toBe("查看规则集内容");
    const publish = wrapper
      .findAll("button")
      .find((button) => button.text() === "请先查看并确认");
    expect(publish?.attributes("disabled")).toBeDefined();
    wrapper.unmount();
  });

  it("treats quality sampling as optional and refreshes readiness after audit", async () => {
    let readinessCalls = 0;
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        requests.push(url.pathname + url.search);
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: [
              "RULE_REVIEWER",
              "RULE_PUBLISHER",
              "DATA_GOVERNANCE",
            ],
          });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches:
              url.searchParams.get("status") === "REVIEW_READY"
                ? [batchPayload({ batchId: "batch-1", status: "REVIEW_READY" })]
                : [],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({
            rule_set: {
              rule_set_id: "rule-set-1",
              batch_id: "batch-1",
              doc_id: "charter:00000000-0000-0000-0000-000000000001",
              revision: 1,
              status: "PUBLISHED",
              selected_provinces: ["湖南"],
              rule_count: 2,
              rules_sha256: "a".repeat(64),
              approved_by: "reviewer",
              approved_at: "2026-12-04T10:00:00Z",
              error_message: "",
            },
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/rule-set-1/readiness"
        ) {
          readinessCalls += 1;
          return jsonResponse({
            rule_set_id: "rule-set-1",
            status: "PUBLISHED",
            publish_ready: true,
            blocking_reasons: [],
            view_confirmed: true,
            view_confirmed_by: "reviewer",
            view_confirmed_at: "2026-12-04T10:00:00Z",
            provinces: [
              {
                province: "湖南",
                application_year: 2025,
                projection_count: 4,
                not_applicable_count: 2,
                clean_count: 2,
                high_risk_count: 2,
                exception_count: 0,
                pending_count: 0,
                stale_count: 0,
                sample_passed_count: 0,
                sample_pending_count: 2,
                sample_failed_count: 0,
                high_risk_passed_count: 2,
                activation_status: "PENDING",
                adapter_version: "hunan-2025-v1",
                adapter_sha256: "b".repeat(64),
                plan_snapshot_sha256: "c".repeat(64),
                ready_for_publish: true,
                ready_for_activation: true,
                blocking_reasons: [],
              },
            ],
          });
        }
        if (url.pathname === "/v1/admin/rule-province-projections") {
          return jsonResponse({
            provinces: [
              {
                rule_set_id: "rule-set-1",
                province: "湖南",
                application_year: 2025,
                projection_count: 4,
                not_applicable_count: 2,
                clean_count: 2,
                high_risk_count: 2,
                exception_count: 0,
                pending_count: 0,
                stale_count: 0,
                sample_pending_count: 2,
                sample_failed_count: 0,
                activation_status: "PENDING",
              },
            ],
          });
        }
        if (url.pathname === "/v1/admin/rule-binding-samples") {
          return jsonResponse({ samples: [] });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(reviewPayload());
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    expect(
      wrapper
        .findAll("button")
        .some((button) => button.text() === "去完成抽样"),
    ).toBe(false);
    const enable = wrapper
      .findAll("button")
      .find((button) => button.text() === "启用省份");
    expect(enable).toBeTruthy();
    expect(enable!.attributes("disabled")).toBeUndefined();

    const qualityAuditButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "投影与质量抽检");
    expect(qualityAuditButton).toBeTruthy();

    await qualityAuditButton!.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("投影与质量抽检");
    expect(requests).toContain(
      "/v1/admin/rule-province-projections?rule_set_id=rule-set-1",
    );

    const close = wrapper
      .findAll("button")
      .find((button) => button.text() === "关闭");
    expect(close).toBeTruthy();
    await close!.trigger("click");
    await flushPromises();

    expect(readinessCalls).toBe(2);
    expect(
      wrapper
        .findAll("button")
        .find((button) => button.text() === "启用省份")!
        .attributes("disabled"),
    ).toBeUndefined();
    wrapper.unmount();
  });

  it("retries readiness and clears a stale storage error after recovery", async () => {
    vi.useFakeTimers();
    let readinessCalls = 0;
    const payload = reviewPayload() as any;
    const ruleSet = {
      rule_set_id: "rule-set-1",
      batch_id: "batch-1",
      doc_id: "charter:00000000-0000-0000-0000-000000000001",
      revision: 1,
      status: "PROJECTING",
      selected_provinces: ["湖南"],
      rule_count: 1,
      rules_sha256: "a".repeat(64),
      approved_by: "reviewer",
      approved_at: "2026-12-04T10:00:00Z",
      error_message: "",
    };
    const readiness = {
      rule_set_id: "rule-set-1",
      status: "PROJECTING",
      publish_ready: false,
      blocking_reasons: ["PROVINCE_PROJECTION_NOT_READY"],
      view_confirmed: false,
      view_confirmed_by: "",
      view_confirmed_at: null,
      provinces: [],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: ruleSet });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/rule-set-1/readiness"
        ) {
          readinessCalls += 1;
          if (readinessCalls === 1) {
            return new Response(
              JSON.stringify({ message: "ADMIN_STORE_UNAVAILABLE" }),
              {
                status: 503,
                headers: { "Content-Type": "application/json" },
              },
            );
          }
          return jsonResponse(readiness);
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    try {
      await flushPromises();
      const dialog = document.body.querySelector('[role="alertdialog"]');
      expect(
        dialog?.querySelector("#operation-error-message")?.textContent,
      ).toContain("后台存储暂时不可用");
      document.body
        .querySelector<HTMLButtonElement>(".operation-error-primary")
        ?.click();
      await flushPromises();

      await vi.advanceTimersByTimeAsync(2000);
      await flushPromises();

      expect(readinessCalls).toBeGreaterThan(1);
      expect(wrapper.find(".background-error-notice").exists()).toBe(false);
      expect(document.body.querySelector('[role="alertdialog"]')).toBeNull();
    } finally {
      wrapper.unmount();
      vi.useRealTimers();
    }
  });

  it("shows a grouped article failure on the affected numbered item", async () => {
    const payload = unsupportedSourceUnitReviewPayload();
    const items = [
      {
        unitId: "rsu_111111111111111111111111",
        text: "1.北京-都柏林国际学院外语单科成绩不得低于110分。",
        disposition: "RULE",
        failureCode: "",
        failureMessage: "",
      },
      {
        unitId: "rsu_222222222222222222222222",
        text:
          "2.交通运输类、生物医学工程、生物技术等专业色盲限报，" +
          "化学生物学、生物医学工程（化生医工交叉双学士学位）等专业色盲、色弱限报。",
        disposition: "UNSUPPORTED",
        failureCode: "EVIDENCE_QUOTE_AMBIGUOUS",
        failureMessage:
          "EVIDENCE_QUOTE_AMBIGUOUS:" +
          "rsu_222222222222222222222222:生物医学工程",
      },
      {
        unitId: "rsu_333333333333333333333333",
        text: "3.英语专业只招收英语考生。",
        disposition: "RULE",
        failureCode: "",
        failureMessage: "",
      },
      {
        unitId: "rsu_444444444444444444444444",
        text:
          "4.在京招生的外培计划专业，外语单科成绩不得低于120分。",
        disposition: "RULE",
        failureCode: "",
        failureMessage: "",
      },
    ];
    const fullText = [
      "第十五条 专业录取的特殊要求和限制条件",
      ...items.map((item) => item.text),
    ].join("\n");
    payload.batch.extraction_contract_version = "SOURCE_UNIT_COVERAGE_V1";
    payload.review_validity = "STALE";
    payload.review_blockers = [];
    payload.candidates = [];
    payload.full_text = fullText;
    payload.documents[0].candidate_count = 0;
    payload.selected_document.candidate_count = 0;
    payload.source_units = items.map((item) => ({
      unit_id: item.unitId,
      clause_group_id: "rsg_article_15",
      source_section:
        "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
      start: fullText.indexOf(item.text),
      end: fullText.indexOf(item.text) + item.text.length,
      text: item.text,
      text_sha256: "a".repeat(64),
      unit_type: "ARTICLE",
      unit_role: "BODY",
      hard_cue: item.disposition === "UNSUPPORTED",
      hard_cue_kinds:
        item.disposition === "UNSUPPORTED" ? ["PHYSICAL_EXAM"] : [],
      disposition: item.disposition,
      disposition_source: "MODEL_SOURCE_UNIT_V1",
      failure_code: item.failureCode,
      failure_message: item.failureMessage,
      attempt_count: item.disposition === "UNSUPPORTED" ? 4 : 1,
      split_depth: item.disposition === "UNSUPPORTED" ? 3 : 0,
      candidate_ids: [],
    }));
    payload.coverage = {
      ...payload.coverage,
      total_units: 4,
      hard_cue_units: 1,
      disposed_units: 4,
      unresolved_units: 1,
      unsupported_units: 1,
      rule_units: 3,
      candidate_count: 0,
    };
    payload.feedbacks = [
      {
        feedback_id: "feedback-wrong-kind",
        doc_id: payload.selected_document.doc_id,
        candidate_id: "",
        feedback_kind: "MISSING_ADVISORY",
        reason_code: "ADVISORY_NOT_EXTRACTED",
        reason_label: "漏掉了资格风险提醒",
        review_note: "遗漏",
        clause_id: "rsu_222222222222222222222222",
        clause_section:
          "第四章 录取 > 第十五条 专业录取的特殊要求和限制条件",
        clause_start: 0,
        clause_end: 20,
        clause_text: items[1].text,
        clause_sha256: "a".repeat(64),
        semantic_rule_id: "",
        source_unit_ids: ["rsu_222222222222222222222222"],
        clause_group_id: "rsg_article_15",
        evidence_ids: [],
        target_contract_version: "SOURCE_UNIT_FEEDBACK_V1",
        reviewed_by: "reviewer",
        created_at: "2026-12-18T16:25:38+08:00",
        reextraction_job_id: "job-wrong-kind",
        reextraction_status: "FAILED",
      },
    ];
    payload.jobs = [
      {
        job_id: "job-wrong-kind",
        feedback_id: "feedback-wrong-kind",
        status: "FAILED",
        error_message: "REEXTRACTION_FEEDBACK_UNRESOLVED",
      },
    ];
    let postedFeedback: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (
          url.pathname ===
            "/v1/admin/charter-rule-reviews/batch-1/feedback" &&
          init?.method === "POST"
        ) {
          postedFeedback = JSON.parse(String(init.body));
          return jsonResponse(payload);
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const clause = wrapper
      .findAll(".charter-clause")
      .find((item) => item.text().includes("第十五条"));
    expect(clause).toBeDefined();
    expect(clause!.text()).toContain(
      "本条共 4 项，其中 1 项抽取失败",
    );
    expect(clause!.text()).toContain("第 2 点");
    expect(clause!.text()).toContain(
      "证据片段“生物医学工程”在原文中出现多次，无法唯一定位",
    );
    expect(clause!.text()).not.toContain(
      "自动抽取已执行，但这条内容无法结构化",
    );
    expect(
      clause!
        .findAll("button")
        .some((button) => button.text() === "处理第 2 点异常"),
    ).toBe(true);
    expect(
      clause!
        .findAll("button")
        .some((button) => button.text() === "重新抽取提醒"),
    ).toBe(false);
    expect(
      clause!
        .findAll("button")
        .some((button) => button.text() === "重试最近任务"),
    ).toBe(false);
    expect(clause!.text()).toContain(
      "本次按“资格风险提醒”重抽，但未生成提醒",
    );
    const ruleReextract = clause!
      .findAll("button")
      .find((button) => button.text() === "重新抽取第 2 点规则");
    expect(ruleReextract).toBeTruthy();
    await ruleReextract!.trigger("click");

    const modal = wrapper.get(".charter-feedback-modal");
    expect(modal.text()).toContain("重新抽取该子项规则");
    expect(modal.get("blockquote").text()).toContain(
      "2.交通运输类、生物医学工程、生物技术",
    );
    expect(
      (
        modal.get(
          'input[type="radio"][value="MISSING_HARD_REQUIREMENT"]',
        ).element as HTMLInputElement
      ).checked,
    ).toBe(true);
    await modal
      .get("textarea")
      .setValue("上次是硬规则抽取失败，请按第十五条第 2 点重新抽取。");
    await modal
      .findAll("button")
      .find((button) => button.text() === "提交并重新抽取")!
      .trigger("click");
    await flushPromises();

    expect(postedFeedback).toMatchObject({
      feedback_kind: "MISSING_RULE",
      reason_code: "MISSING_HARD_REQUIREMENT",
      source_unit_ids: ["rsu_222222222222222222222222"],
      target_contract_version: "SOURCE_UNIT_FEEDBACK_V1",
    });
    wrapper.unmount();
  });

  it("shows exclusions for an explicit all-major rule", async () => {
    const payload = reviewPayload() as any;
    const candidate = payload.candidates[0];
    const excludedNames = [
      "公共事业管理",
      "健康服务与管理",
      "健康服务与管理(中外合作办学)",
      "法学",
      "养老服务管理",
      "大数据管理与应用",
      "知识产权",
      "运动康复",
      "医疗保险",
    ];
    payload.batch.candidate_count = 1;
    payload.candidates = [candidate];
    candidate.source_section = "第四章 录取规则 > 第十六条";
    candidate.source_text =
      "学校2025年招生专业中除公共事业管理、健康服务与管理等专业外，" +
      "其余专业均不接收色盲色弱考生就读。";
    candidate.rule_template_semantic = {
      template_id: "rule_template_all_majors_except",
      applicability_mode: "ALL_PLAN_PROVINCES",
      applicable_provinces: [],
      excluded_provinces: [],
      source_scope_basis: "ALL_MAJORS_EXPLICIT",
      source_major_names: [],
      all_majors_explicit: true,
    };
    candidate.normalized_rule_json = JSON.stringify({
      rule_key: "AHMU_2025_COLOR_VISION_RESTRICTION_color_weak",
      rule_type: "PHYSICAL_RESTRICTION",
      scope_basis: "ALL_MAJORS_EXPLICIT",
      major_names: [],
      major_scope_items: [
        {
          relation: "ALL_MAJORS",
          source_name: "学校2025年招生",
        },
        ...excludedNames.map((sourceName) => ({
          relation: "EXCLUDED",
          source_name: sourceName,
        })),
      ],
      expression: {
        op: "EQ",
        field: "physical_exam.color_vision",
        value: "COLOR_WEAK",
      },
      reason_code: "COLOR_WEAK_RESTRICTED_MAJOR",
    });
    candidate.scope_compilation.scope_basis = "ALL_MAJORS_EXPLICIT";
    candidate.scope_compilation.source_major_names = [];
    candidate.scope_compilation.compiled_scope_status = "ALL_MAJORS";

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/rule-extraction-batches") {
          return jsonResponse({
            batches: [
              batchPayload({ batchId: "batch-1", status: "REVIEW_READY" }),
            ],
          });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-sets/available-provinces"
        ) {
          return jsonResponse({ provinces: ["湖南"] });
        }
        if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
          return jsonResponse({ rule_set: null });
        }
        if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
          return jsonResponse(payload);
        }
        throw new Error(`unexpected request: ${url.toString()}`);
      }),
    );

    const wrapper = mount(CharterRuleReviewPage);
    await flushPromises();

    const scope = wrapper.get(
      '.charter-rule-statement [data-kind="scope"]',
    );
    expect(scope.text()).toContain("除以下专业外的全部招生专业");
    expect(scope.text()).toContain("排除专业");
    for (const name of excludedNames) {
      expect(scope.text()).toContain(name);
    }
    expect(scope.text()).not.toContain("学校2025年招生");
    wrapper.unmount();
  });
});
