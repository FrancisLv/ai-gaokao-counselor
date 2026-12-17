let initialized = false;
let tooltip: HTMLDivElement | null = null;
let activeTrigger: HTMLButtonElement | null = null;
let pinned = false;
let hideTimer: number | null = null;

function ensureTooltip(): HTMLDivElement {
  if (tooltip?.isConnected) return tooltip;
  const existing = document.getElementById(
    "report-advisory-tooltip",
  ) as HTMLDivElement | null;
  if (existing) {
    tooltip = existing;
    return existing;
  }
  tooltip = document.createElement("div");
  tooltip.id = "report-advisory-tooltip";
  tooltip.className = "major-advisory-tooltip";
  tooltip.setAttribute("role", "tooltip");
  tooltip.hidden = true;
  document.body.append(tooltip);
  return tooltip;
}

function triggerFromEvent(event: Event): HTMLButtonElement | null {
  if (!(event.target instanceof Element)) return null;
  return event.target.closest<HTMLButtonElement>("[data-advisory-trigger]");
}

function clearHideTimer(): void {
  if (hideTimer !== null) {
    window.clearTimeout(hideTimer);
    hideTimer = null;
  }
}

function positionTooltip(trigger: HTMLButtonElement): void {
  const element = ensureTooltip();
  const rect = trigger.getBoundingClientRect();
  if (
    rect.bottom < 0 ||
    rect.top > window.innerHeight ||
    rect.right < 0 ||
    rect.left > window.innerWidth
  ) {
    hideAdvisoryTooltip();
    return;
  }
  const gap = 8;
  const margin = 12;
  element.hidden = false;
  const width = element.offsetWidth;
  const height = element.offsetHeight;
  let top = rect.top - height - gap;
  if (top < margin) top = rect.bottom + gap;
  if (top + height > window.innerHeight - margin) {
    top = Math.max(margin, window.innerHeight - height - margin);
  }
  let left = rect.left + rect.width / 2 - width / 2;
  left = Math.max(margin, Math.min(left, window.innerWidth - width - margin));
  element.style.left = `${Math.round(left)}px`;
  element.style.top = `${Math.round(top)}px`;
}

function showTooltip(
  trigger: HTMLButtonElement,
  shouldPin: boolean,
): void {
  const source = trigger
    .closest(".major-advisory-anchor")
    ?.querySelector<HTMLElement>(".major-advisory-source");
  if (!source) {
    hideAdvisoryTooltip();
    return;
  }
  if (activeTrigger && activeTrigger !== trigger) {
    activeTrigger.setAttribute("aria-expanded", "false");
  }
  clearHideTimer();
  const element = ensureTooltip();
  activeTrigger = trigger;
  pinned = shouldPin;
  element.innerHTML = source.innerHTML;
  element.classList.toggle(
    "is-matched",
    trigger.classList.contains("is-matched"),
  );
  element.hidden = false;
  trigger.setAttribute("aria-expanded", "true");
  positionTooltip(trigger);
}

export function hideAdvisoryTooltip(): void {
  clearHideTimer();
  activeTrigger?.setAttribute("aria-expanded", "false");
  activeTrigger = null;
  pinned = false;
  if (tooltip) {
    tooltip.hidden = true;
    tooltip.innerHTML = "";
  }
}

function scheduleHide(): void {
  if (pinned) return;
  clearHideTimer();
  hideTimer = window.setTimeout(() => {
    hideTimer = null;
    if (!pinned) hideAdvisoryTooltip();
  }, 90);
}

export function bindAdvisoryTooltips(): void {
  ensureTooltip();
  if (initialized) return;
  initialized = true;

  document.addEventListener("pointerover", (event) => {
    if ("pointerType" in event && event.pointerType === "touch") return;
    const trigger = triggerFromEvent(event);
    if (!trigger) return;
    showTooltip(
      trigger,
      pinned && activeTrigger === trigger,
    );
  });
  document.addEventListener("pointerout", (event) => {
    const trigger = triggerFromEvent(event);
    if (trigger && trigger === activeTrigger) scheduleHide();
  });
  document.addEventListener("focusin", (event) => {
    const trigger = triggerFromEvent(event);
    if (trigger) showTooltip(trigger, false);
  });
  document.addEventListener("focusout", (event) => {
    const trigger = triggerFromEvent(event);
    if (trigger && trigger === activeTrigger) scheduleHide();
  });
  document.addEventListener("click", (event) => {
    const trigger = triggerFromEvent(event);
    if (!trigger) return;
    event.preventDefault();
    if (pinned && activeTrigger === trigger) {
      hideAdvisoryTooltip();
      return;
    }
    showTooltip(trigger, true);
  });
  document.addEventListener("pointerdown", (event) => {
    if (
      activeTrigger &&
      event.target instanceof Node &&
      activeTrigger.contains(event.target)
    ) {
      return;
    }
    hideAdvisoryTooltip();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && activeTrigger) {
      hideAdvisoryTooltip();
    }
  });
  window.addEventListener(
    "scroll",
    () => {
      if (!activeTrigger) return;
      if (!activeTrigger.isConnected) hideAdvisoryTooltip();
      else positionTooltip(activeTrigger);
    },
    true,
  );
  window.addEventListener("resize", () => {
    if (activeTrigger) positionTooltip(activeTrigger);
  });
  new MutationObserver(() => {
    if (activeTrigger && !activeTrigger.isConnected) {
      hideAdvisoryTooltip();
    }
  }).observe(document.body, { childList: true, subtree: true });
}
