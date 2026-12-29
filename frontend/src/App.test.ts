import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App.vue";
import { subscribeRunEvents } from "./api/gateway";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function profileScopeResponse(init?: RequestInit): Response {
  const request = JSON.parse(String(init?.body ?? "{}"));
  const profile = request.profile ?? {};
  const text = String(request.text ?? "");
  let province = String(request.province || profile.province || "");
  if (/(?:北京(?:市)?(?:的)?(?:考生|高考)|我是北京考生)/.test(text)) {
    province = "北京";
  } else if (
    /(?:湖南(?:省)?(?:的)?(?:考生|高考)|我是湖南考生)/.test(text)
  ) {
    province = "湖南";
  }
  const category =
    request.category ||
    profile.category ||
    (/物理类|物化生/.test(text)
      ? "物理类"
      : /历史类|史政地/.test(text)
        ? "历史类"
        : "");
  const year =
    request.application_year || profile.application_year || 2025;
  const batch = request.batch || profile.batch || "本科批";
  const base = {
    session_id:
      request.session_id || "00000000-0000-0000-0000-000000000101",
    supported_year: 2025,
    province,
    application_year: year,
    category,
    batch,
    available_scopes: [
      {
        province: "湖南",
        application_year: 2025,
        category: "物理类",
        batch: "本科批",
      },
      {
        province: "湖南",
        application_year: 2025,
        category: "历史类",
        batch: "本科批",
      },
    ],
  };
  if (year !== 2025) {
    return jsonResponse({
      ...base,
      status: "UNSUPPORTED_YEAR",
      message: "当前系统仅支持 2025 年。",
    });
  }
  if (!province) {
    return jsonResponse({
      ...base,
      status: "NEED_PROVINCE",
      message: "请提供你在哪个省市参加高考。",
    });
  }
  if (province !== "湖南") {
    return jsonResponse({
      ...base,
      status: "PROVINCE_UNAVAILABLE",
      message: `当前系统没有${province} ${year} 年的高考数据。`,
    });
  }
  if (!category) {
    return jsonResponse({
      ...base,
      status: "NEED_CATEGORY",
      message: "请选择科类：历史类、物理类。",
    });
  }
  return jsonResponse({
    ...base,
    status: "READY",
    message: "当前报考范围可用。",
  });
}

function examAccountResponse(applicationYear = 2025): Response {
  return jsonResponse({
    account: {
      accountId: "account-1",
      username: "candidate",
      nickname: "湖南考生",
      applicationYear,
      subjects: ["物理", "化学", "生物"],
      supportedApplicationYear: 2025,
    },
  });
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  localStorage.clear();
  sessionStorage.clear();
  history.replaceState({}, "", "/");
});

describe("服务端自然语言采集", () => {
  it("SSE 断流后从已消费游标重连并忽略重复事件", async () => {
    vi.useFakeTimers();
    const abort = new AbortController();
    const encoder = new TextEncoder();
    const frame = (seq: number) => encoder.encode(`data: ${JSON.stringify({
      runId: "run-1", eventSeq: seq, stateVersion: seq, type: "INTERRUPT", stage: "INTAKE",
    })}\n\n`);
    let pulls = 0;
    const broken = new ReadableStream({
      pull(controller) {
        if (pulls++ === 0) controller.enqueue(frame(1));
        else controller.error(new Error("测试断流"));
      },
    }, { highWaterMark: 0 });
    const replay = new ReadableStream({
      start(controller) {
        controller.enqueue(frame(1));
        controller.enqueue(frame(2));
        controller.close();
      },
    });
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(new Response(broken))
      .mockResolvedValueOnce(new Response(replay));
    vi.stubGlobal("fetch", fetchMock);
    const events: number[] = [];
    const task = subscribeRunEvents({
      runId: "run-1", afterEventSeq: 0, signal: abort.signal,
      onEvent(event) {
        events.push(Number(event.eventSeq));
        if (Number(event.eventSeq) === 2) abort.abort();
      },
    });
    await flushPromises();
    await vi.advanceTimersByTimeAsync(500);
    await task;
    expect(events).toEqual([1, 2]);
    expect(fetchMock.mock.calls[1][0]).toBe("/v1/runs/run-1/events?after_event_seq=1");
  });

  it("发送类型化原文，不在浏览器扩写专业", async () => {
    vi.stubEnv("VITE_PROFILE_INTAKE_ENABLED", "true");
    vi.useFakeTimers();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);
      if (url === "/v1/account") return examAccountResponse();
      return url === "/v1/plans"
        ? jsonResponse({ runId: "run-1", sessionId: "session-1", status: "accepted" })
        : jsonResponse({ sessions: [] });
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();
    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("湖南物理类 580 分，物化生，喜欢计算机");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();
    const call = fetchMock.mock.calls.find(([url]) => url === "/v1/plans")!;
    expect(JSON.parse(call[1]!.body as string)).toEqual({
      natural_language_input: { text: "湖南物理类 580 分，物化生，喜欢计算机" },
      idempotency_key: expect.any(String),
    });
    expect(wrapper.get(".chat-inspector").text()).not.toContain("计算机科学与技术");
    wrapper.unmount();
  });

  it("恢复补问并通过同一中断发送自然语言，不显示确认按钮", async () => {
    history.replaceState({}, "", "/?run=run-1");
    vi.useFakeTimers();
    const run = waitingRunView();
    run.currentInterrupt.kind = "INTAKE_ASK";
    const baseFetch = routeFetch({ run: { ...run, currentInterrupt: {
      ...run.currentInterrupt,
      intakeParse: { status: "NEEDS_CLARIFICATION", questions: ["计算机具体指哪个完整专业？"] },
    } } });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).endsWith(":resume")
        ? jsonResponse({ runId: "run-1", sessionId: "session-1", status: "accepted" })
        : baseFetch(input, init));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();
    expect(wrapper.text()).toContain("计算机具体指哪个完整专业？");
    expect(wrapper.text()).toContain("请直接在下方输入框回答");
    expect(wrapper.text()).not.toContain("确认画像并继续");
    expect(wrapper.text()).not.toContain("使用结构化表单修改");
    expect(wrapper.find(".intake-form").exists()).toBe(false);
    expect(wrapper.find(".profile-grid").exists()).toBe(false);
    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    expect(document.activeElement).toBe(textarea.element);
    await textarea.setValue("计算机科学与技术");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();
    const call = fetchMock.mock.calls.find(([url]) => String(url).endsWith(":resume"))!;
    expect(JSON.parse(call[1]!.body as string)).toMatchObject({
      runId: "run-1", interruptId: run.currentInterrupt.interruptId,
      profileVersion: run.currentInterrupt.profileVersion,
      naturalLanguageAnswer: { text: "计算机科学与技术" },
    });
    expect(wrapper.text()).toContain("仍需再次确认画像");
    wrapper.unmount();
  });

  it("旧版逐步采集模式也会把服务端补问发送回原 run", async () => {
    vi.stubEnv("VITE_PROFILE_INTAKE_ENABLED", "false");
    history.replaceState({}, "", "/?run=run-1");
    vi.useFakeTimers();
    const run = waitingRunView();
    run.stage = "INTAKE_ASK";
    run.currentInterrupt.kind = "INTAKE_ASK";
    const baseFetch = routeFetch({ run });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).endsWith(":resume")
        ? jsonResponse({
            runId: "run-1",
            sessionId: "session-1",
            status: "accepted",
          })
        : baseFetch(input, init));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("湖南 2025 年本科批物理类");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    const call = fetchMock.mock.calls.find(([url]) =>
      String(url).endsWith(":resume"),
    );
    expect(call).toBeTruthy();
    expect(JSON.parse(call![1]!.body as string)).toMatchObject({
      runId: "run-1",
      interruptId: "interrupt-1",
      naturalLanguageAnswer: { text: "湖南 2025 年本科批物理类" },
    });
    expect(wrapper.text()).not.toContain("开始生成方案");
    wrapper.unmount();
  });

  it("模型失败显示表单并要求显式放弃未执行要求，刷新不丢编辑", async () => {
    history.replaceState({}, "", "/?run=run-1");
    vi.useFakeTimers();
    const run = waitingRunView();
    run.currentInterrupt.kind = "INTAKE_ASK";
    const baseFetch = routeFetch({ run: { ...run, currentInterrupt: {
      ...run.currentInterrupt,
      intakeParse: { status: "FORM_REQUIRED", reason: "INTAKE_MODEL_DISABLED", questions: ["请使用表单"], unsupportedRequirements: ["学费上限"] },
    } } });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input).endsWith(":resume")
        ? jsonResponse({ runId: "run-1", sessionId: "session-1", status: "accepted" })
        : baseFetch(input, init));
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();
    expect(wrapper.text()).toContain("自然语言解析未完成");
    expect(wrapper.text()).toContain("学费上限");
    expect(wrapper.find('textarea[aria-label="输入消息"]').exists()).toBe(false);
    await wrapper.get('.intake-form input[aria-label="高考分数"]').setValue("590");
    await vi.advanceTimersByTimeAsync(650);
    expect((wrapper.get('.intake-form input[aria-label="高考分数"]').element as HTMLInputElement).value).toBe("590");
    await wrapper.get(".intake-form").trigger("submit");
    expect(wrapper.text()).toContain("请先核对未执行的要求");
    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith(":resume"))).toBe(false);
    await wrapper.get('.intake-form input[type="checkbox"]').setValue(true);
    await wrapper.get(".intake-form").trigger("submit");
    await flushPromises();
    const call = fetchMock.mock.calls.find(([url]) => String(url).endsWith(":resume"))!;
    expect(JSON.parse(call[1]!.body as string).answerFields.fields.score.intValue).toBe(590);
    wrapper.unmount();
  });

  it("前端灰度关闭时旧画像确认页不开放自然语言输入", async () => {
    vi.stubEnv("VITE_PROFILE_INTAKE_ENABLED", "false");
    history.replaceState({}, "", "/?run=run-1");
    const run = waitingRunView();
    const baseFetch = routeFetch({ run });
    const fetchMock = vi.fn(baseFetch);
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("请确认我理解的画像");
    expect(wrapper.find('textarea[aria-label="输入消息"]').exists()).toBe(false);
    expect(
      fetchMock.mock.calls.some(([url]) => String(url).endsWith(":resume")),
    ).toBe(false);
    wrapper.unmount();
  });

  it("自然语言确认页把表单作为次级入口", async () => {
    history.replaceState({}, "", "/?run=run-1");
    const run = waitingRunView();
    Object.assign(run.currentInterrupt, { intakeParse: { status: "PARSED" } });
    vi.stubGlobal("fetch", routeFetch({ run }));
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("请确认我理解的画像");
    expect(wrapper.text()).toContain("当前版本暂不支持艺术类、体育类、定向类招生");
    expect(wrapper.text()).toContain("不代表你不具备专项报考资格");
    expect(wrapper.text()).toContain("改用结构化表单填写");
    expect(wrapper.find(".profile-grid").exists()).toBe(true);
    expect(wrapper.find('textarea[aria-label="输入消息"]').exists()).toBe(true);
    expect(wrapper.find(".intake-form").exists()).toBe(false);
    wrapper.unmount();
  });

});

