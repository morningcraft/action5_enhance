(() => {
  "use strict";
  const root = document.documentElement;
  const osButtons = Array.from(document.querySelectorAll("[data-os-choice]"));
  const osStatus = document.getElementById("os-status");
  const OS_KEY = "action5-tutorial-os";
  const OS_LABEL = { macos: "macOS", android: "Android" };

  function getInitialOS() {
    try {
      const fromUrl = new URLSearchParams(location.search).get("os");
      if (fromUrl === "macos" || fromUrl === "android") return fromUrl;
    } catch (_) {}
    try {
      const saved = localStorage.getItem(OS_KEY);
      if (saved === "macos" || saved === "android") return saved;
    } catch (_) {}
    return null;
  }
  function applyOS(os, options = {}) {
    if (!OS_LABEL[os]) return;
    root.dataset.os = os;
    for (const button of osButtons) {
      button.setAttribute("aria-pressed", button.dataset.osChoice === os ? "true" : "false");
    }
    if (osStatus) osStatus.innerHTML = "现在只显示 <strong>" + OS_LABEL[os] + "</strong> 的步骤。要换系统，点另一个卡片。";
    if (options.save) {
      try { localStorage.setItem(OS_KEY, os); } catch (_) {}
      try {
        const url = new URL(location.href);
        url.searchParams.set("os", os);
        history.replaceState(null, "", url);
      } catch (_) {}
    }
    if (options.scroll) {
      requestAnimationFrame(() => {
        const target = document.getElementById("before");
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }
  }
  for (const button of osButtons) {
    button.addEventListener("click", () => applyOS(button.dataset.osChoice, { save: true, scroll: true }));
  }
  const initialOS = getInitialOS();
  if (initialOS) applyOS(initialOS, { save: false, scroll: false });

  const progress = document.getElementById("read-progress");
  let ticking = false;
  function updateProgress() {
    ticking = false;
    if (!progress) return;
    const max = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    progress.style.transform = "scaleX(" + Math.min(1, Math.max(0, window.scrollY / max)).toFixed(4) + ")";
  }
  function requestProgress() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(updateProgress);
  }
  window.addEventListener("scroll", requestProgress, { passive: true });
  window.addEventListener("resize", requestProgress, { passive: true });
  updateProgress();

  const dialog = document.getElementById("lightbox");
  const dialogImage = document.getElementById("lightbox-img");
  const dialogTitle = document.getElementById("lightbox-title");
  const dialogCaption = document.getElementById("lightbox-caption");
  if (dialog && dialogImage && dialog.showModal) {
    for (const button of document.querySelectorAll(".shot-zoom")) {
      button.addEventListener("click", () => {
        dialogImage.src = button.dataset.zoomSrc || "";
        dialogImage.alt = button.dataset.zoomAlt || "";
        dialogTitle.textContent = button.dataset.zoomCaption || "界面截图";
        dialogCaption.textContent = button.dataset.zoomCaption || "";
        dialog.showModal();
      });
    }
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", () => {
      dialogImage.removeAttribute("src");
      dialogImage.alt = "";
    });
  }
})();
