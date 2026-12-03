import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import AdminRulesPage from "./AdminRulesPage.vue";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("rule review admin", () => {
  it("distinguishes batches by school, year, time and short id", async () => {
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
              {
                batchId: "aaaaaaaa-1111-2222-3333-444444444444",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v5",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v5",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-25T10:00:00Z",
                candidateCount: 3,
                pendingCount: 2,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["安徽大学"],
                applicationYears: [2025],
              },
              {
                batchId: "bbbbbbbb-1111-2222-3333-444444444444",
                releaseId: "release-2",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "b".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v5",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v5",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-25T11:30:00Z",
                candidateCount: 5,
                pendingCount: 4,
                approvedCount: 1,
                rejectedCount: 0,
                schoolNames: ["合肥工业大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    const uploadEntry = wrapper.find(
      'a[href="/admin/materials.html"]',
    );
    expect(uploadEntry.exists()).toBe(true);
    expect(uploadEntry.text()).toBe("材料管理");
    expect(wrapper.text()).toContain("安徽大学 · 2025年章程规则审核");
    expect(wrapper.text()).toContain("合肥工业大学 · 2025年章程规则审核");
    expect(wrapper.text()).toContain("批次 aaaaaaaa");
    expect(wrapper.text()).toContain("批次 bbbbbbbb");
    wrapper.unmount();
  });

  it("creates an auditable candidate revision and marks the plan stale", async () => {
    let revisedBody: Record<string, unknown> | undefined;
    let stale = false;
    const candidate = {
      candidateId: "candidate-1",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "中外合作办学",
      sourceText: "高考外语单科分数不得低于115分。",
      sourceSha256: "b".repeat(64),
      clauseClassification: "HARD_REQUIREMENT",
      normalizedRuleJson: JSON.stringify({
        rule_key: "english-min-115",
        rule_type: "SINGLE_SUBJECT_MIN",
        scope: {
          major_group: "（206）",
        },
        expression: {
          op: "LTE",
          field: "single_subject_scores.英语",
          value: 114,
        },
      }),
      compileStatus: "VALID",
      compileReason: "",
      reviewStatus: "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-25T10:00:00Z",
      scopeContext: {
        universityId: 2683,
        universityName: "安徽大学",
        schoolId: "67",
        province: "湖南",
        applicationYear: 2025,
        category: "物理类",
        batch: "本科批",
        majorGroup: "（206）",
        majorCode: "25",
        selectedMajorName: "应用物理学",
        majors: [
          { majorCode: "25", majorName: "应用物理学" },
          { majorCode: "38", majorName: "应用统计学" },
          { majorCode: "39", majorName: "数字媒体技术" },
        ],
      },
    };
    const plan = () => ({
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: stale ? 2 : 1,
        status: stale ? "STALE" : "PREPARED",
        candidateCount: 1,
        informationalCount: 0,
        autoCount: 0,
        exceptionCount: 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        readiness: {
          ready: false,
          status: "BLOCKED",
          blockingReasons: ["REVIEW_TASKS_PENDING"],
        },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "EXCEPTION",
            riskReason: "AUTO_REVIEW_DISABLED",
            ruleType: "SINGLE_SUBJECT_MIN",
            taskKey: "english-min-115",
            status: "PENDING",
            decisionReason: "",
            candidateIds: ["candidate-1"],
            members: [candidate],
          },
        ],
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "m8_rule_extract",
                promptTemplateVersion: "v1",
                responseSchemaKey: "m8_rule_extract_v1",
                responseSchemaVersion: "v1",
                modelId: "deepseek-v4-pro",
                createdBy: "rule-editor",
                createdAt: "2026-11-25T10:00:00Z",
                candidateCount: 1,
                pendingCount: 1,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["安徽大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/rule-extraction-candidates/candidate-1:revise" &&
          init?.method === "POST"
        ) {
          revisedBody = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          stale = true;
          return jsonResponse({
            candidate_id: "candidate-2",
            compile_status: "VALID",
            compile_reason: "",
            supersedes_candidate_id: "candidate-1",
            review_plan_stale: true,
          });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(AdminRulesPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    expect(wrapper.find(".evidence-highlight").text()).toContain(
      "高考外语单科分数不得低于115分",
    );
    expect(wrapper.find(".candidate-source-pane").exists()).toBe(true);
    expect(wrapper.find(".candidate-rule-pane").exists()).toBe(true);
    expect(wrapper.find(".rule-scope-context").text()).toContain("安徽大学");
    expect(wrapper.find(".rule-scope-context").text()).toContain("应用物理学");
    expect(wrapper.find(".rule-scope-context").text()).toContain("应用统计学");
    expect(wrapper.find(".rule-scope-context").text()).toContain(
      "数字媒体技术",
    );
    expect(wrapper.find(".rule-explanation").text()).toContain(
      "等价于英语单科最低要求为115分",
    );
    const revise = wrapper
      .findAll("button")
      .find((button) => button.text() === "修订候选")!;
    await revise.trigger("click");
    const ruleEditor = wrapper.find(".revision-rule");
    const correctedRule = JSON.parse(
      (ruleEditor.element as HTMLTextAreaElement).value,
    ) as Record<string, any>;
    correctedRule.scope.major_code = "25";
    await ruleEditor.setValue(JSON.stringify(correctedRule, null, 2));
    await wrapper
      .find(".revision-reason")
      .setValue("补充应用物理学专业代码");
    await wrapper.find(".revision-confirm").trigger("click");
    await flushPromises();

    expect(revisedBody).toMatchObject({
      reason: "补充应用物理学专业代码",
      normalized_rule: {
        scope: {
          major_group: "（206）",
          major_code: "25",
        },
      },
    });
    expect(wrapper.text()).toContain("原审核计划已过期");
    wrapper.unmount();
  });

  it("loads a grouped review plan and submits selected task decisions", async () => {
    let taskStatus = "PENDING";
    let submittedBody: Record<string, unknown> | undefined;
    const planPayload = () => ({
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: taskStatus === "PENDING" ? 1 : 2,
        status: taskStatus === "PENDING" ? "PREPARED" : "IN_REVIEW",
        candidateCount: 3,
        informationalCount: 1,
        autoCount: 0,
        exceptionCount: 2,
        sampleCount: 1,
        autoReviewEnabled: false,
        readiness: {
          ready: false,
          status: "BLOCKED",
          blockingReasons:
            taskStatus === "PENDING"
              ? ["REVIEW_TASKS_PENDING", "COVERAGE_NOT_ATTESTED"]
              : ["COVERAGE_NOT_ATTESTED"],
        },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "EXCEPTION",
            riskReason: "AUTO_REVIEW_DISABLED",
            ruleType: "PHYSICAL_RESTRICTION",
            taskKey: "color-blind",
            status: taskStatus,
            decisionReason: "",
            candidateIds: ["candidate-1", "candidate-2"],
            members: [
              {
                candidateId: "candidate-1",
                batchId: "batch-1",
                docId: "doc-1",
                chunkId: "chunk-1",
                sourceSection: "体检要求",
                sourceText: "色盲考生不得报考该专业。",
                sourceSha256: "b".repeat(64),
                clauseClassification: "HARD_REQUIREMENT",
                normalizedRuleJson: JSON.stringify({
                  rule_key: "color-blind",
                  rule_type: "PHYSICAL_RESTRICTION",
                }),
                compileStatus: "PENDING",
                compileReason: "",
                reviewStatus: "PENDING",
                promotedRuleVersion: 0,
                createdAt: "2026-11-24T10:00:00Z",
              },
              {
                candidateId: "candidate-2",
                batchId: "batch-1",
                docId: "doc-2",
                chunkId: "chunk-2",
                sourceSection: "体检要求",
                sourceText: "色弱考生不得报考该专业。",
                sourceSha256: "c".repeat(64),
                clauseClassification: "HARD_REQUIREMENT",
                normalizedRuleJson: JSON.stringify({
                  rule_key: "color-blind",
                  rule_type: "PHYSICAL_RESTRICTION",
                }),
                compileStatus: "VALID",
                compileReason: "",
                reviewStatus: "PENDING",
                promotedRuleVersion: 0,
                createdAt: "2026-11-24T10:00:00Z",
              },
            ],
          },
          {
            taskId: "task_2222222222222222",
            lane: "SAMPLE",
            riskReason: "QUALITY_SAMPLE",
            ruleType: "",
            taskKey: "informational-sample:0000",
            status: taskStatus,
            decisionReason: "",
            candidateIds: ["candidate-3"],
            members: [
              {
                candidateId: "candidate-3",
                batchId: "batch-1",
                docId: "doc-3",
                chunkId: "chunk-3",
                sourceSection: "录取规则",
                sourceText: "建议考生结合自身情况慎重报考。",
                sourceSha256: "d".repeat(64),
                clauseClassification: "ADVISORY",
                normalizedRuleJson: "",
                compileStatus: "NEEDS_REVIEW",
                compileReason: "",
                reviewStatus: "EXCLUDED",
                promotedRuleVersion: 0,
                createdAt: "2026-11-24T10:00:00Z",
              },
            ],
          },
        ],
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["RULE_REVIEWER", "RULE_PUBLISHER"],
          });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "m8_rule_extract",
                promptTemplateVersion: "v1",
                responseSchemaKey: "m8_rule_extract_v1",
                responseSchemaVersion: "v1",
                modelId: "deepseek-v4-pro",
                createdBy: "rule-editor",
                createdAt: "2026-11-24T10:00:00Z",
                candidateCount: 1,
                pendingCount: taskStatus === "PENDING" ? 2 : 0,
                approvedCount: taskStatus === "APPROVED" ? 2 : 0,
                rejectedCount: 0,
                schoolNames: ["测试大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(planPayload());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url === "/v1/admin/rule-review-plans/review_aaaaaaaaaaaaaaaa:submit" &&
          init?.method === "POST"
        ) {
          submittedBody = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          taskStatus = "APPROVED";
          return jsonResponse(planPayload());
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(AdminRulesPage);
    await flushPromises();

    expect(wrapper.text()).toContain("测试大学 · 2025年章程规则审核");
    await wrapper
      .findAll(".batch-card")
      .find((item) => item.text().includes("测试大学"))!
      .trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("审核计划");
    expect(wrapper.text()).toContain("未发现硬性要求");
    expect(wrapper.text()).toContain("需人工判断");
    expect(wrapper.text()).toContain("抽查复核");
    expect(wrapper.text()).toContain(
      "所有硬性规则都需要人工判断",
    );
    expect(wrapper.text()).toContain("应用最新审核策略");
    expect(wrapper.text()).not.toContain("人工异常成员");
    expect(wrapper.text()).toContain("需人工判断");
    expect(wrapper.text()).toContain("色盲考生不得报考该专业");
    expect(wrapper.text()).toContain("色弱考生不得报考该专业");
    await wrapper.find(".task-select").setValue(true);
    const approve = wrapper
      .findAll("button")
      .find((button) => button.text() === "批准所选")!;
    await approve.trigger("click");
    await flushPromises();

    const reviewCall = fetchMock.mock.calls.find(([input]) =>
      String(input).includes("review_aaaaaaaaaaaaaaaa:submit"),
    );
    expect(reviewCall).toBeTruthy();
    expect(submittedBody).toMatchObject({
      plan_id: "review_aaaaaaaaaaaaaaaa",
      expected_revision: 1,
      expected_plan_sha256: "c".repeat(64),
      decisions: [
        {
          task_id: "task_1111111111111111",
          expected_plan_sha256: "c".repeat(64),
          decision: "APPROVED",
        },
      ],
    });
    wrapper.unmount();
  });

  it("requires a separate employee session for a user account", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({ message: "EMPLOYEE_SESSION_REQUIRED" }, 401),
      ),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    expect(wrapper.text()).toContain("登录后继续");
    expect(
      wrapper.get('a[href="/admin/login.html?return=/admin/rules.html"]'),
    ).toBeTruthy();
    wrapper.unmount();
  });

  it("confirms coverage signoff and shows a visible result dialog", async () => {
    let signoffSubmitted = false;
    let signoffBody: Record<string, unknown> | undefined;
    const candidate = {
      candidateId: "candidate-1",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "体检要求",
      sourceText: "色盲考生不得报考该专业。",
      sourceSha256: "b".repeat(64),
      clauseClassification: "HARD_REQUIREMENT",
      normalizedRuleJson: JSON.stringify({
        rule_key: "color-blind",
        rule_type: "PHYSICAL_RESTRICTION",
        scope: {
          province: "湖南",
          application_year: 2025,
          category: "物理类",
          batch: "本科批",
          university_id: 1001,
          major_code: "080901",
        },
        expression: { op: "EQ", field: "color_vision", value: "BLIND" },
      }),
      compileStatus: "VALID",
      compileReason: "",
      reviewStatus: "APPROVED",
      promotedRuleVersion: 1,
      createdAt: "2026-11-24T10:00:00Z",
      scopeContext: {
        universityId: 1001,
        universityName: "验收大学",
        schoolId: "31",
        province: "湖南",
        applicationYear: 2025,
        category: "物理类",
        batch: "本科批",
        majorGroup: "01",
        majorCode: "080901",
        selectedMajorName: "计算机科学与技术",
        majors: [
          { majorCode: "080901", majorName: "计算机科学与技术" },
        ],
      },
    };
    const readyPlan = () => ({
      plan: {
        planId: "review_bbbbbbbbbbbbbbbb",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: 3,
        status: signoffSubmitted ? "PASSED" : "IN_REVIEW",
        candidateCount: 1,
        informationalCount: 0,
        autoCount: 0,
        exceptionCount: 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        readiness: {
          ready: signoffSubmitted,
          status: signoffSubmitted ? "READY_TO_PUBLISH" : "BLOCKED",
          blockingReasons: signoffSubmitted
            ? []
            : ["COVERAGE_NOT_ATTESTED"],
        },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "EXCEPTION",
            riskReason: "AUTO_REVIEW_DISABLED",
            ruleType: "PHYSICAL_RESTRICTION",
            taskKey: "color-blind",
            status: "APPROVED",
            decisionReason: "",
            candidateIds: ["candidate-1"],
            members: [candidate],
          },
        ],
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["RULE_REVIEWER", "RULE_PUBLISHER"],
          });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "m8_rule_extract",
                promptTemplateVersion: "v1",
                responseSchemaKey: "m8_rule_extract_v1",
                responseSchemaVersion: "v1",
                modelId: "deepseek-v4-pro",
                createdBy: "rule-editor",
                createdAt: "2026-11-24T10:00:00Z",
                candidateCount: 1,
                pendingCount: 0,
                approvedCount: 1,
                rejectedCount: 0,
                schoolNames: ["验收大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(readyPlan());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/rule-review-plans/review_bbbbbbbbbbbbbbbb:submit" &&
          init?.method === "POST"
        ) {
          signoffBody = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          signoffSubmitted = true;
          return jsonResponse(readyPlan());
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(AdminRulesPage, {
      attachTo: document.body,
    });
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    const notes = wrapper.find(".coverage-notes");
    await notes.setValue("全部体检材料已处理，质量抽样通过");
    const signButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "签署覆盖证明")!;
    expect(signButton.attributes("disabled")).toBeUndefined();
    await signButton.trigger("click");

    expect(wrapper.find('[role="dialog"]').exists()).toBe(true);
    expect(wrapper.text()).toContain("确认签署覆盖证明");
    expect(
      fetchMock.mock.calls.some(([input]) =>
        String(input).includes(":submit"),
      ),
    ).toBe(false);

    await wrapper.find(".coverage-confirm").trigger("click");
    await flushPromises();
    expect(signoffSubmitted).toBe(true);
    expect(signoffBody?.signoffs).toEqual([
      expect.objectContaining({
        rule_type: "PHYSICAL_RESTRICTION",
        scope_json: JSON.stringify({
          province: "湖南",
          application_year: 2025,
          category: "物理类",
          batch: "本科批",
          university_id: 1001,
        }),
      }),
    ]);
    expect(wrapper.find(".coverage-result").exists()).toBe(true);
    expect(wrapper.text()).toContain("覆盖证明已签署");
    wrapper.unmount();
  });

  it("confirms publishing and shows a visible success result", async () => {
    let publishCalled = false;
    let publishBody: Record<string, unknown> | undefined;
    const plan = () => ({
      plan: {
        planId: "review_cccccccccccccccc",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: publishCalled ? 4 : 3,
        status: publishCalled ? "PUBLISHED" : "PASSED",
        candidateCount: 1,
        informationalCount: 0,
        autoCount: 0,
        autoReviewEnabled: false,
        exceptionCount: 1,
        sampleCount: 0,
        readiness: {
          ready: true,
          status: "READY_TO_PUBLISH",
          blockingReasons: [],
        },
        tasks: [],
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({
            roles: ["RULE_REVIEWER", "RULE_PUBLISHER"],
          });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v5",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v5",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-25T10:00:00Z",
                candidateCount: 1,
                pendingCount: 0,
                approvedCount: 1,
                rejectedCount: 0,
                schoolNames: ["安徽大学"],
                applicationYears: [2025],
                reviewPlanStatus: publishCalled ? "PUBLISHED" : "PASSED",
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/rule-review-plans/review_cccccccccccccccc:publish" &&
          init?.method === "POST"
        ) {
          publishCalled = true;
          publishBody = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          return jsonResponse(plan());
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(AdminRulesPage, { attachTo: document.body });
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    const publishButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "发布整个审核计划")!;
    await publishButton.trigger("click");
    expect(wrapper.text()).toContain("确认发布审核计划");
    expect(
      fetchMock.mock.calls.some(([input]) =>
        String(input).includes(":publish"),
      ),
    ).toBe(false);

    await wrapper.find(".publish-confirm").trigger("click");
    await flushPromises();

    expect(publishCalled).toBe(true);
    expect(publishBody).toMatchObject({
      plan_id: "review_cccccccccccccccc",
    });
    expect(wrapper.text()).toContain("审核计划已发布");
    expect(wrapper.find(".batch-overview-panel .admin-chip").text()).toBe(
      "已发布",
    );
    expect(wrapper.find(".batch-card .batch-state").text()).toBe("已发布");
    wrapper.unmount();
  });

  it("explains an incomplete omission audit without exposing its code first", async () => {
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
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                errorMessage:
                  "OMISSION_AUDIT_INCOMPLETE: 18 findings, 1 unknown chunks",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 5,
                pendingCount: 5,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["中国农业大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse({
            plan: {
              planId: "review_aaaaaaaaaaaaaaaa",
              batchId: "batch-1",
              releaseId: "release-1",
              sourceSnapshotSha256: "a".repeat(64),
              reviewPolicyVersion: "auto-review-disabled-v1",
              planSha256: "c".repeat(64),
              revision: 1,
              status: "PREPARED",
              candidateCount: 5,
              informationalCount: 0,
              autoCount: 0,
              exceptionCount: 5,
              sampleCount: 0,
              autoReviewEnabled: false,
              readiness: {
                ready: false,
                status: "BLOCKED",
                blockingReasons: ["OMISSION_AUDIT_INCOMPLETE"],
              },
              tasks: [],
            },
          });
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    const notice = wrapper.find(".batch-status-notice");
    expect(notice.text()).toContain("遗漏审计未通过");
    expect(notice.text()).toContain("18 项待复核内容");
    expect(notice.text()).toContain("不是规则抽取失败");
    expect(notice.text()).not.toContain("OMISSION_AUDIT_INCOMPLETE");
    expect(wrapper.find(".batch-error-code").text()).toContain(
      "OMISSION_AUDIT_INCOMPLETE: 18 findings, 1 unknown chunks",
    );
    expect(wrapper.text()).toContain("遗漏审计仍有未解决发现");
    wrapper.unmount();
  });

  it("explains majors absent from the provincial plan as expected mapping gaps", async () => {
    const candidate = {
      candidateId: "candidate-1",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "体检要求",
      sourceText: "轻度色觉异常不能录取农学、园林等专业。",
      sourceSha256: "b".repeat(64),
      clauseClassification: "HARD_REQUIREMENT",
      normalizedRuleJson: JSON.stringify({
        rule_key: "color-weak",
        rule_type: "PHYSICAL_RESTRICTION",
        scope: {
          province: "湖南",
          application_year: 2025,
          category: "物理类",
          batch: "本科批",
          university_id: 2578,
          major_codes: ["16"],
        },
        expression: {
          op: "EQ",
          field: "physical_exam.color_vision",
          value: "COLOR_WEAK",
        },
      }),
      compileStatus: "VALID",
      compileReason: "",
      reviewStatus: "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-27T10:00:00Z",
      ruleTemplateId: "rule_template_aaaaaaaaaaaaaaaaaaaaaaaa",
      ruleBindingId: "00000000-0000-0000-0000-000000000001",
      mappingSummaryJson: JSON.stringify({
        status: "PARTIAL",
        source_major_count: 26,
        matched_major_codes: ["16"],
        missing_major_names: ["生物育种科学", "园林", "生物工程"],
        ambiguous_major_names: ["种子科学与工程", "生态学", "环境工程"],
        missing_reason:
          "原文专业未在当前省份、科类、批次的招生计划中出现",
        ambiguous_reason:
          "专业名只对应混合大类中的部分方向，不能整类映射",
      }),
    };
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
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 1,
                pendingCount: 1,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["中国农业大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse({
            plan: {
              planId: "review_aaaaaaaaaaaaaaaa",
              batchId: "batch-1",
              releaseId: "release-1",
              sourceSnapshotSha256: "a".repeat(64),
              reviewPolicyVersion: "auto-review-disabled-v1",
              planSha256: "c".repeat(64),
              revision: 1,
              status: "PREPARED",
              candidateCount: 1,
              informationalCount: 0,
              autoCount: 0,
              exceptionCount: 1,
              sampleCount: 0,
              autoReviewEnabled: false,
              readiness: {
                ready: false,
                status: "BLOCKED",
                blockingReasons: ["REVIEW_TASKS_PENDING"],
              },
              tasks: [
                {
                  taskId: "task_1111111111111111",
                  lane: "EXCEPTION",
                  riskReason: "AUTO_REVIEW_DISABLED",
                  ruleType: "PHYSICAL_RESTRICTION",
                  taskKey: "color-weak",
                  status: "PENDING",
                  decisionReason: "",
                  candidateIds: ["candidate-1"],
                  members: [candidate],
                },
              ],
            },
          });
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    const summary = wrapper.find(".rule-mapping-summary");
    expect(summary.text()).toContain("原文列出 26 个专业");
    expect(summary.text()).toContain("本省招生计划未设置该专业");
    expect(summary.text()).toContain("不是章程抽取遗漏");
    expect(summary.text()).toContain("生物育种科学、园林、生物工程");
    expect(summary.text()).toContain("已从该规则绑定中排除");
    expect(summary.text()).toContain("不能自动把整个大类纳入规则");
    expect(summary.text()).toContain("种子科学与工程、生态学、环境工程");
    expect(summary.text()).toContain("Template ID");
    expect(summary.text()).toContain("Binding ID");
    wrapper.unmount();
  });

  it("closes an audit finding without replacing the review plan", async () => {
    let submitted: Record<string, unknown> | undefined;
    let disposed = false;
    const auditCandidate = () => ({
      candidateId: "candidate-audit",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "专项计划",
      sourceText: "获得高校专项计划资格的考生方可填报专项计划。",
      sourceSha256: "b".repeat(64),
      clauseClassification: "UNSUPPORTED",
      normalizedRuleJson: "",
      compileStatus: "NEEDS_REVIEW",
      compileReason:
        "OMISSION_AUDIT_MISSING_REQUIREMENT: 专项计划资格要求未被抽取为规则。 | 原文：获得高校专项计划资格的考生方可填报专项计划。",
      reviewStatus: disposed ? "REJECTED" : "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-27T10:00:00Z",
      auditFindingIndex: 0,
      auditDisposition: disposed ? "NO_RULE_REQUIRED" : "",
      auditDispositionReason: disposed ? "当前批次没有对应招生计划" : "",
      auditResolvedCandidateId: "",
    });
    const plan = () => ({
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: disposed ? 2 : 1,
        status: disposed ? "IN_REVIEW" : "PREPARED",
        candidateCount: 1,
        informationalCount: 1,
        autoCount: 0,
        exceptionCount: 0,
        auditFindingCount: 1,
        auditUnresolvedCount: disposed ? 0 : 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        readiness: disposed
          ? {
              ready: true,
              status: "READY_TO_PUBLISH",
              blockingReasons: [],
            }
          : {
              ready: false,
              status: "BLOCKED",
              blockingReasons: ["OMISSION_AUDIT_INCOMPLETE"],
            },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "AUDIT",
            riskReason: "OMISSION_AUDIT_FINDINGS",
            ruleType: "",
            taskKey: "omission-audit:chunk-1",
            status: "PENDING",
            decisionReason: "",
            candidateIds: ["candidate-audit"],
            members: [auditCandidate()],
          },
        ],
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 1,
                pendingCount: disposed ? 0 : 1,
                approvedCount: 0,
                rejectedCount: disposed ? 1 : 0,
                schoolNames: ["中国农业大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/rule-review-plans/review_aaaaaaaaaaaaaaaa:submit" &&
          init?.method === "POST"
        ) {
          submitted = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          disposed = true;
          return jsonResponse(plan());
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("疑似漏抽硬要求");
    expect(wrapper.text()).toContain("待处置 1 条");
    const supplementRule = wrapper
      .findAll("button")
      .find((button) => button.text() === "补充规则")!;
    await supplementRule.trigger("click");
    expect(wrapper.text()).toContain("为审计发现补充规则");
    expect(
      (wrapper.find(".revision-rule").element as HTMLTextAreaElement).value,
    ).toContain('"reason_code": "AUDIT_MANUAL_RULE"');
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "取消")!
      .trigger("click");
    await wrapper
      .find(".audit-resolution-pane textarea")
      .setValue("当前湖南本科批没有对应专项计划");
    const stageButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "标记为无需规则")!;
    await stageButton.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("已标记");
    const batchButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "批量提交审计处置（1）")!;
    await batchButton.trigger("click");
    await flushPromises();

    expect(submitted).toMatchObject({
      decisions: [],
      audit_dispositions: [
        {
          candidate_id: "candidate-audit",
          disposition: "NO_RULE_REQUIRED",
          reason: "当前湖南本科批没有对应专项计划",
        },
      ],
    });
    expect(wrapper.text()).toContain("已批量提交 1 条审计处置");
    expect(wrapper.text()).toContain("当前计划仍可继续审核");
    expect(wrapper.text()).toContain("已确认无需规则");
    wrapper.unmount();
  });

  it("applies one audit evidence disposition to the whole group", async () => {
    let submitCalls = 0;
    let submitted: Record<string, unknown> | undefined;
    const sourceText = "定向西藏就业考生为国家指令性计划。";
    const auditCandidate = (index: number, reason: string) => ({
      candidateId: `candidate-audit-${index}`,
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "定向就业生",
      sourceText,
      sourceSha256: "b".repeat(64),
      clauseClassification: "UNSUPPORTED",
      normalizedRuleJson: "",
      compileStatus: "NEEDS_REVIEW",
      compileReason: `OMISSION_AUDIT_MISSING_REQUIREMENT: ${reason} | 原文：${sourceText}`,
      reviewStatus: "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-27T10:00:00Z",
      auditFindingIndex: index,
      auditDisposition: "",
      auditDispositionReason: "",
      auditResolvedCandidateId: "",
    });
    const findings = [
      auditCandidate(0, "缺少书面申请要求"),
      auditCandidate(1, "缺少监护人签署要求"),
      auditCandidate(2, "缺少应届高中毕业身份要求"),
    ];
    const plan = {
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: 1,
        status: "PREPARED",
        candidateCount: 3,
        informationalCount: 3,
        autoCount: 0,
        exceptionCount: 0,
        auditFindingCount: 3,
        auditUnresolvedCount: 3,
        sampleCount: 0,
        autoReviewEnabled: false,
        readiness: {
          ready: false,
          status: "BLOCKED",
          blockingReasons: ["OMISSION_AUDIT_INCOMPLETE"],
        },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "AUDIT",
            riskReason: "OMISSION_AUDIT_FINDINGS",
            ruleType: "",
            taskKey: "omission-audit:chunk-1",
            status: "PENDING",
            decisionReason: "",
            candidateIds: findings.map((item) => item.candidateId),
            members: findings,
          },
        ],
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 3,
                pendingCount: 3,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["中国农业大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url === "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan);
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/rule-review-plans/review_aaaaaaaaaaaaaaaa:submit" &&
          init?.method === "POST"
        ) {
          submitCalls += 1;
          submitted = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          return jsonResponse(plan);
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    await wrapper
      .find(".audit-group-resolution textarea")
      .setValue("同一原文条款均不属于当前招生计划");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "整组标记为无需规则")!
      .trigger("click");
    await flushPromises();

    const batchButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "批量提交审计处置（3）")!;
    await batchButton.trigger("click");
    await flushPromises();

    expect(submitCalls).toBe(1);
    expect(submitted).toMatchObject({
      decisions: [],
      audit_dispositions: [
        {
          candidate_id: "candidate-audit-0",
          disposition: "NO_RULE_REQUIRED",
          reason: "同一原文条款均不属于当前招生计划",
        },
        {
          candidate_id: "candidate-audit-1",
          disposition: "NO_RULE_REQUIRED",
          reason: "同一原文条款均不属于当前招生计划",
        },
        {
          candidate_id: "candidate-audit-2",
          disposition: "NO_RULE_REQUIRED",
          reason: "同一原文条款均不属于当前招生计划",
        },
      ],
    });
    expect(wrapper.text()).toContain("已批量提交 3 条审计处置");
    wrapper.unmount();
  });

  it("routes data governance audit findings away from reviewer actions", async () => {
    const finding = {
      candidateId: "candidate-data-governance",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "体检要求",
      sourceText: "考生须如实报告镜片度数。",
      sourceSha256: "b".repeat(64),
      clauseClassification: "UNSUPPORTED",
      normalizedRuleJson: "",
      compileStatus: "NEEDS_REVIEW",
      compileReason:
        "OMISSION_AUDIT_UNSUPPORTED_FACT: 缺少镜片度数画像字段。 | 原文：考生须如实报告镜片度数。",
      reviewStatus: "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-27T10:00:00Z",
      auditFindingIndex: 0,
      auditDisposition: "",
      auditDispositionReason: "",
      auditResolvedCandidateId: "",
    };
    const plan = {
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: 1,
        status: "PREPARED",
        candidateCount: 1,
        informationalCount: 1,
        autoCount: 0,
        exceptionCount: 0,
        auditFindingCount: 1,
        auditUnresolvedCount: 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        readiness: {
          ready: false,
          status: "BLOCKED",
          blockingReasons: ["OMISSION_AUDIT_INCOMPLETE"],
        },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "AUDIT",
            riskReason: "OMISSION_AUDIT_DATA_GOVERNANCE",
            ruleType: "",
            taskKey: "omission-audit:data_governance:evidence",
            status: "PENDING",
            decisionReason: "",
            candidateIds: [finding.candidateId],
            members: [finding],
          },
        ],
      },
    };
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
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 1,
                pendingCount: 1,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["验收测试大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url === "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan);
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("待数据治理");
    expect(wrapper.text()).toContain(
      "该发现涉及招生计划映射或受控画像字段",
    );
    expect(wrapper.find(".audit-resolution-pane textarea").exists()).toBe(false);
    expect(
      wrapper
        .findAll("button")
        .some((button) => button.text() === "标记为无需规则"),
    ).toBe(false);
    wrapper.unmount();
  });

  it("lets a data governance owner resolve a binding exception cluster", async () => {
    let submitted: Record<string, unknown> | undefined;
    const cluster = {
      clusterId: "binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa",
      releaseId: "release-1",
      province: "湖南",
      applicationYear: 2025,
      category: "物理类",
      batch: "本科批",
      kind: "MISSING_MAJOR",
      sourceMajorName: "园林",
      adapterVersion: "hunan-2025-v1",
      adapterSha256: "d".repeat(64),
      status: "OPEN",
      memberCount: 3,
      resolutionKind: "",
      targetMajorName: "",
      resolutionReason: "",
      reviewedBy: "",
      resolutionAt: "",
    };
    const plan = {
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: 1,
        status: "PREPARED",
        candidateCount: 1,
        informationalCount: 0,
        autoCount: 0,
        autoEligibleCount: 0,
        exceptionCount: 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        autoReviewShadowEnabled: false,
        patternFamilyCount: 1,
        bindingExceptionClusterCount: 1,
        bindingExceptionClusters: [cluster],
        readiness: {
          ready: false,
          status: "BLOCKED",
          blockingReasons: ["REVIEW_TASKS_PENDING"],
        },
        tasks: [],
      },
    };
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 1,
                pendingCount: 1,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["验收测试大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url === "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan);
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/binding-exception-clusters/binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa:resolve" &&
          init?.method === "POST"
        ) {
          submitted = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          return jsonResponse({
            cluster: {
              ...cluster,
              status: "RESOLVED",
              resolutionKind: "ALIAS_TO_MAJOR",
              targetMajorName: "园林",
              resolutionReason: "规范专业名称",
              reviewedBy: "account-1",
              resolutionAt: "2026-12-01T10:00:00Z",
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("省份绑定异常簇");
    expect(wrapper.text()).toContain("园林");
    await wrapper
      .findAll("input")
      .find((input) => input.attributes("placeholder") === "例如：生物科学")!
      .setValue("园林");
    await wrapper
      .findAll("textarea")
      .find((textarea) =>
        textarea
          .attributes("placeholder")
          ?.includes("异常簇为何可以采用该处置"),
      )!
      .setValue("规范专业名称");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "提交异常簇处置")!
      .trigger("click");
    await flushPromises();

    expect(submitted).toMatchObject({
      cluster_id: "binding_exception_aaaaaaaaaaaaaaaaaaaaaaaa",
      resolution_kind: "ALIAS_TO_MAJOR",
      target_major_name: "园林",
      reason: "规范专业名称",
    });
    expect(wrapper.text()).toContain("异常簇别名结论已保存");
    wrapper.unmount();
  });

  it("lets a data governance owner close a data finding", async () => {
    let disposed = false;
    let submitted: Record<string, unknown> | undefined;
    const finding = () => ({
      candidateId: "candidate-data-governance",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "体检要求",
      sourceText: "考生须如实报告镜片度数。",
      sourceSha256: "b".repeat(64),
      clauseClassification: "UNSUPPORTED",
      normalizedRuleJson: "",
      compileStatus: "NEEDS_REVIEW",
      compileReason:
        "OMISSION_AUDIT_UNSUPPORTED_FACT: 缺少镜片度数画像字段。 | 原文：考生须如实报告镜片度数。",
      reviewStatus: disposed ? "REJECTED" : "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-27T10:00:00Z",
      auditFindingIndex: 0,
      auditDisposition: disposed ? "DATA_HANDLED" : "",
      auditDispositionReason: disposed
        ? "镜片度数已加入受控画像字段目录"
        : "",
      auditResolvedCandidateId: "",
    });
    const plan = () => ({
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: disposed ? 2 : 1,
        status: disposed ? "IN_REVIEW" : "PREPARED",
        candidateCount: 1,
        informationalCount: 1,
        autoCount: 0,
        exceptionCount: 0,
        auditFindingCount: 1,
        auditUnresolvedCount: disposed ? 0 : 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        readiness: disposed
          ? {
              ready: true,
              status: "READY_TO_PUBLISH",
              blockingReasons: [],
            }
          : {
              ready: false,
              status: "BLOCKED",
              blockingReasons: ["OMISSION_AUDIT_INCOMPLETE"],
            },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "AUDIT",
            riskReason: "OMISSION_AUDIT_DATA_GOVERNANCE",
            ruleType: "",
            taskKey: "omission-audit:data_governance:evidence",
            status: "PENDING",
            decisionReason: "",
            candidateIds: [finding().candidateId],
            members: [finding()],
          },
        ],
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 1,
                pendingCount: 1,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["验收测试大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url === "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse(plan());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url ===
            "/v1/admin/rule-review-plans/review_aaaaaaaaaaaaaaaa:submit" &&
          init?.method === "POST"
        ) {
          submitted = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          disposed = true;
          return jsonResponse(plan());
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    await wrapper
      .find(".data-governance-resolution textarea")
      .setValue("镜片度数已加入受控画像字段目录");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "标记为数据问题已处理")!
      .trigger("click");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "批量提交审计处置（1）")!
      .trigger("click");
    await flushPromises();

    expect(submitted).toMatchObject({
      decisions: [],
      audit_dispositions: [
        {
          candidate_id: "candidate-data-governance",
          disposition: "DATA_HANDLED",
          reason: "镜片度数已加入受控画像字段目录",
        },
      ],
    });
    expect(wrapper.text()).toContain("数据问题已处理");
    wrapper.unmount();
  });

  it("renders one audit source block with separate findings below it", async () => {
    const sourceText =
      "学校招收的非西藏生源定向西藏就业考生为国家指令性计划，列有招生计划省份的考生可自愿填报。";
    const auditCandidate = (index: number, reason: string) => ({
      candidateId: `candidate-audit-${index}`,
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "定向就业生",
      sourceText,
      sourceSha256: "b".repeat(64),
      clauseClassification: "UNSUPPORTED",
      normalizedRuleJson: "",
      compileStatus: "NEEDS_REVIEW",
      compileReason: `OMISSION_AUDIT_MISSING_REQUIREMENT: ${reason} | 原文：${sourceText}`,
      reviewStatus: "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-11-27T10:00:00Z",
      auditFindingIndex: index,
      auditDisposition: "",
      auditDispositionReason: "",
      auditResolvedCandidateId: "",
    });
    const findings = [
      auditCandidate(0, "缺少书面申请要求"),
      auditCandidate(1, "缺少监护人签署要求"),
      auditCandidate(2, "缺少应届高中毕业身份要求"),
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
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "rule_extract",
                promptTemplateVersion: "v9",
                responseSchemaKey: "rule_extract",
                responseSchemaVersion: "v9",
                modelId: "deepseek-v4-pro",
                createdBy: "reviewer",
                createdAt: "2026-11-27T10:00:00Z",
                candidateCount: 3,
                pendingCount: 3,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["中国农业大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (
          url ===
          "/v1/admin/rule-extraction-batches/batch-1/review-plan"
        ) {
          return jsonResponse({
            plan: {
              planId: "review_aaaaaaaaaaaaaaaa",
              batchId: "batch-1",
              releaseId: "release-1",
              sourceSnapshotSha256: "a".repeat(64),
              reviewPolicyVersion: "auto-review-disabled-v1",
              planSha256: "c".repeat(64),
              revision: 1,
              status: "PREPARED",
              candidateCount: 3,
              informationalCount: 3,
              autoCount: 0,
              exceptionCount: 0,
              auditFindingCount: 3,
              auditUnresolvedCount: 3,
              sampleCount: 0,
              autoReviewEnabled: false,
              readiness: {
                ready: false,
                status: "BLOCKED",
                blockingReasons: ["OMISSION_AUDIT_INCOMPLETE"],
              },
              tasks: [
                {
                  taskId: "task_1111111111111111",
                  lane: "AUDIT",
                  riskReason: "OMISSION_AUDIT_FINDINGS",
                  ruleType: "",
                  taskKey: "omission-audit:chunk-1",
                  status: "PENDING",
                  decisionReason: "",
                  candidateIds: findings.map((item) => item.candidateId),
                  members: findings,
                },
              ],
            },
          });
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    expect(wrapper.findAll(".audit-source-pane")).toHaveLength(1);
    expect(wrapper.findAll(".audit-source-text")).toHaveLength(1);
    expect(wrapper.find(".audit-source-text").text()).toBe(sourceText);
    expect(wrapper.findAll(".audit-finding-card")).toHaveLength(3);
    expect(wrapper.text()).toContain("缺少书面申请要求");
    expect(wrapper.text()).toContain("缺少监护人签署要求");
    expect(wrapper.text()).toContain("缺少应届高中毕业身份要求");
    wrapper.unmount();
  });

  it("shows four-layer evidence for a scope that needs independent review", async () => {
    let confirmedBody: Record<string, unknown> | undefined;
    const verification = {
      verificationId: "scope_aaaaaaaaaaaaaaaa",
      groupKey: "a".repeat(64),
      ruleTemplateId: "template-1",
      ruleBindingId: "binding-1",
      professionalObjectType: "ALL_CURRENT_PLAN_MAJORS",
      machineStatus: "NEEDS_REVIEW",
      layers: [
        {
          key: "IDENTITY",
          label: "学校与报考年",
          status: "PASSED",
          sourceType: "DOCUMENT_METADATA",
          summary: "学校名称、内部学校 ID 和报考年可投影",
          evidenceJson: "{}",
        },
        {
          key: "APPLICABILITY",
          label: "适用域",
          status: "PASSED",
          sourceType: "PROVINCE_ADAPTER",
          summary: "省份、科类、批次与当前招生计划一致",
          evidenceJson: "{}",
        },
        {
          key: "PROFESSIONAL_OBJECT",
          label: "专业作用对象",
          status: "PASSED",
          sourceType: "SEMANTIC_DEFAULT",
          summary: "原文未限定专业，按当前 release 全部专业核验",
          evidenceJson: "{}",
        },
        {
          key: "PLAN_BINDING",
          label: "招生计划绑定",
          status: "PASSED",
          sourceType: "ADMISSION_PLAN_BINDING",
          summary: "专业组和专业代码可在当前 release 招生计划中唯一解析",
          evidenceJson: "{}",
        },
      ],
      evidenceJson: "{}",
      bindingSnapshotJson: JSON.stringify({ release_id: "release-1" }),
      bindingSha256: "b".repeat(64),
      dependencySha256: "c".repeat(64),
      autoPolicyVersion: "scope-auto-v1",
      blockingReason: "高风险规则范围必须人工复核",
      candidateIds: ["candidate-1"],
      conclusion: "",
      notes: "",
      reviewedBy: "",
      reviewedAt: "",
    };
    const candidate = {
      candidateId: "candidate-1",
      batchId: "batch-1",
      docId: "doc-1",
      chunkId: "chunk-1",
      sourceSection: "录取规则",
      sourceText: "考生须符合学校招生章程中的相应要求。",
      sourceSha256: "d".repeat(64),
      clauseClassification: "HARD_REQUIREMENT",
      normalizedRuleJson: JSON.stringify({
        rule_key: "scope-test",
        rule_type: "SUBJECT_REQUIREMENT",
        scope: {
          university_id: 1,
          application_year: 2025,
          province: "湖南",
          category: "物理类",
          batch: "本科批",
        },
        expression: { op: "EXISTS", field: "openid" },
      }),
      compileStatus: "VALID",
      compileReason: "",
      reviewStatus: "PENDING",
      promotedRuleVersion: 0,
      createdAt: "2026-12-02T10:00:00Z",
      scopeContext: {
        universityId: 1,
        universityName: "测试大学",
        schoolId: "1001",
        province: "湖南",
        applicationYear: 2025,
        category: "物理类",
        batch: "本科批",
        majorGroup: "",
        majorCode: "",
        selectedMajorName: "",
        majors: [
          { majorCode: "01", majorName: "计算机科学与技术" },
          { majorCode: "02", majorName: "软件工程" },
        ],
      },
      scopeVerification: verification,
    };
    const plan = (confirmed = false) => ({
      plan: {
        planId: "review_aaaaaaaaaaaaaaaa",
        batchId: "batch-1",
        releaseId: "release-1",
        sourceSnapshotSha256: "a".repeat(64),
        reviewPolicyVersion: "auto-review-disabled-v1",
        planSha256: "c".repeat(64),
        revision: confirmed ? 2 : 1,
        status: "PREPARED",
        candidateCount: 1,
        informationalCount: 0,
        autoCount: 0,
        exceptionCount: 1,
        sampleCount: 0,
        autoReviewEnabled: false,
        scopeVerificationCount: 1,
        scopeVerificationPending: confirmed ? 0 : 1,
        scopeVerificationBlocked: 0,
        readiness: {
          ready: false,
          status: "BLOCKED",
          blockingReasons: [
            confirmed
              ? "REVIEW_TASKS_PENDING"
              : "SCOPE_VERIFICATION_PENDING",
          ],
        },
        tasks: [
          {
            taskId: "task_1111111111111111",
            lane: "EXCEPTION",
            riskReason: "AUTO_REVIEW_DISABLED",
            ruleType: "SUBJECT_REQUIREMENT",
            taskKey: "scope-test",
            status: "PENDING",
            decisionReason: "",
            candidateIds: ["candidate-1"],
            members: [
              confirmed
                ? {
                    ...candidate,
                    scopeVerification: {
                      ...verification,
                      conclusion: "VERIFIED",
                      notes: "四层证据一致",
                      reviewedBy: "reviewer",
                      reviewedAt: "2026-12-02T10:30:00Z",
                    },
                  }
                : candidate,
            ],
          },
        ],
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER", "DATA_GOVERNANCE"] });
        }
        if (url.startsWith("/v1/admin/rule-extraction-batches?")) {
          return jsonResponse({
            batches: [
              {
                batchId: "batch-1",
                releaseId: "release-1",
                status: "REVIEW_READY",
                sourceSnapshotSha256: "a".repeat(64),
                promptTemplateKey: "scope",
                promptTemplateVersion: "v1",
                responseSchemaKey: "scope",
                responseSchemaVersion: "v1",
                modelId: "model",
                createdBy: "reviewer",
                createdAt: "2026-12-02T10:00:00Z",
                candidateCount: 1,
                pendingCount: 1,
                approvedCount: 0,
                rejectedCount: 0,
                schoolNames: ["测试大学"],
                applicationYears: [2025],
              },
            ],
          });
        }
        if (url.endsWith("/review-plan")) {
          return jsonResponse(plan());
        }
        if (url.startsWith("/v1/admin/rules?")) {
          return jsonResponse({ rules: [] });
        }
        if (
          url.endsWith(
            "/scope-verifications/scope_aaaaaaaaaaaaaaaa:confirm",
          ) &&
          init?.method === "POST"
        ) {
          confirmedBody = JSON.parse(init.body as string) as Record<
            string,
            unknown
          >;
          return jsonResponse(plan(true));
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(AdminRulesPage);
    await flushPromises();
    await wrapper.find(".batch-card").trigger("click");
    await flushPromises();

    const panel = wrapper.get(".scope-verification-card");
    expect(panel.text()).toContain("全部当年计划专业");
    expect(panel.text()).toContain("学校与报考年");
    expect(panel.text()).toContain("适用域");
    expect(panel.text()).toContain("专业作用对象");
    expect(panel.text()).toContain("招生计划绑定");
    await panel.find("textarea").setValue("人工复核专业范围与原文一致");
    await panel
      .findAll("button")
      .find((button) => button.text() === "确认范围核验")!
      .trigger("click");
    await flushPromises();

    expect(confirmedBody).toMatchObject({
      verification_id: "scope_aaaaaaaaaaaaaaaa",
      conclusion: "VERIFIED",
    });
    expect(wrapper.text()).toContain("范围核验已确认");
    wrapper.unmount();
  });
});
