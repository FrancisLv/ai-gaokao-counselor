<script setup lang="ts">
import { computed } from "vue";

import type {
  EligibilityResult,
  FormalQualificationResult,
  ReportExplanationAction,
} from "../api/types";

const props = defineProps<{
  result: EligibilityResult;
}>();

const emit = defineEmits<{
  action: [action: ReportExplanationAction];
}>();

const statusLabels: Record<string, string> = {
  PASS: "未发现硬性限制",
  PASS_PARTIAL: "部分专业不满足硬性要求",
  FAIL: "不满足硬性要求",
  UNKNOWN: "需要补充信息",
  UNAVAILABLE: "无法核验",
};

const qualificationResults = computed(
  () => props.result.qualificationResults ?? [],
);
const suggestedActions = computed(
  () => props.result.suggestedActions ?? [],
);
const boundaryVisible = computed(
  () =>
    !String(props.result.answer || "").includes(
      "最终以学校和招生考试机构审核为准",
    ),
);

function statusLabel(item: FormalQualificationResult): string {
  return statusLabels[String(item.status || "").toUpperCase()] ??
    "无法核验";
}

function candidateTitle(item: FormalQualificationResult): string {
  const school = String(item.universityName || "").trim();
  const code = String(item.universityCode || "").trim();
  const group = String(item.majorGroup || "").trim();
  const schoolLabel =
    school && code ? `${school}（${code}）` : school || code;
  const separator =
    schoolLabel && !schoolLabel.endsWith("）") ? " " : "";
  return (
    `${schoolLabel}${
      group ? `${separator}${group}专业组` : ""
    }`.trim() || "该专业组"
  );
}
</script>

<template>
  <section
    class="eligibility-result-card"
    :data-status="result.status"
  >
    <header class="eligibility-head">
      <span class="eyebrow">资格核验</span>
      <h3>
        {{
          result.status === "NO_FORMAL_REPORT"
            ? "本次未生成正式报告"
            : "资格核验结果"
        }}
      </h3>
    </header>

    <p v-if="result.answer" class="eligibility-summary">
      {{ result.answer }}
    </p>

    <div
      v-if="qualificationResults.length"
      class="eligibility-list"
    >
      <article
        v-for="item in qualificationResults"
        :key="`${item.universityCode}|${item.majorGroup}`"
        class="eligibility-item"
        :data-qualification-status="item.status"
      >
        <div class="eligibility-item-head">
          <strong>{{ candidateTitle(item) }}</strong>
          <span
            v-if="item.pendingTarget"
            class="candidate-kind pending"
          >
            非推荐候选
          </span>
          <span
            v-else-if="item.recommended"
            class="candidate-kind recommended"
          >
            推荐候选
          </span>
        </div>
        <p class="eligibility-status">{{ statusLabel(item) }}</p>
        <ul
          v-if="item.reasonDetails?.length"
          class="eligibility-reasons"
        >
          <li
            v-for="(detail, index) in item.reasonDetails"
            :key="`${detail}-${index}`"
          >
            {{ detail }}
          </li>
        </ul>
      </article>
    </div>

    <p v-if="boundaryVisible" class="eligibility-boundary">
      仅按当前填写信息核验，最终以学校和招生考试机构审核为准。
    </p>

    <div
      v-if="suggestedActions.length"
      class="eligibility-actions"
    >
      <button
        v-for="(action, index) in suggestedActions"
        :key="`${action.kind}-${action.label}-${index}`"
        type="button"
        @click="emit('action', action)"
      >
        {{ action.label }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.eligibility-result-card {
  border: 1px solid #d7e4f1;
  border-radius: 14px;
  background: #fff;
  padding: 16px 18px;
  color: #1f2a37;
}

.eligibility-head {
  margin-bottom: 10px;
}

.eyebrow {
  display: block;
  color: #60758d;
  font-size: 12px;
  letter-spacing: 0.04em;
}

.eligibility-head h3 {
  margin: 4px 0 0;
  font-size: 17px;
}

.eligibility-summary {
  margin: 0 0 12px;
  line-height: 1.65;
  white-space: pre-line;
}

.eligibility-list {
  display: grid;
  gap: 10px;
}

.eligibility-item {
  border: 1px solid #e3ebf4;
  border-radius: 10px;
  background: #f8fbff;
  padding: 11px 12px;
}

.eligibility-item-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.candidate-kind {
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 600;
}

.candidate-kind.pending {
  background: #fff2d8;
  color: #7b5310;
}

.candidate-kind.recommended {
  background: #e6f3eb;
  color: #276043;
}

.eligibility-status {
  margin: 7px 0 0;
  color: #244e78;
  font-weight: 600;
}

.eligibility-reasons {
  margin: 6px 0 0;
  padding-left: 18px;
  color: #52677f;
  line-height: 1.55;
}

.eligibility-boundary {
  margin: 12px 0 0;
  color: #60758d;
  font-size: 12px;
  line-height: 1.55;
}

.eligibility-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.eligibility-actions button {
  border: 1px solid #bdd0e5;
  border-radius: 999px;
  background: #fff;
  padding: 6px 11px;
  color: #264968;
  cursor: pointer;
}
</style>
