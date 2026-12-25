<script setup lang="ts">
import { computed } from "vue";

import type {
  ReportExplanation,
  ReportExplanationAction,
  ReportExplanationBlock,
  ReportExplanationStatus,
} from "../api/types";

const props = defineProps<{
  explanation: ReportExplanation;
}>();

const emit = defineEmits<{
  followUp: [text: string];
  action: [action: ReportExplanationAction];
}>();

const statusLabels: Record<ReportExplanationStatus, string> = {
  ANSWERED: "报告解释",
  INSUFFICIENT_EVIDENCE: "证据不足",
  CLARIFICATION_REQUIRED: "需要澄清",
  DECLINED: "暂不回答",
};

const statusLabel = computed(
  () => statusLabels[props.explanation.status] ?? "报告解释",
);
const citations = computed(() => props.explanation.citations ?? []);
const suggestedFollowups = computed(
  () => props.explanation.suggestedFollowups ?? [],
);
const suggestedActions = computed(
  () => props.explanation.suggestedActions ?? [],
);

const disclaimerMarkers = ["不保证录取", "不构成录取保证"];

function normalizeExplanationText(text: string | undefined): string {
  return String(text ?? "")
    .trim()
    .replace(/[ \t]+/gu, " ")
    .replace(/(策略分档：)\s*(?:策略分档：\s*)+/gu, "$1")
    .replace(/(录取概率约)\s*(?:录取概率约\s*)+/gu, "$1")
    .replace(/(历史估计概率)\s*(?:历史估计概率\s*)+/gu, "$1");
}

function compactText(text: string): string {
  return text.replace(/[\s，。；：,.!?！？、]/gu, "");
}

function hasDisclaimer(text: string): boolean {
  return disclaimerMarkers.some((marker) => text.includes(marker));
}

const blocks = computed<ReportExplanationBlock[]>(() => {
  const rendered: ReportExplanationBlock[] = [];
  const seen = new Set<string>();
  for (const block of props.explanation.blocks ?? []) {
    const text = normalizeExplanationText(block.text);
    const key = compactText(text);
    if (!text || seen.has(key)) continue;
    seen.add(key);
    rendered.push({ ...block, text });
  }
  if (!rendered.length) {
    const answer = normalizeExplanationText(props.explanation.answer);
    if (answer) {
      rendered.push({
        kind: "SUMMARY",
        text: answer,
        factRefs: [],
        evidenceIds: [],
      });
    }
  }
  return rendered;
});

const limitations = computed(() => {
  const visible: string[] = [];
  const seen = new Set<string>();
  const renderedBlocks = blocks.value.map((block) => block.text);
  const blockHasDisclaimer = renderedBlocks.some(hasDisclaimer);
  for (const rawLimitation of props.explanation.limitations ?? []) {
    const text = normalizeExplanationText(rawLimitation);
    const key = compactText(text);
    if (!text || seen.has(key)) continue;
    if (
      renderedBlocks.some((block) =>
        compactText(block).includes(key),
      )
    ) {
      continue;
    }
    if (blockHasDisclaimer && hasDisclaimer(text)) {
      continue;
    }
    seen.add(key);
    visible.push(text);
  }
  return visible;
});

function blockLabel(kind: ReportExplanationBlock["kind"]): string {
  switch (kind) {
    case "REASON":
      return "依据";
    case "FACT":
      return "事实";
    case "LIMITATION":
      return "限制";
    default:
      return "说明";
  }
}
</script>

