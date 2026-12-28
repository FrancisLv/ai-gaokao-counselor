import { ref } from "vue";

import { GatewayError } from "../api/gateway";

export type OperationErrorDialogState = {
  title: string;
  message: string;
  technical?: string;
  authRequired: boolean;
  loginHref: string;
};

type OperationErrorOptions = {
  loginHref?: string;
  humanize?: (cause: unknown, message: string) => string;
  sessionExpiry?: boolean;
};

const codeMessages: Record<string, string> = {
  ADMIN_CONFLICT: "当前数据状态已变化，请刷新页面后重试。",
  ADMIN_FORBIDDEN: "当前账号没有执行该操作的权限。",
  EMPLOYEE_SESSION_REQUIRED: "请先登录员工账号后继续操作。",
  EMPLOYEE_SESSION_EXPIRED: "员工登录已失效，请重新登录。",
  CHARTER_ALREADY_EXISTS:
    "该学校该年度的招生章程已经存在。如果这是新版本，请返回当前章程并选择“上传更正版本”。",
  METADATA_INCOMPLETE:
    "未能识别学校或报考年份等必要信息，请上传包含这些信息的完整招生章程。",
  LOGIN_INVALID: "用户名或密码不正确。",
  INVITE_INVALID: "邀请码无效或已失效。",
  USERNAME_RESERVED: "该用户名不可用，请更换。",
  USERNAME_TAKEN: "该用户名已被使用。",
  USERNAME_INVALID: "用户名格式不符合要求。",
  NICKNAME_INVALID: "昵称格式不符合要求。",
  EXAM_CONTEXT_INVALID:
    "请填写有效的高考年份，并选择一门首选科目和两门不重复的再选科目。",
  ACCOUNT_EXAM_CONTEXT_REQUIRED:
    "请先在账户设置中填写高考年份和选科组合。",
  PASSWORD_POLICY_FAILED: "密码不符合安全要求。",
  CURRENT_PASSWORD_INVALID: "当前密码不正确。",
  RECOVERY_CODE_INVALID: "恢复码无效或已使用。",
  RECOVERY_CODE_FAILED: "恢复码处理失败，请稍后重试。",
  GATEWAY_ERROR: "后台服务暂时不可用，请稍后重试。",
  DEPENDENCY_UNAVAILABLE: "依赖服务暂时不可用，请稍后重试。",
};

export function loginHrefFor(kind: "admin" | "user"): string {
  const loginPath = kind === "admin" ? "/admin/login.html" : "/login.html";
  if (location.pathname === loginPath) return "";
  const returnPath = `${location.pathname}${location.search}`;
  return `${loginPath}?return=${encodeURIComponent(returnPath)}`;
}

export function operationErrorFrom(
  cause: unknown,
  title: string,
  options: OperationErrorOptions = {},
): OperationErrorDialogState {
  const raw =
    cause instanceof Error ? cause.message.trim() : String(cause).trim();
  if (
    options.sessionExpiry !== false &&
    cause instanceof GatewayError &&
    cause.status === 401
  ) {
    return {
      title: "登录已失效",
      message: "登录状态已过期，请重新登录后继续操作。",
      technical: raw || "HTTP 401",
      authRequired: true,
      loginHref: options.loginHref ?? "",
    };
  }

  const prefixed = raw.match(
    /^([A-Z][A-Z0-9_]{2,})(?::\s*|\s+)([\s\S]+)$/u,
  );
  const bareCode = raw.match(/^[A-Z][A-Z0-9_]{2,}$/u)?.[0] ?? "";
  const code = prefixed?.[1] ?? bareCode;
  const detail = prefixed?.[2]?.trim() ?? "";
  const humanized = options.humanize?.(cause, raw);
  const codeMessage = code
    ? codeMessages[code] ?? "操作未完成，请稍后重试。"
    : "";
  let message =
    humanized ??
    (detail ||
      codeMessage ||
      (raw && !/^gateway \d+$/iu.test(raw)
        ? raw
        : "后台服务响应异常，请稍后重试。"));
  if (message.includes("Failed to fetch")) {
    message = "网络连接失败，请检查网络或服务状态后重试。";
  }
  const technical = code || (message !== raw ? raw : undefined);
  return {
    title: title || "操作未完成",
    message,
    technical: technical || undefined,
    authRequired: false,
    loginHref: options.loginHref ?? "",
  };
}

export function useOperationErrorDialog(
  options: OperationErrorOptions = {},
) {
  const operationError = ref<OperationErrorDialogState | null>(null);

  function showOperationError(
    cause: unknown,
    title: string,
    overrides: OperationErrorOptions = {},
  ): void {
    operationError.value = operationErrorFrom(cause, title, {
      ...options,
      ...overrides,
    });
  }

  function clearOperationError(): void {
    operationError.value = null;
  }

  return {
    operationError,
    showOperationError,
    clearOperationError,
  };
}
