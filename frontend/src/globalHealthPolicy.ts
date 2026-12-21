import type { GlobalHealthPolicyClauseView } from "./api/types";

function normalizedClauseText(value: string): string {
  return value.replace(/\s+/g, "");
}

export function visibleGlobalHealthPolicyClauses(
  clauses: GlobalHealthPolicyClauseView[],
): GlobalHealthPolicyClauseView[] {
  return clauses.filter((clause) => {
    const childText = normalizedClauseText(clause.clauseText);
    if (!childText) return true;
    return !clauses.some(
      (parent) =>
        parent.clausePath !== clause.clausePath &&
        clause.clausePath.startsWith(`${parent.clausePath}/`) &&
        normalizedClauseText(parent.clauseText).includes(childText),
    );
  });
}
