import type {
  ReportEligibilityAdvisory,
  ReportMajor,
} from "../api/types";
import { escapeHtml, visibleMajorAdvisories } from "./model";

type MajorAdvisoryPresentation = {
  baseLabel: string;
  badgeLabel: string;
  matched: boolean;
  rules: string[];
};

function ensureSentence(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return "";
  return /[。！？.!?]$/u.test(trimmed) ? trimmed : `${trimmed}。`;
}

export function conciseAdvisoryRule(conditionText: string): string {
  const normalized = conditionText.replace(/\s+/gu, " ").trim();
  if (!normalized) return "";

  const scopedMajors = normalized.match(
    /^(.+?)(谨慎填报|谨慎报考|慎重报考)的专业[：:][\s\S]+$/u,
  );
  if (scopedMajors) {
    return ensureSentence(`${scopedMajors[1]}${scopedMajors[2]}`);
  }

  const unsuitable = normalized.indexOf("不宜就读");
  if (unsuitable > 0) {
    return ensureSentence(
      `${normalized.slice(0, unsuitable + "不宜就读".length)}本专业`,
    );
  }

  return ensureSentence(normalized);
}

export function uniqueMajorAdvisories(
  major: Pick<ReportMajor, "advisories">,
): ReportEligibilityAdvisory[] {
  const seen = new Set<string>();
  return visibleMajorAdvisories(major).filter((advisory) => {
    const key = conciseAdvisoryRule(advisory.conditionText);
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

export function majorAdvisoryPresentation(
  advisories: ReportEligibilityAdvisory[],
): MajorAdvisoryPresentation {
  const kinds = [
    ...new Set(
      advisories.map((advisory) => advisory.kind.trim().toUpperCase()),
    ),
  ];
  let baseLabel = "填报提醒";
  if (kinds.length === 1 && kinds[0] === "HEALTH") {
    baseLabel = "体检提醒";
  } else if (kinds.length === 1 && kinds[0] === "LANGUAGE") {
    baseLabel = "语种提醒";
  }
  return {
    baseLabel,
    badgeLabel:
      advisories.length > 1
        ? `${baseLabel} ×${advisories.length}`
        : baseLabel,
    matched: advisories.some(
      (advisory) => advisory.displayState === "MATCHED",
    ),
    rules: advisories.map((advisory) =>
      conciseAdvisoryRule(advisory.conditionText),
    ),
  };
}

export function renderMajorAdvisoryIndicator(
  major: Pick<ReportMajor, "advisories">,
): string {
  const advisories = uniqueMajorAdvisories(major);
  if (!advisories.length) return "";
  const presentation = majorAdvisoryPresentation(advisories);
  const accessibleLabel = [
    presentation.badgeLabel,
    ...(presentation.matched ? ["与你的信息相关"] : []),
    ...presentation.rules.map((rule) =>
      rule.replace(/[。！？.!?]+$/u, ""),
    ),
  ].join("。");
  const title =
    presentation.rules.length > 1
      ? `${presentation.baseLabel} · ${presentation.rules.length} 条规则`
      : presentation.baseLabel;
  return `<span class="major-advisory-anchor">
    <button
      type="button"
      class="major-advisory-trigger${presentation.matched ? " is-matched" : ""}"
      data-advisory-trigger
      aria-expanded="false"
      aria-controls="report-advisory-tooltip"
      aria-label="${escapeHtml(accessibleLabel)}"
    >
      <span class="major-advisory-icon" aria-hidden="true">!</span>
      <span>${escapeHtml(presentation.badgeLabel)}</span>
    </button>
    <span class="major-advisory-source" hidden>
      <strong class="major-advisory-tooltip-title">${escapeHtml(title)}</strong>
      ${
        presentation.matched
          ? '<span class="major-advisory-match">与你的信息相关</span>'
          : ""
      }
      <ul class="major-advisory-rule-list">
        ${presentation.rules
          .map((rule) => `<li>${escapeHtml(rule)}</li>`)
          .join("")}
      </ul>
    </span>
  </span>`;
}