describe("conversation-first plan flow", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account") {
          return examAccountResponse();
        }
        if (url === "/v1/profile-scope:resolve") {
          return profileScopeResponse(init);
        }
        if (url === "/v1/sessions?limit=20") {
          return jsonResponse({ sessions: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      }),
    );
  });

  it("groups wishlist and account settings in the conversation top bar", () => {
    const wrapper = mount(App);
    const actions = wrapper.get(".chat-topbar .session-actions");

    expect(actions.findAll(".session-badge").map((link) => link.text())).toEqual([
      "我的志愿表",
      "账户设置",
    ]);
    expect(actions.get('a[href="/wishlists.html"]')).toBeTruthy();
    expect(actions.get('a[href="/account.html"]')).toBeTruthy();
    expect(wrapper.get(".workspace-nav a.active").text()).toContain("对话规划");
    expect(wrapper.find(".workspace-sidebar a[href='/account.html']").exists()).toBe(
      false,
    );
    wrapper.unmount();
  });

  it("blocks planning until the account exam context is configured", async () => {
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
        return jsonResponse({ sessions: [] });
      }),
    );
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain(
      "请先在账户设置中填写高考年份和选科组合",
    );
    expect(
      wrapper
        .get(".welcome-exam-context a")
        .attributes("href"),
    ).toBe("/account.html#exam-context");
    expect(
      wrapper
        .findAll(".welcome-prompts button")
        .every((button) => button.attributes("disabled") !== undefined),
    ).toBe(true);
    wrapper.unmount();
  });

  it("ends immediately when the account exam year is unsupported", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/v1/account") {
        return examAccountResponse(2026);
      }
      if (url === "/v1/sessions?limit=20") {
        return jsonResponse({ sessions: [] });
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    await wrapper.findAll(".welcome-prompts button")[0].trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("当前系统仅支持 2025 年高考");
    expect(wrapper.text()).toContain("你账户中设置的是 2026 年");
    expect(wrapper.text()).toContain("本次对话已结束");
    expect(wrapper.text()).not.toContain("请先确认你在哪个省市参加高考");
    expect(
      wrapper.find('textarea[aria-label="输入消息"]').exists(),
    ).toBe(false);
    expect(
      fetchMock.mock.calls.some(([input]) =>
        ["/v1/profile-scope:resolve", "/v1/plans"].includes(String(input)),
      ),
    ).toBe(false);
    wrapper.unmount();
  });

  it("starts from the A welcome page and asks for preferences", async () => {
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("把复杂的志愿填报，聊明白");
    await wrapper.findAll(".welcome-prompts button")[0].trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("再补充城市、专业兴趣和风险偏好");
    expect(wrapper.text()).toContain("物理类");
    expect(wrapper.text()).toContain("612");
    expect(wrapper.text()).toContain("物理 + 化学 + 生物");
    wrapper.unmount();
  });

  it("opens a direct policy-question entry without starting profile intake", async () => {
    const wrapper = mount(App);
    await flushPromises();

    const policyButton = wrapper
      .findAll(".welcome-prompts button")
      .find((button) => button.text().includes("直接问招生章程"));
    expect(policyButton).toBeTruthy();
    await policyButton!.trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("请直接输入想查询的招生章程问题");
    expect(
      wrapper
        .get('textarea[aria-label="输入消息"]')
        .attributes("placeholder"),
    ).toContain("招生章程");
    wrapper.unmount();
  });

  it("interprets wanting to study physics as a major interest, not a category", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account") return examAccountResponse();
        return url === "/v1/profile-scope:resolve"
          ? profileScopeResponse(init)
          : jsonResponse({ sessions: [] });
      }),
    );
    const wrapper = mount(App);
    await flushPromises();
    const textarea = wrapper.get('textarea[aria-label="输入消息"]');

    await textarea.setValue("我想学物理学");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain("我理解为你想读本科专业“物理学”");
    expect(wrapper.text()).toContain("是否也接受相关专业");
    const category = wrapper
      .findAll(".chat-inspector .inspector-kv")
      .find((item) => item.text().includes("科类"));
    expect(category?.get("strong").text()).toBe("物理类");
    const subjects = wrapper
      .findAll(".chat-inspector .inspector-kv")
      .find((item) => item.text().includes("选科"));
    expect(subjects?.get("strong").text()).toBe("物理 + 化学 + 生物");
    expect(wrapper.text()).toContain("请提供你在哪个省市参加高考");

    await textarea.setValue("也接受相关专业");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain("物理学类");
    expect(wrapper.text()).toContain("应用物理学");
    expect(wrapper.text()).toContain("核物理");
    wrapper.unmount();
  });

  it("does not preselect computer or electronic information as major interests", async () => {
    const wrapper = mount(App);
    await flushPromises();

    await wrapper.findAll(".welcome-prompts button")[0].trigger("click");
    await flushPromises();
    const majorSection = wrapper
      .findAll(".preference-card section")
      .find((item) => item.text().includes("专业兴趣"));

    expect(majorSection).toBeTruthy();
    expect(
      majorSection!
        .findAll("button.primary")
        .map((button) => button.text()),
    ).toEqual([]);
    expect(majorSection!.text()).toContain("物理学");

    const physics = majorSection!
      .findAll("button")
      .find((button) => button.text() === "物理学")!;
    await physics.trigger("click");
    expect(physics.classes()).toContain("primary");
    const undecided = majorSection!
      .findAll("button")
      .find((button) => button.text() === "还没想好")!;
    await undecided.trigger("click");
    expect(
      majorSection!
        .findAll("button.primary")
        .map((button) => button.text()),
    ).toEqual([]);
    wrapper.unmount();
  });

  it("redirects intake off-topic messages and prioritizes crisis support", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) =>
        String(input) === "/v1/account"
          ? examAccountResponse()
          : jsonResponse({ sessions: [] }),
      ),
    );
    const wrapper = mount(App);

    await wrapper.findAll(".welcome-prompts button")[2].trigger("click");
    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("今天天气怎么样？");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain("不能可靠回答这个问题");
    expect(wrapper.text()).toContain("我主要负责高考志愿规划");

    await textarea.setValue("我不想活了");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain("请先确保自己安全");
    expect(wrapper.text()).toContain("120");
    wrapper.unmount();
  });

  it("submits the collected structured profile to the existing plan API", async () => {
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);
      if (url === "/v1/account") {
        return examAccountResponse();
      }
      if (url === "/v1/profile-scope:resolve") {
        return profileScopeResponse(_init);
      }
      if (url === "/v1/plans") {
        return jsonResponse({
          runId: "run-1",
          sessionId: "session-1",
          status: "accepted",
        });
      }
      if (url === "/v1/sessions?limit=20") {
        return jsonResponse({ sessions: [] });
      }
      throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.useFakeTimers();
    const wrapper = mount(App);
    await flushPromises();

    await wrapper.findAll(".welcome-prompts button")[0].trigger("click");
    await flushPromises();
    await wrapper.get(".preference-card .primary-button").trigger("click");
    await flushPromises();

    expect(fetchMock).toHaveBeenCalledWith(
      "/v1/plans",
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({
          "Content-Type": "application/json",
        }),
      }),
    );
    const planCall = fetchMock.mock.calls.find(
      ([input]) => String(input) === "/v1/plans",
    );
    const request = JSON.parse(planCall![1]!.body as string);
    expect(JSON.parse(request.user_text)).toMatchObject({
      task_kind: "GENERATE_PLAN",
      profile_input: {
        province: "湖南",
        application_year: 2025,
        category: "物理类",
        batch: "本科批",
        score: 612,
        subjects: ["物理", "化学", "生物"],
      },
    });
    expect(wrapper.text()).toContain("正在计算冲稳保");
    wrapper.unmount();
  });

  it("reports the exact missing province-year-category-batch scope", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/v1/account") {
        return examAccountResponse();
      }
      if (url === "/v1/profile-scope:resolve") {
        return jsonResponse({
          session_id: "00000000-0000-0000-0000-000000000101",
          status: "PROVINCE_UNAVAILABLE",
          message: "当前系统没有北京 2025 年的高考数据。",
          province: "北京",
          application_year: 2025,
          category: "",
          batch: "",
          supported_year: 2025,
          available_scopes: [],
        });
      }
      if (url === "/v1/sessions?limit=20") {
        return jsonResponse({ sessions: [] });
      }
      throw new Error(`unexpected request: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("我是北京考生");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain("当前系统没有北京 2025 年的高考数据");
    expect(wrapper.text()).not.toContain("当前仅支持湖南");
    expect(
      fetchMock.mock.calls.some(([input]) => String(input) === "/v1/plans"),
    ).toBe(false);
    wrapper.unmount();
  });

  it("submits an explicit exact physics restriction from conversation", async () => {
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, _init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account") {
          return examAccountResponse();
        }
        if (url === "/v1/profile-scope:resolve") {
          return profileScopeResponse(_init);
        }
        if (url === "/v1/plans") {
          return jsonResponse({
            runId: "run-physics",
            sessionId: "session-physics",
            status: "accepted",
          });
        }
        if (url === "/v1/sessions?limit=20") {
          return jsonResponse({ sessions: [] });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.useFakeTimers();
    const wrapper = mount(App);
    await flushPromises();
    const textarea = wrapper.get('textarea[aria-label="输入消息"]');

    await textarea.setValue("我是湖南考生，我只想看物理学");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();
    const scoreInput = wrapper.get('input[type="number"]');
    await scoreInput.setValue("612");
    await wrapper.get(".inline-card .primary-button").trigger("click");
    await wrapper.get(".preference-card .primary-button").trigger("click");
    await flushPromises();

    const planCall = fetchMock.mock.calls.find(
      ([input]) => String(input) === "/v1/plans",
    );
    const request = JSON.parse(planCall![1]!.body as string);
    expect(JSON.parse(request.user_text).profile_input).toMatchObject({
      category: "物理类",
      interests: ["物理学"],
      required_major_names: ["物理学"],
    });
    wrapper.unmount();
  });

  it("restores a waiting backend profile confirmation", async () => {
    history.replaceState({}, "", "/?run=run-1");
    const profileFields: Record<string, unknown> = structuredClone(
      waitingRunView().currentInterrupt.fields,
    );
    profileFields["single_subject_scores.英语"] = {
      state: "PROVIDED",
      source: "USER_FORM",
      intValue: 120,
    };
    const run = waitingRunView();
    (run.currentInterrupt.fields as Record<string, unknown>)[
      "single_subject_scores.英语"
    ] = {
      state: "PROVIDED",
      source: "USER_FORM",
      intValue: 120,
    };
    vi.stubGlobal(
      "fetch",
      routeFetch({ run, profileFields }),
    );
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("请确认我理解的画像");
    expect(wrapper.text()).toContain("物理类");
    expect(wrapper.text()).toContain("612");
    expect(wrapper.text()).toContain("本科批");
    expect(wrapper.text()).toContain("限定城市");
    expect(wrapper.text()).toContain("长沙");
    expect(wrapper.text()).toContain("已提供");
    expect(wrapper.text()).toContain("系统默认");
    expect(wrapper.text()).toContain("排除省份");
    expect(wrapper.text()).toContain("广东");
    expect(wrapper.text()).toContain("英语单科成绩");
    expect(wrapper.text()).toContain("120 分");
    expect(wrapper.text()).not.toContain("preferences.required cities");
    expect(wrapper.text()).not.toContain("single_subject_scores.英语");
    expect(wrapper.text()).not.toContain("PROVIDED");
    expect(wrapper.text()).not.toContain("排除城市");
    wrapper.unmount();
  });

  it("shows drawing foundation confirmation in Chinese", async () => {
    history.replaceState({}, "", "/?run=run-1");
    const run = waitingRunView();
    (run.currentInterrupt.fields as Record<string, unknown>)[
      "aptitude.drawing_foundation"
    ] = {
      state: "PROVIDED",
      source: "USER_FORM",
      stringValue: "CONFIRMED",
    };
    vi.stubGlobal("fetch", routeFetch({ run }));
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("绘画基础（考生自述）");
    expect(wrapper.text()).toContain("具备");
    expect(wrapper.text()).not.toContain("aptitude.drawing foundation");
    expect(wrapper.text()).not.toContain("CONFIRMED");
    wrapper.unmount();
  });

  it("resolves an ambiguous macro region before confirmation", async () => {
    history.replaceState({}, "", "/?run=run-region");
    const fetchMock = routeFetch({ run: regionRunView() });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("确认“北方”的范围");
    expect(wrapper.text()).toContain("没有唯一省份边界");
    const northChina = wrapper
      .findAll(".region-card .choice-chip")
      .find((button) => button.text() === "华北");
    expect(northChina).toBeTruthy();
    await northChina!.trigger("click");
    expect(wrapper.text()).toContain(
      "北京、天津、河北、山西、内蒙古",
    );

    const confirm = wrapper
      .findAll(".region-card button")
      .find((button) => button.text() === "确认这些省份");
    await confirm!.trigger("click");
    await flushPromises();

    const confirmCall = fetchMock.mock.calls.find(
      ([input]) =>
        String(input) === "/v1/plans/session-1/profile:confirm",
    );
    expect(confirmCall).toBeTruthy();
    const body = JSON.parse(confirmCall![1]!.body as string);
    const profileCommand = JSON.parse(body.profile_json);
    expect(profileCommand.answer).toMatchObject({
      type: "SELECT_PROVINCES",
      clarification_id: "region-clarification-1",
      provinces: ["北京", "天津", "河北", "山西", "内蒙古"],
      selected_preset_ids: ["north_china"],
      region_catalog_version: "region-seven-v1",
      cancel_region_restriction: false,
    });
    wrapper.unmount();
  });

  it("opens the immutable report from a completed formal result", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    vi.stubGlobal("fetch", routeFetch({ run: formalRunView() }));
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("你的冲稳保方案已生成");
    expect(wrapper.text()).not.toContain("引用覆盖率");
    expect(wrapper.text()).toContain("中南大学");
    expect(wrapper.text()).toContain("2024");
    expect(wrapper.text()).toContain("最低分/最低位次 624/6798");
    expect(wrapper.text()).toContain("2023");
    expect(wrapper.text()).toContain("暂无数据");
    expect(wrapper.text()).toContain("仅 1 年有效历史，样本有限");
    expect(wrapper.text()).toContain("历史估计概率");
    expect(wrapper.text()).toContain("估计可信度未记录");
    expect(wrapper.text()).not.toContain("查看分档依据");
    expect(wrapper.text()).not.toContain("该报告未记录分档依据");
    expect(wrapper.findAll(".preview-tier")).toHaveLength(3);
    expect(wrapper.text()).toContain("冲刺");
    expect(wrapper.text()).toContain("稳妥");
    expect(wrapper.text()).toContain("保底");
    expect(
      wrapper.findAll(".preview-tier .probability").map((item) => item.text()),
    ).toEqual(["34%", "55%", "86%"]);
    const reportLink = wrapper.get('.result-footer a[href^="/reports/"]');
    expect(reportLink.attributes("href")).toBe(
      "/reports/run-formal",
    );
    expect(reportLink.attributes("target")).toBe("_blank");
    wrapper.unmount();
  });

  it("单年低可信度高概率候选保持稳档并展示限制原因", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    const run = formalRunView();
    const candidate = run.formalResult.report.sections[1];
    candidate.body =
      "院校：北京工业大学（203）专业组。录取概率约 99%，策略分档：保，招生计划数：18，样本年份为 2024。";
    Object.assign(candidate, {
      historicalEstimationProbability: 0.99,
      strategyTier: "稳",
      estimationConfidence: "低",
      dataQualityRisks: ["MISSING_HISTORY_YEARS"],
      probabilityAlgorithmVersion: "weighted-hit-v2",
      probabilityParameterVersion: "weighted-hit-v2-defaults",
      probabilityBasis: {
        rawProbability: 1,
        years: [
          {
            year: 2024,
            historyPercentile: 0.1,
            difference: 0.08,
            hitStrength: 1,
            timeWeight: 1,
            critical: false,
            mappingMethod: "EXACT_CODE",
            mappingConfidence: 1,
          },
        ],
        validYears: [2024],
        missingYears: [2022, 2023],
        windowYears: 3,
        decayFactor: 0.7,
        criticalMargin: 0.002,
        hitStrengthBandWidth: 0.02,
        rushThreshold: 0.2,
        stableThreshold: 0.5,
        safeThreshold: 0.8,
        minSafeGuardYears: 2,
        minMappingConfidence: 0.8,
        highConfidenceYears: 3,
        reportYear: 2025,
      },
      strategyTierGate: {
        safeTierEligible: false,
        safeGuardEligible: false,
        blockingReasons: ["INSUFFICIENT_HISTORY_YEARS"],
      },
      strategyTierBasis: {
        strategyTier: "稳",
        historicalEstimationProbability: 0.99,
        estimationConfidence: "低",
        probabilityAlgorithmVersion: "weighted-hit-v2",
        probabilityParameterVersion: "weighted-hit-v2-defaults",
        thresholds: {
          rushMin: 0.2,
          stableMin: 0.5,
          safeMin: 0.8,
        },
        gate: {
          safeTierEligible: false,
          safeGuardEligible: false,
          blockingReasons: ["INSUFFICIENT_HISTORY_YEARS"],
        },
      },
    });
    vi.stubGlobal("fetch", routeFetch({ run }));
    const wrapper = mount(App);
    await flushPromises();

    const tiers = wrapper.findAll(".preview-tier");
    const stableTier = tiers.find((tier) =>
      tier.get(".preview-tier-heading").text().includes("稳妥"),
    );
    const safeTier = tiers.find((tier) =>
      tier.get(".preview-tier-heading").text().includes("保底"),
    );
    expect(stableTier).toBeDefined();
    expect(safeTier).toBeDefined();
    expect(stableTier!.text()).toContain(
      "中南大学 03专业组",
    );
    expect(stableTier!.text()).toContain("历史估计概率99%");
    expect(stableTier!.text()).toContain("估计可信度低");
    expect(stableTier!.text()).toContain("最高仅作为稳档参考");
    expect(stableTier!.text()).not.toContain("查看分档依据");
    expect(stableTier!.text()).not.toContain("weighted-hit-v2");
    expect(safeTier!.text()).not.toContain("中南大学");
    expect(wrapper.text()).not.toContain("稳拿保底");
    wrapper.unmount();
  });

  it("explains a below-control-line terminal reason", async () => {
    history.replaceState({}, "", "/?run=run-low-score");
    vi.stubGlobal(
      "fetch",
      routeFetch({
        run: {
          runId: "run-low-score",
          sessionId: "session-low-score",
          taskKind: "GENERATE_PLAN",
          state: "FAILED",
          stage: "PROFILE_CONFIRMED",
          terminalReason: "SCORE_BELOW_CONTROL_LINE",
          stateVersion: 9,
          releaseId: "release-2025",
        },
      }),
    );
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("分数低于当前报考范围的本科批控制线");
    expect(wrapper.text()).not.toContain("SCORE_BELOW_CONTROL_LINE");
    wrapper.unmount();
  });

  it("explains a rule-coverage terminal reason", async () => {
    history.replaceState({}, "", "/?run=run-coverage-blocked");
    vi.stubGlobal(
      "fetch",
      routeFetch({
        run: {
          runId: "run-coverage-blocked",
          sessionId: "session-coverage-blocked",
          taskKind: "GENERATE_PLAN",
          state: "FAILED",
          stage: "PROFILE_CONFIRMED",
          terminalReason: "RULE_COVERAGE_BLOCKED",
          stateVersion: 9,
          releaseId: "release-2025",
        },
      }),
    );
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("缺少完整的资格规则覆盖");
    expect(wrapper.text()).not.toContain("历史录取或招生计划数据");
    expect(wrapper.text()).not.toContain("RULE_COVERAGE_BLOCKED");
    wrapper.unmount();
  });

  it("explains an unsatisfied target-allocation revision", async () => {
    history.replaceState({}, "", "/?run=run-allocation-failed");
    vi.stubGlobal(
      "fetch",
      routeFetch({
        run: {
          runId: "run-allocation-failed",
          sessionId: "session-allocation-failed",
          taskKind: "REVISE_PLAN",
          state: "FAILED",
          stage: "PROFILE_CONFIRMED",
          terminalReason: "TARGET_ALLOCATION_UNSATISFIED",
          stateVersion: 11,
          releaseId: "release-2025",
        },
      }),
    );
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("没有更多目标档候选");
    expect(wrapper.text()).toContain("已保留原报告");
    expect(wrapper.text()).not.toContain("TARGET_ALLOCATION_UNSATISFIED");
    expect(wrapper.find(".error-card").exists()).toBe(false);
    expect(wrapper.get(".chat-message.assistant .message-status").text()).toContain(
      "没有更多目标档候选",
    );
    expect(wrapper.text()).not.toContain("开始新对话");
    wrapper.unmount();
  });

  it("keeps the report open and sends a post-report filter message", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    const fetchMock = routeFetch({
      run: formalRunView(),
      conversation: {
        sessionId: "session-1",
        runId: "run-revision",
        taskKind: "REVISE_PLAN",
        status: "accepted",
        assistantMessage: "已收到筛选条件，正在重新计算方案。",
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("你的冲稳保方案已生成");
    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("不要武汉，只看计算机");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    const conversationCall = fetchMock.mock.calls.find(
      ([input]) => String(input) === "/v1/sessions/session-1/messages",
    );
    expect(conversationCall).toBeTruthy();
    const body = JSON.parse(conversationCall![1]!.body as string);
    expect(body).toMatchObject({
      parent_result_version: "result-formal",
      message_text: "不要武汉，只看计算机",
      profile_input: {
        required_provinces: [],
        excluded_provinces: ["广东"],
      },
    });
    expect(wrapper.text()).toContain("你的冲稳保方案已生成");
    const threadHtml = wrapper.get(".thread").html();
    expect(threadHtml.indexOf("你的冲稳保方案已生成")).toBeLessThan(
      threadHtml.indexOf("不要武汉，只看计算机"),
    );
    wrapper.unmount();
  });

  it("asks for exact provinces when a post-report message uses a macro region", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    const region = regionRunView().currentInterrupt.regionClarification;
    const fetchMock = routeFetch({
      run: formalRunView(),
      conversation: {
        sessionId: "session-1",
        status: "clarification_required",
        assistantMessage: "“北方”的覆盖范围并不唯一。",
        regionClarification: region,
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("我不想去北方读大学");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain("你的冲稳保方案已生成");
    expect(wrapper.text()).toContain("确认“北方”的范围");
    expect(wrapper.text()).toContain("华北");
    expect(wrapper.text()).toContain("先不管这个地域限制");
    wrapper.unmount();
  });

  it("restores empty preferred cities before sending a report revision", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    const profileFields: Record<string, unknown> = structuredClone(
      waitingRunView().currentInterrupt.fields,
    );
    profileFields["preferences.risk_appetite"] = {
      state: "PROVIDED",
      source: "USER",
      stringValue: "aggressive",
    };
    profileFields["preferences.preferred_cities"] = {
      state: "PROVIDED",
      source: "USER",
      stringList: { values: [] },
    };
    profileFields["preferences.excluded_provinces"] = {
      state: "PROVIDED",
      source: "USER",
      stringList: { values: ["湖南"] },
    };
    const fetchMock = routeFetch({
      run: formalRunView(),
      profileFields,
      conversation: {
        sessionId: "session-1",
        runId: "run-more-rush",
        taskKind: "REVISE_PLAN",
        status: "accepted",
        assistantMessage: "已收到增加冲档请求。",
      },
    });
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App);
    await flushPromises();

    const textarea = wrapper.get('textarea[aria-label="输入消息"]');
    await textarea.setValue("冲的比例太少了，增加多几个");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    const conversationCall = fetchMock.mock.calls.find(
      ([input]) => String(input) === "/v1/sessions/session-1/messages",
    );
    expect(conversationCall).toBeTruthy();
    const body = JSON.parse(conversationCall![1]!.body as string);
    expect(body.profile_input).toMatchObject({
      risk_appetite: "aggressive",
      preferred_cities: [],
      excluded_provinces: ["湖南"],
    });
    wrapper.unmount();
  });

  it("collects candidate-driven eligibility facts before regenerating", async () => {
    history.replaceState({}, "", "/?run=run-backfill");
    const fetchMock = routeFetch({ run: backfillRunView() });
    vi.stubGlobal("fetch", fetchMock);
    vi.useFakeTimers();
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("补充资格要求信息");
    expect(wrapper.text()).toContain("2 个专业组待核验");
    expect(wrapper.text()).toContain("色觉");
    expect(wrapper.text()).toContain("英语单科成绩");

    const colorVision = wrapper
      .findAll(".backfill-field")
      .find((field) => field.text().includes("色觉"))!
      .get("select");
    await colorVision.setValue("NORMAL");
    const english = wrapper
      .findAll(".backfill-field")
      .find((field) => field.text().includes("英语单科成绩"))!
      .get("input");
    await english.setValue("120");
    await wrapper.get(".consent-check input").setValue(true);
    await wrapper.get(".backfill-card .primary-button").trigger("click");
    await flushPromises();

    const call = fetchMock.mock.calls.find(([input]) =>
      String(input).includes("/profile:backfill"),
    );
    expect(call).toBeTruthy();
    const body = JSON.parse(call![1]!.body as string);
    const payload = JSON.parse(body.backfill_json);
    expect(payload.answer).toEqual({
      type: "ANSWER_FIELDS",
      fields: {
        "physical_exam.color_vision": {
          state: "PROVIDED",
          source: "USER_FORM",
          value: "NORMAL",
        },
        "single_subject_scores.英语": {
          state: "PROVIDED",
          source: "USER_FORM",
          value: 120,
        },
      },
    });
    wrapper.unmount();
  });

  it("asks for drawing foundation only after the rule requires it", async () => {
    history.replaceState({}, "", "/?run=run-backfill");
    const run = backfillRunView() as any;
    run.currentInterrupt.affectedGroupCount = 1;
    run.currentInterrupt.findings[0].fieldKeys = [
      "aptitude.drawing_foundation",
    ];
    run.currentInterrupt.fields = {
      "aptitude.drawing_foundation": {
        state: "UNKNOWN",
        source: "ELIGIBILITY_RULE",
      },
    };
    const fetchMock = routeFetch({ run });
    vi.stubGlobal("fetch", fetchMock);
    vi.useFakeTimers();
    const wrapper = mount(App);
    await flushPromises();

    expect(wrapper.text()).toContain("绘画基础");
    const drawing = wrapper
      .findAll(".backfill-field")
      .find((field) => field.text().includes("绘画基础"))!
      .get("select");
    const options = drawing.findAll("option");
    expect(options.map((option) => option.text())).toContain("具备");
    expect(options.map((option) => option.text())).toContain("不具备");
    await drawing.setValue("CONFIRMED");
    await wrapper.get(".backfill-card .primary-button").trigger("click");
    await flushPromises();

    const call = fetchMock.mock.calls.find(([input]) =>
      String(input).includes("/profile:backfill"),
    );
    expect(call).toBeTruthy();
    const body = JSON.parse(call![1]!.body as string);
    expect(JSON.parse(body.backfill_json).answer.fields).toEqual({
      "aptitude.drawing_foundation": {
        state: "PROVIDED",
        source: "USER_FORM",
        value: "CONFIRMED",
      },
    });
    wrapper.unmount();
  });
});

describe("全局健康前置确认", () => {
  it("在画像确认后展示独立健康步骤并提交粗粒度答案", async () => {
    history.replaceState({}, "", "/?run=run-1");
    vi.useFakeTimers();
    const run = globalHealthRunView();
    const baseFetch = routeFetch({ run });
    let resumed: Record<string, unknown> | null = null;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account/global-health-prerequisite") {
          return jsonResponse(globalHealthStatePayload());
        }
        if (url === "/v1/runs/run-1:resume") {
          resumed = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            accepted: true,
            runId: "run-1",
            sessionId: "session-1",
            state: "QUEUED",
            stage: "GLOBAL_HEALTH_CONFIRMED",
            stateVersion: 5,
          });
        }
        return baseFetch(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const card = wrapper.get(".global-health-card");
    expect(card.text()).toContain("健康前置确认");
    expect(card.text()).toContain("系统无法代替学校或医疗机构");
    expect(card.text()).toContain("普通高等学校招生体检工作指导意见");
    expect(card.text()).toContain("教学〔2003〕3号");
    expect(card.text()).toContain("没有");
    expect(card.text()).toContain("有");
    expect(card.text()).toContain("不确定");
    expect(card.text()).not.toContain("所有学校都不会录取");
    expect(card.get("details summary").text()).toContain(
      "查看严重疾病范围与例外说明",
    );
    expect(
      card
        .findAll("a")
        .some(
          (link) =>
            link.text() === "查看教育部政府门户网站原文" &&
            link.attributes("href") ===
              "http://www.moe.gov.cn/test-guidance",
        ),
    ).toBe(true);
    expect(
      wrapper.find('textarea[aria-label="输入消息"]').exists(),
    ).toBe(false);

    await card.get('button[data-answer="NONE"]').trigger("click");
    await flushPromises();
    expect(resumed).toMatchObject({
      runId: "run-1",
      interruptId: "health-interrupt-1",
      expectedStateVersion: 4,
      profileVersion: "profile-1",
      globalHealthPrerequisiteAnswer: {
        answer: "NONE",
      },
    });
    expect(resumed).not.toHaveProperty("answer", "NONE");
    wrapper.unmount();
  });

  it("关闭健康问题按不确定处理并进入停止推荐页面", async () => {
    history.replaceState({}, "", "/?run=run-1");
    vi.useFakeTimers();
    const run = globalHealthRunView();
    const baseFetch = routeFetch({ run });
    let resumed: Record<string, unknown> | null = null;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account/global-health-prerequisite") {
          return jsonResponse(globalHealthStatePayload("STOPPED"));
        }
        if (url === "/v1/runs/run-1:resume") {
          resumed = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            accepted: true,
            runId: "run-1",
            sessionId: "session-1",
            state: "BLOCKED",
            stage: "GLOBAL_HEALTH_STOPPED",
            stateVersion: 5,
          });
        }
        return baseFetch(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();
    await wrapper.get(".global-health-close").trigger("click");
    await flushPromises();

    expect(resumed).toMatchObject({
      globalHealthPrerequisiteAnswer: {
        answer: "UNSURE",
      },
    });
    expect(wrapper.find(".global-health-blocked-card").exists()).toBe(true);
    expect(wrapper.text()).toContain("已停止生成个性化推荐");
    expect(wrapper.text()).toContain("没有生成学校、专业、概率、排序或推荐报告");
    wrapper.unmount();
  });

  it("选择“有”只提交粗粒度健康答案并进入停止推荐", async () => {
    history.replaceState({}, "", "/?run=run-1");
    vi.useFakeTimers();
    const run = globalHealthRunView();
    const baseFetch = routeFetch({ run });
    let resumed: Record<string, unknown> | null = null;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account/global-health-prerequisite") {
          return jsonResponse(globalHealthStatePayload("STOPPED"));
        }
        if (url === "/v1/runs/run-1:resume") {
          resumed = JSON.parse(String(init?.body ?? "{}"));
          return jsonResponse({
            accepted: true,
            runId: "run-1",
            sessionId: "session-1",
            state: "BLOCKED",
            stage: "GLOBAL_HEALTH_STOPPED",
            stateVersion: 5,
          });
        }
        return baseFetch(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();
    await wrapper
      .get('.global-health-card button[data-answer="PRESENT"]')
      .trigger("click");
    await flushPromises();

    expect(resumed).toMatchObject({
      globalHealthPrerequisiteAnswer: {
        answer: "PRESENT",
      },
    });
    expect(wrapper.find(".global-health-blocked-card").exists()).toBe(true);
    wrapper.unmount();
  });

  it("停止推荐页面提供官方范围与非个性化入口且不显示推荐方案", async () => {
    history.replaceState({}, "", "/?run=run-blocked");
    const run = {
      ...globalHealthRunView(),
      runId: "run-blocked",
      state: "BLOCKED",
      stage: "GLOBAL_HEALTH_STOPPED",
      terminalReason: "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
      currentInterrupt: undefined,
    };
    const baseFetch = routeFetch({ run });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) === "/v1/account/global-health-prerequisite") {
          return jsonResponse(globalHealthStatePayload("STOPPED"));
        }
        return baseFetch(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const card = wrapper.get(".global-health-blocked-card");
    expect(card.text()).toContain("已停止生成个性化推荐");
    expect(card.text()).toContain("无法完成体检与录取资格核验");
    expect(card.text()).toContain("不是医学诊断");
    expect(card.text()).not.toContain("所有学校都不会录取");
    expect(card.text()).toContain("查看教育部政府门户网站原文");
    expect(
      card
        .findAll(".global-health-secondary-links a")
        .some(
          (link) =>
            link.text() === "查看官方体检政策原文" &&
            link.attributes("href") ===
              "http://www.moe.gov.cn/test-guidance",
        ),
    ).toBe(true);
    expect(card.get('a[href="/"]').text()).toBe("返回首页");
    expect(wrapper.text()).not.toContain("中南大学");
    expect(
      wrapper.find('textarea[aria-label="输入消息"]').exists(),
    ).toBe(false);
    wrapper.unmount();
  });

  it("在停止状态下隐藏历史推荐内容并提供账户纠正入口", async () => {
    history.replaceState({}, "", "/?run=run-historical-blocked");
    const run = {
      ...formalRunView(),
      runId: "run-historical-blocked",
      state: "SUCCEEDED",
      stage: "FORMAL_READY",
      stateVersion: 6,
      formalResult: undefined,
      personalizedContentBlocked: true,
      personalizedContentBlockReason:
        "GLOBAL_HEALTH_PREREQUISITE_STOPPED",
      conversationAnswer: "",
    };
    const baseFetch = routeFetch({ run });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        if (
          String(input) ===
          "/v1/account/global-health-prerequisite"
        ) {
          return jsonResponse(globalHealthStatePayload("STOPPED"));
        }
        return baseFetch(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const blocked = wrapper.get(".global-health-blocked-card");
    expect(blocked.text()).toContain("历史推荐内容已隐藏");
    expect(blocked.text()).toContain("不会删除后台审计数据");
    expect(blocked.text()).toContain(
      "没有展示学校、专业、概率、排序",
    );
    expect(
      blocked
        .findAll("a")
        .some(
          (link) =>
            link.text().includes("纠正健康前置状态") &&
            link.attributes("href") ===
              "/account.html#global-health",
        ),
    ).toBe(true);
    expect(
      blocked
        .findAll("a")
        .some(
          (link) =>
            link.text() === "查看官方体检政策原文" &&
            link.attributes("href") ===
              "http://www.moe.gov.cn/test-guidance",
        ),
    ).toBe(true);
    expect(wrapper.text()).not.toContain("正式推荐方案已生成");
    expect(wrapper.find(".report-card").exists()).toBe(false);
    wrapper.unmount();
  });
});

describe("报告解释结构化结果", () => {
  it("从会话历史恢复结构化回答卡和限制，不展示证据来源清单", async () => {
    history.replaceState(
      {},
      "",
      "/?session=session-explain&run=run-formal",
    );
    const formal = {
      ...formalRunView(),
      sessionId: "session-explain",
    };
    const explanation = {
      resultVersion: "result-explain",
      parentResultVersion: "result-formal",
      status: "ANSWERED",
      blocks: [
        {
          kind: "SUMMARY",
          text: "这份方案先使用已确认画像筛除不符合规则的专业组。",
          factRefs: [],
          evidenceIds: [],
        },
        {
          kind: "REASON",
          text: "中南大学 03专业组：录取概率约 34%，策略分档：冲。",
          factRefs: ["claim:candidate:1001|03:probability"],
          evidenceIds: ["evidence:1001|03:probability"],
        },
      ],
      candidateRefs: ["candidate:1001|03"],
      factRefs: ["claim:candidate:1001|03:probability"],
      citations: [
        {
          evidenceId: "evidence:1001|03:probability",
          evidenceType: "DERIVED",
          label: "中南大学 03专业组录取概率为 0.34 比例。",
          sourceUri: "",
          sectionPath: "candidate:1001|03:probability",
          releaseId: "rel_legacy_v1",
          contentSha256: "d".repeat(64),
          excerpt: "",
        },
      ],
      limitations: ["概率为历史估计，不构成录取保证。"],
      suggestedFollowups: ["这个专业组的资格限制是什么？"],
      suggestedActions: [],
      degraded: false,
      degradationReason: "",
      answer: "这份方案先使用已确认画像筛除不符合规则的专业组。",
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/v1/sessions?limit=20") {
        return jsonResponse({
          sessions: [
            {
              sessionId: "session-explain",
              title: "物理类 612 分志愿方案",
              latestRunId: "run-formal",
              latestState: "SUCCEEDED",
              runCount: 2,
            },
          ],
        });
      }
      if (url === "/v1/runs/run-formal") {
        return jsonResponse(formal);
      }
      if (url === "/v1/account/global-health-prerequisite") {
        return jsonResponse(globalHealthStatePayload("CONFIRMED_NONE"));
      }
      if (url === "/v1/sessions/session-explain") {
        return jsonResponse({
          summary: {
            sessionId: "session-explain",
            title: "物理类 612 分志愿方案",
            latestRunId: "run-formal",
            latestState: "SUCCEEDED",
            runCount: 2,
          },
          messages: [
            {
              messageId: "message-user",
              role: "USER",
              kind: "TEXT",
              content: "我物理类 612 分，选的是物化生",
            },
            {
              messageId: "message-report",
              runId: "run-formal",
              role: "ASSISTANT",
              kind: "RESULT",
              content: "正式推荐方案已生成。",
              metadata: {
                initial_followups: JSON.stringify([
                  "北京工业大学 203专业组的录取风险是什么？",
                  "北京工业大学 203专业组有哪些资格限制？",
                ]),
              },
            },
            {
              messageId: "message-question",
              runId: "run-explain",
              role: "USER",
              kind: "TEXT",
              content: "为什么中南大学排在前面？",
            },
            {
              messageId: "message-explanation",
              runId: "run-explain",
              role: "ASSISTANT",
              kind: "TEXT",
              content: explanation.answer,
              metadata: {
                explanation_result_version: "result-explain",
              },
              reportExplanation: explanation,
            },
          ],
          runs: [
            {
              runId: "run-formal",
              taskKind: "GENERATE_PLAN",
              state: "SUCCEEDED",
              stage: "FORMAL_READY",
              resultVersion: "result-formal",
              resultKind: "V1_FORMAL",
            },
            {
              runId: "run-explain",
              taskKind: "EXPLAIN_RESULT",
              state: "SUCCEEDED",
              stage: "EXPLAIN_READY",
              resultVersion: "result-explain",
              resultKind: "EXPLAIN_RESULT",
            },
          ],
          profileFields: {},
        });
      }
      return jsonResponse({});
    });
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const card = wrapper.get(".report-explanation-card");
    expect(card.text()).toContain("报告解释");
    expect(card.text()).toContain("中南大学 03专业组");
    expect(card.text()).toContain("限制与风险");
    expect(card.text()).toContain("概率为历史估计");
    expect(card.text()).not.toContain("证据来源");
    expect(card.text()).not.toContain(
      "中南大学 03专业组录取概率为 0.34 比例",
    );
    const initialFollowups = wrapper.get(".result-followups");
    expect(initialFollowups.text()).toContain("你可以继续问我");
    expect(
      initialFollowups
        .findAll(".result-followup")
        .map((button) => button.text()),
    ).toEqual([
      "北京工业大学 203专业组的录取风险是什么？",
      "北京工业大学 203专业组有哪些资格限制？",
    ]);
    await initialFollowups
      .findAll(".result-followup")[1]!
      .trigger("click");
    expect(
      (
        wrapper.get(
          'textarea[aria-label="输入消息"]',
        ).element as HTMLTextAreaElement
      ).value,
    ).toBe("北京工业大学 203专业组有哪些资格限制？");
    wrapper.unmount();
  });

  it("恢复多轮解释卡并通过现有追问入口继续提交", async () => {
    history.replaceState(
      {},
      "",
      "/?session=session-multi&run=run-formal",
    );
    const formal = {
      ...formalRunView(),
      sessionId: "session-multi",
    };
    const firstExplanation = {
      resultVersion: "result-explain-1",
      parentResultVersion: "result-formal",
      status: "ANSWERED",
      blocks: [
        {
          kind: "SUMMARY",
          text: "第一轮解释：中南大学 03专业组当前排在第一。",
          factRefs: [],
          evidenceIds: [],
        },
      ],
      candidateRefs: ["candidate:1001|03"],
      factRefs: [],
      citations: [],
      limitations: [],
      suggestedFollowups: ["它的资格限制是什么？"],
      suggestedActions: [],
      degraded: false,
      degradationReason: "",
      answer: "第一轮解释：中南大学 03专业组当前排在第一。",
    };
    const secondExplanation = {
      ...firstExplanation,
      resultVersion: "result-explain-2",
      blocks: [
        {
          kind: "SUMMARY",
          text: "第二轮解释：当前章程没有确认该项限制。",
          factRefs: [],
          evidenceIds: ["evidence-policy-1"],
        },
      ],
      citations: [
        {
          evidenceId: "evidence-policy-1",
          evidenceType: "DOCUMENT",
          label: "中南大学2025年招生章程",
          sourceUri: "https://example.invalid/charter",
          sectionPath: "第二章 > 录取规则",
          releaseId: "rel_legacy_v1",
          contentSha256: "a".repeat(64),
          excerpt: "该专业组按投档成绩择优录取。",
          applicableCandidateLabels: ["中南大学 03专业组"],
        },
      ],
      answer: "第二轮解释：当前章程没有确认该项限制。",
    };
    const sessionPayload = {
      summary: {
        sessionId: "session-multi",
        title: "物理类 612 分志愿方案",
        latestRunId: "run-explain-2",
        latestState: "SUCCEEDED",
        latestResultKind: "EXPLAIN_RESULT",
        runCount: 3,
      },
      messages: [
        {
          messageId: "message-question-1",
          runId: "run-explain-1",
          role: "USER",
          kind: "TEXT",
          content: "为什么中南大学03专业组排在前面？",
        },
        {
          messageId: "message-explanation-1",
          runId: "run-explain-1",
          role: "ASSISTANT",
          kind: "TEXT",
          content: firstExplanation.answer,
          metadata: {
            explanation_result_version: "result-explain-1",
          },
          reportExplanation: firstExplanation,
        },
        {
          messageId: "message-question-2",
          runId: "run-explain-2",
          role: "USER",
          kind: "TEXT",
          content: "它的资格限制是什么？",
        },
        {
          messageId: "message-explanation-2",
          runId: "run-explain-2",
          role: "ASSISTANT",
          kind: "TEXT",
          content: secondExplanation.answer,
          metadata: {
            explanation_result_version: "result-explain-2",
          },
          reportExplanation: secondExplanation,
        },
      ],
      runs: [
        {
          runId: "run-formal",
          taskKind: "GENERATE_PLAN",
          state: "SUCCEEDED",
          stage: "FORMAL_READY",
          resultVersion: "result-formal",
          resultKind: "V1_FORMAL",
        },
        {
          runId: "run-explain-1",
          taskKind: "EXPLAIN_RESULT",
          state: "SUCCEEDED",
          stage: "EXPLAIN_READY",
          resultVersion: "result-explain-1",
          resultKind: "EXPLAIN_RESULT",
        },
        {
          runId: "run-explain-2",
          taskKind: "EXPLAIN_RESULT",
          state: "SUCCEEDED",
          stage: "EXPLAIN_READY",
          resultVersion: "result-explain-2",
          resultKind: "EXPLAIN_RESULT",
        },
      ],
      profileFields:
        waitingRunView().currentInterrupt.fields,
    };
    let conversationSubmitted = false;
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/sessions?limit=20") {
          return jsonResponse({
            sessions: [
              {
                sessionId: "session-multi",
                title: "物理类 612 分志愿方案",
                latestRunId: "run-explain-2",
                latestState: "SUCCEEDED",
                latestResultKind: "EXPLAIN_RESULT",
                runCount: 3,
              },
            ],
          });
        }
        if (url === "/v1/runs/run-formal") {
          return jsonResponse(formal);
        }
        if (url === "/v1/runs/run-explain-2") {
          return jsonResponse({
            ...formal,
            runId: "run-explain-2",
            taskKind: "EXPLAIN_RESULT",
            stage: "EXPLAIN_READY",
            formalResult: undefined,
            result: {
              resultVersion: "result-explain-2",
              resultKind: "EXPLAIN_RESULT",
            },
            conversationAnswer: secondExplanation.answer,
            reportExplanation: secondExplanation,
          });
        }
        if (
          url ===
          "/v1/account/global-health-prerequisite"
        ) {
          return jsonResponse(
            globalHealthStatePayload("CONFIRMED_NONE"),
          );
        }
        if (url === "/v1/sessions/session-multi") {
          return jsonResponse(
            conversationSubmitted
              ? {
                  ...sessionPayload,
                  messages: [
                    ...sessionPayload.messages,
                    {
                      messageId: "message-question-3",
                      role: "USER",
                      kind: "TEXT",
                      content: "它的资格限制是什么？",
                    },
                    {
                      messageId: "message-notice-3",
                      role: "ASSISTANT",
                      kind: "TEXT",
                      content:
                        "当前还有一条报告解释正在生成，请稍后再次提问。",
                    },
                  ],
                }
              : sessionPayload,
          );
        }
        if (
          url === "/v1/sessions/session-multi/messages" &&
          init?.method === "POST"
        ) {
          conversationSubmitted = true;
          return jsonResponse({
            sessionId: "session-multi",
            status: "explanation_in_progress",
            assistantMessage:
              "当前还有一条报告解释正在生成，请稍后再次提问。",
          });
        }
        return jsonResponse({});
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const cards = wrapper.findAll(".report-explanation-card");
    expect(cards).toHaveLength(2);
    expect(cards[0]!.text()).toContain("第一轮解释");
    expect(cards[1]!.text()).toContain("第二轮解释");
    expect(cards[1]!.text()).not.toContain("证据来源");
    expect(cards[1]!.text()).not.toContain("中南大学2025年招生章程");
    expect(cards[1]!.text()).not.toContain("该专业组按投档成绩择优录取");

    await cards[1]!.get(".explanation-followup").trigger("click");
    const textarea = wrapper.get(
      'textarea[aria-label="输入消息"]',
    );
    expect((textarea.element as HTMLTextAreaElement).value).toBe(
      "它的资格限制是什么？",
    );
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    const conversationCall = fetchMock.mock.calls.find(
      ([input]) =>
        String(input) === "/v1/sessions/session-multi/messages",
    );
    expect(conversationCall).toBeTruthy();
    const body = JSON.parse(
      conversationCall![1]!.body as string,
    );
    expect(body).toMatchObject({
      parent_result_version: "result-formal",
      message_text: "它的资格限制是什么？",
    });
    expect(
      wrapper.findAll(".report-explanation-card"),
    ).toHaveLength(2);
    expect(wrapper.text()).toContain("正在生成");
    wrapper.unmount();
  });

  it("旧父结果被替代时显示可读的拒绝提示", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    const fallback = routeFetch({ run: formalRunView() });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) === "/v1/sessions/session-1/messages") {
          return new Response(
            JSON.stringify({
              message: "PARENT_RESULT_STALE",
            }),
            {
              status: 409,
              headers: {
                "content-type": "application/json",
              },
            },
          );
        }
        return fallback(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const textarea = wrapper.get(
      'textarea[aria-label="输入消息"]',
    );
    await textarea.setValue("它的资格限制是什么？");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain(
      "当前报告已失效或被新版本替代",
    );
    wrapper.unmount();
  });

  it("解释运行中只显示通用阶段进度和限制提示", async () => {
    history.replaceState({}, "", "/?run=run-formal");
    const base = routeFetch({
      run: formalRunView(),
      conversation: {
        sessionId: "session-1",
        runId: "run-explain-progress",
        taskKind: "EXPLAIN_RESULT",
        status: "accepted",
        assistantMessage:
          "正在核对当前报告事实并检索关联证据。",
      },
    });
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) === "/v1/runs/run-explain-progress") {
          return jsonResponse({
            ...formalRunView(),
            runId: "run-explain-progress",
            taskKind: "EXPLAIN_RESULT",
            state: "RUNNING",
            stage: "EXPLAINING",
            formalResult: undefined,
          });
        }
        return base(input, init);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const textarea = wrapper.get(
      'textarea[aria-label="输入消息"]',
    );
    await textarea.setValue("为什么中南大学03专业组排在前面？");
    await textarea.trigger("keydown", { key: "Enter" });
    await flushPromises();

    expect(wrapper.text()).toContain(
      "正在核对当前报告事实并检索关联证据。",
    );
    for (const forbidden of [
      "report_explain_tool_trace",
      "tool_name",
      "duration_ms",
      "system prompt",
    ]) {
      expect(wrapper.text()).not.toContain(forbidden);
    }
    wrapper.unmount();
  });
});

describe("资格引导", () => {
  it("无正式报告时保留政策问答，只补缺失信息并在同一会话提交待核验专业组", async () => {
    vi.stubEnv("VITE_PROFILE_INTAKE_ENABLED", "true");
    vi.useFakeTimers();
    history.replaceState(
      {},
      "",
      "/?session=session-1&run=run-policy",
    );
    const policyAnswer = {
      resultVersion: "policy-result-1",
      runId: "run-policy",
      effectiveMode: "POLICY_QA",
      schemaVersion: "readonly-inquiry-answer-v1",
      status: "HANDOFF_REQUIRED",
      blocks: [
        {
          kind: "POLICY_EXPLANATION",
          text: "该专业组还有明确的资格要求，需要结合个人情况核验。",
        },
        {
          kind: "BOUNDARY_NOTICE",
          text: "以上仅说明招生章程要求，不代表个人资格结论。",
        },
      ],
      candidateRefs: [],
      limitations: [],
      suggestedFollowups: [],
      suggestedActions: [
        {
          kind: "HANDOFF_ELIGIBILITY_CHECK",
          label: "生成正式报告并核验资格",
          actionTarget: "START_FORMAL_REPORT",
          targetUniversityCode: "1001",
          targetUniversityName: "北京工业大学",
          targetMajorGroup: "203",
          targetSchoolId: "school-1001",
        },
      ],
      degraded: false,
      answer: "该专业组还有明确的资格要求，需要结合个人情况核验。",
    };
    const policyRun = {
      runId: "run-policy",
      sessionId: "session-1",
      taskKind: "POLICY_QA",
      state: "SUCCEEDED",
      stage: "ANSWERED",
      stateVersion: 2,
      releaseId: "release-2025",
    };
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/v1/account") return examAccountResponse();
        if (url === "/v1/sessions?limit=20") {
          return jsonResponse({
            sessions: [
              {
                sessionId: "session-1",
                title: "招生章程问答",
                latestRunId: "run-policy",
                latestState: "SUCCEEDED",
                runCount: 1,
              },
            ],
          });
        }
        if (url === "/v1/runs/run-policy") {
          return jsonResponse(policyRun);
        }
        if (url === "/v1/sessions/session-1") {
          return jsonResponse({
            summary: {
              sessionId: "session-1",
              title: "招生章程问答",
              latestRunId: "run-policy",
              latestState: "SUCCEEDED",
              runCount: 1,
            },
            messages: [
              {
                messageId: "policy-user",
                runId: "run-policy",
                role: "USER",
                kind: "TEXT",
                content: "北京工业大学 203专业组有哪些资格限制？",
              },
              {
                messageId: "policy-answer",
                runId: "run-policy",
                role: "ASSISTANT",
                kind: "TEXT",
                content: policyAnswer.answer,
                policyAnswer,
              },
            ],
            runs: [
              {
                runId: "run-policy",
                taskKind: "POLICY_QA",
                state: "SUCCEEDED",
                stage: "ANSWERED",
                resultVersion: "policy-result-1",
                resultKind: "POLICY_ANSWER",
              },
            ],
            profileFields: {},
          });
        }
        if (url === "/v1/profile-scope:resolve") {
          return profileScopeResponse(init);
        }
        if (url === "/v1/plans") {
          return jsonResponse({
            runId: "run-formal",
            sessionId: "session-1",
            status: "accepted",
          });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    await wrapper
      .find(".policy-answer-card button")
      .trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("保留刚才的招生章程问答");
    expect(wrapper.text()).toContain("待核验专业组");

    const provinceInput = wrapper.get(
      'textarea[aria-label="输入消息"]',
    );
    await provinceInput.setValue("我是湖南考生");
    await provinceInput.trigger("keydown", { key: "Enter" });
    await flushPromises();
    expect(wrapper.text()).toContain("你的高考分数是多少");
    expect(wrapper.text()).not.toContain("先确认你的科类");

    await wrapper
      .get('input[type="number"]')
      .setValue("612");
    await wrapper
      .get(".inline-card .primary-button")
      .trigger("click");
    await wrapper
      .get(".preference-card .primary-button")
      .trigger("click");
    await flushPromises();

    const call = fetchMock.mock.calls.find(
      ([input]) => String(input) === "/v1/plans",
    );
    const request = JSON.parse(String(call?.[1]?.body));
    const plan = JSON.parse(request.user_text);
    expect(plan.session_id).toBe("session-1");
    expect(plan.pending_eligibility_target).toEqual({
      university_code: "1001",
      university_name: "北京工业大学",
      major_group: "203",
      school_id: "school-1001",
    });
    expect(
      plan.messages.map((item: { content: string }) => item.content),
    ).toEqual(
      expect.arrayContaining([
        "北京工业大学 203专业组有哪些资格限制？",
        policyAnswer.answer,
      ]),
    );
    wrapper.unmount();
  });

  it("展示正式报告未能生成时的点名专业组资格结果卡", async () => {
    history.replaceState(
      {},
      "",
      "/?session=session-1&run=run-eligibility",
    );
    const eligibilityResult = {
      resultVersion: "eligibility-result-1",
      runId: "run-eligibility",
      status: "NO_FORMAL_REPORT",
      answer:
        "本次未能生成正式报告：当前推荐候选均未通过资格核验。" +
        "仅核验你点名的该专业组，不代表正式报告的推荐候选结论。",
      qualificationResults: [
        {
          candidateRef: "candidate:1001|203",
          universityCode: "1001",
          universityId: 1001,
          universityName: "北京工业大学",
          majorGroup: "203",
          schoolId: "school-1001",
          status: "FAIL",
          reasonDetails: [
            "按当前填写信息，不满足该专业组的硬性资格要求",
          ],
          recommended: false,
          pendingTarget: true,
        },
      ],
      suggestedActions: [],
      degraded: false,
      schemaVersion: "formal-eligibility-result-v1",
    };
    const runView = {
      runId: "run-eligibility",
      sessionId: "session-1",
      taskKind: "GENERATE_PLAN",
      state: "SUCCEEDED",
      stage: "ELIGIBILITY_READY",
      stateVersion: 3,
      releaseId: "release-2025",
      eligibilityResult,
    };
    const fetchMock = vi.fn(
      async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url === "/v1/account") return examAccountResponse();
        if (url === "/v1/sessions?limit=20") {
          return jsonResponse({
            sessions: [
              {
                sessionId: "session-1",
                title: "资格核验",
                latestRunId: "run-eligibility",
                latestState: "SUCCEEDED",
                runCount: 1,
              },
            ],
          });
        }
        if (url === "/v1/runs/run-eligibility") {
          return jsonResponse(runView);
        }
        if (url === "/v1/sessions/session-1") {
          return jsonResponse({
            summary: {
              sessionId: "session-1",
              title: "资格核验",
              latestRunId: "run-eligibility",
              latestState: "SUCCEEDED",
              runCount: 1,
            },
            messages: [
              {
                messageId: "eligibility-message",
                runId: "run-eligibility",
                role: "ASSISTANT",
                kind: "RESULT",
                content: eligibilityResult.answer,
                metadata: {
                  eligibility_result_version:
                    "eligibility-result-1",
                },
                eligibilityResult,
              },
            ],
            runs: [
              {
                runId: "run-eligibility",
                taskKind: "GENERATE_PLAN",
                state: "SUCCEEDED",
                stage: "ELIGIBILITY_READY",
                resultVersion: "eligibility-result-1",
                resultKind: "ELIGIBILITY_RESULT",
              },
            ],
            profileFields: {},
          });
        }
        throw new Error(`unexpected request: ${url}`);
      },
    );
    vi.stubGlobal("fetch", fetchMock);
    const wrapper = mount(App, { attachTo: document.body });
    await flushPromises();

    const card = wrapper.get(".eligibility-result-card");
    expect(card.text()).toContain("北京工业大学（1001）203专业组");
    expect(card.text()).toContain("非推荐候选");
    expect(card.text()).toContain("不满足硬性要求");
    expect(card.text()).not.toContain("FAIL");
    wrapper.unmount();
  });
});

function routeFetch({
  run,
  conversation,
  profileFields,
}: {
  run: Record<string, unknown>;
  conversation?: Record<string, unknown>;
  profileFields?: Record<string, unknown>;
}) {
  return vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const url = String(input);
    if (url === "/v1/account") {
      return examAccountResponse();
    }
    if (url === "/v1/sessions?limit=20") {
      return jsonResponse({
        sessions: [
          {
            sessionId: String(run.sessionId || "session-1"),
            title: "物理类 612 分志愿方案",
            latestRunId: String(run.runId),
            latestState: run.state,
            runCount: 1,
          },
        ],
      });
    }
    if (url === `/v1/runs/${String(run.runId)}`) {
      return jsonResponse(run);
    }
    if (url === `/v1/sessions/${String(run.sessionId || "session-1")}`) {
      return jsonResponse({
        summary: {
          sessionId: String(run.sessionId || "session-1"),
          title: "物理类 612 分志愿方案",
          latestRunId: run.runId,
          latestState: run.state,
          runCount: run.formalResult ? 1 : 0,
        },
        messages: [
          {
            messageId: "message-user",
            role: "USER",
            kind: "TEXT",
            content: "我物理类 612 分，选的是物化生",
          },
          {
            messageId: "message-assistant",
            role: "ASSISTANT",
            kind: "TEXT",
            content: "画像已整理完成。",
          },
          ...(run.formalResult
            ? [
                {
                  messageId: "message-result",
                  runId: String(run.runId),
                  role: "ASSISTANT",
                  kind: "RESULT",
                  content: "正式推荐方案已生成。",
                },
              ]
            : []),
        ],
        runs: [
          {
            runId: String(run.runId),
            taskKind: String(run.taskKind || "GENERATE_PLAN"),
            state: run.state,
            stage: run.stage,
            resultVersion: run.formalResult
              ? "result-formal"
              : undefined,
            resultKind: run.formalResult ? "V1_FORMAL" : undefined,
          },
        ],
        profileFields:
          profileFields ?? waitingRunView().currentInterrupt.fields,
      });
    }
    if (
      conversation &&
      url === `/v1/sessions/${String(run.sessionId || "session-1")}/messages`
    ) {
      return jsonResponse(conversation);
    }
    if (
      url === `/v1/plans/${String(run.sessionId || "session-1")}/profile:confirm`
    ) {
      return jsonResponse({
        sessionId: String(run.sessionId || "session-1"),
        runId: String(run.runId),
        status: "accepted",
      });
    }
    if (
      url === `/v1/plans/${String(run.sessionId || "session-1")}/profile:backfill`
    ) {
      return jsonResponse({
        sessionId: String(run.sessionId || "session-1"),
        runId: String(run.runId),
        status: "accepted",
      });
    }
    if (url === "/v1/account/consents/sensitive:grant") {
      return jsonResponse({ policyVersion: "m5b-consent-v1" });
    }
    throw new Error(`unexpected request: ${url}`);
  });
}

function waitingRunView() {
  return {
    runId: "run-1",
    sessionId: "session-1",
    taskKind: "GENERATE_PLAN",
    state: "WAITING_HITL",
    stage: "PROFILE_CONFIRM",
    stateVersion: 3,
    releaseId: "release-2025",
    currentInterrupt: {
      interruptId: "interrupt-1",
      kind: "PROFILE_CONFIRM",
      state: "OPEN",
      profileVersion: "profile-1",
      fields: {
        province: {
          state: "PROVIDED",
          source: "USER",
          stringValue: "湖南",
        },
        application_year: {
          state: "PROVIDED",
          source: "USER",
          intValue: 2025,
        },
        category: {
          state: "PROVIDED",
          source: "USER",
          stringValue: "物理类",
        },
        batch: {
          state: "DEFAULT",
          source: "SYSTEM",
          stringValue: "本科批",
        },
        score: {
          state: "PROVIDED",
          source: "USER",
          intValue: 612,
        },
        subjects: {
          state: "PROVIDED",
          source: "USER",
          stringList: { values: ["物理", "化学", "生物"] },
        },
        "preferences.risk_appetite": {
          state: "PROVIDED",
          source: "USER",
          stringValue: "balanced",
        },
        "preferences.required_cities": {
          state: "PROVIDED",
          source: "USER",
          stringList: { values: ["长沙"] },
        },
        "preferences.excluded_cities": {
          state: "PROVIDED",
          source: "USER",
          stringList: { values: [] },
        },
        "preferences.excluded_provinces": {
          state: "PROVIDED",
          source: "USER",
          stringList: { values: ["广东"] },
        },
      },
    },
  };
}

function globalHealthStatePayload(
  state: "UNCONFIRMED" | "CONFIRMED_NONE" | "STOPPED" = "UNCONFIRMED",
) {
  return {
    state,
    questionVersion: "global-health-v1",
    policyAvailable: true,
    unavailableReason: "",
    question: {
      ...globalHealthQuestion(),
    },
  };
}

function globalHealthQuestion() {
  return {
    questionVersion: "global-health-v1",
    title: "健康前置确认",
    prompt:
      "请确认：你是否属于《普通高等学校招生体检工作指导意见》第一条列出的严重疾病范围（以官方原文及所列例外为准）？",
    boundaryNotice:
      "系统无法代替学校或医疗机构进行体检与录取资格认定。选择“有”或“不确定”只会停止生成个性化推荐，并非医学诊断或学校录取结论；你不需要填写具体病名、诊断、病历或治疗信息。",
    options: ["没有", "有", "不确定"],
    policy: {
      policyIdentityId: "national_physical_exam_guidance_2003",
      policyTitle: "普通高等学校招生体检工作指导意见",
      documentNumber: "教学〔2003〕3号",
      issuers: ["教育部", "卫生部", "中国残疾人联合会"],
      revisionId: "policy_revision_physical_exam",
      revisionLabel: "moe-2026-12-12",
      revisionStatus: "ACTIVE",
      clauseId: "policy_clause_article_1",
      clausePath: "article-1",
      clauseHeading: "一、患有下列疾病者，学校可以不予录取",
      clauseText: "1、严重心脏病；2、重症支气管扩张等。",
      clauses: [
        {
          clausePath: "article-1/item-1",
          clauseHeading: "",
          clauseText: "1、严重心脏病、心肌病、高血压病。",
        },
        {
          clausePath: "article-1/item-2",
          clauseHeading: "",
          clauseText: "2、重症支气管扩张、哮喘，恶性肿瘤、慢性肾炎、尿毒症。",
        },
      ],
      officialUrl: "http://www.moe.gov.cn/test-guidance",
      userFacingUrl: "https://yz.chsi.com.cn/test-guidance",
      backupUrl: "https://www.sceea.cn/test-guidance",
      revisionSha256: "a".repeat(64),
      clauseSha256: "b".repeat(64),
    },
  };
}

function globalHealthRunView() {
  const run = waitingRunView();
  return {
    ...run,
    stage: "GLOBAL_HEALTH_PREREQUISITE",
    stateVersion: 4,
    currentInterrupt: {
      ...run.currentInterrupt,
      interruptId: "health-interrupt-1",
      kind: "GLOBAL_HEALTH_PREREQUISITE",
      globalHealthPrerequisite: globalHealthStatePayload(),
    },
  };
}

function formalRunView() {
  return {
    ...waitingRunView(),
    runId: "run-formal",
    state: "SUCCEEDED",
    stage: "FORMAL_READY",
    stateVersion: 5,
    currentInterrupt: undefined,
    formalResult: {
      resultVersion: "result-formal",
      resultKind: "V1_FORMAL",
      releaseId: "release-2025",
      confirmedProfileVersion: "profile-1",
      verificationStatus: "PASS",
      citationCoverage: 1,
      resultState: "ACTIVE",
      disclaimer: "本方案仅供志愿参考。",
      riskNotice: "概率为历史估计。",
      noAdmissionGuarantee: "不保证录取。",
      report: {
        reportVersion: "m5b-report-v1",
        generationMode: "DETERMINISTIC",
        claimIds: [],
        unverifiedFacts: [],
        sections: [
          {
            sectionKey: "plan",
            title: "方案概况",
            body: "湖南物理类考生位次 8640 名，百分位 0.1200。",
            citations: [],
          },
          {
            sectionKey: "candidate:1001|03",
            title: "1. 中南大学 03专业组",
            body:
              "院校：中南大学 03专业组。专业：计算机科学（080901）。录取概率约 34%，策略分档：冲，招生计划数：12，样本年份为 2022、2023、2024。",
            citations: [],
            history: [
              {
                year: 2022,
                minScore: 630,
                minRank: 6100,
                totalCount: 313685,
                mappingMethod: "EXACT_CODE",
                mappingConfidence: 1,
              },
              { year: 2023 },
              {
                year: 2024,
                minScore: 624,
                minRank: 6798,
                totalCount: 313685,
                mappingMethod: "MAJOR_NAME_JACCARD",
                mappingConfidence: 0.75,
              },
            ],
          },
          {
            sectionKey: "candidate:1002|01",
            title: "2. 湖南大学 01专业组",
            body:
              "院校：湖南大学 01专业组。专业：软件工程（080902）。录取概率约 55%，策略分档：稳，招生计划数：20，样本年份为 2022、2023、2024。",
            citations: [],
            history: [
              { year: 2022 },
              { year: 2023 },
              {
                year: 2024,
                minScore: 592,
                minRank: 17398,
                totalCount: 313685,
                mappingMethod: "MAJOR_NAME_JACCARD",
                mappingConfidence: 0.7273,
              },
            ],
          },
          {
            sectionKey: "candidate:1003|01",
            title: "3. 湘潭大学 01专业组",
            body:
              "院校：湘潭大学 01专业组。专业：计算机科学与技术（080901）。录取概率约 86%，策略分档：保，招生计划数：30，样本年份为 2022、2023、2024。",
            citations: [],
          },
        ],
      },
    },
  };
}

function regionRunView() {
  return {
    ...waitingRunView(),
    runId: "run-region",
    state: "WAITING_HITL",
    stage: "INTAKE_ASK",
    stateVersion: 4,
    currentInterrupt: {
      interruptId: "region-interrupt-1",
      kind: "INTAKE_ASK",
      state: "OPEN",
      profileVersion: "profile-1",
      fields: waitingRunView().currentInterrupt.fields,
      regionClarification: {
        clarificationId: "region-clarification-1",
        clarificationKind: "SELECT_PROVINCES",
        reasonCode: "MACRO_REGION_SCOPE_UNRESOLVED",
        term: "北方",
        operation: "exclude",
        catalogVersion: "region-seven-v1",
        provinces: [
          "北京",
          "天津",
          "河北",
          "山西",
          "内蒙古",
          "辽宁",
          "吉林",
          "黑龙江",
          "广东",
        ],
        presets: [
          {
            id: "north_china",
            name: "华北",
            provinces: ["北京", "天津", "河北", "山西", "内蒙古"],
          },
          {
            id: "northeast",
            name: "东北",
            provinces: ["辽宁", "吉林", "黑龙江"],
          },
          {
            id: "south_china",
            name: "华南",
            provinces: ["广东"],
          },
        ],
      },
    },
  };
}

function backfillRunView() {
  return {
    ...waitingRunView(),
    runId: "run-backfill",
    stage: "ELIGIBILITY_BACKFILL",
    currentInterrupt: {
      interruptId: "backfill-interrupt-1",
      kind: "BACKFILL_ASK",
      state: "OPEN",
      profileVersion: "profile-1",
      affectedGroupCount: 2,
      findings: [
        {
          code: "ELIGIBILITY_REQUIRED_FACTS",
          fieldKeys: [
            "physical_exam.color_vision",
            "single_subject_scores.英语",
          ],
          blocking: true,
          messageKey: "profile.backfill.eligibility",
        },
      ],
      fields: {
        "physical_exam.color_vision": {
          state: "UNKNOWN",
          source: "ELIGIBILITY_RULE",
        },
        "single_subject_scores.英语": {
          state: "UNKNOWN",
          source: "ELIGIBILITY_RULE",
        },
      },
    },
  };
}
