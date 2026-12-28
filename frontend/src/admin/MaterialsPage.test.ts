import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import MaterialsPage from "./MaterialsPage.vue";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function currentHunanScienceMaterial() {
  const revisionID = "00000000-0000-0000-0000-000000000031";
  const batch = {
    import_id: "charter_import_dddddddddddddddd",
    source_channel: "MANUAL_UPLOAD",
    manifest_sha256: "d".repeat(64),
    status: "REVIEW_READY",
    created_by: "reviewer",
    created_at: "2026-12-12T10:00:00Z",
    file_count: 1,
    items: [
      {
        item_index: 0,
        revision_id: revisionID,
        charter_id: "00000000-0000-0000-0000-000000000032",
        file_name: "湖南科技大学.txt",
        title: "湖南科技大学2025年全日制普通本科招生章程",
        university_id: 2353,
        school_id: "388",
        application_year: 2025,
        source_uri: "https://zs.hnust.edu.cn",
        source_uri_type: "ADMISSIONS_SITE",
        status: "REVIEW_READY",
        provenance_status: "SOURCE_DECLARED",
        error_code: "",
        error_message: "",
        created_at: "2026-12-12T10:00:00Z",
      },
    ],
  };
  const summary = {
    import_id: batch.import_id,
    source_channel: "MANUAL_UPLOAD",
    manifest_sha256: batch.manifest_sha256,
    status: "REVIEW_READY",
    created_by: "reviewer",
    created_at: "2026-12-12T10:00:00Z",
    file_count: 1,
    university_names: ["湖南科技大学"],
    document_titles: ["湖南科技大学2025年全日制普通本科招生章程"],
    materials: [
      {
        charter_id: "00000000-0000-0000-0000-000000000032",
        revision_id: revisionID,
        file_name: "湖南科技大学.txt",
        title: "湖南科技大学2025年全日制普通本科招生章程",
        university_id: 2353,
        university_name: "湖南科技大学",
        application_year: 2025,
        status: "REVIEW_READY",
        created_at: "2026-12-12T10:00:00Z",
        is_current: true,
      },
    ],
  };
  return { batch, summary, revisionID };
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("charter materials admin", () => {
  it("shows a published charter as published rather than waiting for review", async () => {
    const revisionID = "00000000-0000-0000-0000-000000000041";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({
            imports: [
              {
                import_id: "charter_import_cccccccccccccccc",
                source_channel: "MANUAL_UPLOAD",
                manifest_sha256: "c".repeat(64),
                status: "PUBLISHED",
                created_by: "reviewer",
                created_at: "2026-12-20T10:00:00Z",
                file_count: 1,
                university_names: ["北京工业大学"],
                document_titles: ["北京工业大学2025年本科招生章程"],
                materials: [
                  {
                    charter_id: "00000000-0000-0000-0000-000000000042",
                    revision_id: revisionID,
                    file_name: "北京工业大学2025年本科招生章程.txt",
                    title: "北京工业大学2025年本科招生章程",
                    university_id: 1001,
                    university_name: "北京工业大学",
                    application_year: 2025,
                    status: "PUBLISHED",
                    created_at: "2026-12-20T10:00:00Z",
                    is_current: true,
                  },
                ],
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();

    expect(wrapper.find(".material-batch-card").text()).toContain("已发布");
    expect(wrapper.find(".material-batch-card").text()).not.toContain(
      "待审核",
    );
    wrapper.unmount();
  });

  it("shows one current material and keeps replaced revisions in history", async () => {
    const charterID = "00000000-0000-0000-0000-000000000020";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({
            imports: [
              {
                import_id: "charter_import_bbbbbbbbbbbbbbbb",
                source_channel: "MANUAL_UPLOAD",
                manifest_sha256: "a".repeat(64),
                status: "REVIEW_READY",
                created_by: "reviewer",
                created_at: "2026-12-12T14:47:47Z",
                file_count: 1,
                university_names: ["中南林业科技大学"],
                document_titles: [
                  "中南林业科技大学2025年普通本科招生章程",
                ],
                materials: [
                  {
                    charter_id: charterID,
                    revision_id:
                      "00000000-0000-0000-0000-000000000022",
                    file_name: "中南林业科技大学2025年普通本科招生章程.txt",
                    title: "中南林业科技大学2025年普通本科招生章程",
                    university_id: 2353,
                    university_name: "中南林业科技大学",
                    application_year: 2025,
                    status: "REVIEW_READY",
                    created_at: "2026-12-12T14:47:47Z",
                    is_current: true,
                  },
                ],
              },
              {
                import_id: "charter_import_aaaaaaaaaaaaaaaa",
                source_channel: "MANUAL_UPLOAD",
                manifest_sha256: "a".repeat(64),
                status: "SUPERSEDED",
                created_by: "reviewer",
                created_at: "2026-11-26T14:47:47Z",
                file_count: 1,
                university_names: ["中南林业科技大学"],
                document_titles: [
                  "中南林业科技大学2025年普通本科招生章程",
                ],
                materials: [
                  {
                    charter_id: charterID,
                    revision_id:
                      "00000000-0000-0000-0000-000000000021",
                    file_name: "中南林业科技大学2025年普通本科招生章程.txt",
                    title: "中南林业科技大学2025年普通本科招生章程",
                    university_id: 2353,
                    university_name: "中南林业科技大学",
                    application_year: 2025,
                    status: "SUPERSEDED",
                    created_at: "2026-11-26T14:47:47Z",
                    is_current: false,
                  },
                ],
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();

    expect(wrapper.find("#upload-charter").exists()).toBe(true);
    expect(wrapper.findAll(".material-batch-card")).toHaveLength(1);
    expect(wrapper.find(".material-batch-card").text()).toContain("待审核");
    expect(wrapper.find(".material-batch-card").text()).toContain(
      "中南林业科技大学2025年普通本科招生章程",
    );
    expect(wrapper.find(".material-batch-card").text()).not.toContain(
      "待补充来源",
    );
    expect(wrapper.get(".material-version-history").text()).toContain(
      "历史版本 1",
    );
    await wrapper.get(".material-version-history summary").trigger("click");
    expect(wrapper.get(".material-version-history").text()).toContain(
      "已被替代",
    );
    const search = wrapper.get('input[aria-label="搜索当前章程"]');
    await search.setValue("中南林业科技大学");
    expect(wrapper.findAll(".material-batch-card")).toHaveLength(1);
    await search.setValue("不存在的大学");
    expect(wrapper.findAll(".material-batch-card")).toHaveLength(0);
    wrapper.unmount();
  });

  it("parses directly and asks for one explicit confirmation before extraction", async () => {
    let parsed = false;
    let extracted = false;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({
            imports: [
              {
                import_id: "charter_import_aaaaaaaaaaaaaaaa",
                source_channel: "MANUAL_UPLOAD",
                manifest_sha256: "a".repeat(64),
                status: extracted
                  ? "EXTRACTING"
                  : parsed
                    ? "PARSED"
                    : "STAGED",
                created_by: "reviewer",
                created_at: "2026-11-24T10:00:00Z",
                file_count: 1,
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/charter-imports/charter_import_aaaaaaaaaaaaaaaa"
        ) {
          return jsonResponse({
            import_id: "charter_import_aaaaaaaaaaaaaaaa",
            source_channel: "MANUAL_UPLOAD",
            manifest_sha256: "a".repeat(64),
            status: extracted
              ? "EXTRACTING"
              : parsed
                ? "PARSED"
                : "STAGED",
            created_by: "reviewer",
            created_at: "2026-11-24T10:00:00Z",
            items: [
              {
                item_index: 0,
                revision_id: "00000000-0000-0000-0000-000000000001",
                charter_id: "00000000-0000-0000-0000-000000000002",
                file_name: "charter.txt",
                title: "测试大学2025年普通本科招生章程",
                university_id: 1001,
                school_id: "31",
                application_year: 2025,
                source_uri: "https://example.edu.cn/charter",
                status: extracted
                  ? "EXTRACTING"
                  : parsed
                    ? "PARSED"
                    : "STAGED",
                provenance_status: "SOURCE_DECLARED",
                error_code: "",
                error_message: "",
                created_at: "2026-11-24T10:00:00Z",
              },
            ],
          });
        }
        if (
          url ===
            "/v1/admin/charter-imports/charter_import_aaaaaaaaaaaaaaaa:parse" &&
          init?.method === "POST"
        ) {
          parsed = true;
          return jsonResponse({
            import_id: "charter_import_aaaaaaaaaaaaaaaa",
            source_channel: "MANUAL_UPLOAD",
            manifest_sha256: "a".repeat(64),
            status: "PARSED",
            created_by: "reviewer",
            created_at: "2026-11-24T10:00:00Z",
            items: [],
          });
        }
        if (
          url ===
            "/v1/admin/charter-imports/charter_import_aaaaaaaaaaaaaaaa:start-extraction" &&
          init?.method === "POST"
        ) {
          extracted = true;
          return jsonResponse({
            import_id: "charter_import_aaaaaaaaaaaaaaaa",
            source_channel: "MANUAL_UPLOAD",
            manifest_sha256: "a".repeat(64),
            status: "EXTRACTING",
            created_by: "reviewer",
            created_at: "2026-11-24T10:00:00Z",
            items: [],
          });
        }
        if (url.startsWith("/v1/admin/universities?")) {
          return jsonResponse({ universities: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    expect(wrapper.text()).toContain("材料导入");
    expect(wrapper.text()).toContain("charter_import_aaaaaaaaaaaaaaaa");

    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("charter.txt");
    expect(wrapper.text()).toContain("待解析");

    const parseButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "解析章程")!;
    await parseButton.trigger("click");
    await flushPromises();
    expect(parsed).toBe(true);
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(wrapper.text()).toContain(
      "章程解析已完成，请确认解析结果并开始规则抽取",
    );
    expect(wrapper.text()).toContain("已解析");

    const extractButton = wrapper
      .findAll("button")
      .find(
        (button) =>
          button.text() === "确认解析结果并开始抽取",
      )!;
    await extractButton.trigger("click");
    const dialog = wrapper.get('[role="dialog"]');
    expect(dialog.text()).toContain("确认开始规则抽取");
    expect(dialog.text()).toContain("确认后会调用模型并产生费用");
    await dialog.get(".material-confirm").trigger("click");
    await flushPromises();
    expect(extracted).toBe(true);
    expect(wrapper.text()).toContain("规则抽取已启动");
    wrapper.unmount();
  });

  it("shows reviewer-facing source labels without internal school or enum noise", async () => {
    const batch = {
      import_id: "charter_import_cccccccccccccccc",
      source_channel: "MANUAL_UPLOAD",
      manifest_sha256: "c".repeat(64),
      status: "REVIEW_READY",
      created_by: "reviewer",
      created_at: "2026-12-12T10:00:00Z",
      file_count: 1,
      items: [
        {
          item_index: 0,
          revision_id: "00000000-0000-0000-0000-000000000010",
          charter_id: "00000000-0000-0000-0000-000000000011",
          file_name: "湖南科技大学2025年招生章程.txt",
          title: "湖南科技大学2025年全日制普通本科招生章程",
          university_id: 2353,
          school_id: "388",
          application_year: 2025,
          source_uri: "https://zs.hnust.edu.cn/charter",
          source_uri_type: "ADMISSIONS_SITE",
          status: "REVIEW_READY",
          provenance_status: "SOURCE_DECLARED",
          error_code: "",
          error_message: "",
          created_at: "2026-12-12T10:00:00Z",
        },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [batch] });
        }
        if (
          url ===
          "/v1/admin/charter-imports/charter_import_cccccccccccccccc"
        ) {
          return jsonResponse(batch);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();

    const card = wrapper.get(".task-card");
    expect(card.text()).toContain("招生信息网");
    expect(card.text()).toContain("已声明官方来源");
    expect(card.text()).not.toContain("ADMISSIONS_SITE");
    expect(card.text()).not.toContain("SOURCE_DECLARED");
    expect(card.text()).not.toContain("学校 388");

    const correction = card
      .findAll("button")
      .find((button) => button.text() === "上传更正版本");
    const voidAction = card
      .findAll("button")
      .find((button) => button.text() === "作废错误章程");
    expect(correction?.classes()).toContain("material-correction-action");
    expect(voidAction?.classes()).toContain("material-void-action");
    await voidAction!.trigger("click");
    const confirm = wrapper.get(".material-confirm");
    expect(confirm.text()).toBe("确认作废章程");
    expect(confirm.classes()).toContain("material-danger-confirm");
    wrapper.unmount();
  });

  it("imports one file after inferring all metadata on the server", async () => {
    let importedManifest:
      | { documents?: Array<Record<string, unknown>> }
      | undefined;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [] });
        }
        if (
          url === "/v1/admin/charter-imports:infer-metadata" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            document: {
              university_id: 1001,
              school_id: "31",
              application_year: 2025,
              title: "湖南大学2025年普通本科招生章程",
              provinces: ["湖南"],
              categories: ["物理类", "历史类"],
              batches: ["本科批"],
              source_uri: "",
              acquired_from_uri:
                "https://gaokao.eol.cn/bei_jing/dongtai/202507/t20250710_2680095.shtml",
              acquired_at: "2026-11-25T10:00:00Z",
              acquired_method: "MANUAL_FILE_UPLOAD",
              effective_from: "2025-01-01",
              file_name: "湖南大学2025年普通本科招生章程.txt",
            },
          });
        }
        if (
          url === "/v1/admin/charter-imports" &&
          init?.method === "POST"
        ) {
          const body = JSON.parse(String(init.body)) as {
            manifest: {
              documents?: Array<Record<string, unknown>>;
            };
          };
          importedManifest = body.manifest;
          return jsonResponse({
            import_id: "charter_import_aaaaaaaaaaaaaaaa",
            source_channel: "MANUAL_UPLOAD",
            manifest_sha256: "a".repeat(64),
            status: "PARSED",
            created_by: "reviewer",
            created_at: "2026-11-25T10:00:00Z",
            items: [],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    const file = new File(
      ["湖南大学2025年普通本科招生章程"],
      "湖南大学2025年普通本科招生章程.txt",
      { type: "text/plain" },
    );
    const fileInput = wrapper.find(
      'input[type="file"][accept=".pdf,.html,.htm,.txt,.json"]',
    );
    Object.defineProperty(fileInput.element, "files", {
      configurable: true,
      value: [file],
    });
    await fileInput.trigger("change");
    await wrapper
      .find('input[name="charter-source-uri"]')
      .setValue(
        "https://jwzs.cau.edu.cn/art/2025/5/29/art_4528_1070318.html",
      );
    const upload = wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!;
    await upload.trigger("click");
    await vi.waitFor(() => {
      expect(importedManifest?.documents?.[0]).toBeDefined();
    });

    expect(importedManifest?.documents?.[0]).toMatchObject({
      university_id: 1001,
      application_year: 2025,
      title: "湖南大学2025年普通本科招生章程",
      provinces: ["湖南"],
      source_uri:
        "https://jwzs.cau.edu.cn/art/2025/5/29/art_4528_1070318.html",
      acquired_from_uri:
        "https://gaokao.eol.cn/bei_jing/dongtai/202507/t20250710_2680095.shtml",
    });
    expect(wrapper.text()).toContain(
      "已完成元数据识别和章程解析：湖南大学2025年普通本科招生章程",
    );
    wrapper.unmount();
  });

  it("explains when a correction file is unchanged", async () => {
    const revisionID = "00000000-0000-0000-0000-000000000010";
    const batch = {
      import_id: "charter_import_cccccccccccccccc",
      source_channel: "MANUAL_UPLOAD",
      manifest_sha256: "c".repeat(64),
      status: "REVIEW_READY",
      created_by: "reviewer",
      created_at: "2026-12-12T10:00:00Z",
      file_count: 1,
      items: [
        {
          item_index: 0,
          revision_id: revisionID,
          charter_id: "00000000-0000-0000-0000-000000000011",
          file_name: "湖南科技大学.txt",
          title: "湖南科技大学2025年全日制普通本科招生章程",
          university_id: 2353,
          school_id: "388",
          application_year: 2025,
          source_uri: "https://zs.hnust.edu.cn",
          source_uri_type: "ADMISSIONS_SITE",
          status: "REVIEW_READY",
          provenance_status: "SOURCE_DECLARED",
          error_code: "",
          error_message: "",
          created_at: "2026-12-12T10:00:00Z",
        },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [batch] });
        }
        if (
          url ===
          "/v1/admin/charter-imports/charter_import_cccccccccccccccc"
        ) {
          return jsonResponse(batch);
        }
        if (
          url === "/v1/admin/charter-imports:infer-metadata" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            document: {
              university_id: 2353,
              school_id: "388",
              application_year: 2025,
              title: "湖南科技大学2025年全日制普通本科招生章程",
              provinces: ["湖南"],
              categories: ["物理类", "历史类"],
              batches: ["本科批"],
              source_uri: "https://zs.hnust.edu.cn",
              acquired_at: "2026-12-12T10:10:00Z",
              acquired_method: "MANUAL_FILE_UPLOAD",
              effective_from: "2025-01-01",
              file_name: "湖南科技大学.txt",
            },
          });
        }
        if (
          url === "/v1/admin/charter-imports" &&
          init?.method === "POST"
        ) {
          return jsonResponse(batch);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "上传更正版本")!
      .trigger("click");
    expect(wrapper.text()).toContain("正在更正 湖南科技大学.txt");

    const file = new File(["湖南科技大学招生章程"], "湖南科技大学.txt", {
      type: "text/plain",
    });
    const fileInput = wrapper.find(
      'input[type="file"][accept=".pdf,.html,.htm,.txt,.json"]',
    );
    Object.defineProperty(fileInput.element, "files", {
      configurable: true,
      value: [file],
    });
    await fileInput.trigger("change");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!
      .trigger("click");
    await vi.waitFor(() => {
      const resultDialog = wrapper.get('[role="dialog"]');
      expect(resultDialog.get("h2").text()).toBe("无需更正");
      expect(resultDialog.text()).toContain(
        "上传文件与原章程内容完全一致，系统没有创建新的修订版本。",
      );
    });
    expect(wrapper.find(".admin-alert.success").exists()).toBe(false);
    await wrapper
      .findAll('[role="dialog"] button')
      .find((button) => button.text() === "知道了")!
      .trigger("click");
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain("更正模式");
    expect(wrapper.text()).toContain(
      "拖拽招生章程到这里，或点击选择文件",
    );
    wrapper.unmount();
  });

  it("blocks a direct upload when the same charter already exists", async () => {
    const fixture = currentHunanScienceMaterial();
    let importCalls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [fixture.summary] });
        }
        if (
          url ===
          `/v1/admin/charter-imports/${fixture.batch.import_id}`
        ) {
          return jsonResponse(fixture.batch);
        }
        if (
          url === "/v1/admin/charter-imports:infer-metadata" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            document: {
              university_id: 2353,
              school_id: "388",
              application_year: 2025,
              title: "湖南科技大学2025年全日制普通本科招生章程",
              provinces: ["湖南"],
              categories: ["物理类", "历史类"],
              batches: ["本科批"],
              source_uri: "https://zs.hnust.edu.cn",
              acquired_at: "2026-12-12T10:10:00Z",
              acquired_method: "MANUAL_FILE_UPLOAD",
              effective_from: "2025-01-01",
              file_name: "湖南科技大学.txt",
            },
            duplicate: {
              exists: true,
              exact: true,
              charter_id:
                "00000000-0000-0000-0000-000000000032",
              revision_id: fixture.revisionID,
              import_id: fixture.batch.import_id,
              title: "湖南科技大学2025年全日制普通本科招生章程",
              status: "REVIEW_READY",
            },
          });
        }
        if (
          url === "/v1/admin/charter-imports" &&
          init?.method === "POST"
        ) {
          importCalls += 1;
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    const file = new File(["湖南科技大学招生章程"], "湖南科技大学.txt", {
      type: "text/plain",
    });
    const fileInput = wrapper.find(
      'input[type="file"][accept=".pdf,.html,.htm,.txt,.json"]',
    );
    Object.defineProperty(fileInput.element, "files", {
      configurable: true,
      value: [file],
    });
    await fileInput.trigger("change");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!
      .trigger("click");
    await vi.waitFor(() => {
      expect(wrapper.get('[role="dialog"]').text()).toContain(
        "已存在相同章程",
      );
    });
    expect(importCalls).toBe(0);
    expect(wrapper.get('[role="dialog"]').text()).toContain(
      "无需重复导入",
    );
    await wrapper
      .findAll('[role="dialog"] button')
      .find((button) => button.text() === "查看现有章程")!
      .trigger("click");
    await flushPromises();
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false);
    expect(wrapper.get(".task-card").text()).toContain(
      "湖南科技大学2025年全日制普通本科招生章程",
    );
    wrapper.unmount();
  });

  it("requires explicit correction confirmation for a changed duplicate charter", async () => {
    const fixture = currentHunanScienceMaterial();
    let submitted: Record<string, any> | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [fixture.summary] });
        }
        if (
          url ===
          `/v1/admin/charter-imports/${fixture.batch.import_id}`
        ) {
          return jsonResponse(fixture.batch);
        }
        if (
          url === "/v1/admin/charter-imports:infer-metadata" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            document: {
              university_id: 2353,
              school_id: "388",
              application_year: 2025,
              title: "湖南科技大学2025年全日制普通本科招生章程",
              provinces: ["湖南"],
              categories: ["物理类", "历史类"],
              batches: ["本科批"],
              source_uri: "https://zs.hnust.edu.cn",
              acquired_at: "2026-12-12T10:10:00Z",
              acquired_method: "MANUAL_FILE_UPLOAD",
              effective_from: "2025-01-01",
              file_name: "湖南科技大学.txt",
            },
            duplicate: {
              exists: true,
              exact: false,
              charter_id:
                "00000000-0000-0000-0000-000000000032",
              revision_id: fixture.revisionID,
              import_id: fixture.batch.import_id,
              title: "湖南科技大学2025年全日制普通本科招生章程",
              status: "REVIEW_READY",
            },
          });
        }
        if (
          url === "/v1/admin/charter-imports" &&
          init?.method === "POST"
        ) {
          submitted = JSON.parse(String(init.body));
          return jsonResponse({
            ...fixture.batch,
            items: [
              {
                ...fixture.batch.items[0],
                revision_id:
                  "00000000-0000-0000-0000-000000000033",
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    const file = new File(["更新后的湖南科技大学招生章程"], "湖南科技大学.txt", {
      type: "text/plain",
    });
    const fileInput = wrapper.find(
      'input[type="file"][accept=".pdf,.html,.htm,.txt,.json"]',
    );
    Object.defineProperty(fileInput.element, "files", {
      configurable: true,
      value: [file],
    });
    await fileInput.trigger("change");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!
      .trigger("click");
    await vi.waitFor(() => {
      expect(wrapper.get('[role="dialog"]').text()).toContain(
        "该校章程已存在",
      );
    });
    expect(submitted).toBeUndefined();
    await wrapper
      .findAll('[role="dialog"] button')
      .find((button) => button.text() === "作为更正版本继续")!
      .trigger("click");
    await vi.waitFor(() => {
      expect(submitted).toBeDefined();
    });
    expect(
      submitted?.manifest.documents[0].supersedes_revision_id,
    ).toBe(fixture.revisionID);
    await vi.waitFor(() => {
      expect(wrapper.text()).toContain("已完成元数据识别和章程解析");
    });
    wrapper.unmount();
  });

  it("explains how to recover an upload without an official source", async () => {
    const batch = {
      import_id: "charter_import_bbbbbbbbbbbbbbbb",
      source_channel: "MANUAL_UPLOAD",
      manifest_sha256: "b".repeat(64),
      status: "UNVERIFIED_SOURCE",
      created_by: "reviewer",
      created_at: "2026-11-26T14:47:47Z",
      file_count: 1,
      items: [
        {
          item_index: 0,
          revision_id: "00000000-0000-0000-0000-000000000003",
          charter_id: "00000000-0000-0000-0000-000000000004",
          file_name: "中国农业大学.txt",
          title: "中国农业大学2025年本科招生章程",
          university_id: 557,
          school_id: "1112",
          application_year: 2025,
          source_uri: "",
          acquired_from_uri:
            "https://gaokao.eol.cn/bei_jing/dongtai/202507/t20250710_2680095.shtml",
          status: "UNVERIFIED_SOURCE",
          provenance_status: "UNVERIFIED_SOURCE",
          error_code: "",
          error_message: "",
          created_at: "2026-11-26T14:47:47Z",
        },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [batch] });
        }
        if (
          url ===
          "/v1/admin/charter-imports/charter_import_bbbbbbbbbbbbbbbb"
        ) {
          return jsonResponse(batch);
        }
        if (
          url === "/v1/admin/charter-imports:infer-metadata" &&
          init?.method === "POST"
        ) {
          return jsonResponse({
            document: {
              university_id: 557,
              school_id: "1112",
              application_year: 2025,
              title: "中国农业大学2025年本科招生章程",
              provinces: ["全国"],
              categories: ["物理类", "历史类"],
              batches: ["本科批"],
              source_uri: "",
              acquired_from_uri:
                "https://gaokao.eol.cn/bei_jing/dongtai/202507/t20250710_2680095.shtml",
              acquired_at: "2026-11-26T14:47:47Z",
              acquired_method: "MANUAL_FILE_UPLOAD",
              effective_from: "2025-01-01",
              file_name: "中国农业大学.txt",
            },
          });
        }
        if (
          url === "/v1/admin/charter-imports" &&
          init?.method === "POST"
        ) {
          return jsonResponse(batch);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("未识别到官方来源 URL");
    expect(wrapper.text()).toContain("上传更正版本");
    expect(wrapper.text()).not.toContain("已完成元数据识别和章程解析");

    const file = new File(["中国农业大学2025年本科招生章程"], "中国农业大学.txt", {
      type: "text/plain",
    });
    const fileInput = wrapper.find(
      'input[type="file"][accept=".pdf,.html,.htm,.txt,.json"]',
    );
    Object.defineProperty(fileInput.element, "files", {
      configurable: true,
      value: [file],
    });
    await fileInput.trigger("change");
    const upload = wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!;
    await upload.trigger("click");
    await vi.waitFor(() => {
      expect(wrapper.text()).toContain("未识别到官方来源 URL");
    });
    expect(wrapper.text()).not.toContain("已完成元数据识别和章程解析");
    wrapper.unmount();
  });

  it("shows missing metadata fields returned by inference", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [] });
        }
        if (url === "/v1/admin/charter-imports:infer-metadata") {
          return jsonResponse(
            {
              message:
                "METADATA_INCOMPLETE: 无法识别学校、报考年，请上传包含这些信息的完整章程",
            },
            400,
          );
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    const file = new File(["不完整章程"], "charter.txt", {
      type: "text/plain",
    });
    const fileInput = wrapper.find(
      'input[type="file"][accept=".pdf,.html,.htm,.txt,.json"]',
    );
    Object.defineProperty(fileInput.element, "files", {
      configurable: true,
      value: [file],
    });
    await fileInput.trigger("change");
    const upload = wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!;
    await upload.trigger("click");
    await vi.waitFor(() => {
      const dialog = document.body.querySelector('[role="alertdialog"]');
      expect(dialog?.querySelector("h2")?.textContent).toBe("章程导入失败");
      expect(dialog?.querySelector("#operation-error-message")?.textContent)
        .toContain("无法识别学校、报考年");
      expect(
        dialog?.querySelector(".operation-error-technical")?.hasAttribute(
          "open",
        ),
      ).toBe(false);
    });
    wrapper.unmount();
  });

  it("shows file selection validation beside the upload control", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({ imports: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();

    await wrapper
      .findAll("button")
      .find((button) => button.text() === "自动识别并导入")!
      .trigger("click");

    expect(wrapper.get(".admin-field-error").text()).toContain(
      "请先选择章程文件",
    );
    expect(wrapper.find(".admin-alert.success").exists()).toBe(false);
    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull();
    wrapper.unmount();
  });

  it("requires an employee session for an ordinary user", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({ message: "EMPLOYEE_SESSION_REQUIRED" }, 401),
      ),
    );
    const wrapper = mount(MaterialsPage);
    await flushPromises();
    expect(wrapper.text()).toContain("登录后继续");
    expect(
      wrapper.get(
        'a[href="/admin/login.html?return=/admin/materials.html"]',
      ),
    ).toBeTruthy();
    wrapper.unmount();
  });

  it.each(["PARTIAL", "FAILED"])(
    "retries only failed extraction files in a %s batch",
    async (batchStatus) => {
    let started = false;
    const importID = "charter_import_bbbbbbbbbbbbbbbb";
    const item = (
      index: number,
      status: string,
      errorCode = "",
    ) => ({
      item_index: index,
      revision_id: `00000000-0000-0000-0000-00000000000${index}`,
      charter_id: `00000000-0000-0000-0000-00000000010${index}`,
      file_name: `charter-${index}.txt`,
      title: `测试大学2025年招生章程${index}`,
      university_id: 1000 + index,
      school_id: String(30 + index),
      application_year: 2025,
      source_uri: "https://example.edu.cn/charter",
      status,
      provenance_status: "SOURCE_DECLARED",
      error_code: errorCode,
      error_message:
        errorCode === "EXTRACTION_FAILED"
          ? "供应商输出不符合已注册 response schema"
          : "",
      created_at: "2026-11-24T10:00:00Z",
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({
            imports: [
              {
                import_id: importID,
                source_channel: "BULK_IMPORT",
                manifest_sha256: "b".repeat(64),
                status: batchStatus,
                created_by: "reviewer",
                created_at: "2026-11-24T10:00:00Z",
                file_count: 2,
              },
            ],
          });
        }
        if (url === `/v1/admin/charter-imports/${importID}`) {
          return jsonResponse({
            import_id: importID,
            source_channel: "BULK_IMPORT",
            manifest_sha256: "b".repeat(64),
            status: batchStatus,
            created_by: "reviewer",
            created_at: "2026-11-24T10:00:00Z",
            items: [
              item(0, "REVIEW_READY"),
              item(1, "FAILED", "EXTRACTION_FAILED"),
            ],
          });
        }
        if (
          url === `/v1/admin/charter-imports/${importID}:start-extraction` &&
          init?.method === "POST"
        ) {
          started = true;
          return jsonResponse({
            import_id: importID,
            source_channel: "BULK_IMPORT",
            manifest_sha256: "b".repeat(64),
            status: "EXTRACTING",
            created_by: "reviewer",
            created_at: "2026-11-24T10:00:00Z",
            items: [
              item(0, "REVIEW_READY"),
              item(1, "EXTRACTING"),
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();

    const retry = wrapper
      .findAll("button")
      .find((button) => button.text() === "重试失败抽取")!;
    expect(retry.exists()).toBe(true);
    await retry.trigger("click");
    expect(wrapper.text()).toContain("确认重试失败抽取");
    expect(wrapper.text()).toContain("仅重新抽取失败文件");
    await wrapper.find(".material-confirm").trigger("click");
    await flushPromises();
    expect(started).toBe(true);
    expect(wrapper.text()).toContain("规则抽取已启动");
    expect(wrapper.text()).toContain("抽取中");
    wrapper.unmount();
    },
  );

  it("polls an extracting batch until review is ready", async () => {
    vi.useFakeTimers();
    let detailRequests = 0;
    const importID = "charter_import_cccccccccccccccc";
    const batch = (status: string) => ({
      import_id: importID,
      source_channel: "MANUAL_UPLOAD",
      manifest_sha256: "c".repeat(64),
      status,
      created_by: "reviewer",
      created_at: "2026-11-25T10:00:00Z",
      items: [
        {
          item_index: 0,
          revision_id: "00000000-0000-0000-0000-000000000001",
          rule_extraction_batch_id: "batch-target-1",
          charter_id: "00000000-0000-0000-0000-000000000002",
          file_name: "charter.txt",
          title: "测试大学2025年招生章程",
          university_id: 1001,
          school_id: "31",
          application_year: 2025,
          source_uri: "https://example.edu.cn/charter",
          status,
          provenance_status: "SOURCE_DECLARED",
          error_code: "",
          error_message: "",
          created_at: "2026-11-25T10:00:00Z",
        },
      ],
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({
            imports: [
              {
                import_id: importID,
                source_channel: "MANUAL_UPLOAD",
                manifest_sha256: "c".repeat(64),
                status:
                  detailRequests > 1 ? "REVIEW_READY" : "EXTRACTING",
                created_by: "reviewer",
                created_at: "2026-11-25T10:00:00Z",
                file_count: 1,
              },
            ],
          });
        }
        if (url === `/v1/admin/charter-imports/${importID}`) {
          detailRequests += 1;
          return jsonResponse(
            batch(detailRequests > 1 ? "REVIEW_READY" : "EXTRACTING"),
          );
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("抽取中");

    await vi.advanceTimersByTimeAsync(3000);
    await flushPromises();

    expect(wrapper.text()).toContain("待审核");
    expect(wrapper.text()).toContain("规则抽取完成");
    const detailActions = wrapper.get(
      ".admin-detail-actions .material-actions",
    );
    expect(detailActions.text()).toContain(
      "本批次有 1 份章程待审核，请在下方对应材料中进入审核。",
    );
    expect(detailActions.find("a").exists()).toBe(false);
    const reviewLink = wrapper.get(
      '.task-card .material-review-action[href^="/admin/charter-rule-review.html?"]',
    );
    expect(reviewLink.text()).toBe("审核这份章程");
    const reviewURL = new URL(
      reviewLink.attributes("href")!,
      "http://localhost",
    );
    expect(reviewURL.searchParams.get("batch_id")).toBe("batch-target-1");
    expect(reviewURL.searchParams.get("doc_id")).toBe(
      "charter:00000000-0000-0000-0000-000000000001",
    );
    wrapper.unmount();
  });

  it("shows per-file extraction progress and a batch summary", async () => {
    vi.useFakeTimers();
    const importID = "charter_import_dddddddddddddddd";
    const sharedBatchID = "00000000-0000-0000-0000-000000000099";
    const item = (
      index: number,
      status: string,
      progressState: string,
      completedBatches: number,
      totalBatches: number,
      processedUnits: number,
      totalUnits: number,
    ) => ({
      item_index: index,
      revision_id: `00000000-0000-0000-0000-00000000010${index}`,
      rule_extraction_batch_id:
        status === "REVIEW_READY" ? sharedBatchID : "",
      extraction_progress: {
        batch_id: sharedBatchID,
        progress_state: progressState,
        completed_batch_count: completedBatches,
        total_batch_count: totalBatches,
        processed_unit_count: processedUnits,
        total_unit_count: totalUnits,
        retryable: false,
        failure_code: "",
      },
      charter_id: `00000000-0000-0000-0000-00000000020${index}`,
      file_name: `charter-${index}.txt`,
      title: `测试大学2025年招生章程${index}`,
      university_id: 1000 + index,
      school_id: String(30 + index),
      application_year: 2025,
      source_uri: "https://example.edu.cn/charter",
      status,
      provenance_status: "SOURCE_DECLARED",
      error_code: "",
      error_message: "",
      created_at: "2026-11-25T10:00:00Z",
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/v1/admin/auth/session") {
        return jsonResponse({ roles: ["RULE_REVIEWER"] });
      }
      if (url.startsWith("/v1/admin/charter-imports?")) {
        return jsonResponse({
          imports: [
            {
              import_id: importID,
              source_channel: "BULK_IMPORT",
              manifest_sha256: "d".repeat(64),
              status: "EXTRACTING",
              created_by: "reviewer",
              created_at: "2026-11-25T10:00:00Z",
              file_count: 2,
            },
          ],
        });
      }
      if (url === `/v1/admin/charter-imports/${importID}`) {
        return jsonResponse({
          import_id: importID,
          source_channel: "BULK_IMPORT",
          manifest_sha256: "d".repeat(64),
          status: "EXTRACTING",
          created_by: "reviewer",
          created_at: "2026-11-25T10:00:00Z",
          items: [
            item(0, "EXTRACTING", "RUNNING", 1, 2, 10, 20),
            item(1, "REVIEW_READY", "COMPLETED", 3, 3, 30, 30),
          ],
        });
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();

    expect(
      wrapper.get(".admin-material-detail .panel-heading").text(),
    ).toContain("1 份抽取中、1 份已完成");
    const cards = wrapper.findAll(".task-card");
    expect(cards).toHaveLength(2);
    expect(cards[0].find(".material-extraction-progress").text()).toContain(
      "抽取中",
    );
    expect(cards[0].text()).toContain("已完成 1 / 2 批");
    expect(cards[0].text()).toContain("已处理 10 / 20 个来源单元");
    expect(cards[1].find(".material-extraction-progress").text()).toContain(
      "已完成",
    );
    expect(cards[1].text()).toContain("已完成 3 / 3 批");
    expect(cards[1].text()).toContain("已处理 30 / 30 个来源单元");

    const runningLink = cards[0].get(
      ".material-review-action[href^='/admin/charter-rule-review.html?']",
    );
    expect(runningLink.text()).toBe("查看抽取进度");
    const runningURL = new URL(
      runningLink.attributes("href")!,
      "http://localhost",
    );
    expect(runningURL.searchParams.get("batch_id")).toBe(sharedBatchID);
    expect(runningURL.searchParams.get("doc_id")).toBe(
      "charter:00000000-0000-0000-0000-000000000100",
    );
    const completedLink = cards[1].get(
      ".material-review-action[href^='/admin/charter-rule-review.html?']",
    );
    expect(completedLink.text()).toBe("审核这份章程");
    expect(
      fetchMock.mock.calls.filter(([input]) =>
        String(input).includes("/v1/admin/charter-imports/"),
      ),
    ).toHaveLength(1);
    wrapper.unmount();
  });

  it("offers one adaptive action for waiting, interrupted, and content failures", async () => {
    vi.useFakeTimers();
    const importID = "charter_import_eeeeeeeeeeeeeeee";
    const sharedBatchID = "00000000-0000-0000-0000-000000000199";
    const item = (
      index: number,
      status: string,
      progressState: string,
      batchID: string,
      completedBatches: number,
      totalBatches: number,
      processedUnits: number,
      totalUnits: number,
      failureCode: string,
    ) => ({
      item_index: index,
      revision_id: `00000000-0000-0000-0000-00000000030${index}`,
      rule_extraction_batch_id:
        status === "REVIEW_READY" ? batchID : "",
      extraction_progress: {
        batch_id: batchID,
        progress_state: progressState,
        completed_batch_count: completedBatches,
        total_batch_count: totalBatches,
        processed_unit_count: processedUnits,
        total_unit_count: totalUnits,
        retryable: progressState === "INFRASTRUCTURE_FAILURE",
        failure_code: failureCode,
      },
      charter_id: `00000000-0000-0000-0000-00000000040${index}`,
      file_name: `charter-${index}.txt`,
      title: `测试大学2025年招生章程${index}`,
      university_id: 1000 + index,
      school_id: String(40 + index),
      application_year: 2025,
      source_uri: "https://example.edu.cn/charter",
      status,
      provenance_status: "SOURCE_DECLARED",
      error_code: "",
      error_message: "",
      created_at: "2026-11-25T10:00:00Z",
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/charter-imports?")) {
          return jsonResponse({
            imports: [
              {
                import_id: importID,
                source_channel: "BULK_IMPORT",
                manifest_sha256: "e".repeat(64),
                status: "EXTRACTING",
                created_by: "reviewer",
                created_at: "2026-11-25T10:00:00Z",
                file_count: 3,
              },
            ],
          });
        }
        if (url === `/v1/admin/charter-imports/${importID}`) {
          return jsonResponse({
            import_id: importID,
            source_channel: "BULK_IMPORT",
            manifest_sha256: "e".repeat(64),
            status: "EXTRACTING",
            created_by: "reviewer",
            created_at: "2026-11-25T10:00:00Z",
            items: [
              item(
                0,
                "EXTRACTING",
                "WAITING",
                "",
                0,
                0,
                0,
                0,
                "",
              ),
              item(
                1,
                "EXTRACTING",
                "INFRASTRUCTURE_FAILURE",
                sharedBatchID,
                1,
                3,
                8,
                24,
                "RULE_MODEL_UNAVAILABLE",
              ),
              item(
                2,
                "REVIEW_READY",
                "CONTENT_FAILURE",
                sharedBatchID,
                3,
                3,
                24,
                24,
                "RULE_MODEL_SCHEMA_REJECTED",
              ),
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(MaterialsPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".material-batch-card").trigger("click");
    await flushPromises();

    const cards = wrapper.findAll(".task-card");
    expect(cards).toHaveLength(3);
    expect(
      cards[0].get("button.material-review-action").attributes("disabled"),
    ).toBeDefined();
    expect(cards[0].get("button.material-review-action").text()).toBe(
      "等待抽取任务启动",
    );
    expect(cards[0].find("a.material-review-action").exists()).toBe(false);

    expect(cards[1].text()).toContain("已中断");
    expect(cards[1].text()).toContain("模型服务暂时不可用");
    expect(
      cards[1].get(
        "a.material-review-action[href^='/admin/charter-rule-review.html?']",
      ).text(),
    ).toBe("查看处理详情");

    expect(cards[2].text()).toContain("内容异常");
    expect(cards[2].text()).toContain("模型输出未通过结构校验");
    expect(
      cards[2].get(
        "a.material-review-action[href^='/admin/charter-rule-review.html?']",
      ).text(),
    ).toBe("查看处理详情");
    wrapper.unmount();
  });
});
