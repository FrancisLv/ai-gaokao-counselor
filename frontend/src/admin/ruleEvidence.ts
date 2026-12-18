export interface RuleEvidenceSegment {
  text: string;
  highlighted: boolean;
}

export interface ServerRuleEvidenceSpan {
  start: number;
  end: number;
}

type UnknownRecord = Record<string, unknown>;

const evidenceSentencePattern = /[^。；;！？!?\n]+[。；;！？!?]?/g;
const evidenceClausePattern = /[^，,。；;！？!?\n]+[，,。；;！？!?]?/g;

const fieldKeywords: Record<string, string[]> = {
  "single_subject_scores.语文": ["语文"],
  "single_subject_scores.数学": ["数学"],
  "single_subject_scores.外语": [
    "外语",
    "日语",
    "俄语",
    "德语",
    "法语",
    "西班牙语",
  ],
  "single_subject_scores.英语": ["英语"],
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
  SUBJECT_REQUIREMENT: ["选科", "首选科目", "再选科目", "科目要求"],
  SINGLE_SUBJECT_MIN: ["单科"],
  PHYSICAL_RESTRICTION: [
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
  OTHER_HARD: [],
};

const actionPattern =
  /不得|不予|不能|限报|仅招|只招|须|应当|要求|不低于|不高于|达到|低于|高于/;
const scopeConditionPattern = /报考|仅限|只限|限报|限定|面向|适用于|招收|招生/;

export function evidenceTextSegments(
  sourceText: string,
  spans: ServerRuleEvidenceSpan[],
): RuleEvidenceSegment[] {
  const characters = Array.from(sourceText);
  const ranges = spans
    .filter(
      (span) =>
        Number.isInteger(span.start) &&
        Number.isInteger(span.end) &&
        span.start >= 0 &&
        span.end > span.start &&
        span.end <= characters.length,
    )
    .map((span) => ({ start: span.start, end: span.end }))
    .sort((left, right) => left.start - right.start || left.end - right.end);
  if (!ranges.length) {
    return [{ text: sourceText, highlighted: false }];
  }
  const merged: Array<{ start: number; end: number }> = [];
  for (const range of ranges) {
    const previous = merged.at(-1);
    if (previous && range.start <= previous.end) {
      previous.end = Math.max(previous.end, range.end);
    } else {
      merged.push({ ...range });
    }
  }
  const segments: RuleEvidenceSegment[] = [];
  let cursor = 0;
  for (const range of merged) {
    if (cursor < range.start) {
      segments.push({
        text: characters.slice(cursor, range.start).join(""),
        highlighted: false,
      });
    }
    segments.push({
      text: characters.slice(range.start, range.end).join(""),
      highlighted: true,
    });
    cursor = range.end;
  }
  if (cursor < characters.length) {
    segments.push({
      text: characters.slice(cursor).join(""),
      highlighted: false,
    });
  }
  return segments;
}

export function highlightRuleEvidence(
  sourceText: string,
  normalizedRuleJson: string,
  scopeContext?: {
    selectedMajorName?: string;
    majors?: Array<{ majorCode: string; majorName: string }>;
  },
): RuleEvidenceSegment[] {
  const whitespaceNormalized = sourceText.replace(/\r\n?/g, "\n");
  const evidenceSentences = (
    whitespaceNormalized.match(evidenceSentencePattern) ??
    [whitespaceNormalized]
  )
    .map((text) => text.trim())
    .filter(Boolean);
  if (!evidenceSentences.length) return [];

  const rule = parseRule(normalizedRuleJson);
  if (!rule) {
    return evidenceSentences.map((text) => ({
      text,
      highlighted: false,
    }));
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
  const ruleTypeTokens = new Set<string>();
  for (const keyword of ruleTypeKeywords[String(rule.rule_type ?? "")] ?? []) {
    ruleTypeTokens.add(keyword);
  }
  const scopeTokens = new Set<string>();
  for (const name of scopeSpecificMajorNames(scopeContext)) {
    if (name.length >= 2) scopeTokens.add(name);
  }
  const strongTokens = new Set([
    ...fieldTokens,
    ...ruleTypeTokens,
    ...scopeTokens,
  ]);

  const result: RuleEvidenceSegment[] = [];
  for (const sentence of evidenceSentences) {
    if (
      isRuleSectionHeading(sentence) &&
      [...strongTokens].some((token) => sentence.includes(token))
    ) {
      result.push({ text: sentence, highlighted: true });
      continue;
    }
    const clauses = (
      sentence.match(evidenceClausePattern) ?? [sentence]
    )
      .map((text) => text.trim())
      .filter(Boolean);
    const highlighted = clauses.map((text) =>
      isStrongEvidenceClause(
        text,
        fieldTokens,
        ruleTypeTokens,
        scopeTokens,
        numericValues,
      ),
    );
    if (highlighted.some(Boolean) && isProfessionalListSentence(sentence)) {
      result.push({ text: sentence, highlighted: true });
      continue;
    }
    clauses.forEach((text, index) => {
      result.push({ text, highlighted: highlighted[index] });
    });
  }
  return result;
}

function isRuleSectionHeading(sentence: string): boolean {
  return (
    /^第[一二三四五六七八九十百千0-9]+条(?:\s|$)/.test(sentence) ||
    /^[一二三四五六七八九十]+、\s*/.test(sentence)
  );
}

function isStrongEvidenceClause(
  text: string,
  fieldTokens: Set<string>,
  ruleTypeTokens: Set<string>,
  scopeTokens: Set<string>,
  numericValues: Set<number>,
): boolean {
  const fieldMatches = [...fieldTokens].filter((token) =>
    text.includes(token),
  ).length;
  const ruleTypeMatches = [...ruleTypeTokens].filter((token) =>
    text.includes(token),
  ).length;
  const scopeMatches = [...scopeTokens].filter((token) =>
    text.includes(token),
  ).length;
  const numberMatches = [...numericValues].filter((value) =>
    text.includes(String(value)),
  ).length;
  const hasAction = actionPattern.test(text);
  const hasScopeCondition =
    scopeMatches > 0 && scopeConditionPattern.test(text);
  const hasScopedRestriction = scopeMatches > 0 && hasAction;
  const hasConstraintEvidence =
    (fieldMatches > 0 || ruleTypeMatches > 0) &&
    (hasAction || numberMatches > 0) &&
    (numericValues.size === 0 || numberMatches > 0);
  return (
    hasScopeCondition ||
    hasScopedRestriction ||
    hasConstraintEvidence
  );
}

function isProfessionalListSentence(sentence: string): boolean {
  if (!sentence.includes("专业") || !sentence.includes("、")) {
    return false;
  }
  return (
    sentence.includes("专业：") ||
    sentence.includes("专业:") ||
    sentence.includes("专业，") ||
    sentence.includes("专业,") ||
    sentence.includes("包括") ||
    sentence.includes("等专业")
  );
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

function scopeSpecificMajorNames(
  scopeContext:
    | {
        selectedMajorName?: string;
        majors?: Array<{ majorCode: string; majorName: string }>;
      }
    | undefined,
): string[] {
  if (!scopeContext) return [];
  const selected = (scopeContext.selectedMajorName ?? "")
    .split(/[、,，]/)
    .map((value) => value.trim())
    .filter(Boolean);
  if (selected.length > 0) return selected;
  return [];
}
