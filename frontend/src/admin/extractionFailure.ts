export interface ExtractionFailureLike {
  failure_code?: string;
  failure_message?: string;
}

export function extractionFailureLabel(code?: string): string {
  switch (code) {
    case "RULE_MODEL_TIMEOUT":
      return "模型请求超时";
    case "RULE_MODEL_UNAVAILABLE":
      return "模型服务暂时不可用";
    case "RULE_MODEL_RATE_LIMITED":
      return "模型请求被限流";
    case "RULE_MODEL_SCHEMA_REJECTED":
      return "模型输出未通过结构校验";
    case "RULE_MODEL_OUTPUT_MALFORMED":
      return "模型输出字段不符合规则约定";
    case "RULE_MODEL_OUTPUT_TRUNCATED":
      return "模型输出达到长度上限";
    case "RULE_MODEL_OUTPUT_LIMIT_UNAVAILABLE":
      return "模型服务不支持更高的输出上限";
    case "EVIDENCE_QUOTE_AMBIGUOUS":
      return "证据引用无法唯一定位";
    case "RULE_MODEL_UNSUPPORTED":
      return "模型无法可靠抽取该来源单元";
    case "CONTEXT_SIZE_SOURCE_UNIT_TOO_LARGE":
      return "来源单元超过条款输入上限";
    case "CONTEXT_SIZE_PARENT_TOO_LARGE":
      return "条款父级上下文超过输入上限";
    case "CONTEXT_SIZE_UNSPLITTABLE":
      return "超长条款无法按来源单元安全拆分";
    case "EXTRACTION_FAILED":
      return "抽取执行失败，可重试";
    case "":
    case undefined:
      return "—";
    default:
      return "抽取执行异常，请查看处理详情";
  }
}

function taggedValue(message: string, names: string[]): string {
  for (const name of names) {
    const match = new RegExp(
      `(?:^|[;\\[\\s])${name}=([^;]+)`,
    ).exec(message);
    const value = match?.[1]?.trim().replace(/\]+$/, "") ?? "";
    if (value) return value;
  }
  return "";
}

function malformedReason(message: string): string {
  const lower = message.toLowerCase();
  if (
    lower.includes("major_names") ||
    lower.includes("major_scope_items")
  ) {
    return "专业范围条目与 major_names 不一致";
  }
  if (lower.includes("required_profile_fields")) {
    return "必需画像字段列表不符合要求";
  }
  if (lower.includes("inherits_from")) {
    return "专业范围的继承关系不符合要求";
  }
  if (lower.includes("advisory")) {
    return "资格风险提醒的范围、受众或处置类型不符合要求";
  }
  if (lower.includes("evidence") || lower.includes("quote")) {
    return "原文证据缺失、无法逐字定位或证据角色不符合要求";
  }
  if (lower.includes("major scope") || lower.includes("scope")) {
    return "专业范围字段或原文范围证据不符合要求";
  }
  if (
    lower.includes("disposition") ||
    lower.includes("rules must")
  ) {
    return "来源单元处置类型与规则内容不匹配";
  }
  return "";
}

function constraintLabel(issue: string): string {
  switch (issue) {
    case "required":
      return "缺少必填字段";
    case "additionalProperties":
      return "包含未允许的字段";
    case "minItems":
    case "length":
      return "数量少于下限";
    case "maxItems":
      return "数量超过上限";
    case "uniqueItems":
      return "存在重复项";
    case "type":
      return "字段类型不符合要求";
    case "enum":
    case "const":
      return "取值不在允许范围";
    case "pattern":
      return "格式不符合约束";
    case "range":
      return "数值超出允许范围";
    case "oneOf":
    case "anyOf":
    case "allOf":
      return "不满足允许的结构";
    case "json_syntax_error":
      return "响应 JSON 语法错误";
    case "invalid_json":
      return "响应不是有效 JSON";
    default:
      return issue ? `约束 ${issue}` : "";
  }
}

export function extractionFailureSummary(
  failure: ExtractionFailureLike,
): string {
  const code = failure.failure_code ?? "";
  const message = (failure.failure_message ?? "").trim();
  if (code === "RULE_MODEL_OUTPUT_TRUNCATED") {
    const outputTokens = taggedValue(message, ["output_tokens"]);
    const maxTokens = taggedValue(message, ["max_output_tokens"]);
    if (outputTokens && maxTokens) {
      return `模型输出达到长度上限（${outputTokens} / ${maxTokens} tokens），该来源单元已隔离`;
    }
    if (outputTokens) {
      return `模型输出达到长度上限（${outputTokens} tokens），该来源单元已隔离`;
    }
    return "模型输出达到长度上限，该来源单元已隔离";
  }
  if (code === "RULE_MODEL_SCHEMA_REJECTED") {
    const path = taggedValue(message, ["validation_path", "path"]);
    const issue = taggedValue(message, ["issue", "keyword"]);
    const issueText = constraintLabel(issue);
    if (path) {
      return `模型输出未通过结构校验：${path}${
        issueText ? `（${issueText}）` : ""
      }`;
    }
    if (issueText) {
      return `模型输出未通过结构校验：${issueText}`;
    }
    return "模型输出未通过结构校验，需人工处理";
  }
  if (code === "RULE_MODEL_OUTPUT_MALFORMED") {
    const reason = malformedReason(message);
    return `模型输出字段不符合规则约定${
      reason ? `：${reason}` : "，需人工处理"
    }`;
  }
  if (code === "EVIDENCE_QUOTE_AMBIGUOUS") {
    const quote =
      /^EVIDENCE_QUOTE_AMBIGUOUS:rsu_[0-9a-f]{24}:(.+)$/.exec(
        message,
      )?.[1]?.trim() ?? "";
    if (quote) {
      return `证据片段“${quote.slice(0, 80)}”在原文中出现多次，无法唯一定位`;
    }
    return "证据引用无法在原文中唯一定位";
  }
  return extractionFailureLabel(code);
}

export function extractionFailureTechnical(
  failure: ExtractionFailureLike,
): string {
  return (failure.failure_message ?? "").trim();
}
