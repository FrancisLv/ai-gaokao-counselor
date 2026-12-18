export interface RuleExplanation {
  condition: string;
  summary: string;
  warnings: string[];
}

type UnknownRecord = Record<string, unknown>;

const fieldLabels: Record<string, string> = {
  "single_subject_scores.语文": "语文单科成绩",
  "single_subject_scores.数学": "数学单科成绩",
  "single_subject_scores.外语": "外语单科成绩",
  "single_subject_scores.英语": "英语单科成绩",
  "single_subject_scores.物理": "物理单科成绩",
  "single_subject_scores.历史": "历史单科成绩",
  "single_subject_scores.化学": "化学单科成绩",
  "single_subject_scores.生物": "生物单科成绩",
  "single_subject_scores.思想政治": "思想政治单科成绩",
  "single_subject_scores.地理": "地理单科成绩",
  foreign_language: "高考外语语种",
  gender: "性别",
  graduate_status: "应届/往届状态",
  household_province: "户籍省份",
  "physical_exam.color_vision": "色觉",
  "physical_exam.color_discrimination": "颜色识别能力",
  "physical_exam.height_cm": "身高",
  "physical_exam.hearing": "听力",
  "physical_exam.speech": "语言表达",
  "physical_exam.uncorrected_vision_left_tenths": "左眼裸眼视力",
  "physical_exam.uncorrected_vision_right_tenths": "右眼裸眼视力",
  "physical_exam.corrected_vision_left_tenths": "左眼矫正视力",
  "physical_exam.corrected_vision_right_tenths": "右眼矫正视力",
  "aptitude.drawing_foundation": "绘画基础（考生自述）",
  subjects: "选考科目",
};

const valueLabels: Record<string, string> = {
  COLOR_BLIND: "色盲",
  COLOR_WEAK: "色弱",
  NORMAL: "正常",
  MALE: "男",
  FEMALE: "女",
  FRESH: "应届",
  PREVIOUS: "往届",
  IMPAIRED: "异常",
  STUTTER: "口吃",
  CONFIRMED: "具备",
  NOT_CONFIRMED: "不具备",
};

const operatorLabels: Record<string, string> = {
  EQ: "=",
  NEQ: "≠",
  GTE: "≥",
  LTE: "≤",
};

export function explainRule(value: string): RuleExplanation | null {
  if (!value) return null;
  let rule: UnknownRecord;
  try {
    const parsed = JSON.parse(value) as unknown;
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return null;
    }
    rule = parsed as UnknownRecord;
  } catch {
    return null;
  }
  const expression = rule.expression;
  const expressionRecord =
    expression &&
    typeof expression === "object" &&
    !Array.isArray(expression)
      ? (expression as UnknownRecord)
      : {};
  const rendered =
    Object.keys(expressionRecord).length > 0
      ? renderExpression(expressionRecord)
      : renderRequirement(asRecord(rule.requirement));
  if (!rendered) return null;
  const condition = rendered.condition;
  let summary = rendered.summary;
  const op = expressionRecord.op;
  const field = expressionRecord.field;
  const threshold = expressionRecord.value;
  if (
    op === "LTE" &&
    typeof threshold === "number" &&
    (rule.rule_type === "SINGLE_SUBJECT_MIN" ||
      String(rule.reason_code ?? "").includes("MIN")) &&
    field === "single_subject_scores.英语"
  ) {
    summary =
      summary.replace(/。$/, "") +
      `，等价于英语单科最低要求为${threshold + 1}分。`;
  }
  const warnings: string[] = [];
  if (
    field === "aptitude.drawing_foundation" &&
    op === "NEQ" &&
    threshold === "CONFIRMED"
  ) {
    summary =
      "考生未确认具备章程要求的绘画基础时，判定为不符合。" +
      "该判断依据考生自述，最终录取仍以学校审核为准。";
    warnings.push(
      "绘画基础属于考生自述资格事实，不替代学校最终审核。",
    );
  }
  const compilation = asRecord(rule.requirement_compilation);
  if (
    String(compilation.status ?? "") === "NEEDS_REVIEW" ||
    (Array.isArray(compilation.errors) && compilation.errors.length > 0)
  ) {
    const compilationErrors = Array.isArray(compilation.errors)
      ? compilation.errors.map((item) => String(item))
      : [];
    const evidenceDoesNotSupportValue = compilationErrors.some((item) =>
      item.includes("not present in evidence"),
    );
    summary = evidenceDoesNotSupportValue
      ? `模型拟判断“${condition}”为不符合条件，但条件证据不支持该取值，尚未生成可执行判断逻辑，需人工复核原文证据。`
      : `模型拟判断“${condition}”为不符合条件，但该要求尚未通过运行表达式编译，需人工复核原文证据和规则结构。`;
    warnings.push(
      evidenceDoesNotSupportValue
        ? "条件证据不支持模型要求的取值。"
        : "该规则尚未完成运行表达式编译，需人工复核原文证据。",
    );
  }
  const scope = rule.scope;
  if (scope && typeof scope === "object" && !Array.isArray(scope)) {
    const scopeRecord = scope as UnknownRecord;
    if (
      !scopeRecord.major_group &&
      !scopeRecord.major_code &&
      !Array.isArray(scopeRecord.major_codes)
    ) {
      warnings.push("该规则未限定专业组或专业，可能是校级宽范围规则。");
    } else if (
      scopeRecord.major_group &&
      !scopeRecord.major_code &&
      !Array.isArray(scopeRecord.major_codes)
    ) {
      warnings.push("该规则只限定到专业组，组内全部专业均可能受影响。");
    }
  }
  return { condition, summary, warnings };
}

