<script setup lang="ts">
import { ref } from "vue";
import type { ProfileFieldView } from "../api/types";

const props = defineProps<{
  fields: Record<string, ProfileFieldView>;
  busy: boolean;
  needsAcknowledgement: boolean;
}>();
const emit = defineEmits<{
  submit: [fields: Record<string, ProfileFieldView>];
}>();
const values = ref<Record<string, string>>({});
const acknowledged = ref(false);
const error = ref("");
const scalarFields = [
  ["province", "省份"], ["application_year", "报考年份"],
  ["category", "科类"], ["batch", "批次"], ["score", "高考分数"],
  ["preferences.risk_appetite", "风险偏好（conservative / balanced / aggressive）"],
] as const;
const listFields = [
  ["subjects", "选科组合"],
  ["preferences.major_interests", "专业兴趣（软偏好，填写完整专业名称）"],
  ["preferences.preferred_cities", "偏好城市（软偏好）"],
  ["preferences.required_provinces", "限定省份"],
  ["preferences.excluded_provinces", "排除省份"],
  ["preferences.required_cities", "限定城市"],
  ["preferences.excluded_cities", "排除城市"],
  ["preferences.required_major_names", "限定专业（完整名称）"],
  ["preferences.excluded_major_names", "排除专业（完整名称）"],
  ["preferences.required_tiers", "限定学校层次"],
  ["preferences.required_major_keywords", "限定专业关键词"],
  ["preferences.excluded_major_keywords", "排除专业关键词"],
  ["preferences.excluded_universities", "排除院校"],
] as const;
// 组件按 interruptId 重建；轮询刷新同一中断不能覆盖正在编辑的表单。
function initialize(): void {
  const fields = props.fields;
  const defaults: Record<string, string> = {
    province: "湖南", application_year: "2025", batch: "本科批",
    "preferences.risk_appetite": "balanced",
  };
  values.value = Object.fromEntries([...scalarFields, ...listFields].map(([key]) => {
    const field = fields[key];
    return [key, field?.stringList?.values?.join("、") ??
      String(field?.intValue ?? field?.stringValue ?? defaults[key] ?? "")];
  }));
  acknowledged.value = false;
}
initialize();

function submit(): void {
  error.value = "";
  if (props.needsAcknowledgement && !acknowledged.value) {
    error.value = "请先核对未执行的要求，并确认改用下列表单。";
    return;
  }
  const fields: Record<string, ProfileFieldView> = {};
  for (const [key, label] of scalarFields) {
    const value = String(values.value[key] ?? "").trim();
    if (!value) { error.value = `请填写${label}。`; return; }
    const field: ProfileFieldView = { state: "PROVIDED", source: "USER_FORM" };
    if (key === "score" || key === "application_year") {
      const number = Number(value);
      if (!Number.isInteger(number) || (key === "score" && (number < 0 || number > 750))) {
        error.value = `${label}不合法。`; return;
      }
      field.intValue = number;
    } else field.stringValue = value;
    fields[key] = field;
  }
  for (const [key] of listFields) {
    fields[key] = {
      state: "PROVIDED", source: "USER_FORM",
      stringList: { values: [...new Set((values.value[key] ?? "").split(/[、,，\n]+/).map(v => v.trim()).filter(Boolean))] },
    };
  }
  emit("submit", fields);
}
</script>

<template>
  <form class="intake-form" @submit.prevent="submit">
    <p>请核对全部字段。列表用顿号分隔；清空列表表示明确撤销该项限制。表单不采集体检或证件信息，提交后还需确认画像。</p>
    <div class="backfill-grid">
      <label v-for="([key, label]) in scalarFields" :key="key" class="backfill-field">
        <span>{{ label }}</span>
        <select v-if="key === 'category'" v-model="values[key]" :aria-label="label">
          <option value="">请选择</option><option>物理类</option><option>历史类</option>
        </select>
        <select v-else-if="key === 'preferences.risk_appetite'" v-model="values[key]" :aria-label="label">
          <option value="balanced">均衡</option><option value="conservative">偏稳妥</option><option value="aggressive">偏冲刺</option>
        </select>
        <input v-else v-model="values[key]" :aria-label="label" :type="key === 'score' || key === 'application_year' ? 'number' : 'text'" required />
      </label>
      <label v-for="([key, label]) in listFields" :key="key" class="backfill-field">
        <span>{{ label }}</span><input v-model="values[key]" :aria-label="label" type="text" />
      </label>
    </div>
    <label v-if="needsAcknowledgement" class="consent-check">
      <input v-model="acknowledged" type="checkbox" />
      <span>我已核对未解决或未支持的要求，同意仅按此表单继续；未列入表单的要求不会执行。</span>
    </label>
    <p v-if="error" role="alert">{{ error }}</p>
    <button class="primary-button" :disabled="busy" type="submit">提交表单并重新核对</button>
  </form>
</template>
