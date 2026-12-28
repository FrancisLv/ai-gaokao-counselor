<script setup lang="ts">
import type {
  ProbabilityBasis,
  RunView,
  StrategyTierBasis,
  StrategyTierGate,
} from "../api/types";
import HistoricalScope from "./HistoricalScope.vue";

type CandidateHistory = {
  year: number;
  minScore: number | null;
  minRank: number | null;
};

type CandidatePreview = {
  sectionKey: string;
  title: string;
  probability: string;
  planCount: string;
  estimationConfidence?: string;
  dataQualityRisks?: string[];
  probabilityAlgorithmVersion?: string;
  probabilityParameterVersion?: string;
  probabilityBasis?: ProbabilityBasis;
  strategyTierGate?: StrategyTierGate;
  strategyTierBasis?: StrategyTierBasis;
  history: CandidateHistory[];
};

type TierPreview = {
  tier: "冲" | "稳" | "保";
  label: string;
  className: string;
  total: number;
  schools: CandidatePreview[];
};

type FormalVersion = {
  runId: string;
  resultVersion?: string;
};

const props = defineProps<{
  reportRun: RunView;
  tierGroups: TierPreview[];
  formalVersions: FormalVersion[];
  suggestedFollowups?: string[];
}>();

const emit = defineEmits<{
  followUp: [text: string];
}>();

function availableHistoryYears(candidate: CandidatePreview): number {
  if (Array.isArray(candidate.probabilityBasis?.validYears)) {
    return candidate.probabilityBasis.validYears.length;
  }
  return candidate.history.filter(
    (history) => history.minScore !== null && history.minRank !== null,
  ).length;
}

function historyCompletenessLabel(candidate: CandidatePreview): string {
  const years = availableHistoryYears(candidate);
  if (years === 0) return "暂无有效历史，样本不足";
  if (years === 1) return "仅 1 年有效历史，样本有限";
  if (years === 2) return "2 年历史参考";
  return "已核验关键事实";
}

const dataQualityRiskLabels: Record<string, string> = {
  MISSING_HISTORY_YEARS: "缺失历史年份",
  LOW_MAPPING_CONFIDENCE: "跨年专业组映射置信度偏低",
  PLAN_NOTE_ANOMALY: "招生计划备注异常",
};

const gateReasonLabels: Record<string, string> = {
  INSUFFICIENT_HISTORY_YEARS: "有效历史年份不足",
  LOW_MAPPING_CONFIDENCE: "跨年专业组映射置信度不足",
};

function percentText(value: number | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "未记录";
  return `${Math.round(value * 100)}%`;
}

function fixedNumber(value: number | undefined): string {
  return typeof value === "number" && Number.isFinite(value)
    ? value.toFixed(2)
    : "未记录";
}

function yearListText(years: number[] | undefined): string {
  return Array.isArray(years) && years.length ? years.join("、") : "无";
}

function riskText(risks: string[] | undefined): string {
  if (!risks?.length) return "无";
  return risks.map((risk) => dataQualityRiskLabels[risk] ?? risk).join("、");
}

function gateReasonText(gate: StrategyTierGate | undefined): string {
  if (!gate) return "未记录";
  if (gate.blockingReasons?.length) {
    return gate.blockingReasons
      .map((reason) => gateReasonLabels[reason] ?? reason)
      .join("、");
  }
  if (gate.safeTierEligible === false) return "未通过";
  if (gate.safeTierEligible === true) return "通过";
  return "未记录";
}

function hasProbabilityBasisContent(
  basis: ProbabilityBasis | undefined,
): boolean {
  return Boolean(
    basis &&
      (basis.rawProbability !== undefined ||
        basis.years?.length ||
        basis.validYears !== undefined ||
        basis.missingYears !== undefined ||
        basis.windowYears !== undefined),
  );
}

function hasStrategyTierBasisContent(
  basis: StrategyTierBasis | undefined,
): boolean {
  return Boolean(
    basis &&
      (basis.strategyTier ||
        basis.historicalEstimationProbability !== undefined ||
        basis.estimationConfidence ||
        basis.thresholds ||
        basis.gate),
  );
}

function hasCandidateBasis(candidate: CandidatePreview): boolean {
  return Boolean(
    hasProbabilityBasisContent(candidate.probabilityBasis) ||
      hasStrategyTierBasisContent(candidate.strategyTierBasis) ||
      candidate.probabilityAlgorithmVersion ||
      candidate.probabilityParameterVersion ||
      candidateAlgorithmVersion(candidate) ||
      candidateParameterVersion(candidate) ||
      (Array.isArray(candidate.dataQualityRisks) &&
        candidate.dataQualityRisks.length > 0),
  );
}

function candidateAlgorithmVersion(candidate: CandidatePreview): string {
  return (
    candidate.probabilityAlgorithmVersion ||
    candidate.strategyTierBasis?.probabilityAlgorithmVersion ||
    props.reportRun.formalResult?.report.probabilityAlgorithmVersions?.join(
      "、",
    ) ||
    ""
  );
}

