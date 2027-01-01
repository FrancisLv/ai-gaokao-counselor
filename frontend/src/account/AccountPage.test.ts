import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";

import AccountPage from "./AccountPage.vue";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("account settings", () => {
  it("shows the remaining AI quota amount and usage", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/account") {
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
            },
          });
        }
        if (url === "/v1/account/global-health-prerequisite") {
          return jsonResponse({}, 500);
        }
        if (url === "/v1/account/quota") {
          return jsonResponse({
            available: true,
            state: "AVAILABLE",
            currency: "USD",
            total_amount: "0.30",
            used_amount: "0.024742",
            remaining_amount: "0.275258",
            used_percent: 8,
            message: "AI 服务额度可用",
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(AccountPage);
    await flushPromises();

    const quotaCard = wrapper.get("#account-quota");
    expect(quotaCard.text()).toContain("已使用");
    expect(quotaCard.text()).toContain("$0.024742");
    expect(quotaCard.text()).toContain("$0.30");
    expect(quotaCard.text()).toContain("已使用 8%");
    expect(quotaCard.text()).toContain("剩余");
    expect(quotaCard.text()).toContain("$0.275258");
    const progress = quotaCard.get('[role="progressbar"]');
    expect(progress.attributes("aria-valuenow")).toBe("8");
    expect(progress.get("span").attributes("style")).toContain("width: 8%");
    wrapper.unmount();
  });

  it("saves the account exam year and subject combination", async () => {
    const requests: Array<{ url: string; body: unknown }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account" && !init?.method) {
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
              availableApplicationYears: [
                2024, 2025, 2026, 2027, 2028, 2029, 2030,
              ],
            },
          });
        }
        if (url === "/v1/account/exam-context") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          requests.push({ url, body });
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
              applicationYear: body.application_year,
              subjects: body.subjects,
              availableApplicationYears: [
                2024, 2025, 2026, 2027, 2028, 2029, 2030,
              ],
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(AccountPage);
    await flushPromises();
    const examYearSelect = wrapper.get('select[aria-label="高考年份"]');
    expect(
      examYearSelect.findAll("option").map((option) => option.text()),
    ).toEqual([
      "请选择高考年份",
      "2024 年",
      "2025 年",
      "2026 年",
      "2027 年",
      "2028 年",
      "2029 年",
      "2030 年",
    ]);
    await examYearSelect.setValue("2025");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "物理")!
      .trigger("click");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "化学")!
      .trigger("click");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "生物")!
      .trigger("click");
    await wrapper
      .findAll("button")
      .find((button) => button.text() === "保存高考信息")!
      .trigger("click");
    await flushPromises();

    expect(requests).toEqual([
      {
        url: "/v1/account/exam-context",
        body: {
          application_year: 2025,
          subjects: ["物理", "化学", "生物"],
        },
      },
    ]);
    expect(wrapper.text()).toContain("高考信息已保存");
    wrapper.unmount();
  });

  it("keeps logout visible and does not expose account data export", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/account") {
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(AccountPage);
    await flushPromises();

    expect(wrapper.get(".account-topbar .account-signout").text()).toBe(
      "退出登录",
    );
    expect(wrapper.get(".workspace-nav a.active").text()).toContain(
      "账户与安全",
    );
    expect(wrapper.text()).not.toContain("导出账号数据");
    expect(wrapper.text()).toContain("不能用于日常登录");
    expect(wrapper.text()).toContain("全部遗失后无法自助找回账号");
    expect(wrapper.text()).toContain("敏感资格数据");
    expect(wrapper.text()).toContain("撤销敏感资格同意");
    expect(wrapper.text()).not.toContain("登录设备");
    expect(wrapper.text()).not.toContain("隐私设置");
    wrapper.unmount();
  });

  it("shows revocation feedback next to the sensitive consent action", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/account") {
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
            },
          });
        }
        if (url === "/v1/account/consents/sensitive:revoke") {
          return jsonResponse({ revokedCount: 0 });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(AccountPage);
    await flushPromises();
    const revoke = wrapper
      .findAll("button")
      .find((button) => button.text() === "撤销敏感资格同意")!;
    await revoke.trigger("click");
    await flushPromises();

    expect(wrapper.get(".sensitive-consent-feedback").text()).toContain(
      "当前没有可撤销的敏感资格同意",
    );
    wrapper.unmount();
  });

  it("shows, corrects and clears the coarse health prerequisite state", async () => {
    let healthState: "UNCONFIRMED" | "CONFIRMED_NONE" | "STOPPED" =
      "STOPPED";
    const submissions: Array<Record<string, unknown>> = [];
    const healthPayload = () => ({
      state: healthState,
      questionVersion: "global-health-v1",
      policyAvailable: true,
      unavailableReason: "",
      question: {
        questionVersion: "global-health-v1",
        title: "健康前置确认",
        prompt:
          "请确认：你是否属于《普通高等学校招生体检工作指导意见》第一条列出的严重疾病范围？",
        boundaryNotice:
          "系统无法代替学校或医疗机构进行体检与录取资格认定。",
        options: ["没有", "有", "不确定"],
        policy: {
          policyIdentityId: "national_physical_exam_guidance_2003",
          policyTitle: "普通高等学校招生体检工作指导意见",
          documentNumber: "教学〔2003〕3号",
          issuers: ["教育部", "卫生部", "中国残疾人联合会"],
          revisionId: "policy-revision-1",
          revisionLabel: "moe-2026-12-12",
          revisionStatus: "ACTIVE",
          clauseId: "policy-clause-article-1",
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
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account") {
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
            },
          });
        }
        if (url === "/v1/account/global-health-prerequisite") {
          return jsonResponse(healthPayload());
        }
        if (
          url ===
          "/v1/account/global-health-prerequisite:answer"
        ) {
          const body = JSON.parse(String(init?.body ?? "{}"));
          submissions.push(body);
          healthState =
            body.answer === "NONE"
              ? "CONFIRMED_NONE"
              : body.answer === "CLEAR"
                ? "UNCONFIRMED"
                : "STOPPED";
          return jsonResponse(healthPayload());
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(AccountPage);
    await flushPromises();

    const card = wrapper.get("#global-health");
    expect(card.text()).toContain("健康前置状态");
    expect(card.text()).toContain("已停止生成个性化推荐");
    expect(card.text()).toContain("普通高等学校招生体检工作指导意见");
    expect(card.text()).toContain("教学〔2003〕3号");
    expect(
      card
        .findAll("a")
        .some(
          (link) =>
            link.attributes("href") ===
            "http://www.moe.gov.cn/test-guidance",
        ),
    ).toBe(true);

    await card
      .findAll("button")
      .find((button) => button.text() === "纠正为“没有”")!
      .trigger("click");
    await flushPromises();
    expect(submissions[0]).toEqual({
      answer: "NONE",
      idempotencyKey: expect.any(String),
    });
    expect(card.text()).toContain("已确认：没有");

    await card
      .findAll("button")
      .find((button) => button.text() === "暂不确定")!
      .trigger("click");
    await flushPromises();
    expect(submissions[1]).toEqual({
      answer: "UNSURE",
      idempotencyKey: expect.any(String),
    });
    expect(card.text()).toContain("已停止生成个性化推荐");

    await card
      .findAll("button")
      .find((button) => button.text() === "清除确认状态")!
      .trigger("click");
    await flushPromises();
    expect(submissions[2]).toEqual({
      answer: "CLEAR",
      idempotencyKey: expect.any(String),
    });
    expect(card.text()).toContain("尚未确认");
    wrapper.unmount();
  });

  it("renders duplicated tuberculosis children once without adding another number", async () => {
    const tuberculosis = [
      "（1）原发型肺结核、浸润性肺结核已硬结稳定；结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；",
      "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、血行性播散型肺结核治愈后一年以上未复发，经二级以上医院（或结核病防治所）专科检查无变化者；",
      "（3）淋巴腺结核已临床治愈无症状者。",
    ].join("\n");
    const parentClause =
      "6、结核病除下列情况外可以不予录取。\n" + tuberculosis;
    const clauses = [
      {
        clausePath: "article-1/item-1",
        clauseHeading: "",
        clauseText:
          "1、严重心脏病、心肌病、高血压病。",
      },
      {
        clausePath: "article-1/item-2",
        clauseHeading: "",
        clauseText:
          "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。",
      },
      {
        clausePath: "article-1/item-3",
        clauseHeading: "",
        clauseText:
          "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。",
      },
      {
        clausePath: "article-1/item-6",
        clauseHeading: "",
        clauseText: parentClause,
      },
      {
        clausePath: "article-1/item-6/subitem-1",
        clauseHeading: "",
        clauseText:
          "（1）原发型肺结核、浸润性肺结核已硬结稳定；结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；",
      },
      {
        clausePath: "article-1/item-6/subitem-2",
        clauseHeading: "",
        clauseText:
          "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）、血行性播散型肺结核治愈后一年以上未复发，经二级以上医院（或结核病防治所）专科检查无变化者；",
      },
      {
        clausePath: "article-1/item-6/subitem-3",
        clauseHeading: "",
        clauseText: "（3）淋巴腺结核已临床治愈无症状者。",
      },
    ];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/account") {
          return jsonResponse({
            account: {
              accountId: "account-1",
              username: "candidate",
              nickname: "湖南考生",
            },
          });
        }
        if (url === "/v1/account/global-health-prerequisite") {
          return jsonResponse({
            state: "CONFIRMED_NONE",
            questionVersion: "global-health-v1",
            policyAvailable: true,
            unavailableReason: "",
            question: {
              questionVersion: "global-health-v1",
              title: "健康前置确认",
              prompt: "请确认是否属于严重疾病范围。",
              boundaryNotice: "系统无法代替学校或医疗机构进行资格认定。",
              options: ["没有", "有", "不确定"],
              policy: {
                policyIdentityId:
                  "national_physical_exam_guidance_2003",
                policyTitle:
                  "普通高等学校招生体检工作指导意见",
                documentNumber: "教学〔2003〕3号",
                issuers: ["教育部"],
                revisionId: "revision-1",
                revisionLabel: "moe-2026-12-12",
                revisionStatus: "ACTIVE",
                clauseId: "policy-clause-article-1",
                clausePath: "article-1",
                clauseHeading:
                  "一、患有下列疾病者，学校可以不予录取",
                clauseText: parentClause,
                clauses,
                officialUrl:
                  "http://www.moe.gov.cn/test-guidance",
                userFacingUrl:
                  "https://yz.chsi.com.cn/test-guidance",
                backupUrl:
                  "https://www.sceea.cn/test-guidance",
                revisionSha256: "a".repeat(64),
                clauseSha256: "b".repeat(64),
              },
            },
          });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );

    const wrapper = mount(AccountPage);
    await flushPromises();

    const list = wrapper.get(
      "#global-health details .global-health-clause-list",
    );
    expect(list.element.tagName).toBe("UL");
    const items = list.findAll("li");
    expect(items).toHaveLength(4);
    expect(items[2].text()).toBe(
      "3、严重的血液、内分泌及代谢系统疾病、风湿性疾病。",
    );
    const rendered = list.text();
    const tuberculosisChild =
      "（1）原发型肺结核、浸润性肺结核已硬结稳定；结核型胸膜炎已治愈或治愈后遗有胸膜肥厚者；";
    expect(
      rendered.split(tuberculosisChild).length - 1,
    ).toBe(1);
    expect(rendered).toContain(
      "（2）一切肺外结核（肾结核、骨结核、腹膜结核等等）",
    );
    expect(rendered).toContain(
      "（3）淋巴腺结核已临床治愈无症状者。",
    );
    expect(rendered).not.toContain("3.3、");
    wrapper.unmount();
  });
});
