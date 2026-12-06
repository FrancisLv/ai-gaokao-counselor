<script setup lang="ts">
import type { HistoricalDemoView } from "../api/types";
import { historicalScopeLines } from "../report/model";

defineProps<{ demo?: HistoricalDemoView }>();
</script>

<template>
  <section v-if="demo" class="historical-scope" aria-label="历史参考范围">
    <strong>2025 历史参考、限定院校范围</strong>
    <p v-for="(line, index) in historicalScopeLines(demo)" :key="index">
      {{ line }}
    </p>
  </section>
</template>
