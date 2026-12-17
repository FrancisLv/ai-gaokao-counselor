<script setup lang="ts">
import { onMounted, ref } from "vue";

import {
  generateAdminRuleBindingSamples,
  listAdminRuleBindingSamples,
  listAdminRuleProvinceProjections,
  reviewAdminRuleBindingSample,
} from "../api/gateway";
import type {
  AdminRuleBindingSample,
  AdminRuleProvinceProjection,
} from "../api/types";
import {
  activationStatusLabel,
  sampleStatusLabel,
} from "./charterRuleReviewModel";

const props = withDefaults(
  defineProps<{
    ruleSetId: string;
    canReview: boolean;
    initialProvince?: string;
    initialApplicationYear?: number;
  }>(),
  {
    initialProvince: "",
    initialApplicationYear: 0,
  },
);
const emit = defineEmits<{ close: [] }>();

const projections = ref<AdminRuleProvinceProjection[]>([]);
const selectedProvince = ref<AdminRuleProvinceProjection | null>(null);
const samples = ref<AdminRuleBindingSample[]>([]);
const policyVersion = ref("rule-binding-sampling-initial-v1");
const sampleReasons = ref<Record<string, string>>({});
const busy = ref(false);
const error = ref("");
const notice = ref("");

onMounted(initialize);

function newKey(prefix: string): string {
  return `${prefix}:${crypto.randomUUID()}`;
}

async function run(action: () => Promise<void>): Promise<void> {
  busy.value = true;
  error.value = "";
  try {
    await action();
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause);
  } finally {
    busy.value = false;
  }
}

async function initialize(): Promise<void> {
  await loadProjections();
  if (selectedProvince.value) await loadSamples();
}

async function loadProjections(): Promise<void> {
  await run(async () => {
    projections.value = await listAdminRuleProvinceProjections(props.ruleSetId);
    const current = selectedProvince.value;
    selectedProvince.value =
      (current
        ? projections.value.find(
            (item) =>
              item.province === current.province &&
              item.application_year === current.application_year,
          )
        : null) ??
      projections.value.find(
        (item) =>
          item.province === props.initialProvince &&
          (props.initialApplicationYear <= 0 ||
            item.application_year === props.initialApplicationYear),
      ) ??
      (projections.value.length === 1 ? projections.value[0] : null);
    if (!selectedProvince.value) {
      samples.value = [];
    }
  });
}

async function selectProvince(
  projection: AdminRuleProvinceProjection,
): Promise<void> {
  selectedProvince.value = projection;
  await loadSamples();
}

async function loadSamples(): Promise<void> {
  if (!selectedProvince.value) return;
  await run(async () => {
    samples.value = await listAdminRuleBindingSamples(
      props.ruleSetId,
      selectedProvince.value!.province,
      selectedProvince.value!.application_year,
    );
  });
}

async function generateSamples(): Promise<void> {
  if (!selectedProvince.value) return;
  await run(async () => {
    samples.value = await generateAdminRuleBindingSamples({
      ruleSetId: props.ruleSetId,
      province: selectedProvince.value!.province,
      applicationYear: selectedProvince.value!.application_year,
      policyVersion: policyVersion.value,
      idempotencyKey: newKey("binding-sample"),
    });
    notice.value = `已生成 ${samples.value.length} 条质量抽检记录。`;
    await loadProjections();
  });
}

async function reviewSample(
  sample: AdminRuleBindingSample,
  decision: "PASSED" | "FAILED",
): Promise<void> {
  const reason = (sampleReasons.value[sample.sample_id] ?? "").trim();
  if (!reason) {
    error.value = "请填写质量抽检复核说明。";
    return;
  }
  await run(async () => {
    await reviewAdminRuleBindingSample({
      sampleId: sample.sample_id,
      decision,
      reason,
      idempotencyKey: newKey("binding-sample-review"),
    });
    notice.value =
      decision === "PASSED"
        ? "质量抽检已通过。"
        : "质量抽检未通过，省份已进入暂停检查。";
    sampleReasons.value[sample.sample_id] = "";
    await loadSamples();
    await loadProjections();
  });
}

function sampleTone(status: string): string {
  if (status === "PASSED") return "success";
  if (status === "FAILED") return "danger";
  return "warning";
}

function matchedOffers(sample: AdminRuleBindingSample): string[] {
  try {
    const values = JSON.parse(sample.matched_offers_json);
    if (!Array.isArray(values)) return [];
    return values
      .map((item) => {
        const group = String(item.major_group ?? "");
        const code = String(item.major_code ?? "");
        const name = String(item.major_name ?? "");
        return [group ? `${group}组` : "", code, name].filter(Boolean).join(" ");
      })
      .filter(Boolean);
  } catch {
    return [];
  }
}
</script>