<template>
  <section
    class="report-explanation-card"
    :data-status="explanation.status"
  >
    <header class="explanation-head">
      <div>
        <span class="eyebrow">报告解释</span>
        <h3>{{ statusLabel }}</h3>
      </div>
      <span
        v-if="explanation.degraded"
        class="degraded-badge"
      >
        已降级
      </span>
    </header>

    <p
      v-if="explanation.degraded"
      class="degradation-note"
      role="status"
    >
      本次回答使用安全降级内容。
      <span v-if="explanation.degradationReason">
        原因：{{ explanation.degradationReason }}
      </span>
    </p>

    <div class="explanation-blocks">
      <template
        v-for="(block, index) in blocks"
        :key="`${block.kind}-${index}`"
      >
        <p
          v-if="block.kind === 'SUMMARY'"
          class="explanation-summary"
        >
          {{ block.text }}
        </p>
        <article
          v-else
          class="explanation-block"
        >
          <span class="block-kind">{{ blockLabel(block.kind) }}</span>
          <p>{{ block.text }}</p>
        </article>
      </template>
    </div>

    <section
      v-if="limitations.length"
      class="explanation-limitations"
    >
      <h4>限制与风险</h4>
      <ul>
        <li
          v-for="(limitation, index) in limitations"
          :key="`${limitation}-${index}`"
        >
          {{ limitation }}
        </li>
      </ul>
    </section>

    <section
      v-if="citations.length"
      class="explanation-evidence"
    >
      <h4>证据来源</h4>
      <details
        v-for="citation in citations"
        :key="citation.evidenceId"
        class="evidence-card"
      >
        <summary>{{ citation.label || "查看证据" }}</summary>
        <dl>
          <template
            v-if="
              citation.applicableCandidateLabels &&
              citation.applicableCandidateLabels.length
            "
          >
            <dt>适用候选</dt>
            <dd>
              {{ citation.applicableCandidateLabels.join("、") }}
            </dd>
          </template>
          <template v-if="citation.sectionPath">
            <dt>定位</dt>
            <dd>{{ citation.sectionPath }}</dd>
          </template>
          <template v-if="citation.releaseId">
            <dt>release</dt>
            <dd>{{ citation.releaseId }}</dd>
          </template>
        </dl>
        <p
          v-if="citation.excerpt"
          class="evidence-excerpt"
        >
          {{ citation.excerpt }}
        </p>
      </details>
    </section>

    <div
      v-if="suggestedFollowups.length || suggestedActions.length"
      class="explanation-next"
    >
      <button
        v-for="(followUp, index) in suggestedFollowups"
        :key="`${followUp}-${index}`"
        class="explanation-followup"
        type="button"
        @click="emit('followUp', followUp)"
      >
        {{ followUp }}
      </button>
      <button
        v-for="(action, index) in suggestedActions"
        :key="`${action.kind}-${action.label}-${index}`"
        class="explanation-action"
        type="button"
        @click="emit('action', action)"
      >
        {{ action.label }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.report-explanation-card {
  border: 1px solid #dbe5f0;
  border-radius: 14px;
  background: #f8fbff;
  padding: 16px 18px;
  color: #1f2a37;
}

.explanation-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.eyebrow {
  display: block;
  color: #60758d;
  font-size: 12px;
  letter-spacing: 0.04em;
}

.explanation-head h3 {
  margin: 4px 0 10px;
  font-size: 17px;
}

.degraded-badge {
  border-radius: 999px;
  background: #fff2cc;
  color: #805b00;
  padding: 3px 10px;
  font-size: 12px;
  font-weight: 600;
}

.degradation-note {
  margin: 0 0 12px;
  border-radius: 8px;
  background: #fff8e1;
  padding: 8px 10px;
  color: #805b00;
  font-size: 13px;
}

.explanation-summary {
  margin: 0 0 10px;
  line-height: 1.65;
}

.explanation-block {
  margin: 8px 0;
  border-left: 3px solid #9eb9d8;
  padding: 2px 0 2px 12px;
}

.explanation-block p {
  margin: 3px 0 0;
  line-height: 1.6;
}

.block-kind {
  color: #60758d;
  font-size: 12px;
  font-weight: 600;
}

.explanation-limitations,
.explanation-evidence {
  margin-top: 14px;
}

.explanation-limitations h4,
.explanation-evidence h4 {
  margin: 0 0 7px;
  font-size: 13px;
  color: #52677f;
}

.explanation-limitations ul {
  margin: 0;
  padding-left: 20px;
  color: #6b4e16;
  line-height: 1.55;
}

.evidence-card {
  margin: 6px 0;
  border: 1px solid #d8e2ee;
  border-radius: 8px;
  background: #fff;
  padding: 8px 10px;
}

.evidence-card summary {
  cursor: pointer;
  color: #315273;
  font-weight: 600;
}

.evidence-card dl {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 4px 10px;
  margin: 10px 0 0;
  font-size: 12px;
}

.evidence-card dt {
  color: #718096;
}

.evidence-card dd {
  margin: 0;
  overflow-wrap: anywhere;
}

.evidence-excerpt {
  margin: 8px 0 0;
  color: #334155;
  font-size: 13px;
  line-height: 1.55;
}

.explanation-next {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}

.explanation-followup,
.explanation-action {
  border: 1px solid #cbd8e8;
  border-radius: 999px;
  background: #fff;
  color: #315273;
  cursor: pointer;
  padding: 6px 11px;
  font-size: 12px;
}

.explanation-action {
  border-color: #95b2d2;
  background: #eaf3fc;
}
</style>
