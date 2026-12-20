import type { AdminCharterRuleSetRuleView } from "../api/types";

export interface RuleSetRuleDisplayGroup {
  key: string;
  templateID: string;
  category: string;
  batch: string;
  representative: AdminCharterRuleSetRuleView;
  bindings: AdminCharterRuleSetRuleView[];
}

export interface EnrollmentPlanCheckContext {
  ruleSetID: string;
  applicationYear: number;
  province: string;
  universityName: string;
}

export interface EnrollmentPlanCheckScope {
  majorGroup?: string;
  programType?: string;
}

function majorGroupOf(rule: AdminCharterRuleSetRuleView): string {
  return (
    rule.matched_offers[0]?.major_group ??
    rule.major_groups[0]?.major_group ??
    ""
  );
}

function sourceGroupKey(rule: AdminCharterRuleSetRuleView): string {
  return [
    rule.template_id || rule.rule_key,
    rule.category,
    rule.batch,
    rule.source_chunk_id,
    rule.source_sha256,
  ].join("\u0000");
}

export function groupRuleSetRules(
  rules: AdminCharterRuleSetRuleView[],
): RuleSetRuleDisplayGroup[] {
  const grouped = new Map<string, RuleSetRuleDisplayGroup>();
  for (const rule of rules) {
    const key = sourceGroupKey(rule);
    const existing = grouped.get(key);
    if (existing) {
      existing.bindings.push(rule);
      continue;
    }
    grouped.set(key, {
      key,
      templateID: rule.template_id || rule.rule_key,
      category: rule.category,
      batch: rule.batch,
      representative: rule,
      bindings: [rule],
    });
  }
  return Array.from(grouped.values()).map((group) => ({
    ...group,
    bindings: [...group.bindings].sort((left, right) => {
      const groupOrder = majorGroupOf(left).localeCompare(
        majorGroupOf(right),
        "zh-CN",
      );
      return groupOrder || left.rule_id.localeCompare(right.rule_id);
    }),
  }));
}

export function enrollmentPlanCheckPath(
  rule: AdminCharterRuleSetRuleView,
  context: EnrollmentPlanCheckContext,
  scope: EnrollmentPlanCheckScope = {},
): string {
  const ruleSetID = context.ruleSetID.trim();
  const templateID = rule.template_id?.trim() ?? "";
  if (!ruleSetID || !templateID) return "";
  const query = new URLSearchParams({
    rule_set_id: ruleSetID,
    template_id: templateID,
    application_year: String(context.applicationYear || ""),
    province: context.province,
    university_name: context.universityName,
    category: rule.category,
    batch: rule.batch,
  });
  const majorGroup = scope.majorGroup?.trim() ?? "";
  if (majorGroup) query.set("major_group", majorGroup);
  const programType = scope.programType?.trim() ?? "";
  if (programType) query.set("plan_program_type", programType);
  return `/admin/enrollment-plans.html?${query}`;
}
