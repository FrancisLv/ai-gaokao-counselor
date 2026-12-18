<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from "vue";

import type { OperationErrorDialogState } from "./operationError";

const props = defineProps<{
  error: OperationErrorDialogState | null;
}>();
const emit = defineEmits<{
  close: [];
}>();

const dialog = ref<HTMLElement | null>(null);
const closeButton = ref<HTMLButtonElement | null>(null);
const loginLink = ref<HTMLAnchorElement | null>(null);
let previousFocus: HTMLElement | null = null;

watch(
  () => props.error,
  async (error) => {
    if (error) {
      previousFocus =
        document.activeElement instanceof HTMLElement
          ? document.activeElement
          : null;
      await nextTick();
      const target =
        error.authRequired && error.loginHref
          ? loginLink.value
          : closeButton.value;
      target?.focus();
      return;
    }
    previousFocus?.focus();
    previousFocus = null;
  },
  { immediate: true, flush: "post" },
);

onBeforeUnmount(() => {
  previousFocus?.focus();
});

function close(): void {
  emit("close");
}

function handleKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault();
    close();
    return;
  }
  if (event.key !== "Tab" || !dialog.value) return;
  const focusable = Array.from(
    dialog.value.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), summary',
    ),
  );
  if (!focusable.length) {
    event.preventDefault();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="error" class="operation-error-backdrop">
      <section
        ref="dialog"
        class="operation-error-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="operation-error-title"
        aria-describedby="operation-error-message"
        @keydown="handleKeydown"
      >
        <header>
          <span class="operation-error-icon" aria-hidden="true">!</span>
          <div>
            <small>操作未完成</small>
            <h2 id="operation-error-title">{{ error.title }}</h2>
          </div>
        </header>
        <p id="operation-error-message">{{ error.message }}</p>
        <details v-if="error.technical" class="operation-error-technical">
          <summary>技术信息</summary>
          <code>{{ error.technical }}</code>
        </details>
        <footer>
          <button
            v-if="error.authRequired && error.loginHref"
            type="button"
            class="operation-error-secondary"
            @click="close"
          >
            关闭
          </button>
          <a
            v-if="error.authRequired && error.loginHref"
            ref="loginLink"
            class="operation-error-primary"
            :href="error.loginHref"
          >
            去登录
          </a>
          <button
            v-else
            ref="closeButton"
            type="button"
            class="operation-error-primary"
            @click="close"
          >
            知道了
          </button>
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<style scoped>
.operation-error-backdrop {
  position: fixed;
  z-index: 2200;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background: rgba(22, 31, 46, 0.52);
}

.operation-error-dialog {
  box-sizing: border-box;
  width: min(520px, 100%);
  padding: 24px;
  border: 1px solid #e6d8c9;
  border-radius: 16px;
  background: #fff;
  color: #263247;
  box-shadow: 0 24px 70px rgba(19, 31, 49, 0.24);
}

.operation-error-dialog header {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}

.operation-error-icon {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: #b85c38;
  color: #fff;
  font-size: 20px;
  font-weight: 900;
}

.operation-error-dialog small {
  display: block;
  margin-bottom: 3px;
  color: #9b5b42;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.08em;
}

.operation-error-dialog h2 {
  margin: 0;
  color: #263247;
  font-size: 21px;
}

.operation-error-dialog > p {
  margin: 16px 0 0;
  color: #445066;
  font-size: 14px;
  line-height: 1.75;
  overflow-wrap: anywhere;
}

.operation-error-technical {
  margin-top: 14px;
  padding: 9px 11px;
  border-radius: 8px;
  background: #f7f8fa;
  color: #687488;
  font-size: 12px;
}

.operation-error-technical summary {
  cursor: pointer;
  font-weight: 700;
}

.operation-error-technical code {
  display: block;
  margin-top: 8px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.operation-error-dialog footer {
  display: flex;
  gap: 10px;
  justify-content: flex-end;
  margin-top: 22px;
}

.operation-error-primary,
.operation-error-secondary {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 38px;
  padding: 0 18px;
  border-radius: 9px;
  font: inherit;
  font-weight: 800;
  text-decoration: none;
  cursor: pointer;
}

.operation-error-primary {
  border: 1px solid #315f9e;
  background: #315f9e;
  color: #fff;
}

.operation-error-secondary {
  border: 1px solid #d6dce6;
  background: #fff;
  color: #445066;
}

.operation-error-primary:focus-visible,
.operation-error-secondary:focus-visible,
.operation-error-technical summary:focus-visible {
  outline: 2px solid #315f9e;
  outline-offset: 2px;
}
</style>
