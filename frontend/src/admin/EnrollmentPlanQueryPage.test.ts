import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import EnrollmentPlanQueryPage from "./EnrollmentPlanQueryPage.vue";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

function planItem(id: number) {
  return {
    id,
    application_year: 2025,
    province: "湖南",
    university_id: 2578,
    university_name: "中国农业大学",
    university_code: "10019",
    category: "物理类",
    batch: "本科批",
    major_group: "（103）",
    major_code: "16",
    major_name: "农学",
    plan_program_type: "NORMAL",
    plan_count: 8,
    subject_req: "首选物理，再选化学",
    duration: "四年",
    tuition: 3000,
    major_note: "",
  };
}

describe("enrollment plan query page", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("queries exact major names and paginates twenty records per page", async () => {
    const requests: URL[] = [];
    history.replaceState(
      {},
      "",
      "/admin/enrollment-plans.html?application_year=2025&province=" +
        encodeURIComponent("湖南") +
        "&university_name=" +
        encodeURIComponent("中国农业大学") +
        "&category=" +
        encodeURIComponent("物理类") +
        "&batch=" +
        encodeURIComponent("本科批") +
        "&major_group=" +
        encodeURIComponent("（315）") +
        "&plan_program_type=NORMAL" +
        "&major_names=" +
        encodeURIComponent("农学、园艺"),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/enrollment-plans") {
          requests.push(url);
          const page = Number(url.searchParams.get("page") ?? "1");
          return jsonResponse({
            items: [planItem(page)],
            total: 21,
            page,
            page_size: 20,
            options: {
              application_years: [2025, 2024],
              categories: ["历史类", "物理类"],
              program_types: ["NORMAL", "NATIONAL_SPECIAL"],
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
    const wrapper = mount(EnrollmentPlanQueryPage);
    await flushPromises();

    expect(wrapper.text()).toContain("中国农业大学");
    expect(wrapper.text()).toContain("首选物理，再选化学");
    expect(wrapper.text()).toContain("共 21 条");
    expect(wrapper.text()).toContain("每页 20 条");
    expect(requests.some((url) => url.searchParams.get("application_year") === "2025")).toBe(
      true,
    );
    const linkedQuery = requests.at(-1)!;
    expect(linkedQuery.searchParams.get("province")).toBe("湖南");
    expect(linkedQuery.searchParams.get("university_name")).toBe(
      "中国农业大学",
    );
    expect(linkedQuery.searchParams.get("category")).toBe("物理类");
    expect(linkedQuery.searchParams.get("batch")).toBe("本科批");
    expect(linkedQuery.searchParams.get("major_group")).toBe("（315）");
    expect(linkedQuery.searchParams.get("plan_program_type")).toBe("NORMAL");
    expect(linkedQuery.searchParams.get("major_names")).toBe("农学、园艺");
    expect(
      (wrapper.get('input[aria-label="批次"]').element as HTMLInputElement)
        .value,
    ).toBe("本科批");
    expect(
      (wrapper.get('input[aria-label="专业组"]').element as HTMLInputElement)
        .value,
    ).toBe("（315）");

    const majorInput = wrapper.get(
      'input[placeholder="多个专业用顿号分隔，例如 农学、园艺"]',
    );
    await majorInput.setValue("农学、园艺");
    const queryButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "查询");
    await queryButton!.trigger("click");
    await flushPromises();

    const exactSearch = requests.at(-1)!;
    expect(exactSearch.searchParams.get("major_names")).toBe("农学、园艺");
    expect(exactSearch.searchParams.get("batch")).toBe("本科批");
    expect(exactSearch.searchParams.get("major_group")).toBe("（315）");
    expect(exactSearch.searchParams.get("plan_program_type")).toBe("NORMAL");
    expect(exactSearch.searchParams.get("page")).toBe("1");

    const next = wrapper
      .findAll("button")
      .find((button) => button.text() === "下一页");
    expect(next?.attributes("disabled")).toBeUndefined();
    await next!.trigger("click");
    await flushPromises();
    expect(requests.at(-1)?.searchParams.get("page")).toBe("2");
    expect(wrapper.text()).toContain("第 2 / 2 页");
    wrapper.unmount();
    history.replaceState({}, "", "/");
  });
});
