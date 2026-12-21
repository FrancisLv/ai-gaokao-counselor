import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import WishlistsPage from "./WishlistsPage.vue";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("my wishlists", () => {
  it("renders current and stale states and refetches by status", async () => {
    const current = {
      draftVersionId: "draft-2",
      resultVersion: "result-current",
      runId: "run-current",
      releaseId: "release-1",
      draftVersion: 2,
      title: "2025 物理类 本科批 志愿表",
      applicationYear: 2025,
      category: "物理类",
      batch: "本科批",
      groupCount: 3,
      majorCount: 8,
      status: "CURRENT",
      savedAt: "2026-11-23T02:00:00Z",
    };
    const stale = {
      ...current,
      draftVersionId: "draft-old",
      resultVersion: "result-old",
      runId: "run-old",
      draftVersion: 1,
      status: "STALE",
      staleReason: "RELEASE_REVOKED",
      title: "2024 历史类 本科批 志愿表",
    };
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("status=STALE")) {
          return jsonResponse({ wishlists: [stale] });
        }
        return jsonResponse({ wishlists: [current, stale] });
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(WishlistsPage);
    await flushPromises();

    expect(wrapper.get(".workspace-nav a.active").text()).toContain(
      "我的志愿表",
    );
    expect(wrapper.text()).toContain("当前可用");
    expect(wrapper.text()).toContain("已失效");
    expect(wrapper.text()).toContain("RELEASE_REVOKED");
    await wrapper
      .findAll(".filter-row button")
      .find((button) => button.text() === "已失效")!
      .trigger("click");
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("status=STALE"),
      expect.any(Object),
    );
    expect(wrapper.text()).not.toContain("2025 物理类 本科批 志愿表");
    wrapper.unmount();
  });

  it("hides saved wishlists while health state is stopped and links to correction", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith("/v1/wishlists")) {
        return jsonResponse({
          wishlists: [],
          personalizedContentBlocked: true,
          personalizedContentBlockReason:
            "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
        });
      }
      if (url === "/v1/account/global-health-prerequisite") {
        return jsonResponse({
          state: "STOPPED",
          questionVersion: "global-health-v1",
          policyAvailable: true,
          unavailableReason: "",
          question: {
            questionVersion: "global-health-v1",
            title: "健康前置确认",
            prompt: "请确认。",
            boundaryNotice:
              "系统无法代替学校或医疗机构进行体检与录取资格认定。",
            options: ["没有", "有", "不确定"],
            policy: {
              policyIdentityId: "national_physical_exam_guidance_2003",
              policyTitle: "普通高等学校招生体检工作指导意见",
              documentNumber: "教学〔2003〕3号",
              issuers: ["教育部"],
              revisionId: "revision-1",
              revisionLabel: "moe-2026-12-12",
              revisionStatus: "ACTIVE",
              clauseId: "clause-1",
              clausePath: "article-1",
              clauseHeading: "一、患有下列疾病者，学校可以不予录取",
              clauseText: "第一条严重疾病范围。",
              clauses: [
                {
                  clausePath: "article-1/item-1",
                  clauseHeading: "",
                  clauseText: "严重心脏病、心肌病、高血压病。",
                },
              ],
              officialUrl: "http://www.moe.gov.cn/test-guidance",
              userFacingUrl: "https://yz.chsi.com.cn/test-guidance",
              backupUrl: "https://www.sceea.cn/test-guidance",
              revisionSha256: "a".repeat(64),
              clauseSha256: "b".repeat(64),
            },
          },
        });
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(WishlistsPage);
    await flushPromises();

    const blocked = wrapper.get(".wishlist-health-blocked-card");
    expect(blocked.text()).toContain("已停止展示历史志愿表");
    expect(blocked.text()).toContain("不会删除后台审计数据");
    expect(blocked.text()).toContain("普通高等学校招生体检工作指导意见");
    expect(blocked.text()).toContain("教学〔2003〕3号");
    expect(
      blocked
        .findAll("a")
        .some(
          (link) =>
            link.text().includes("纠正健康前置状态") &&
            link.attributes("href") === "/account.html#global-health",
        ),
    ).toBe(true);
    expect(
      blocked
        .findAll("a")
        .some(
          (link) =>
            link.attributes("href") ===
            "http://www.moe.gov.cn/test-guidance",
        ),
    ).toBe(true);
    expect(wrapper.find(".wishlist-grid").exists()).toBe(false);
    expect(wrapper.find(".wishlist-toolbar").exists()).toBe(false);
    wrapper.unmount();
  });
});
