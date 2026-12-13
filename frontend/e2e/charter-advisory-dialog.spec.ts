import { expect, test } from "@playwright/test";

const docId = "charter:00000000-0000-0000-0000-000000000001";
const sourceText =
  "第十七条 体检提醒\n色盲、色弱谨慎填报的专业：农学、园艺。";
const approvedAdvisoryReviewNote =
  "审核员已确认提醒条件、专业范围及政策依据与当前审核快照一致。";

function reviewPayload() {
  return {
    batch: {
      batch_id: "batch-1",
      release_id: "release-1",
      status: "REVIEW_READY",
      candidate_count: 0,
      extraction_contract_version: "SOURCE_UNIT_COVERAGE_V1",
    },
    documents: [
      {
        doc_id: docId,
        title: "测试大学2025年招生章程",
        university_name: "测试大学",
        application_year: 2025,
        candidate_count: 0,
        parse_quality_status: "VALID",
        parse_quality_warning_count: 0,
        parse_quality_blocker_count: 0,
        artifact_version: "parsed-text-v1",
      },
    ],
    selected_document: {
      doc_id: docId,
      title: "测试大学2025年招生章程",
      university_name: "测试大学",
      application_year: 2025,
      candidate_count: 0,
      parse_quality_status: "VALID",
      parse_quality_warning_count: 0,
      parse_quality_blocker_count: 0,
      artifact_version: "parsed-text-v1",
    },
    revision_id: "00000000-0000-0000-0000-000000000001",
    full_text: sourceText,
    parse_quality: {
      artifact_id: "parsed-text-v1",
      artifact_sha256: "a".repeat(64),
      schema_version: "v1",
      parser_name: "parser",
      parser_version: "v1",
      quality_policy_version: "v1",
      status: "VALID",
      blocking_for_extraction: false,
      blocking_for_completion: false,
      counts: { blocker: 0, warning: 0, info: 0 },
      diagnostics: [],
    },
    candidates: [
      {
        candidate_id: "candidate-1",
        doc_id: docId,
        source_section: "第十七条 体检提醒",
        source_text: "色盲、色弱谨慎填报的专业：农学、园艺。",
        clause_classification: "HARD_REQUIREMENT",
        normalized_rule_json: JSON.stringify({
          rule_key: "color-vision",
          rule_type: "PHYSICAL_EXAM",
          major_names: ["农学", "园艺"],
          required_profile_fields: ["physical_exam.color_vision"],
          expression: {
            op: "IN",
            field: "physical_exam.color_vision",
            value: ["COLOR_WEAK", "COLOR_BLIND"],
          },
          reason_code: "COLOR_VISION_RESTRICTION",
        }),
        compile_status: "VALID",
        compile_reason: "",
        review_status: "PENDING",
        reviewed_by: "",
        reviewed_at: "",
        created_at: "2026-12-13T10:00:00Z",
        evidence: [],
        evidence_set_sha256: "",
      },
    ],
    source_units: [
      {
        unit_id: "rsu_aaaaaaaaaaaaaaaaaaaaaaaa",
        clause_group_id: "rsg_aaaaaaaaaaaaaaaaaaaaaaaa",
        source_section: "第十七条 体检提醒",
        start: 0,
        end: sourceText.length,
        text: sourceText,
        text_sha256: "f".repeat(64),
        unit_type: "ARTICLE",
        unit_role: "BODY",
        hard_cue: true,
        hard_cue_kinds: ["PHYSICAL_EXAM"],
        disposition: "ADVISORY",
        candidate_ids: ["candidate-1"],
        failure_code: "",
        failure_message: "",
        attempt_count: 1,
        split_depth: 0,
      },
    ],
    advisories: [
      {
        advisory_id: "advisory-1",
        advisory_key: "advisory_aaaaaaaaaaaaaaaaaaaaaaaa",
        doc_id: docId,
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
        evidence: [],
        policy_references: [],
        policy_reference_error: "",
        policy_reference_error_code: "",
      },
    ],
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
    review_validity: "VALID",
    review_blockers: [],
    readiness: {
      contract_version: "SOURCE_UNIT_COVERAGE_V1",
      legacy: false,
      revision_id: "00000000-0000-0000-0000-000000000001",
      can_complete_review: false,
      can_approve_rule_set: false,
      review_snapshot: "snapshot",
      coverage: null,
      blockers: [],
    },
    feedback_reason_options: [],
  };
}

