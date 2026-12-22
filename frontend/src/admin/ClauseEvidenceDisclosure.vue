<script setup lang="ts">
import {
  computed,
  nextTick,
  onMounted,
  onUnmounted,
  ref,
  watch,
} from "vue";

export interface ClauseEvidenceSegment {
  text: string;
  highlighted: boolean;
}

const props = defineProps<{
  segments: ClauseEvidenceSegment[];
  sourceLabel?: string;
  title?: string;
}>();

const content = ref<HTMLElement | null>(null);
const expanded = ref(false);
const isLong = ref(false);
const heading = computed(
  () => props.title?.trim() || "查看原文证据",
);

function measure(): void {
  const element = content.value;
  if (!element) return;
  const lineHeight =
    Number.parseFloat(window.getComputedStyle(element).lineHeight) || 22.75;
  isLong.value = element.scrollHeight > lineHeight * 5 + 2;
  if (!isLong.value) expanded.value = false;
}

function refreshMeasurement(): void {
  void nextTick(measure);
}

onMounted(() => {
  refreshMeasurement();
  window.addEventListener("resize", measure);
});

watch(
  () => props.segments,
  () => {
    expanded.value = false;
    refreshMeasurement();
  },
  { deep: true },
);

onUnmounted(() => {
  window.removeEventListener("resize", measure);
});
</script>

<template>
  <section class="clause-evidence-disclosure" @click.stop>
    <header>
      <div>
        <strong>{{ heading }}</strong>
        <small v-if="sourceLabel">{{ sourceLabel }}</small>
      </div>
      <button
        v-if="isLong"
        type="button"
        class="secondary compact-button"
        :aria-expanded="expanded"
        @click.stop="expanded = !expanded"
      >
        {{ expanded ? "收起原文证据" : "展开原文证据" }}
      </button>
    </header>
    <div
      ref="content"
      class="clause-evidence-content"
      :class="{ collapsed: isLong && !expanded }"
    >
      <template
        v-for="(segment, index) in props.segments"
        :key="`${index}-${segment.highlighted}`"
      >
        <mark v-if="segment.highlighted">{{ segment.text }}</mark>
        <template v-else>{{ segment.text }}</template>
      </template>
    </div>
  </section>
</template>

<style scoped>
.clause-evidence-disclosure {
  display: grid;
  gap: 8px;
  margin-top: 10px;
  padding: 10px 12px;
  border: 1px solid #eadcb4;
  border-radius: 9px;
  background: #fffaf0;
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

header > div {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}

strong {
  color: #59451e;
  font-size: 12px;
}

small {
  overflow: hidden;
  color: #88734b;
  font-size: 10px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.clause-evidence-content {
  color: #3f3a31;
  font-size: 12px;
  line-height: 1.75;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}

.clause-evidence-content.collapsed {
  position: relative;
  max-height: 8.75em;
  overflow: hidden;
}

.clause-evidence-content.collapsed::after {
  position: absolute;
  right: 0;
  bottom: 0;
  left: 0;
  height: 1.75em;
  background: linear-gradient(transparent, #fffaf0 78%);
  content: "";
  pointer-events: none;
}

mark {
  padding: 0 1px;
  border-radius: 2px;
  background: #ffe69a;
  color: #30260f;
  font-weight: 650;
}
</style>
