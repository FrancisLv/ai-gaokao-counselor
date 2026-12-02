import { expect, test } from "@playwright/test";

test("shows provincial plan gaps and keeps audit codes in technical details", async ({
  page,
}) => {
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
  const auditCandidate = {
    candidateId: "candidate-audit",
    batchId: "batch-1",
    docId: "doc-1",
    chunkId: "chunk-audit",
    sourceSection: "专项计划",
    sourceText: "获得高校专项计划资格的考生方可填报专项计划。",
    sourceSha256: "d".repeat(64),
    clauseClassification: "UNSUPPORTED",
    normalizedRuleJson: "",
    compileStatus: "NEEDS_REVIEW",
    compileReason:
      "OMISSION_AUDIT_MISSING_REQUIREMENT: 专项计划资格要求未被抽取为规则。 | 原文：获得高校专项计划资格的考生方可填报专项计划。",
    reviewStatus: "PENDING",
    promotedRuleVersion: 0,
    createdAt: "2026-11-27T10:00:00Z",
    auditFindingIndex: 0,
    auditDisposition: "",
    auditDispositionReason: "",
    auditResolvedCandidateId: "",
  };

  await page.route("**/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.pathname === "/v1/admin/auth/session") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ roles: ["RULE_REVIEWER"] }),
      });
      return;
    }
    if (url.pathname === "/v1/admin/rule-extraction-batches") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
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
              candidateCount: 2,
              pendingCount: 2,
              approvedCount: 0,
              rejectedCount: 0,
              schoolNames: ["中国农业大学"],
              applicationYears: [2025],
            },
          ],
        }),
      });
      return;
    }
    if (
      url.pathname ===
      "/v1/admin/rule-extraction-batches/batch-1/review-plan"
    ) {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          plan: {
            planId: "review_aaaaaaaaaaaaaaaa",
            batchId: "batch-1",
            releaseId: "release-1",
            sourceSnapshotSha256: "a".repeat(64),
            reviewPolicyVersion: "auto-review-disabled-v1",
            planSha256: "c".repeat(64),
            revision: 1,
            status: "PREPARED",
            candidateCount: 2,
            informationalCount: 0,
            autoCount: 0,
            exceptionCount: 1,
            sampleCount: 0,
            auditFindingCount: 1,
            auditUnresolvedCount: 1,
            autoReviewEnabled: false,
            readiness: {
              ready: false,
              status: "BLOCKED",
              blockingReasons: [
                "REVIEW_TASKS_PENDING",
                "OMISSION_AUDIT_INCOMPLETE",
              ],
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
              {
                taskId: "task_2222222222222222",
                lane: "AUDIT",
                riskReason: "OMISSION_AUDIT_FINDINGS",
                ruleType: "",
                taskKey: "omission-audit:chunk-audit",
                status: "PENDING",
                decisionReason: "",
                candidateIds: ["candidate-audit"],
                members: [auditCandidate],
              },
            ],
          },
        }),
      });
      return;
    }
    if (url.pathname === "/v1/admin/rules") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({ rules: [] }),
      });
      return;
    }
    throw new Error(
      `unexpected request: ${request.method()} ${url.pathname}`,
    );
  });

  await page.goto("/admin/rules.html");
  await page.locator(".batch-card").click();

  await expect(page.locator(".batch-status-notice")).toContainText(
    "遗漏审计未通过",
  );
  await expect(page.locator(".batch-status-notice")).toContainText(
    "18 项待复核内容",
  );
  await expect(page.locator(".batch-status-notice")).not.toContainText(
    "OMISSION_AUDIT_INCOMPLETE",
  );
  await page.getByText("查看批次技术信息").click();
  await expect(page.locator(".batch-error-code")).toContainText(
    "OMISSION_AUDIT_INCOMPLETE: 18 findings, 1 unknown chunks",
  );

  const mapping = page.locator(".rule-mapping-summary");
  await expect(mapping).toContainText("原文列出 26 个专业");
  await expect(mapping).toContainText("本省招生计划未设置该专业");
  await expect(mapping).toContainText("不是章程抽取遗漏");
  await expect(mapping).toContainText("生物育种科学、园林、生物工程");
  await expect(mapping).toContainText("已从该规则绑定中排除");
  await expect(mapping).toContainText("不能自动把整个大类纳入规则");
  await expect(mapping).toContainText("种子科学与工程、生态学、环境工程");
  await expect(page.locator(".audit-resolution-pane")).toContainText(
    "疑似漏抽硬要求",
  );
  await expect(
    page.getByRole("button", { name: "标记为无需规则" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "补充规则" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: /批量提交审计处置/ }),
  ).toBeVisible();
});
