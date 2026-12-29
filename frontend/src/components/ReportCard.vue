<script setup lang="ts">
import { computed } from "vue";

import type {
  FormalQualificationResult,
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

const qualificationStatusLabels: Record<string, string> = {
  PASS: "未发现硬性限制",
  PASS_PARTIAL: "部分专业不满足硬性要求",
  FAIL: "不满足硬性要求",
  UNKNOWN: "需要补充信息",
  UNAVAILABLE: "无法核验",
};

const pendingQualifications = computed<FormalQualificationResult[]>(() => {
  const section =
    props.reportRun.formalResult?.report.sections.find(
      (item) => item.sectionKey === "qualification",
    );
  return (section?.qualificationResults ?? []).filter(
    (item) => item.pendingTarget,
  );
});

function qualificationStatusLabel(
  item: FormalQualificationResult,
): string {
  return qualificationStatusLabels[
    String(item.status || "").toUpperCase()
  ] ?? "无法核验";
}

function qualificationHref(
  item: FormalQualificationResult,
): string {
  const runId = props.reportRun.runId;
  const qualification = encodeURIComponent(
    `${item.universityCode}|${item.majorGroup}`,
  );
  return `/reports/${encodeURIComponent(runId)}?qualification=${qualification}#qualification`;
}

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
      v-if="pendingQualifications.length"
      class="result-qualification"
      aria-label="待核验专业组资格结果"
    >
      <div class="result-qualification-head">
        <strong>资格核验</strong>
        <a
          :href="`/reports/${encodeURIComponent(reportRun.runId)}#qualification`"
          target="_blank"
        >
          查看完整报告中的资格核验 ↗
        </a>
      </div>
      <div
        v-for="item in pendingQualifications"
        :key="`${item.universityCode}|${item.majorGroup}`"
        class="result-qualification-item"
      >
        <div>
          <span class="pending-target-badge">待核验专业组 · 非推荐候选</span>
          <a :href="qualificationHref(item)" target="_blank">
            <strong>
              {{ item.universityName }} {{ item.majorGroup }}专业组
            </strong>
          </a>
        </div>
        <span
          class="qualification-status"
          :data-status="item.status"
        >
          {{ qualificationStatusLabel(item) }}
        </span>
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
  </div>
</template>

<style scoped>
.result-qualification {
  margin: 14px 18px 0;
  border: 1px solid #dbe5f0;
  border-radius: 10px;
  background: #f8fbff;
  padding: 12px 14px;
}

.result-qualification-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 9px;
  color: #315273;
  font-size: 13px;
}

.result-qualification-head a {
  color: #315273;
  font-size: 12px;
}

.result-qualification-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-top: 1px solid #e2ebf4;
  padding: 9px 0;
}

.result-qualification-item:first-of-type {
  border-top: 0;
  padding-top: 0;
}

.result-qualification-item > div {
  display: grid;
  gap: 4px;
}

.result-qualification-item a {
  color: #1f3f5f;
}

.pending-target-badge {
  width: fit-content;
  border-radius: 999px;
  background: #fff2d8;
  padding: 2px 8px;
  color: #7b5310;
  font-size: 11px;
  font-weight: 600;
}

.qualification-status {
  flex: 0 0 auto;
  color: #244e78;
  font-size: 12px;
  font-weight: 600;
}

.result-followups {
  margin: 14px 18px 18px;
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
