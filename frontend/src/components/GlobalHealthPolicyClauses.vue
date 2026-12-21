<script setup lang="ts">
import { computed } from "vue";

import type { GlobalHealthPolicyClauseView } from "../api/types";
import { visibleGlobalHealthPolicyClauses } from "../globalHealthPolicy";

const props = defineProps<{
  clauses?: GlobalHealthPolicyClauseView[];
}>();

const visibleClauses = computed(() =>
  visibleGlobalHealthPolicyClauses(props.clauses ?? []),
);
</script>

<template>
  <ul class="global-health-clause-list" role="list">
    <li
      v-for="clause in visibleClauses"
      :key="clause.clausePath"
    >
      {{ clause.clauseText }}
    </li>
  </ul>
</template>