function renderRequirement(
  requirement: UnknownRecord,
): { condition: string; summary: string } | null {
  const kind = String(requirement.kind ?? "");
  if (kind === "ALL" || kind === "ANY") {
    const rawChildren = requirement.requirements;
    if (!Array.isArray(rawChildren)) return null;
    const children = rawChildren
      .map((item) => renderRequirement(asRecord(item)))
      .filter(
        (
          item,
        ): item is { condition: string; summary: string } =>
          item !== null,
      );
    if (children.length < 2) return null;
    const joiner = kind === "ALL" ? "或" : "且";
    const condition = children
      .map((item) => `（${item.condition}）`)
      .join(` ${joiner} `);
    const details = children
      .map((item) => item.summary)
      .join("；");
    const summary =
      kind === "ALL"
        ? `满足以下任一条件时，判定为不符合：${details}`
        : `同时满足以下条件时，判定为不符合：${details}`;
    return { condition, summary };
  }
  const field = String(requirement.field ?? "");
  const fieldLabel = fieldLabels[field] ?? field;
  if (!fieldLabel) return null;
  const values = Array.isArray(requirement.values)
    ? requirement.values.map((item) => formatValue(item, field))
    : [];
  if (kind === "ALLOWED_VALUES" && values.length > 0) {
    if (values.length === 1) {
      return {
        condition: `${fieldLabel} ≠ ${values[0]}`,
        summary: `当${fieldLabel}不等于${values[0]}时，判定为不符合。`,
      };
    }
    const renderedValues = values.join("、");
    return {
      condition: `${fieldLabel} 不属于（${renderedValues}）`,
      summary: `当${fieldLabel}不属于（${renderedValues}）时，判定为不符合。`,
    };
  }
  if (kind === "FORBIDDEN_VALUES" && values.length > 0) {
    if (values.length === 1) {
      return {
        condition: `${fieldLabel} = ${values[0]}`,
        summary: `当${fieldLabel}为${values[0]}时，判定为不符合。`,
      };
    }
    const renderedValues = values.join("、");
    return {
      condition: `${fieldLabel} 属于（${renderedValues}）`,
      summary: `当${fieldLabel}属于（${renderedValues}）时，判定为不符合。`,
    };
  }
  if (kind === "MIN_VALUE" || kind === "MAX_VALUE") {
    const threshold = formatValue(requirement.value, field);
    if (kind === "MIN_VALUE") {
      return {
        condition: `${fieldLabel} 低于 ${threshold}`,
        summary: `当${fieldLabel}低于${threshold}时，判定为不符合。`,
      };
    }
    return {
      condition: `${fieldLabel} 高于 ${threshold}`,
      summary: `当${fieldLabel}高于${threshold}时，判定为不符合。`,
    };
  }
  return null;
}

