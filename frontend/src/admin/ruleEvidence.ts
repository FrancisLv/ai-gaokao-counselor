export interface RuleEvidenceSegment {
  text: string;
  highlighted: boolean;
}

type UnknownRecord = Record<string, unknown>;

const sentencePattern = /[^。；;！？!?\n]+[。；;！？!?]?/g;

const fieldKeywords: Record<string, string[]> = {
  "single_subject_scores.语文": ["语文"],
  "single_subject_scores.数学": ["数学"],
  "single_subject_scores.英语": ["英语", "外语", "英文"],
  "single_subject_scores.物理": ["物理"],
  "single_subject_scores.历史": ["历史"],
  "single_subject_scores.化学": ["化学"],
  "single_subject_scores.生物": ["生物"],
  "single_subject_scores.思想政治": ["思想政治", "政治"],
  "single_subject_scores.地理": ["地理"],
  foreign_language: ["外语", "语种", "英语"],
  gender: ["性别", "男生", "女生", "男性", "女性"],
  graduate_status: ["应届", "往届", "毕业"],
  household_province: ["户籍", "生源地"],
  "physical_exam.color_vision": [
    "色盲",
    "色弱",
    "色觉",
    "辨色",
    "单色识别",
  ],
  "physical_exam.color_discrimination": [
    "不能准确识别",
    "显示器",
    "颜色",
  ],
  "physical_exam.height_cm": ["身高", "厘米", "cm"],
  "physical_exam.hearing": ["听力", "两耳"],
  "physical_exam.speech": ["口吃", "语言表达"],
  "physical_exam.uncorrected_vision_left_tenths": ["左眼", "裸眼视力"],
  "physical_exam.uncorrected_vision_right_tenths": ["右眼", "裸眼视力"],
  "physical_exam.corrected_vision_left_tenths": ["左眼", "矫正视力"],
  "physical_exam.corrected_vision_right_tenths": ["右眼", "矫正视力"],
  subjects: ["选科", "首选科目", "再选科目", "科目要求"],
};

const ruleTypeKeywords: Record<string, string[]> = {
  SUBJECT_REQUIREMENT: ["选科", "科目", "首选", "再选"],
  SINGLE_SUBJECT_MIN: ["单科", "外语", "英语", "成绩"],
  PHYSICAL_RESTRICTION: [
    "体检",
    "身体",
    "色盲",
    "色弱",
    "色觉",
    "颜色识别",
    "视力",
    "身高",
  ],
  GENDER_RESTRICTION: ["性别", "男生", "女生"],
  BATCH_RESTRICTION: ["批次", "提前批", "本科批"],
  TUITION_LIMIT: ["学费", "收费"],
  OTHER_HARD: ["不得", "不予录取", "限报"],
};

const actionPattern =
  /不得|不予|不能|限报|仅招|只招|须|应当|要求|不低于|不高于|达到|低于|高于/;

export function highlightRuleEvidence(
  sourceText: string,
  normalizedRuleJson: string,
): RuleEvidenceSegment[] {
  const whitespaceNormalized = sourceText.replace(/\r\n?/g, "\n");
  const sentences = (
    whitespaceNormalized.match(sentencePattern) ?? [whitespaceNormalized]
  )
    .map((text) => text.trim())
    .filter(Boolean);
  if (!sentences.length) return [];

  const rule = parseRule(normalizedRuleJson);
  if (!rule) {
    return sentences.map((text) => ({ text, highlighted: false }));
  }
  const fields = new Set<string>();
  const numericValues = new Set<number>();
  collectExpressionEvidence(rule.expression, fields, numericValues);

  const fieldTokens = new Set<string>();
  for (const field of fields) {
    for (const keyword of fieldKeywords[field] ?? []) {
      fieldTokens.add(keyword);
    }
  }
  for (const keyword of ruleTypeKeywords[String(rule.rule_type ?? "")] ?? []) {
    fieldTokens.add(keyword);
  }
  for (const token of stableTokens(rule.reason_code)) {
    if (token === "ENGLISH") {
      fieldTokens.add("英语");
      fieldTokens.add("外语");
      fieldTokens.add("英文");
    }
    if (token === "TUITION") fieldTokens.add("学费");
    if (token === "GENDER") fieldTokens.add("性别");
  }
  for (const token of stableTokens(rule.rule_key)) {
    for (const value of String(token).matchAll(/\d{2,3}/g)) {
      numericValues.add(Number(value[0]));
    }
  }
  for (const value of String(rule.reason_code ?? "").matchAll(/\d{2,3}/g)) {
    numericValues.add(Number(value[0]));
  }

  return sentences.map((text) => {
    const fieldMatches = [...fieldTokens].filter((token) =>
      text.includes(token),
    ).length;
    const numberMatches = [...numericValues].filter((value) =>
      text.includes(String(value)),
    ).length;
    const hasAction = actionPattern.test(text);
    const score =
      fieldMatches * 4 + numberMatches * 4 + (hasAction ? 2 : 0);
    return {
      text,
      highlighted: fieldMatches > 0 && score >= 6,
    };
  });
}

function parseRule(value: string): UnknownRecord | null {
  if (!value) return null;
  try {
    const parsed = JSON.parse(value) as unknown;
    return parsed && typeof parsed === "object" && !Array.isArray(parsed)
      ? (parsed as UnknownRecord)
      : null;
  } catch {
    return null;
  }
}

function collectExpressionEvidence(
  expression: unknown,
  fields: Set<string>,
  numericValues: Set<number>,
): void {
  if (!expression || typeof expression !== "object" || Array.isArray(expression)) {
    return;
  }
  const node = expression as UnknownRecord;
  if (typeof node.field === "string") {
    fields.add(node.field);
  }
  if (typeof node.value === "number") {
    numericValues.add(node.value);
    if (node.op === "LTE") numericValues.add(node.value + 1);
  }
  if (Array.isArray(node.values)) {
    for (const value of node.values) {
      if (typeof value === "number") numericValues.add(value);
    }
  }
  collectExpressionEvidence(node.left, fields, numericValues);
  collectExpressionEvidence(node.right, fields, numericValues);
  collectExpressionEvidence(node.child, fields, numericValues);
}

function stableTokens(value: unknown): string[] {
  return String(value ?? "")
    .toUpperCase()
    .split(/[^A-Z0-9]+/)
    .filter((token) => token.length >= 2);
}