<template>
  <div class="coverage-modal-backdrop" @click.self="emit('close')">
    <section role="dialog" aria-modal="true" class="coverage-modal rule-sampling-modal">
      <header class="rule-sampling-header">
        <div>
          <span class="panel-kicker">省份绑定质量</span>
          <h2>投影与质量抽检</h2>
          <p>
            异常和高风险投影全量人工处理；普通投影可按需抽检，未抽检不阻断启用，
            抽检未通过会暂停对应省份。
          </p>
        </div>
        <button type="button" class="secondary" @click="emit('close')">关闭</button>
      </header>

      <p v-if="error" class="admin-alert error">{{ error }}</p>
      <p v-if="notice" class="admin-alert success">{{ notice }}</p>

      <div class="rule-sampling-layout">
        <aside class="rule-sampling-provinces">
          <h3>省份状态</h3>
          <button
            v-for="projection in projections"
            :key="`${projection.province}:${projection.application_year}`"
            type="button"
            class="rule-sampling-province"
            :class="{ active:
              selectedProvince?.province === projection.province &&
              selectedProvince?.application_year === projection.application_year,
            }"
            @click="selectProvince(projection)"
          >
            <strong>{{ projection.province }} · {{ projection.application_year }}</strong>
            <span>{{ activationStatusLabel(projection.activation_status) }}</span>
            <small>
              完整 {{ projection.clean_count }} · 高风险 {{ projection.high_risk_count }} ·
              异常 {{ projection.exception_count }} · 本省不招生
              {{ projection.not_applicable_count }}
            </small>
          </button>
          <p v-if="!projections.length" class="admin-empty-state compact">
            当前规则集没有省份投影。
          </p>
        </aside>

        <div v-if="selectedProvince" class="rule-sampling-content">
          <article class="admin-panel">
            <header class="rule-sampling-summary">
              <div>
                <h3>{{ selectedProvince.province }} 投影质量</h3>
                <p>
                  共 {{ selectedProvince.projection_count }} 条 ·
                  待复核 {{ selectedProvince.sample_pending_count }} ·
                  抽检失败 {{ selectedProvince.sample_failed_count }} ·
                  本省不招生 {{ selectedProvince.not_applicable_count }}
                </p>
              </div>
              <label>
                抽检阶段
                <select v-model="policyVersion">
                  <option value="rule-binding-sampling-initial-v1">
                    初始抽检：10%，每省至少 5 条（不足全检）
                  </option>
                  <option value="rule-binding-sampling-stable-v1">
                    稳定抽检：2%，每省至少 2 条（不足全检）
                  </option>
                </select>
              </label>
              <button
                type="button"
                :disabled="busy || !canReview || selectedProvince.clean_count === 0"
                @click="generateSamples"
              >
                生成抽检样本
              </button>
            </header>
            <div class="rule-sampling-metrics">
              <span>完整 {{ selectedProvince.clean_count }}</span>
              <span>本省不招生 {{ selectedProvince.not_applicable_count }}</span>
              <span>高风险 {{ selectedProvince.high_risk_count }}</span>
              <span>异常 {{ selectedProvince.exception_count }}</span>
              <span>待处理 {{ selectedProvince.pending_count }}</span>
              <span>失效 {{ selectedProvince.stale_count }}</span>
            </div>
          </article>

          <article class="admin-panel">
            <h3>质量抽检复核</h3>
            <p v-if="!samples.length" class="admin-empty-state compact">
              尚无质量抽检记录。可按需生成抽检样本，未抽检不影响省份启用。
            </p>
            <article
              v-for="sample in samples"
              :key="sample.sample_id"
              class="rule-binding-sample-card"
            >
              <header>
                <div>
                  <strong>{{ sample.category }} · {{ sample.batch }}</strong>
                  <small>{{ sample.template_id }}</small>
                </div>
                <span class="admin-status" :data-tone="sampleTone(sample.status)">
                  {{ sampleStatusLabel(sample.status) }}
                </span>
              </header>
              <p>
                匹配专业：
                {{ matchedOffers(sample).join("；") || "无" }}
              </p>
              <p v-if="sample.missing_major_names.length">
                缺失专业：{{ sample.missing_major_names.join("、") }}
              </p>
              <p v-if="sample.ambiguous_major_names.length">
                歧义专业：{{ sample.ambiguous_major_names.join("、") }}
              </p>
              <template v-if="sample.status === 'PENDING'">
                <textarea
                  v-model="sampleReasons[sample.sample_id]"
                  rows="2"
                  placeholder="填写质量抽检复核依据"
                />
                <footer>
                  <button
                    type="button"
                    :disabled="busy || !canReview"
                    @click="reviewSample(sample, 'PASSED')"
                  >
                    抽检通过
                  </button>
                  <button
                    type="button"
                    class="danger"
                    :disabled="busy || !canReview"
                    @click="reviewSample(sample, 'FAILED')"
                  >
                    抽检未通过
                  </button>
                </footer>
              </template>
              <p v-else class="rule-sampling-reviewed">
                {{ sample.reviewed_by }} · {{ sample.review_reason }}
              </p>
            </article>
          </article>
        </div>
      </div>
    </section>
  </div>
</template>
