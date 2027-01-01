<script setup lang="ts">
import { computed } from "vue";

import { logoutEmployee } from "../api/gateway";
import type { AdminSession } from "../api/types";

const props = defineProps<{
  session: AdminSession;
  active:
    | "materials"
    | "plans"
    | "rules"
    | "ruleExtraction"
    | "ruleSets"
    | "majorClasses"
    | "quota"
    | "account";
}>();

const displayName = computed(
  () => props.session.displayName || props.session.username || "内部员工",
);
const avatarText = computed(() =>
  displayName.value.trim().slice(0, 1).toUpperCase(),
);

function roleLabel(role: string): string {
  return {
    RULE_REVIEWER: "审核员",
    RULE_PUBLISHER: "发布员",
    DATA_GOVERNANCE: "数据治理",
  }[role] ?? role;
}

async function logout(): Promise<void> {
  await logoutEmployee().catch(() => undefined);
  location.assign("/admin/login.html");
}
</script>

<template>
  <header class="admin-header">
    <a href="/admin/charter-rule-review.html" class="admin-brand-block">
      <span class="admin-brand-mark">愿</span>
      <span>
        <strong class="admin-brand">内部管理后台</strong>
        <small>招生章程与资格规则运营</small>
      </span>
    </a>

    <nav class="admin-main-nav" aria-label="主要功能">
      <a
        class="admin-nav-link"
        :class="{ active: active === 'materials' }"
        href="/admin/materials.html"
        :aria-current="active === 'materials' ? 'page' : undefined"
      >
        材料管理
      </a>
      <a
        class="admin-nav-link"
        :class="{ active: active === 'plans' }"
        href="/admin/enrollment-plans.html"
        :aria-current="active === 'plans' ? 'page' : undefined"
      >
        招生计划
      </a>
      <a
        class="admin-nav-link"
        :class="{ active: active === 'ruleExtraction' }"
        href="/admin/charter-rule-review.html"
        :aria-current="active === 'ruleExtraction' ? 'page' : undefined"
      >
        规则审核
      </a>
      <a
        class="admin-nav-link"
        :class="{ active: active === 'ruleSets' }"
        href="/admin/rule-set-view.html"
        :aria-current="active === 'ruleSets' ? 'page' : undefined"
      >
        规则集查看
      </a>
      <a
        class="admin-nav-link"
        :class="{ active: active === 'majorClasses' }"
        href="/admin/major-class-resolutions.html"
        :aria-current="active === 'majorClasses' ? 'page' : undefined"
      >
        范围解析
      </a>
      <a
        v-if="session.roles.includes('DATA_GOVERNANCE')"
        class="admin-nav-link"
        :class="{ active: active === 'quota' }"
        href="/admin/quota.html"
        :aria-current="active === 'quota' ? 'page' : undefined"
      >
        额度管理
      </a>
    </nav>

    <section class="admin-user-area" aria-label="当前员工账号">
      <div class="admin-user-profile">
        <span class="admin-avatar" aria-hidden="true">{{ avatarText }}</span>
        <div class="admin-user-copy">
          <strong class="admin-user-name">{{ displayName }}</strong>
          <div class="admin-role-list" aria-label="员工角色">
            <span
              v-for="role in session.roles"
              :key="role"
              class="admin-role-badge"
              :data-role="role"
            >
              {{ roleLabel(role) }}
            </span>
          </div>
        </div>
      </div>
      <div class="admin-user-actions">
        <a
          class="admin-account-link"
          :class="{ active: active === 'account' }"
          href="/admin/account.html"
          :aria-current="active === 'account' ? 'page' : undefined"
        >
          账户安全
        </a>
        <button class="admin-logout" type="button" @click="logout">
          退出
        </button>
      </div>
    </section>
  </header>
</template>
