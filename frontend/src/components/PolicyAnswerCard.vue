<script setup lang="ts">
import { computed } from "vue";

import type {
  PolicyAnswer,
  PolicyAnswerAction,
  PolicyAnswerBlock,
} from "../api/types";

const props = defineProps<{
  policyAnswer: PolicyAnswer;
}>();

const emit = defineEmits<{
  followUp: [text: string];
  action: [action: PolicyAnswerAction];
}>();

const statusLabels: Record<string, string> = {
  ANSWERED: "招生章程回答",
  PARTIAL_ANSWERED: "招生章程回答",
  INSUFFICIENT_EVIDENCE: "暂无法确认",
  HANDOFF_REQUIRED: "需要确认后续操作",
  OUT_OF_SCOPE: "超出当前范围",
  REFUSED: "暂不回答",
  FAILED: "暂无法回答",
};

const blockLabels: Record<PolicyAnswerBlock["kind"], string> = {
  POLICY_EXPLANATION: "政策说明",
  STRUCTURED_FACT: "已核对信息",
  BOUNDARY_NOTICE: "填报边界",
};

const statusLabel = computed(
  () => statusLabels[props.policyAnswer.status] ?? "招生章程回答",
);
const blocks = computed(() => {
  const seen = new Set<string>();
  const result: PolicyAnswerBlock[] = [];
  for (const raw of props.policyAnswer.blocks ?? []) {
    const text = String(raw.text ?? "").trim();
    if (!text || seen.has(text)) continue;
    seen.add(text);
    result.push({ ...raw, text });
  }
  if (!result.length && props.policyAnswer.answer.trim()) {
    result.push({
      kind: "POLICY_EXPLANATION",
      text: props.policyAnswer.answer.trim(),
    });
  }
  return result;
});
const limitations = computed(() => {
  const seen = new Set(blocks.value.map((item) => item.text));
  return (props.policyAnswer.limitations ?? [])
    .map((item) => String(item ?? "").trim())
    .filter((item) => item && !seen.has(item));
});
const followups = computed(
  () => props.policyAnswer.suggestedFollowups ?? [],
);
const actions = computed(
  () => props.policyAnswer.suggestedActions ?? [],
);
</script>

<template>
  <section
    class="policy-answer-card"
    :data-status="policyAnswer.status"
  >
    <header class="answer-head">
      <span class="eyebrow">招生章程问答</span>
      <h3>{{ statusLabel }}</h3>
    </header>

    <div class="answer-blocks">
      <article
        v-for="(block, index) in blocks"
        :key="`${block.kind}-${index}`"
        class="answer-block"
        :class="{ boundary: block.kind === 'BOUNDARY_NOTICE' }"
      >
        <span class="block-kind">{{ blockLabels[block.kind] }}</span>
        <p>{{ block.text }}</p>
      </article>
    </div>

    <ul v-if="limitations.length" class="answer-limitations">
      <li
        v-for="(item, index) in limitations"
        :key="`${item}-${index}`"
      >
        {{ item }}
      </li>
    </ul>

    <div
      v-if="followups.length || actions.length"
      class="answer-next"
    >
      <button
        v-for="(item, index) in followups"
        :key="`${item}-${index}`"
        type="button"
        @click="emit('followUp', item)"
      >
        {{ item }}
      </button>
      <button
        v-for="(action, index) in actions"
        :key="`${action.kind}-${index}`"
        type="button"
        @click="emit('action', action)"
      >
        {{ action.label }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.policy-answer-card {
  border: 1px solid #dbe5f0;
  border-radius: 14px;
  background: #f8fbff;
  padding: 16px 18px;
  color: #1f2a37;
}

.answer-head {
  margin-bottom: 10px;
}

.eyebrow {
  display: block;
  color: #60758d;
  font-size: 12px;
  letter-spacing: 0.04em;
}

.answer-head h3 {
  margin: 4px 0 0;
  font-size: 17px;
}

.answer-block {
  margin: 9px 0;
  border-left: 3px solid #7eacd9;
  padding: 2px 0 2px 12px;
}

.answer-block.boundary {
  border-left-color: #c7b07a;
  color: #5d5340;
}

.answer-block p {
  margin: 3px 0 0;
  line-height: 1.65;
  white-space: pre-wrap;
}

.block-kind {
  color: #60758d;
  font-size: 12px;
  font-weight: 600;
}

.answer-limitations {
  margin: 10px 0 0;
  padding-left: 18px;
  color: #5d6875;
  line-height: 1.6;
}

.answer-next {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.answer-next button {
  border: 1px solid #bdd0e5;
  border-radius: 999px;
  background: #fff;
  padding: 6px 11px;
  color: #264968;
  cursor: pointer;
}
</style>
