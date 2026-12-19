import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import MajorClassResolutionPage from "./MajorClassResolutionPage.vue";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

const proposed = {
  resolution_id: "resolution-1",
  university_id: 2360,
  university_name: "长沙理工大学",
  application_year: 2025,
  source_revision_id: "revision-1",
  source_class_name: "设计艺术类",
  normalized_class_name: "设计艺术类",
  status: "PROPOSED",
  standard_class_code: "1305",
  standard_class_name: "设计学类",
  member_major_names: [
    "视觉传达设计",
    "环境设计",
    "工艺美术",
    "数字媒体艺术",
  ],
  evidence_summary: "国家专业代码族 1305；所属学院：设计艺术学院",
  evidence_json: "[]",
  evidence_sha256: "a".repeat(64),
  resolution_scope_key: "",
  version: 1,
  impact_rule_count: 3,
  impact_major_group_count: 2,
  decision_note: "",
  confirmed_by: "",
  confirmed_at: null,
  created_at: "2026-12-14T10:00:00Z",
};

const proposedAcademicUnit = {
  resolution_id: "academic-unit-resolution-1",
  university_id: 1676,
  university_name: "北京工业大学",
  application_year: 2025,
  source_revision_id: "revision-1",
  source_unit_name: "北京工业大学北京-都柏林国际学院",
  normalized_unit_name: "北京工业大学北京-都柏林国际学院",
  status: "PROPOSED",
  member_offerings: [
    {
      major_name: "电子信息工程",
      plan_program_type: "OTHER",
    },
    {
      major_name: "软件工程",
      plan_program_type: "OTHER",
    },
  ],
  available_offerings: [
    {
      major_name: "电子信息工程",
      plan_program_type: "NORMAL",
      tuition: 5000,
      major_groups: ["（102）"],
    },
    {
      major_name: "电子信息工程",
      plan_program_type: "OTHER",
      tuition: 95000,
      major_groups: ["（203）"],
    },
    {
      major_name: "软件工程",
      plan_program_type: "OTHER",
      tuition: 95000,
      major_groups: ["（203）"],
    },
  ],
  available_provinces: ["湖南"],
  not_offered_provinces: [],
  evidence_summary: "根据章程中的学院事实与当前招生计划生成唯一候选。",
  evidence_json: "[]",
  evidence_sha256: "b".repeat(64),
  plan_snapshot_sha256: "c".repeat(64),
  version: 1,
  impact_rule_count: 1,
  impact_major_group_count: 1,
  decision_note: "",
  confirmed_by: "",
  confirmed_at: null,
  created_at: "2026-12-18T10:00:00Z",
};

const officialDirectoryDetail = {
  snapshot_id: "snapshot-1",
  university_id: 1676,
  university_name: "北京工业大学",
  application_year: 2025,
  source_url:
    "https://admissions.bjut.edu.cn/2025/major-directory.html",
  source_version: "2025-v1",
  fetched_at: "2026-12-19T08:00:00Z",
  media_type: "text/html",
  file_name: "major-directory.html",
  source_kind: "AUTO_DISCOVERY",
  content_sha256: "a".repeat(64),
  content_size: 2048,
  parser_version: "school-major-directory-v1",
  latest_run_id: "run-1",
  latest_extraction_method: "MODEL_ASSISTED",
  latest_status: "NEEDS_REVIEW",
  candidate_count: 1,
  issue_count: 1,
  raw_content_url:
    "/v1/admin/school-major-directories/snapshot-1/raw",
  created_by: "governor-1",
  created_at: "2026-12-19T08:01:00Z",
  runs: [
    {
      run_id: "run-1",
      snapshot_id: "snapshot-1",
      extraction_method: "MODEL_ASSISTED",
      parser_version: "school-major-directory-v1",
      status: "NEEDS_REVIEW",
      candidates: [
        {
          class_name: "材料类",
          normalized_class_name: "材料类",
          complete: true,
          members: [
            {
              national_major_code: "080401",
              school_major_name: "材料科学与工程",
              base_major_name: "材料科学与工程",
            },
            {
              national_major_code: "080402T",
              school_major_name: "材料物理",
              base_major_name: "材料物理",
            },
          ],
          evidence: [
            {
              quote: "材料类：包含专业：材料科学与工程、材料物理",
              start_offset: 0,
              end_offset: 63,
              quote_sha256: "b".repeat(64),
            },
          ],
          extraction_method: "MODEL_ASSISTED",
        },
      ],
      issues: [
        {
          code: "NON_COMPLETE_MEMBER_NOTE",
          message: "备注仅包含局部说明，不能作为完整成员定义",
        },
      ],
      output_sha256: "c".repeat(64),
      created_by: "governor-1",
      created_at: "2026-12-19T08:02:00Z",
    },
  ],
};