test("keeps charter and rule panes independently scrollable during review", async ({
  page,
}) => {
  let payload = reviewPayload();
  const secondAdvisory = structuredClone(payload.advisories[0]);
  secondAdvisory.advisory_id = "advisory-2";
  secondAdvisory.advisory_key = "advisory_bbbbbbbbbbbbbbbbbbbbbbbb";
  secondAdvisory.condition_text = "乙型肝炎表面抗原携带者";
  secondAdvisory.message = "请谨慎填报。";
  payload.advisories.push(secondAdvisory);
  const thirdAdvisory = structuredClone(payload.advisories[0]);
  thirdAdvisory.advisory_id = "advisory-3";
  thirdAdvisory.advisory_key = "advisory_cccccccccccccccccccccccc";
  thirdAdvisory.condition_text = "一眼失明另一眼矫正到4.8";
  thirdAdvisory.message = "请谨慎填报。";
  payload.advisories.push(thirdAdvisory);
  let reviewLoads = 0;
  let releaseReviewRefresh: (() => void) | undefined;
  await page.route("**/v1/**", async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body: unknown) =>
      route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(body),
      });

    if (url.pathname === "/v1/admin/auth/session") {
      return json({ roles: ["RULE_REVIEWER"] });
    }
    if (url.pathname === "/v1/admin/rule-extraction-batches") {
      return json({
        batches:
          url.searchParams.get("status") === "REVIEW_READY"
            ? [
                {
                  batchId: "batch-1",
                  releaseId: "release-1",
                  status: "REVIEW_READY",
                  sourceSnapshotSha256: "b".repeat(64),
                  promptTemplateKey: "extract",
                  promptTemplateVersion: "v8",
                  responseSchemaKey: "schema",
                  responseSchemaVersion: "v7",
                  modelId: "model",
                  createdBy: "reviewer",
                  createdAt: "2026-12-03T10:00:00Z",
                  candidateCount: 0,
                  pendingCount: 0,
                  approvedCount: 0,
                  rejectedCount: 0,
                  schoolNames: ["测试大学"],
                  applicationYears: [2025],
                },
              ]
            : [],
      });
    }
    if (url.pathname === "/v1/admin/charter-rule-sets/available-provinces") {
      return json({ provinces: ["湖南"] });
    }
    if (url.pathname === "/v1/admin/charter-rule-sets/latest") {
      return json({ rule_set: null });
    }
    const advisoryReviewMatch = url.pathname.match(
      /\/advisories\/([^/:]+):review$/,
    );
    if (advisoryReviewMatch) {
      const advisoryID = advisoryReviewMatch[1];
      const submitted = JSON.parse(String(request.postData() ?? "{}"));
      const reviewNote =
        String(submitted.review_note ?? "").trim() ||
        approvedAdvisoryReviewNote;
      payload = {
        ...payload,
        advisories: payload.advisories.map((advisory) => ({
          ...advisory,
          ...(advisory.advisory_id === advisoryID
            ? {
                review_status: "APPROVED",
                reviewed_by: "reviewer",
                reviewed_at: "2026-12-12T10:05:00Z",
                review_note: reviewNote,
              }
            : {}),
        })),
      };
      return json({
        advisory_id: advisoryID,
        review_status: "APPROVED",
        reviewed_by: "reviewer",
        reviewed_at: "2026-12-12T10:05:00Z",
        review_note: reviewNote,
      });
    }
    if (url.pathname === "/v1/admin/charter-rule-reviews/batch-1") {
      reviewLoads += 1;
      if (reviewLoads === 2) {
        await new Promise<void>((resolve) => {
          releaseReviewRefresh = resolve;
        });
      }
      return json(payload);
    }
    return route.fulfill({ status: 404, body: url.pathname });
  });

  await page.goto("/admin/charter-rule-review.html");
  const sourcePanel = page.locator(".charter-source-panel");
  const rulesPanel = page.locator(".charter-rules-panel");
  await expect(sourcePanel).toHaveCSS("overflow-y", "auto");
  await expect(rulesPanel).toHaveCSS("overflow-y", "auto");

  await page.evaluate(() => {
    const clauseList = document.querySelector(".charter-clause-list");
    const clause = clauseList?.querySelector(".charter-clause");
    for (let index = 0; index < 30; index += 1) {
      const filler = document.createElement("article");
      filler.className = "charter-clause";
      filler.style.height = "56px";
      clauseList?.insertBefore(filler, clause ?? null);
    }
  });
  const ruleCard = page.locator(".charter-rule-card");
  await ruleCard.scrollIntoViewIfNeeded();
  const pageScrollBeforeRuleClick = await page.evaluate(() => window.scrollY);
  await ruleCard.locator(":scope > header").click();
  await expect
    .poll(() => sourcePanel.evaluate((element) => element.scrollTop))
    .toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollY)).toBe(
    pageScrollBeforeRuleClick,
  );

  await page.evaluate(() => {
    const ruleList = document.querySelector(".charter-rule-list");
    const rule = ruleList?.querySelector(".charter-rule-card");
    for (let index = 0; index < 30; index += 1) {
      const filler = document.createElement("article");
      filler.className = "charter-rule-card";
      filler.style.height = "72px";
      ruleList?.insertBefore(filler, rule ?? null);
    }
  });
  const ruleMarker = page.locator(".charter-clause .rule-marker").last();
  await ruleMarker.scrollIntoViewIfNeeded();
  const pageScrollBeforeMarkerClick = await page.evaluate(
    () => window.scrollY,
  );
  await ruleMarker.click();
  await expect
    .poll(() => rulesPanel.evaluate((element) => element.scrollTop))
    .toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollY)).toBe(
    pageScrollBeforeMarkerClick,
  );

  const advisoryConfirmButtons = page.getByRole("button", {
    name: "确认提醒",
  });
  await advisoryConfirmButtons.first().click();
  const confirmDialog = page.getByRole("dialog", {
    name: "确认这条提醒？",
  });
  const confirmCopy = confirmDialog.locator(
    ".advisory-review-confirm-copy",
  );
  await expect(confirmCopy).toContainText("将自动记录本次审核依据");
  await expect(confirmCopy).toContainText(
    "系统会保存审核人、确认时间和当前证据快照",
  );
  await expect(confirmCopy).toHaveCSS("display", "flex");
  await expect(confirmDialog.getByRole("textbox")).toHaveCount(0);
  await page
    .getByRole("dialog", { name: "确认这条提醒？" })
    .getByRole("button", { name: "确认提醒" })
    .click();

  const result = page.getByRole("dialog", {
    name: "资格风险提醒已确认",
  });
  await expect(result).toBeVisible();
  expect(reviewLoads).toBe(1);
  await result.getByRole("button", { name: "知道了" }).click();
  await expect(result).toBeHidden();
  await expect.poll(() => reviewLoads).toBe(2);

  await page
    .locator(".charter-advisory-card")
    .filter({ hasText: "乙型肝炎表面抗原携带者" })
    .getByRole("button", { name: "确认提醒" })
    .click();
  await expect(
    page.getByRole("dialog", { name: "确认这条提醒？" }),
  ).toContainText("乙型肝炎表面抗原携带者");
  releaseReviewRefresh?.();
  await page
    .getByRole("dialog", { name: "确认这条提醒？" })
    .getByRole("button", { name: "确认提醒" })
    .click();
  const secondResult = page.getByRole("dialog", {
    name: "资格风险提醒已确认",
  });
  await secondResult.getByRole("button", { name: "知道了" }).click();
  await expect(secondResult).toBeHidden();
  await page
    .locator(".charter-advisory-card")
    .filter({ hasText: "一眼失明另一眼矫正到4.8" })
    .getByRole("button", { name: "确认提醒" })
    .click();
  await expect(
    page.getByRole("dialog", { name: "确认这条提醒？" }),
  ).toContainText("一眼失明另一眼矫正到4.8");
});
