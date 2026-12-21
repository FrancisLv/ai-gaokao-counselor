import type { GlobalHealthPrerequisiteView } from "../api/types";
import { visibleGlobalHealthPolicyClauses } from "../globalHealthPolicy";
import { escapeHtml } from "./model";

export function renderBlockedGlobalHealthReport(
  health: GlobalHealthPrerequisiteView | null,
): string {
  const policy = health?.question?.policy ?? null;
  const policySection = policy
    ? `
      <section class="global-health-policy global-health-account-policy" aria-label="健康前置官方依据">
        <strong>${escapeHtml(policy.policyTitle)}</strong>
        <small>
          ${escapeHtml(policy.documentNumber)}
          ${
            policy.revisionLabel
              ? ` · ${escapeHtml(policy.revisionLabel)}`
              : ""
          }
        </small>
        <p>${escapeHtml(policy.clauseHeading)}</p>
        <details open>
          <summary>查看严重疾病范围与例外说明</summary>
          <ul class="global-health-clause-list" role="list">
            ${visibleGlobalHealthPolicyClauses(policy.clauses ?? [])
              .map(
                (clause) =>
                  `<li>${escapeHtml(clause.clauseText)}</li>`,
              )
              .join("")}
          </ul>
        </details>
        ${
          policy.officialUrl
            ? `<a href="${escapeHtml(policy.officialUrl)}" target="_blank" rel="noopener noreferrer">查看教育部政府门户网站原文</a>`
            : ""
        }
      </section>
    `
    : `
      <p class="muted">
        当前无法读取官方政策详情，请前往账户设置查看或纠正健康前置状态。
      </p>
    `;
  return `
    <section class="report-error global-health-history-blocked-card" role="status">
      <span class="empty-state-mark">健康</span>
      <span class="eyebrow">健康前置</span>
      <h1>历史推荐内容已隐藏</h1>
      <p>
        当前健康前置状态为“停止推荐”，已停止展示历史推荐报告。
        系统不会展示学校、专业、概率、排序或其他个性化内容。
      </p>
      <p>
        此限制不会删除后台审计数据，也不会改写历史已发布结果。
        确认自己不属于严重疾病范围后，可在账户设置纠正为“没有”，
        本报告会恢复原有查看行为。
      </p>
      <p class="global-health-boundary">
        该状态不是医学诊断，也不是学校层面的录取结论。具体体检结论请向学校招生办或医疗机构确认。
      </p>
      ${policySection}
      <div class="button-row">
        <a class="primary-button" href="/account.html#global-health">
          前往账户纠正健康前置状态
        </a>
        <a class="secondary-button" href="/">返回对话</a>
      </div>
    </section>
  `;
}
