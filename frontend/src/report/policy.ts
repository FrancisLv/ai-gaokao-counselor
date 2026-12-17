import type {
  ReportEligibilityAdvisory,
  ReportPolicyReference,
} from "../api/types";
import { escapeHtml } from "./model";

export interface PolicyReferenceLink {
  href: string;
  notice: string;
}

const unavailableNotice =
  "官方链接暂时不可用，以下内容来自审核时保存的正文快照。";

function isHTTPS(value: string): boolean {
  try {
    return new URL(value).protocol === "https:";
  } catch {
    return false;
  }
}

function isHTTP(value: string): boolean {
  try {
    return ["http:", "https:"].includes(new URL(value).protocol);
  } catch {
    return false;
  }
}

export function policyReferenceLink(
  reference: ReportPolicyReference,
): PolicyReferenceLink {
  if (
    reference.linkState !== "UNAVAILABLE" &&
    isHTTP(reference.officialUrl)
  ) {
    return { href: reference.officialUrl, notice: "" };
  }
  if (
    reference.linkState !== "UNAVAILABLE" &&
    isHTTPS(reference.officialViewUrl)
  ) {
    return { href: reference.officialViewUrl, notice: "" };
  }
  if (
    reference.linkState !== "UNAVAILABLE" &&
    isHTTPS(reference.backupUrl)
  ) {
    return {
      href: reference.backupUrl,
      notice:
        "主链接暂时不可用，已切换到官方备份；以下正文仍来自审核时保存的完整快照。",
    };
  }
  return { href: "", notice: unavailableNotice };
}

function authorityLabel(value: string): string {
  try {
    const host = new URL(value).hostname;
    if (host === "www.moe.gov.cn" || host === "moe.gov.cn") {
      return "教育部政府门户网站";
    }
    if (host.endsWith("chsi.com.cn")) return "学信网";
    if (host.endsWith("sceea.cn")) return "省级教育考试院";
    return host;
  } catch {
    return "官方来源";
  }
}

function disclosureLabel(reference: ReportPolicyReference): string {
  return reference.policyIdentityId ===
      "national_physical_exam_guidance_2003" &&
    reference.clausePath === "article-1"
    ? "查看六大类疾病范围"
    : "查看政策条款";
}

function renderPolicyBody(
  reference: ReportPolicyReference,
  mode: "screen" | "print",
): string {
  const link = policyReferenceLink(reference);
  const linkAction = link.href
    ? `<a class="policy-official-link" href="${escapeHtml(link.href)}" target="_blank" rel="noopener noreferrer">查看官方全文</a>`
    : "";
  const linkNotice = link.notice
    ? `<p class="policy-link-notice">${escapeHtml(link.notice)}</p>`
    : "";
  const title = mode === "print" ? "<strong>政策依据</strong>" : "";
  return `
    <div class="policy-reference-body">
      ${title}
      <p class="policy-reference-title">
        ${escapeHtml(reference.policyTitle)}
        <span>${escapeHtml(reference.documentNumber)}</span>
      </p>
      <p>
        发布机关：${escapeHtml(reference.issuers.join("、"))}
        · 条款：${escapeHtml(reference.clauseHeading || reference.clausePath)}
      </p>
      <p class="policy-clause-label">条款原文（含例外情形）</p>
      <p class="policy-clause-text">${escapeHtml(reference.clauseText)}</p>
      <p class="policy-authority-source">
        权威来源：${escapeHtml(authorityLabel(reference.officialUrl))}
        <span>${escapeHtml(reference.officialUrl)}</span>
      </p>
      <div class="policy-reference-actions">
        ${linkAction}
        ${linkNotice}
      </div>
      <p class="policy-reference-note">
        以上是学校提醒引用的国家政策背景，不表示系统判定你不符合资格；
        最终以体检结论和学校审核为准。
      </p>
    </div>
  `;
}

export function renderPolicyReferences(
  references: ReportPolicyReference[],
  mode: "screen" | "print",
): string {
  const unique = references.filter(
    (reference, index) =>
      references.findIndex(
        (candidate) =>
          candidate.policyReferenceId === reference.policyReferenceId,
      ) === index,
  );
  if (!unique.length) return "";
  if (mode === "print") {
    return unique
      .map(
        (reference) =>
          `<div class="print-policy-reference">${renderPolicyBody(reference, mode)}</div>`,
      )
      .join("");
  }
  return unique
    .map(
      (reference) => `
        <details class="school-policy-reference">
          <summary>${disclosureLabel(reference)}</summary>
          ${renderPolicyBody(reference, mode)}
        </details>
      `,
    )
    .join("");
}

export function renderDraftAdvisoryEntry(
  schoolAdvisories: ReportEligibilityAdvisory[],
): string {
  if (!schoolAdvisories.length) return "";
  return `
    <a class="draft-advisory-entry" href="#advisories">
      <span>
        <strong>本报告有 ${schoolAdvisories.length} 条全校填报提醒</strong>
        <small>请核对学校招生章程中的身体条件与资格提醒。</small>
      </span>
      <span>查看填报提醒</span>
    </a>
  `;
}

export function renderPrintAdvisories(
  schoolAdvisories: ReportEligibilityAdvisory[],
): string {
  if (!schoolAdvisories.length) return "";
  const policyReferences = schoolAdvisories.flatMap(
    (advisory) => advisory.policyReferences ?? [],
  );
  return `
    <section class="print-school-advisories">
      <h3>填报提醒</h3>
      <p class="print-advisory-disclaimer">
        以下是学校招生章程中的提醒，不表示系统判定你不符合资格。
      </p>
      ${schoolAdvisories
        .map(
          (advisory) => `
            <p>
              <strong>${escapeHtml(advisory.label)}</strong>：
              ${escapeHtml(advisory.conditionText)}，
              ${escapeHtml(advisory.message)}
            </p>
          `,
        )
        .join("")}
      ${renderPolicyReferences(policyReferences, "print")}
    </section>
  `;
}