const discoveryJob = {
  job_id: "discovery-job-1",
  university_id: 1676,
  university_name: "北京工业大学",
  university_website: "https://www.bjut.edu.cn/",
  application_year: 2025,
  source_revision_id: "revision-1",
  trigger_class_names: ["材料类"],
  status: "NEEDS_MATERIAL",
  attempt_count: 3,
  max_attempts: 3,
  progress_stage: "NEEDS_MATERIAL",
  progress_detail: "自动发现连续失败，需要人工上传官方目录",
  source_candidates: [
    {
      url: "https://admissions.bjut.edu.cn/2025/major-directory.html",
      origin: "CHARTER_LINK",
      explicit: true,
    },
  ],
  attempt_history: [
    {
      attempt: 3,
      url: "https://admissions.bjut.edu.cn/2025/major-directory.html",
      origin: "CHARTER_LINK",
      stage: "FETCHED",
      error_kind: "NETWORK",
      error_code: "DIRECTORY_FETCH_NETWORK_FAILED",
      error_message: "官方网站暂时无法访问",
      http_status: 0,
      media_type: "",
      content_sha256: "",
      redirect_chain: [],
      started_at: "2026-12-19T08:00:00Z",
      finished_at: "2026-12-19T08:00:01Z",
      matched_classes: [],
    },
  ],
  last_error_kind: "NETWORK",
  last_error_code: "DIRECTORY_FETCH_NETWORK_FAILED",
  error_message: "官方网站暂时无法访问",
  last_http_status: 0,
  http_metadata: {},
  result_json: {},
  next_attempt_at: null,
  lease_owner: "",
  lease_epoch: 0,
  lease_expires_at: null,
  heartbeat_at: null,
  deadline_at: null,
  snapshot_id: "",
  extraction_run_id: "",
  resolution_mode: "",
  requeued_rule_set_count: 0,
  force_refresh: false,
  created_by: "worker",
  updated_by: "worker",
  created_at: "2026-12-19T08:00:00Z",
  updated_at: "2026-12-19T08:00:00Z",
  started_at: "2026-12-19T08:00:00Z",
  completed_at: "2026-12-19T08:00:01Z",
};

const nationalCatalogFull = {
  versions: [
    {
      catalog_version: "cn-undergraduate-2025-full-v1",
      effective_year: 2025,
      source_uri:
        "http://www.moe.gov.cn/srcsite/A08/moe_1034/s4930/202504/W020250422312780837078.pdf",
      content_sha256:
        "064d7b4d8d48fc203bf1be769a1022efa8d206bb0374c78b22823f60e56f04f8",
      coverage_status: "COMPLETE",
      is_sealed: true,
      created_at: "2026-12-19T06:01:20Z",
      class_count: 93,
      major_count: 845,
      basic_major_count: 319,
      special_major_count: 372,
      state_controlled_major_count: 154,
    },
    {
      catalog_version: "cn-undergraduate-2025-partial-v1",
      effective_year: 2025,
      source_uri: "https://www.moe.gov.cn/",
      content_sha256:
        "790046393ef00e909f21d46f44596e2146766346ab2507994fe039ead2665979",
      coverage_status: "PARTIAL",
      is_sealed: true,
      created_at: "2026-12-14T08:03:25Z",
      class_count: 3,
      major_count: 0,
      basic_major_count: 0,
      special_major_count: 0,
      state_controlled_major_count: 0,
    },
  ],
  catalog_version: "cn-undergraduate-2025-full-v1",
  classes: [
    {
      class_code: "0804",
      class_name: "材料类",
      class_order: 1,
      major_count: 2,
      majors: [
        {
          major_code: "080401",
          major_name: "材料科学与工程",
          major_type: "BASIC",
          member_order: 1,
        },
        {
          major_code: "080402T",
          major_name: "材料物理",
          major_type: "SPECIAL",
          member_order: 2,
        },
      ],
    },
    {
      class_code: "0818",
      class_name: "交通运输类",
      class_order: 2,
      major_count: 1,
      majors: [
        {
          major_code: "081801",
          major_name: "交通运输",
          major_type: "BASIC",
          member_order: 1,
        },
      ],
    },
  ],
};

