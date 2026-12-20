(() => {
  "use strict";
  const progress = document.getElementById("read-progress");
  const tocLinks = Array.from(document.querySelectorAll(".toc a[href^='#']"));
  const sections = [...new Set(tocLinks.map(link => document.getElementById(link.getAttribute("href").slice(1))).filter(Boolean))];

  let ticking = false;
  function updateReadingState() {
    ticking = false;
    const doc = document.documentElement;
    const max = Math.max(1, doc.scrollHeight - window.innerHeight);
    const ratio = Math.min(1, Math.max(0, window.scrollY / max));
    if (progress) progress.style.transform = "scaleX(" + ratio.toFixed(4) + ")";

    let current = "";
    for (const section of sections) {
      if (section.getBoundingClientRect().top <= Math.max(150, window.innerHeight * 0.28)) current = section.id;
    }
    if (!current && sections[0]) current = sections[0].id;
    for (const link of tocLinks) {
      link.classList.toggle("active", link.getAttribute("href") === "#" + current);
      if (link.getAttribute("href") === "#" + current) link.setAttribute("aria-current", "location");
      else link.removeAttribute("aria-current");
    }
  }
  function requestReadingUpdate() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(updateReadingState);
  }
  window.addEventListener("scroll", requestReadingUpdate, { passive: true });
  window.addEventListener("resize", requestReadingUpdate, { passive: true });
  updateReadingState();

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
