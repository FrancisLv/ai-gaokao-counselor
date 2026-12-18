import { describe, expect, it } from "vitest";

import { GatewayError } from "../api/gateway";
import { operationErrorFrom } from "./operationError";

describe("operation error presentation", () => {
  it("separates a readable message from the technical code", () => {
    const error = operationErrorFrom(
      new Error(
        "METADATA_INCOMPLETE: 无法识别学校、报考年，请上传包含这些信息的完整章程",
      ),
      "章程导入失败",
    );

    expect(error).toEqual({
      title: "章程导入失败",
      message: "无法识别学校、报考年，请上传包含这些信息的完整章程",
      technical: "METADATA_INCOMPLETE",
      authRequired: false,
      loginHref: "",
    });
  });

  it("maps stable backend codes to Chinese messages", () => {
    const error = operationErrorFrom(
      new Error("LOGIN_INVALID"),
      "登录失败",
    );

    expect(error.message).toBe("用户名或密码不正确。");
    expect(error.technical).toBe("LOGIN_INVALID");
  });

  it("does not expose an unknown raw code as the message", () => {
    const error = operationErrorFrom(
      new Error("UNMAPPED_BACKEND_FAILURE"),
      "保存失败",
    );

    expect(error.message).toBe("操作未完成，请稍后重试。");
    expect(error.technical).toBe("UNMAPPED_BACKEND_FAILURE");
  });

  it("turns an expired session into a login action", () => {
    const error = operationErrorFrom(
      new GatewayError("ADMIN_CONFLICT", 401),
      "保存失败",
      { loginHref: "/admin/login.html?return=%2Fadmin%2Frules.html" },
    );

    expect(error.title).toBe("登录已失效");
    expect(error.authRequired).toBe(true);
    expect(error.loginHref).toBe(
      "/admin/login.html?return=%2Fadmin%2Frules.html",
    );
  });

  it("supports login-page 401 errors without treating them as session expiry", () => {
    const error = operationErrorFrom(
      new GatewayError("EMPLOYEE_LOGIN_INVALID", 401),
      "登录管理后台失败",
      {
        sessionExpiry: false,
        humanize: () => "账号、密码或动态口令不正确，请重新输入。",
      },
    );

    expect(error.authRequired).toBe(false);
    expect(error.message).toBe(
      "账号、密码或动态口令不正确，请重新输入。",
    );
    expect(error.technical).toBe("EMPLOYEE_LOGIN_INVALID");
  });
});