function candidateParameterVersion(candidate: CandidatePreview): string {
  return (
    candidate.probabilityParameterVersion ||
    candidate.strategyTierBasis?.probabilityParameterVersion ||
    props.reportRun.formalResult?.report.probabilityParameterVersions?.join(
      "、",
    ) ||
    ""
  );
}

function candidateRestrictionText(candidate: CandidatePreview): string {
  const reasons =
    candidate.strategyTierGate?.blockingReasons ??
    candidate.strategyTierBasis?.gate?.blockingReasons ??
    [];
  const restrictions: string[] = [];
  if (
    candidate.estimationConfidence === "低" ||
    reasons.includes("INSUFFICIENT_HISTORY_YEARS")
  ) {
    restrictions.push("仅 1 年有效历史，估计可信度低");
  }
  if (reasons.includes("LOW_MAPPING_CONFIDENCE")) {
    restrictions.push("跨年专业组映射置信度不足");
  }
  if (!restrictions.length) {
    if (candidate.estimationConfidence === "不可估计") {
      return "暂无有效历史年份，估计可信度不可估计。";
    }
    return "";
  }
  return `${restrictions.join("；")}，最高仅作为稳档参考。`;
}
</script>

<template>
  <div class="result-card">
    <div class="result-hero">
      <small>
        {{ reportRun.formalResult?.report.historicalDemo ? "历史参考报告（内部演示）" : "正式推荐报告" }} ·
        {{ reportRun.formalResult?.resultVersion }}
      </small>
      <h2>你的冲稳保方案已生成</h2>
      <p>报告已完成数据与规则校验。</p>
    </div>

    <HistoricalScope :demo="reportRun.formalResult?.report.historicalDemo" />

    <div class="tier-summary">
      <span
        v-for="group in tierGroups"
        :key="group.tier"
        :class="group.className"
      >
        <b>{{ group.tier }}</b>
        {{ group.total }}
      </span>
    </div>

    <section
      v-if="suggestedFollowups?.length"
      class="result-followups"
      aria-label="可以继续提问"
    >
      <strong>你可以继续问我</strong>
      <div class="result-followup-list">
        <button
          v-for="(followUp, index) in suggestedFollowups"
          :key="`${followUp}-${index}`"
          class="result-followup"
          type="button"
          @click="emit('followUp', followUp)"
        >
          {{ followUp }}
        </button>
      </div>
    </section>

    <div
      v-for="group in tierGroups"
      :key="group.tier"
      class="preview-tier"
    >
      <div class="preview-tier-heading">
        <div>
          <span class="tier" :class="group.className">{{ group.tier }}</span>
          <strong>{{ group.label }}</strong>
        </div>
        <a
          v-if="group.total"
          :href="`/reports/${encodeURIComponent(reportRun.runId)}?tier=${encodeURIComponent(group.tier)}#tier-${encodeURIComponent(group.tier)}`"
          target="_blank"
        >
          查看全部 {{ group.total }} 个 ↗
        </a>
      </div>
      <div v-if="group.schools.length" class="preview-list">
        <div
          v-for="candidate in group.schools"
          :key="candidate.sectionKey"
          class="preview-candidate"
        >
          <a
            class="preview-row preview-school-link"
            :href="`/school.html?run=${encodeURIComponent(reportRun.runId)}&section=${encodeURIComponent(candidate.sectionKey)}`"
            target="_blank"
          >
            <div>
              <strong>{{ candidate.title.replace(/^\d+\.\s*/, "") }}</strong>
              <small
                :class="{ 'history-limited': availableHistoryYears(candidate) < 2 }"
              >
                计划数 {{ candidate.planCount }} ·
                {{ historyCompletenessLabel(candidate) }}
              </small>
            </div>
            <div class="candidate-metrics">
              <div class="candidate-metric">
                <small>历史估计概率</small>
                <span class="probability">{{ candidate.probability }}%</span>
              </div>
              <div class="candidate-metric">
                <small>估计可信度</small>
                <span
                  class="confidence"
                  :class="{
                    low: candidate.estimationConfidence === '低',
                    unknown:
                      !candidate.estimationConfidence ||
                      candidate.estimationConfidence === '不可估计',
                  }"
                >
                  {{ candidate.estimationConfidence || "未记录" }}
                </span>
              </div>
            </div>
            <div v-if="candidate.history.length" class="preview-history">
              <span
                v-for="history in candidate.history"
                :key="history.year"
                :class="{
                  missing:
                    history.minScore === null || history.minRank === null,
                }"
              >
                <b>{{ history.year }}</b>
                {{
                  history.minScore !== null && history.minRank !== null
                    ? `最低分/最低位次 ${history.minScore}/${history.minRank}`
                    : "暂无数据"
                }}
              </span>
            </div>
          </a>
          <p
            v-if="candidateRestrictionText(candidate)"
            class="candidate-restriction"
          >
            {{ candidateRestrictionText(candidate) }}
          </p>
          <details
            v-if="hasCandidateBasis(candidate)"
            class="candidate-basis"
          >
            <summary>查看分档依据</summary>
            <div class="candidate-basis-grid">
              <section v-if="candidate.strategyTierBasis">
                <h4>分档依据</h4>
                <p>
                  策略分档：{{
                    candidate.strategyTierBasis.strategyTier || "未记录"
                  }}
                </p>
                <dl class="tier-thresholds">
                  <div>
                    <dt>冲档</dt>
                    <dd>
                      ≥
                      {{
                        percentText(
                          candidate.strategyTierBasis.thresholds?.rushMin,
                        )
                      }}
                    </dd>
                  </div>
                  <div>
                    <dt>稳档</dt>
                    <dd>
                      ≥
                      {{
                        percentText(
                          candidate.strategyTierBasis.thresholds?.stableMin,
                        )
                      }}
                    </dd>
                  </div>
                  <div>
                    <dt>保档</dt>
                    <dd>
                      ≥
                      {{
                        percentText(
                          candidate.strategyTierBasis.thresholds?.safeMin,
                        )
                      }}
                    </dd>
                  </div>
                </dl>
                <p
                  v-if="candidate.strategyTierBasis.gate"
                  class="basis-detail"
                >
                  分档门禁：
                  {{ gateReasonText(candidate.strategyTierBasis.gate) }}
                </p>
              </section>

              <section v-if="candidate.probabilityBasis">
                <h4>概率依据</h4>
                <p>
                  原始概率
                  {{
                    percentText(
                      candidate.probabilityBasis.rawProbability,
                    )
                  }}
                </p>
                <p>
                  有效历史年份：{{
                    yearListText(candidate.probabilityBasis.validYears)
                  }}
                </p>
                <p>
                  缺失历史年份：{{
                    yearListText(candidate.probabilityBasis.missingYears)
                  }}
                </p>
                <ul class="basis-year-list">
                  <li
                    v-for="(year, index) in candidate.probabilityBasis.years ?? []"
                    :key="year.year ?? index"
                  >
                    {{ year.year }} 年命中强度
                    {{ fixedNumber(year.hitStrength) }}、时效权重
                    {{ fixedNumber(year.timeWeight) }}
                    <template
                      v-if="
                        year.mappingConfidence !== undefined &&
                        year.mappingConfidence < 1
                      "
                    >
                      、映射置信度
                      {{ fixedNumber(year.mappingConfidence) }}
                    </template>
                  </li>
                </ul>
              </section>

              <section>
                <h4>数据质量风险</h4>
                <p>{{ riskText(candidate.dataQualityRisks) }}</p>
              </section>

              <section
                v-if="
                  candidateAlgorithmVersion(candidate) ||
                  candidateParameterVersion(candidate)
                "
              >
                <h4>算法版本</h4>
                <p v-if="candidateAlgorithmVersion(candidate)">
                  {{ candidateAlgorithmVersion(candidate) }}
                </p>
                <p v-if="candidateParameterVersion(candidate)">
                  参数版本：{{ candidateParameterVersion(candidate) }}
                </p>
              </section>
            </div>
          </details>
          <p v-else class="candidate-basis-missing">
            该报告未记录分档依据
          </p>
        </div>
      </div>
      <p v-else class="preview-empty">该梯度暂无正式候选。</p>
    </div>

    <div class="result-footer">
      <p>{{ reportRun.formalResult?.riskNotice }}</p>
      <a
        class="primary-button"
        :href="`/reports/${encodeURIComponent(reportRun.runId)}`"
        target="_blank"
      >
        查看完整推荐报告 ↗
      </a>
    </div>
    <div v-if="formalVersions.length > 1" class="result-versions">
      <strong>历史版本</strong>
      <a
        v-for="version in formalVersions"
        :key="version.runId"
        :class="{ current: version.runId === reportRun.runId }"
        :href="`/reports/${encodeURIComponent(version.runId)}`"
        target="_blank"
      >
        {{ version.resultVersion?.slice(0, 8) }}
      </a>
    </div>
  </div>
</template>

<style scoped>
.result-followups {
  margin: 14px 18px 0;
  padding: 12px 14px;
  border: 1px solid #dbe5f0;
  border-radius: 10px;
  background: #f8fbff;
}

.result-followups strong {
  display: block;
  margin-bottom: 8px;
  color: #315273;
  font-size: 13px;
}

.result-followup-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.result-followup {
  border: 1px solid #cbd8e8;
  border-radius: 999px;
  background: #fff;
  color: #315273;
  cursor: pointer;
  padding: 6px 11px;
  font-size: 12px;
  text-align: left;
}

.result-followup:hover {
  border-color: #8aafd6;
  background: #eef6ff;
}
</style>
