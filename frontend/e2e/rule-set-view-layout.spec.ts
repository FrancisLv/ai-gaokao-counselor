import { expect, test } from "@playwright/test";

const readiness = {
  province: "湖南",
  application_year: 2025,
  projection_count: 1,
  not_applicable_count: 0,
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
  adapter_sha256: "a".repeat(64),
  plan_snapshot_sha256: "b".repeat(64),
  ready_for_publish: true,
  ready_for_activation: false,
  blocking_reasons: [],
};

const view = {
  rule_set_id: "rule-set-1",
  batch_id: "batch-1",
  doc_id: "charter:00000000-0000-0000-0000-000000000001",
  revision: 1,
  status: "REVIEW_READY",
  rule_count: 1,
  rules_sha256: "c".repeat(64),
  approved_by: "reviewer",
  approved_at: "2026-12-04T10:00:00Z",
  university_id: 2578,
  university_name: "中国农业大学",
  school_id: "10019",
  application_year: 2025,
  province: "湖南",
  selected_provinces: ["湖南"],
  view_confirmed: false,
  view_confirmed_by: "",
  view_confirmed_at: null,
  readiness,
};

for (const width of [1024, 1280, 1600]) {
  test(`rule set view layout has no overlapping panels at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.route("**/v1/**", async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === "/v1/admin/auth/session") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            roles: ["RULE_REVIEWER", "RULE_PUBLISHER"],
          }),
        });
        return;
      }
      if (url.pathname === "/v1/admin/charter-rule-set-views") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            items: [view],
            options: {
              application_years: [2025],
              provinces: ["湖南"],
              universities: [
                { university_id: 2578, university_name: "中国农业大学" },
              ],
            },
          }),
        });
        return;
      }
      if (
        url.pathname.includes(
          "/v1/admin/charter-rule-set-views/rule-set-1/provinces/",
        )
      ) {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            view,
            rules: [
              {
                rule_id: "charter_rule_1",
                rule_key: "rule",
                rule_type: "PHYSICAL_RESTRICTION",
                category: "物理类",
                batch: "本科批",
                quality_status: "CLEAN",
                source_section: "第二十四条",
                source_text: "色弱不能录取农学。",
                major_selectors: ["农学"],
                major_codes: ["16"],
                matched_offers: [
                  {
                    major_group: "（103）",
                    major_code: "16",
                    major_name: "农学",
                    rule_selected: true,
                  },
                ],
                major_groups: [],
                missing_major_names: [],
                ambiguous_major_names: [],
                scope_json: "{}",
                required_profile_fields_json: "[]",
                expression_json:
                  '{"op":"EQ","field":"physical_exam.color_vision","value":"COLOR_WEAK"}',
                reason_code: "COLOR_WEAK",
                source_chunk_id: "chunk",
                source_sha256: "d".repeat(64),
                evidence_id: "evidence",
                review_status: "PREVIEW",
              },
            ],
            not_applicable: [],
            unsupported_special_plans: [],
            blocked: [],
          }),
        });
        return;
      }
      throw new Error(`unexpected ${url.pathname}`);
    });
    await page.goto("/admin/rule-set-view.html");
    await page.locator(".rule-set-view-card").click();
    await page.locator(".rule-set-view-detail").waitFor();
    const boxes = await page.evaluate(() => {
      const rect = (selector: string) => {
        const item = document.querySelector(selector);
        if (!item) throw new Error(`missing ${selector}`);
        const box = item.getBoundingClientRect();
        return {
          left: box.left,
          right: box.right,
          top: box.top,
          bottom: box.bottom,
        };
      };
      return {
        heading: rect(".admin-page-heading"),
        filters: rect(".rule-set-view-filters"),
        layout: rect(".rule-set-view-layout"),
        list: rect(".rule-set-view-list"),
        detail: rect(".rule-set-view-detail"),
        detailHeader: rect(
          ".rule-set-view-detail > .charter-panel-header",
        ),
      };
    });
    expect(boxes.heading.bottom).toBeLessThanOrEqual(boxes.filters.top + 1);
    expect(boxes.filters.bottom).toBeLessThanOrEqual(boxes.layout.top + 1);
    expect(boxes.list.right).toBeLessThanOrEqual(boxes.detail.left + 1);
    expect(boxes.layout.right).toBeLessThanOrEqual(width);
    expect(boxes.detail.right).toBeLessThanOrEqual(width);
    expect(boxes.detailHeader.top - boxes.detail.top).toBeLessThanOrEqual(24);
  });
}