describe("major class resolution page", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    window.history.replaceState(null, "", "/");
  });

  it("confirms a proposed mapping and shows its rule impact", async () => {
    let decision: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["DATA_GOVERNANCE", "RULE_REVIEWER"],
          });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [proposed] });
        }
        if (
          url ===
          "/v1/admin/major-class-resolutions/resolution-1:decide"
        ) {
          decision = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...proposed,
            resolution_id: "resolution-2",
            status: "AUTO_VERIFIED",
            confirmed_by: "governor",
            version: 2,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain("设计艺术类");
    expect(wrapper.text()).toContain("待确认推荐映射");
    expect(wrapper.text()).toContain("影响 3 条规则");
    expect(wrapper.text()).toContain("2 个专业组");
    expect(wrapper.text()).toContain("视觉传达设计");

    await wrapper
      .findAll("button")
      .find((button) => button.text() === "采用推荐映射")!
      .trigger("click");
    await flushPromises();

    expect(decision).toMatchObject({
      action: "CONFIRM",
      member_major_names: [
        "视觉传达设计",
        "环境设计",
        "工艺美术",
        "数字媒体艺术",
      ],
    });
    expect(wrapper.text()).toContain("专业类别映射已确认");
    wrapper.unmount();
  });

  it("shows catalog source and members for an auto-verified class", async () => {
    const verified = {
      ...proposed,
      resolution_id: "resolution-verified",
      normalized_class_name: "计算机类",
      source_class_name: "计算机类",
      status: "AUTO_VERIFIED",
      standard_class_code: "0809",
      standard_class_name: "计算机类",
      catalog_version: "cn-undergraduate-2025-full-v1",
      catalog_source_uri: "https://www.moe.gov.cn/catalog/2025",
      catalog_content_sha256: "c".repeat(64),
      catalog_coverage_status: "COMPLETE",
      definition_key: "school:1676:2025:计算机类",
      source_type: "NATIONAL_CATALOG",
      source_version: "cn-undergraduate-2025-full-v1",
      input_sha256: "d".repeat(64),
      member_major_names: ["计算机科学与技术", "信息安全"],
      member_majors: [
        {
          national_major_code: "080901",
          national_major_name: "计算机科学与技术",
          school_major_name: "计算机科学与技术",
          base_major_name: "计算机科学与技术",
        },
        {
          national_major_code: "080904K",
          national_major_name: "信息安全",
          school_major_name: "信息安全",
          base_major_name: "信息安全",
        },
      ],
      evidence_summary:
        "完整国家本科专业目录 cn-undergraduate-2025-full-v1 标准专业类 0809 计算机类，包含 2 个标准成员专业",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [verified] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain("已核验通过");
    expect(wrapper.text()).toContain(
      "目录版本 cn-undergraduate-2025-full-v1",
    );
    expect(wrapper.text()).toContain(
      "目录来源 https://www.moe.gov.cn/catalog/2025",
    );
    expect(wrapper.text()).toContain("目录覆盖 完整目录");
    expect(wrapper.text()).toContain("080901 · 计算机科学与技术");
    expect(wrapper.text()).toContain("080904K · 信息安全");
    expect(wrapper.text()).not.toContain("采用推荐映射");
    wrapper.unmount();
  });

  it("shows the national major catalog as a read-only peer tab", async () => {
    window.history.replaceState(
      null,
      "",
      "/admin/major-class-resolutions.html?tab=national-catalog",
    );
    const requestedURLs: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        requestedURLs.push(url);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (
          url ===
          "/v1/admin/major-catalogs?catalog_version=cn-undergraduate-2025-partial-v1"
        ) {
          return jsonResponse({
            ...nationalCatalogFull,
            catalog_version: "cn-undergraduate-2025-partial-v1",
            classes: [
              {
                class_code: "0809",
                class_name: "计算机类",
                class_order: 1,
                major_count: 0,
                majors: [],
              },
            ],
          });
        }
        if (url === "/v1/admin/major-catalogs") {
          return jsonResponse(nationalCatalogFull);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    const activeTab = wrapper
      .findAll(".scope-resolution-tabs button")
      .find((button) => button.classes().includes("active"));
    expect(activeTab?.text()).toBe("国家专业目录");
    expect(wrapper.text()).toContain("国家本科专业目录");
    expect(wrapper.text()).toContain("93");
    expect(wrapper.text()).toContain("845");
    expect(wrapper.text()).toContain("319");
    expect(wrapper.text()).toContain("已封存（不可修改）");
    expect(wrapper.text()).toContain("080401");
    expect(wrapper.text()).toContain("材料科学与工程");
    expect(wrapper.text()).toContain("基本专业");

    await wrapper
      .findAll(".national-catalog-class-button")
      .find((button) => button.text().includes("交通运输类"))!
      .trigger("click");
    expect(wrapper.text()).toContain("0818 · 交通运输类");
    expect(wrapper.text()).toContain("081801");

    const searchInput = wrapper.get(
      'input[placeholder="输入专业类、专业名称或代码"]',
    );
    await searchInput.setValue("080402T");
    expect(wrapper.text()).toContain("1 个专业类");
    expect(wrapper.text()).toContain("0804 · 材料类");
    expect(wrapper.text()).toContain("材料物理");
    expect(wrapper.text()).toContain("特设专业");

    await searchInput.setValue("");
    await wrapper.get("select").setValue(
      "cn-undergraduate-2025-partial-v1",
    );
    await flushPromises();
    expect(requestedURLs).toContain(
      "/v1/admin/major-catalogs?catalog_version=cn-undergraduate-2025-partial-v1",
    );
    expect(wrapper.text()).toContain("部分目录");
    expect(wrapper.text()).toContain(
      "当前选择的是部分目录版本",
    );
    expect(wrapper.text()).toContain("计算机类");
    expect(wrapper.text()).toContain(
      "当前目录版本未包含该专业类的成员专业",
    );
    wrapper.unmount();
  });

  it("shows complete plan member note evidence and variants", async () => {
    const verified = {
      ...proposed,
      resolution_id: "resolution-plan-note",
      normalized_class_name: "材料类",
      source_class_name: "材料类",
      status: "AUTO_VERIFIED",
      standard_class_code: "0804",
      standard_class_name: "材料类",
      catalog_version: "",
      catalog_source_uri: "",
      catalog_coverage_status: "",
      definition_key: "school:1676:2025:材料类",
      source_type: "PLAN_MEMBER_NOTE",
      source_version: "e".repeat(64),
      input_sha256: "f".repeat(64),
      member_major_names: [
        "材料科学与工程",
        "材料物理（新能源材料方向）",
      ],
      member_majors: [
        {
          national_major_code: "080401",
          national_major_name: "材料科学与工程",
          school_major_name: "材料科学与工程",
          base_major_name: "材料科学与工程",
        },
        {
          national_major_code: "080402",
          national_major_name: "材料物理",
          school_major_name: "材料物理（新能源材料方向）",
          base_major_name: "材料物理",
        },
      ],
      evidence_summary:
        "招生计划完整成员备注“包含专业:材料科学与工程、材料物理（新能源材料方向）”",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [verified] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain("已核验通过");
    expect(wrapper.text()).toContain(
      "解析来源 招生计划完整成员备注",
    );
    expect(wrapper.text()).toContain(
      "招生计划完整成员备注“包含专业:材料科学与工程、材料物理（新能源材料方向）”",
    );
    expect(wrapper.text()).toContain(
      "080402 · 材料物理（新能源材料方向）",
    );
    expect(wrapper.text()).not.toContain("采用推荐映射");
    wrapper.unmount();
  });

  it("shows definition scopes and conflicts for same-name definitions", async () => {
    const first = {
      ...proposed,
      resolution_id: "resolution-scope-105",
      normalized_class_name: "工科试验班",
      source_class_name: "工科试验班",
      status: "AUTO_VERIFIED",
      source_type: "PLAN_MEMBER_NOTE",
      definition_key: "school:1676:2025:工科试验班:scope:105",
      definition_scope_json: JSON.stringify({
        province: "湖南",
        category: "物理类",
        batch: "本科批",
        major_group: "（105）",
        plan_program_type: "NORMAL",
        member_note_sha256: "a".repeat(64),
      }),
      member_major_names: ["计算机科学与技术"],
      evidence_summary: "105组完整成员备注",
    };
    const conflict = {
      ...proposed,
      resolution_id: "resolution-scope-106",
      normalized_class_name: "工科试验班",
      source_class_name: "工科试验班",
      status: "UNRESOLVED",
      source_type: "PLAN_MEMBER_NOTE_CONFLICT",
      definition_key: "school:1676:2025:工科试验班:scope:106",
      definition_scope_json: JSON.stringify({
        province: "湖南",
        category: "物理类",
        batch: "本科批",
        major_group: "（106）",
        plan_program_type: "NORMAL",
        member_note_sha256: "b".repeat(64),
      }),
      member_major_names: [],
      evidence_summary: "招生计划存在多个不同完整成员备注",
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [first, conflict] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain(
      "作用域 湖南 · 物理类 · 本科批 · （105）组 · 普通计划 · 备注哈希 aaaaaaaa",
    );
    expect(wrapper.text()).toContain(
      "作用域 湖南 · 物理类 · 本科批 · （106）组 · 普通计划 · 备注哈希 bbbbbbbb",
    );
    expect(wrapper.text()).toContain(
      "冲突：同一计划行作用域下存在多个不同定义，当前省份不能启用。",
    );
    expect(wrapper.text()).toContain("105组完整成员备注");
    expect(wrapper.text()).toContain(
      "招生计划存在多个不同完整成员备注",
    );
    wrapper.unmount();
  });

  it("marks same-layer duplicate definitions as a conflict", async () => {
    const first = {
      ...proposed,
      resolution_id: "resolution-layer-a",
      normalized_class_name: "工科试验班",
      source_class_name: "工科试验班",
      status: "AUTO_VERIFIED",
      source_type: "SCHOOL_MATERIAL",
      definition_key: "school:1676:2025:工科试验班:a",
      definition_scope_json: "{}",
      member_major_names: ["计算机科学与技术"],
    };
    const second = {
      ...first,
      resolution_id: "resolution-layer-b",
      source_type: "MANUAL_CONFIRMATION",
      definition_key: "school:1676:2025:工科试验班:b",
      member_major_names: ["软件工程"],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [first, second] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(
      wrapper.findAll(".major-class-card").every((card) =>
        card
          .text()
          .includes(
            "冲突：同一学校年度、同一类别和作用域存在多个不同定义，当前省份不能启用。",
          ),
      ),
    ).toBe(true);
    expect(wrapper.text()).toContain("计算机科学与技术");
    expect(wrapper.text()).toContain("软件工程");
    wrapper.unmount();
  });

  it("requires a reason before deferring an unresolved class", async () => {
    const unresolved = {
      ...proposed,
      resolution_id: "resolution-unresolved",
      status: "UNRESOLVED",
      standard_class_code: "",
      standard_class_name: "",
      member_major_names: [],
    };
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        requests.push(`${init?.method ?? "GET"} ${url}`);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/major-class-resolutions?")) {
          return jsonResponse({ items: [unresolved] });
        }
        if (
          url ===
          "/v1/admin/major-class-resolutions/resolution-unresolved:decide"
        ) {
          const payload = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...unresolved,
            resolution_id: "resolution-deferred",
            status: "DEFERRED",
            decision_note: payload.note,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "暂缓处理")!
      .trigger("click");
    await wrapper
      .find(".major-class-decision-dialog")
      .findAll("button")
      .find((button) => button.text() === "确认暂缓")!
      .trigger("click");
    expect(wrapper.text()).toContain("请填写处理说明");
    expect(
      requests.some((item) => item.endsWith(":decide")),
    ).toBe(false);

    await wrapper
      .get(".major-class-decision-dialog textarea")
      .setValue("当前材料不足，先暂停该学校省份启用。");
    await wrapper
      .get(".major-class-decision-dialog")
      .findAll("button")
      .find((button) => button.text() === "确认暂缓")!
      .trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("专业类别已暂缓");
    wrapper.unmount();
  });

  it("confirms an academic unit mapping from the academic-units tab", async () => {
    window.history.replaceState(
      null,
      "",
      "/admin/major-class-resolutions.html?tab=academic-units",
    );
    let decision: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/academic-unit-resolutions?")) {
          return jsonResponse({ items: [proposedAcademicUnit] });
        }
        if (
          url ===
          "/v1/admin/academic-unit-resolutions/academic-unit-resolution-1:decide"
        ) {
          decision = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...proposedAcademicUnit,
            resolution_id: "academic-unit-resolution-2",
            status: "CONFIRMED",
            version: 2,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain("范围解析");
    expect(wrapper.text()).toContain(
      "北京工业大学北京-都柏林国际学院",
    );
    expect(wrapper.text()).toContain("电子信息工程 · 其他特殊类型");
    expect(wrapper.text()).toContain("软件工程 · 其他特殊类型");

    await wrapper
      .findAll("button")
      .find((button) => button.text() === "采用推荐映射")!
      .trigger("click");
    await flushPromises();

    expect(decision).toMatchObject({ action: "CONFIRM" });
    expect(wrapper.text()).toContain("学院专业集合已确认");
    wrapper.unmount();
  });

  it("shows official directory source, checksum, evidence and failures", async () => {
    window.history.replaceState(
      null,
      "",
      "/admin/major-class-resolutions.html?tab=official-directories&snapshot_id=snapshot-1",
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (
          url.startsWith("/v1/admin/school-major-directories?")
        ) {
          return jsonResponse({
            items: [officialDirectoryDetail],
          });
        }
        if (
          url.startsWith(
            "/v1/admin/major-category-discovery-jobs?",
          )
        ) {
          return jsonResponse({ items: [discoveryJob] });
        }
        if (
          url ===
          "/v1/admin/school-major-directories/snapshot-1"
        ) {
          return jsonResponse(officialDirectoryDetail);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(wrapper.text()).toContain("官方招生目录");
    expect(wrapper.text()).toContain("北京工业大学 · 2025年");
    expect(wrapper.text()).toContain("待补充官方材料");
    expect(wrapper.text()).toContain("官方网站暂时无法访问");
    expect(wrapper.text()).toContain("第 3/3 次");
    expect(wrapper.text()).toContain("待人工核对");
    expect(wrapper.text()).toContain(
      "https://admissions.bjut.edu.cn/2025/major-directory.html",
    );
    expect(wrapper.text()).toContain("school-major-directory-v1");
    expect(wrapper.text()).toContain("完整成员列表");
    expect(wrapper.text()).toContain("材料科学与工程");
    expect(wrapper.text()).toContain(
      "材料类：包含专业：材料科学与工程、材料物理",
    );
    expect(wrapper.text()).toContain(
      "备注仅包含局部说明，不能作为完整成员定义",
    );
    expect(
      wrapper
        .findAll('a.official-raw-link')
        .some(
          (link) =>
            link.attributes("href") ===
            "/v1/admin/school-major-directories/snapshot-1/raw",
        ),
    ).toBe(true);
    wrapper.unmount();
  });

  it("uploads an official HTML snapshot with source metadata", async () => {
    window.history.replaceState(
      null,
      "",
      "/admin/major-class-resolutions.html?tab=official-directories",
    );
    let imported: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (
          url.startsWith("/v1/admin/school-major-directories?")
        ) {
          return jsonResponse({ items: [] });
        }
        if (
          url.startsWith(
            "/v1/admin/major-category-discovery-jobs?",
          )
        ) {
          return jsonResponse({ items: [discoveryJob] });
        }
        if (
          url.startsWith("/v1/admin/universities?")
        ) {
          return jsonResponse({
            universities: [
              {
                university_id: 1676,
                school_id: "10005",
                name: "北京工业大学",
                province: "北京",
              },
            ],
          });
        }
        if (
          url === "/v1/admin/school-major-directories:import"
        ) {
          imported = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse(officialDirectoryDetail);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find(
        (button) =>
          button.text() === "上传官方快照完成",
      )!
      .trigger("click");

    const sourceInput = wrapper.get(
      'input[placeholder^="https://admissions.example.edu.cn"]',
    );
    await sourceInput.setValue(
      "https://admissions.bjut.edu.cn/2025/directory.html",
    );
    await wrapper
      .findAll("input")
      .find(
        (input) =>
          input.attributes("placeholder") === "可选，例如 2025-v1",
      )!
      .setValue("2025-v1");
    const fileInput = wrapper.get('input[type="file"]');
    const file = new File(
      ["<table><tr><td>材料类</td></tr></table>"],
      "directory.html",
      { type: "text/html" },
    );
    Object.defineProperty(fileInput.element, "files", {
      value: [file],
      configurable: true,
    });
    await fileInput.trigger("change");
    expect(wrapper.text()).toContain("directory.html");
    const importButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "保存快照并解析")!
    expect(importButton.attributes("disabled")).toBeUndefined();
    await wrapper
      .get("form.official-directory-form")
      .trigger("submit");
    await vi.waitFor(() => {
      expect(imported).not.toBeNull();
    });
    await flushPromises();

    const importedBody = imported as Record<
      string,
      unknown
    > | null;
    expect(importedBody).toMatchObject({
      university_id: 1676,
      application_year: 2025,
      file_name: "directory.html",
      media_type: "text/html",
      source_url:
        "https://admissions.bjut.edu.cn/2025/directory.html",
      source_version: "2025-v1",
      discovery_job_id: "discovery-job-1",
    });
    expect(String(importedBody?.content_base64 ?? "")).not.toBe("");
    expect(wrapper.text()).toContain(
      "发现任务已按同一证据契约处理",
    );
    wrapper.unmount();
  });

  it("retries a failed official directory discovery job", async () => {
    window.history.replaceState(
      null,
      "",
      "/admin/major-class-resolutions.html?tab=official-directories",
    );
    let retriedBody: Record<string, unknown> | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (
          url.startsWith("/v1/admin/school-major-directories?")
        ) {
          return jsonResponse({ items: [] });
        }
        if (
          url.startsWith(
            "/v1/admin/major-category-discovery-jobs?",
          )
        ) {
          return jsonResponse({ items: [discoveryJob] });
        }
        if (
          url ===
          "/v1/admin/major-category-discovery-jobs/discovery-job-1:retry"
        ) {
          retriedBody = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            ...discoveryJob,
            status: "QUEUED",
            attempt_count: 0,
            error_message: "",
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "重试发现")!
      .trigger("click");
    await flushPromises();

    expect(retriedBody).toMatchObject({
      reason: "数据治理员手动重新发现学校官方招生目录",
    });
    const retriedPayload = retriedBody as Record<
      string,
      unknown
    > | null;
    expect(String(retriedPayload?.idempotency_key ?? "")).toMatch(
      /^major-category-discovery-retry:/,
    );
    expect(wrapper.text()).toContain("官方招生目录发现任务已重新排队");
    wrapper.unmount();
  });

  it("shows dependency changes, recompute status and version chains", async () => {
    window.history.replaceState(
      null,
      "",
      "/admin/major-class-resolutions.html?tab=major-class-history",
    );
    let requestedURL = "";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (
          url.startsWith(
            "/v1/admin/major-class-resolution-history?",
          )
        ) {
          requestedURL = url;
          return jsonResponse({
            changes: [
              {
                event_id: "event-1",
                recompute_job_id: "recompute-job-1",
                university_id: 1676,
                university_name: "北京工业大学",
                application_year: 2025,
                change_kind: "OFFICIAL_SNAPSHOT",
                source_id: "snapshot-2:run-2",
                source_sha256: "a".repeat(64),
                affected_class_names: ["材料类"],
                affected_provinces: ["湖南"],
                requeued_rule_set_count: 2,
                payload: {},
                detected_at: "2026-12-19T10:00:00Z",
              },
              {
                event_id: "event-2",
                recompute_job_id: "recompute-job-1",
                university_id: 1676,
                university_name: "北京工业大学",
                application_year: 2025,
                change_kind: "LEGACY_MIGRATION",
                source_id: "major-class-definition-backfill-v1",
                source_sha256: "b".repeat(64),
                affected_class_names: [
                  "材料类",
                  "交通运输类",
                ],
                affected_provinces: ["湖南"],
                requeued_rule_set_count: 1,
                payload: {},
                detected_at: "2026-12-19T09:00:00Z",
              },
            ],
            recompute_jobs: [
              {
                job_id: "recompute-job-1",
                university_id: 1676,
                university_name: "北京工业大学",
                application_year: 2025,
                status: "SUCCEEDED",
                generation: 2,
                affected_class_names: ["材料类"],
                affected_provinces: ["湖南"],
                new_version_count: 1,
                requeued_rule_set_count: 2,
                attempt_count: 1,
                last_event_kind: "OFFICIAL_SNAPSHOT",
                last_source_id: "snapshot-2:run-2",
                last_source_sha256: "a".repeat(64),
                error_message: "",
                created_at: "2026-12-19T10:00:00Z",
                updated_at: "2026-12-19T10:00:01Z",
                started_at: "2026-12-19T10:00:00Z",
                completed_at: "2026-12-19T10:00:01Z",
              },
            ],
            version_chains: [
              {
                definition_key: "school:1676:2025:材料类",
                university_id: 1676,
                university_name: "北京工业大学",
                application_year: 2025,
                normalized_class_name: "材料类",
                definition_scope_json: "{}",
                current_version: 2,
                versions: [
                  {
                    resolution_id: "resolution-2",
                    version: 2,
                    status: "AUTO_VERIFIED",
                    source_type: "SCHOOL_DIRECTORY",
                    source_version: "2025-v2",
                    catalog_version: "",
                    source_snapshot_id: "snapshot-2",
                    source_extraction_run_id: "run-2",
                    member_major_names: [
                      "材料科学与工程",
                      "材料化学",
                    ],
                    evidence_sha256: "b".repeat(64),
                    input_sha256: "b".repeat(64),
                    dependency_sha256: "b".repeat(64),
                    upstream_dependency_sha256: "b".repeat(64),
                    plan_revision_ids: ["adr_revision_2"],
                    official_snapshot_sha256s: ["c".repeat(64)],
                    plan_snapshot_sha256: "d".repeat(64),
                    decision_sha256: "",
                    created_by: "worker",
                    created_at: "2026-12-19T10:00:01Z",
                    current: true,
                  },
                  {
                    resolution_id: "resolution-1",
                    version: 1,
                    status: "AUTO_VERIFIED",
                    source_type: "SCHOOL_DIRECTORY",
                    source_version: "2025-v1",
                    catalog_version: "",
                    source_snapshot_id: "snapshot-1",
                    source_extraction_run_id: "run-1",
                    member_major_names: [
                      "材料科学与工程",
                      "材料物理",
                    ],
                    evidence_sha256: "e".repeat(64),
                    input_sha256: "e".repeat(64),
                    dependency_sha256: "e".repeat(64),
                    upstream_dependency_sha256: "e".repeat(64),
                    plan_revision_ids: ["adr_revision_1"],
                    official_snapshot_sha256s: ["f".repeat(64)],
                    plan_snapshot_sha256: "1".repeat(64),
                    decision_sha256: "",
                    created_by: "worker",
                    created_at: "2026-12-19T09:00:00Z",
                    current: false,
                  },
                ],
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(MajorClassResolutionPage);
    await flushPromises();

    expect(requestedURL).toContain(
      "/v1/admin/major-class-resolution-history?",
    );
    expect(requestedURL).toContain("limit=200");
    expect(wrapper.text()).toContain("依赖变化");
    expect(wrapper.text()).toContain("学校官方目录快照更新");
    expect(wrapper.text()).toContain("历史类别迁移回算");
    expect(wrapper.text()).toContain("受影响类别 材料类");
    expect(wrapper.text()).toContain("受影响省份 湖南");
    expect(wrapper.text()).toContain("重新排队 2 个规则集");
    expect(wrapper.text()).toContain("第 2 代");
    expect(wrapper.text()).toContain("新增版本 1 个");
    expect(wrapper.text()).toContain("当前版本");
    expect(wrapper.text()).toContain("历史版本");
    expect(wrapper.text()).toContain("官方快照 snapshot-2");
    expect(wrapper.text()).toContain("计划修订 adr_revision_2");
    expect(wrapper.text()).toContain("材料化学");
    wrapper.unmount();
  });
});