function renderExpression(
  expression: UnknownRecord,
): { condition: string; summary: string } | null {
  const op = String(expression.op ?? "");
  if (op === "AND" || op === "OR") {
    const left = renderExpression(asRecord(expression.left));
    const right = renderExpression(asRecord(expression.right));
    if (!left || !right) return null;
    const joiner = op === "AND" ? "且" : "或";
    return {
      condition: `${left.condition} ${joiner} ${right.condition}`,
      summary:
        op === "AND"
          ? `同时满足“${left.condition}”和“${right.condition}”时，判定为不符合。`
          : `满足“${left.condition}”或“${right.condition}”任一条件时，判定为不符合。`,
    };
  }
  if (op === "NOT") {
    const child = renderExpression(asRecord(expression.child));
    if (!child) return null;
    const childRecord = asRecord(expression.child);
    if (
      String(childRecord.op ?? "") === "SUBJECT_MATCH" &&
      typeof childRecord.subject_req === "string"
    ) {
      const requirement = childRecord.subject_req;
      return {
        condition: `不满足选考要求“${requirement}”`,
        summary: `当考生不满足选考要求“${requirement}”时，判定为不符合。`,
      };
    }
    return {
      condition: `非（${child.condition}）`,
      summary: `当“${child.condition}”不成立时，判定为不符合。`,
    };
  }
  if (op === "SUBJECT_MATCH") {
    const requirement = String(expression.subject_req ?? "");
    return {
      condition: `选考科目满足“${requirement}”`,
      summary: `当选考科目满足“${requirement}”时，判定为不符合。`,
    };
  }
  const field = String(expression.field ?? "");
  const fieldLabel = fieldLabels[field] ?? field;
  if (!fieldLabel) return null;
  if (op === "PRESENT") {
    return {
      condition: `${fieldLabel}已填写`,
      summary: `当${fieldLabel}已填写时，判定为不符合。`,
    };
  }
  if (op === "IN") {
    const values = Array.isArray(expression.values)
      ? expression.values.map((item) => formatValue(item)).join("、")
      : "";
    return {
      condition: `${fieldLabel}属于（${values}）`,
      summary: `当${fieldLabel}属于（${values}）时，判定为不符合。`,
    };
  }
  if (op === "CONTAINS_ALL" || op === "CONTAINS_ANY") {
    const values = Array.isArray(expression.values)
      ? expression.values.map((item) => formatValue(item)).join("、")
      : "";
    const relation = op === "CONTAINS_ALL" ? "全部包含" : "包含任一";
    return {
      condition: `${fieldLabel}${relation}（${values}）`,
      summary: `当${fieldLabel}${relation}（${values}）时，判定为不符合。`,
    };
  }
  const operator = operatorLabels[op];
  if (!operator) return null;
  const renderedValue = formatValue(expression.value, field);
  return {
    condition: `${fieldLabel} ${operator} ${renderedValue}`,
    summary: `当${fieldLabel}${operatorLabelText(op)}${renderedValue}时，判定为不符合。`,
  };
}

function operatorLabelText(operator: string): string {
  return (
    {
      EQ: "等于",
      NEQ: "不等于",
      GTE: "不低于",
      LTE: "不高于",
    }[operator] ?? operator
  );
}

function formatValue(value: unknown, field = ""): string {
  if (typeof value === "string") return valueLabels[value] ?? value;
  if (typeof value === "number") {
    if (field.startsWith("single_subject_scores.")) return `${value}分`;
    if (field === "physical_exam.height_cm") return `${value}厘米`;
    return String(value);
  }
  if (typeof value === "boolean") return value ? "是" : "否";
  return "未提供";
}

function asRecord(value: unknown): UnknownRecord {
  return value && typeof value === "object" && !Array.isArray(value)
    ? (value as UnknownRecord)
    : {};
}
