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
    history.replaceState({}, "", "/");
  });

  it("queries exact majors and follows server pagination metadata", async () => {
    const requests: Array<{
      url: URL;
      body: Record<string, any>;
    }> = [];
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
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/enrollment-plans:query") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          requests.push({ url, body });
          const pageSize = Number(body.page_size ?? 20);
          const total = 45;
          const totalPages = Math.ceil(total / pageSize);
          const page = Math.min(Number(body.page ?? 1), totalPages);
          return jsonResponse({
            items: [planItem(page)],
            total,
            total_pages: totalPages,
            major_groups: ["（315）", "（421）"],
            major_group_count: 2,
            page,
            page_size: pageSize,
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
    expect(wrapper.text()).toContain(
      "共 45 条计划，共 3 页，当前显示 1–20 条",
    );
    expect(
      wrapper.find(".enrollment-plan-major-groups").exists(),
    ).toBe(false);
    const pagination = wrapper.get(".enrollment-plan-pagination");
    const pageSizeSelect = pagination.get(
      'select[aria-label="每页条数"]',
    );
    expect(
      wrapper
        .get(".enrollment-plan-result-header")
        .find('select[aria-label="每页条数"]')
        .exists(),
    ).toBe(false);
    expect((pageSizeSelect.element as HTMLSelectElement).value).toBe("20");
    expect(
      pageSizeSelect
        .findAll("option")
        .map((option) => option.attributes("value")),
    ).toEqual(["10", "20", "30", "50"]);
    expect(
      pagination
        .findAll("button")
        .map((button) => button.text()),
    ).toEqual(["首页", "上一页", "1", "2", "3", "下一页", "末页"]);
    expect(requests.some(({ body }) => body.application_year === 2025)).toBe(
      true,
    );
    const linkedQuery = requests.at(-1)!;
    expect(linkedQuery.url.search).toBe("");
    expect(linkedQuery.body.province).toBe("湖南");
    expect(linkedQuery.body.university_name).toBe(
      "中国农业大学",
    );
    expect(linkedQuery.body.category).toBe("物理类");
    expect(linkedQuery.body.batch).toBe("本科批");
    expect(linkedQuery.body.major_group).toBe("（315）");
    expect(linkedQuery.body.plan_program_type).toBe("NORMAL");
    expect(linkedQuery.body.major_names).toEqual(["农学", "园艺"]);
    expect(
      (wrapper.get('input[aria-label="批次"]').element as HTMLInputElement)
        .value,
    ).toBe("本科批");
    expect(
      (wrapper.get('input[aria-label="专业组"]').element as HTMLInputElement)
        .value,
    ).toBe("（315）");
    expect(requests).toHaveLength(1);

    const next = wrapper
      .get(".enrollment-plan-pagination")
      .findAll("button")
      .find((button) => button.text() === "下一页");
    expect(next?.attributes("disabled")).toBeUndefined();
    await next!.trigger("click");
    await flushPromises();
    expect(requests.at(-1)?.body.page).toBe(2);
    expect(wrapper.text()).toContain("当前显示 21–40 条");

    await wrapper.get('input[aria-label="批次"]').setValue("本科提前批");
    const queryButton = wrapper
      .findAll("button")
      .find((button) => button.text() === "查询");
    await queryButton!.trigger("click");
    await flushPromises();

    const exactSearch = requests.at(-1)!;
    expect(exactSearch.url.search).toBe("");
    expect(exactSearch.body.major_names).toEqual(["农学", "园艺"]);
    expect(exactSearch.body.batch).toBe("本科提前批");
    expect(exactSearch.body.major_group).toBe("（315）");
    expect(exactSearch.body.plan_program_type).toBe("NORMAL");
    expect(exactSearch.body.page).toBe(1);

    await pageSizeSelect.setValue("10");
    await flushPromises();
    expect(requests.at(-1)?.body.page).toBe(1);
    expect(requests.at(-1)?.body.page_size).toBe(10);
    expect(wrapper.text()).toContain(
      "共 45 条计划，共 5 页，当前显示 1–10 条",
    );

    const pageThree = wrapper
      .get(".enrollment-plan-pagination")
      .findAll("button")
      .find((button) => button.text() === "3");
    await pageThree!.trigger("click");
    await flushPromises();
    expect(requests.at(-1)?.body.page).toBe(3);
    expect(requests.at(-1)?.body.page_size).toBe(10);
    expect(wrapper.text()).toContain("当前显示 21–30 条");
    expect(wrapper.text()).toContain("第 3 / 5 页");
    wrapper.unmount();
  });

  it("resolves rule source majors from a compact rule link", async () => {
    const planRequests: Array<{
      url: URL;
      body: Record<string, any>;
    }> = [];
    let contextRequest: URL | null = null;
    history.replaceState(
      {},
      "",
      "/admin/enrollment-plans.html?rule_set_id=rule-set-1" +
        "&template_id=rule_template_color_blind" +
        "&application_year=2025&province=" +
        encodeURIComponent("湖南") +
        "&university_name=" +
        encodeURIComponent("长沙理工大学") +
        "&category=" +
        encodeURIComponent("物理类") +
        "&batch=" +
        encodeURIComponent("本科批") +
        "&major_group=" +
        encodeURIComponent("（105）") +
        "&plan_program_type=NORMAL",
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-plan-check-context"
        ) {
          contextRequest = url;
          return jsonResponse({
            rule_set_id: "rule-set-1",
            template_id: "rule_template_color_blind",
            major_names: ["交通运输", "交通工程"],
          });
        }
        if (url.pathname === "/v1/admin/enrollment-plans:query") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          planRequests.push({ url, body });
          return jsonResponse({
            items: [
              {
                ...planItem(1),
                university_name: "长沙理工大学",
                major_group: "（105）",
                major_code: "60",
                major_name: "交通运输",
              },
              {
                ...planItem(2),
                university_name: "长沙理工大学",
                major_group: "（105）",
                major_code: "61",
                major_name: "交通工程",
              },
            ],
            total: 2,
            total_pages: 1,
            major_groups: ["（105）"],
            major_group_count: 1,
            page: 1,
            page_size: 20,
            options: {
              application_years: [2025],
              categories: ["物理类"],
              program_types: ["NORMAL"],
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(EnrollmentPlanQueryPage);
    await flushPromises();

    expect(contextRequest).toBeTruthy();
    expect(contextRequest!.searchParams.get("rule_set_id")).toBe(
      "rule-set-1",
    );
    expect(contextRequest!.searchParams.get("template_id")).toBe(
      "rule_template_color_blind",
    );
    expect(planRequests).toHaveLength(1);
    const linkedPlanQuery = planRequests.at(-1)!;
    expect(linkedPlanQuery.url.search).toBe("");
    expect(linkedPlanQuery.body.major_names).toEqual([
      "交通运输",
      "交通工程",
    ]);
    expect(linkedPlanQuery.body.major_group).toBe("（105）");
    expect(
      (
        wrapper.get(
          'input[placeholder="多个专业用顿号分隔，例如 农学、园艺"]',
        ).element as HTMLInputElement
      ).value,
    ).toBe("交通运输、交通工程");
    expect(wrapper.text()).toContain(
      "涉及 1 个专业组：（105）",
    );
    expect(
      wrapper.find(".enrollment-plan-major-groups").exists(),
    ).toBe(true);
    wrapper.unmount();
  });

  it("shows nearby pages with leading and trailing ellipses", async () => {
    history.replaceState({}, "", "/admin/enrollment-plans.html");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/enrollment-plans:query") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            items: [planItem(Number(body.page ?? 1))],
            total: 200,
            total_pages: 20,
            major_groups: ["（105）", "（106）"],
            major_group_count: 2,
            page: Number(body.page ?? 1),
            page_size: 10,
            options: {
              application_years: [2025],
              categories: ["物理类"],
              program_types: ["NORMAL"],
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(EnrollmentPlanQueryPage);
    await flushPromises();
    expect(
      wrapper
        .get(".enrollment-plan-pagination")
        .findAll("button")
        .map((button) => button.text()),
    ).toEqual(["首页", "上一页", "1", "2", "3", "4", "5", "20", "下一页", "末页"]);

    const pageFive = wrapper
      .get(".enrollment-plan-pagination")
      .findAll("button")
      .find((button) => button.text() === "5");
    await pageFive!.trigger("click");
    await flushPromises();

    const pagination = wrapper.get(".enrollment-plan-pagination");
    expect(
      pagination
        .findAll("button")
        .map((button) => button.text()),
    ).toEqual([
      "首页",
      "上一页",
      "1",
      "4",
      "5",
      "6",
      "20",
      "下一页",
      "末页",
    ]);
    expect(
      pagination.findAll(".enrollment-plan-page-ellipsis").map(
        (item) => item.text(),
      ),
    ).toEqual(["…", "…"]);
    wrapper.unmount();
  });

  it("shows zero-result metadata without pagination buttons", async () => {
    history.replaceState({}, "", "/admin/enrollment-plans.html");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (url.pathname === "/v1/admin/enrollment-plans:query") {
          return jsonResponse({
            items: [],
            total: 0,
            total_pages: 0,
            major_groups: [],
            major_group_count: 0,
            page: 1,
            page_size: 20,
            options: {
              application_years: [2025],
              categories: ["物理类"],
              program_types: ["NORMAL"],
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(EnrollmentPlanQueryPage);
    await flushPromises();

    expect(wrapper.text()).toContain(
      "共 0 条计划，共 0 页，当前显示 0 条",
    );
    expect(
      wrapper.find(".enrollment-plan-major-groups").exists(),
    ).toBe(false);
    const pagination = wrapper.get(".enrollment-plan-pagination");
    expect(
      pagination
        .find('select[aria-label="每页条数"]')
        .exists(),
    ).toBe(true);
    expect(pagination.findAll("button")).toHaveLength(0);
    wrapper.unmount();
  });

  it("queries non-normal plans for a rule-set group without a program type filter", async () => {
    const params = new URLSearchParams({
      rule_set_id: "rule-set-bjut",
      template_id: "rule_template_dublin",
      application_year: "2025",
      province: "湖南",
      university_name: "北京工业大学",
      category: "物理类",
      batch: "本科批",
      major_group: "（203）",
    });
    history.replaceState(
      {},
      "",
      `/admin/enrollment-plans.html?${params}`,
    );
    let queryBody: Record<string, any> = {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = new URL(String(input), "http://localhost");
        if (url.pathname === "/v1/admin/auth/session") {
          return jsonResponse({ roles: ["RULE_REVIEWER"] });
        }
        if (
          url.pathname ===
          "/v1/admin/charter-rule-plan-check-context"
        ) {
          return jsonResponse({
            rule_set_id: "rule-set-bjut",
            template_id: "rule_template_dublin",
            major_names: [],
          });
        }
        if (url.pathname === "/v1/admin/enrollment-plans:query") {
          queryBody = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            items: [
              {
                ...planItem(1),
                university_id: 1676,
                university_name: "北京工业大学",
                major_group: "（203）",
                major_code: "3",
                major_name: "电子信息工程",
                plan_program_type: "OTHER",
              },
              {
                ...planItem(2),
                university_id: 1676,
                university_name: "北京工业大学",
                major_group: "（203）",
                major_code: "8",
                major_name: "软件工程",
                plan_program_type: "OTHER",
              },
            ],
            total: 2,
            total_pages: 1,
            major_groups: ["（203）"],
            major_group_count: 1,
            page: 1,
            page_size: 20,
            options: {
              application_years: [2025],
              categories: ["物理类"],
              program_types: ["OTHER"],
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(EnrollmentPlanQueryPage);
    await flushPromises();

    expect(queryBody.major_group).toBe("（203）");
    expect(queryBody.plan_program_type).toBe("");
    expect(queryBody.major_names).toEqual([]);
    expect(wrapper.text()).toContain("电子信息工程");
    expect(wrapper.text()).toContain("软件工程");
    expect(wrapper.text()).toContain("其他特殊类型");
    expect(wrapper.text()).toContain(
      "共 2 条计划，共 1 页，当前显示 1–2 条",
    );
    wrapper.unmount();
  });
});
