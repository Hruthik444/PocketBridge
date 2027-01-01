"use strict";

// Presentation-only navigation and appearance. All remote-control handlers stay in app.js.
(() => {
  const root = document.documentElement;
  const dashboard = document.getElementById("dashboard");
  const nav = document.getElementById("bottom-nav");
  const tabletNav = document.getElementById("tablet-nav");
  const pages = Array.from(dashboard.querySelectorAll(".pb-page"));
  const themeSelect = document.getElementById("mobile-theme");
  const connection = document.getElementById("connection-text");
  const laptop = document.getElementById("laptop-name");
  const indicator = document.getElementById("home-connection-indicator");
  let activePage = "home";

  const icons = {
    home: '<path d="m3 10 9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1Z"/>',
    monitor: '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    pointer: '<path d="m5 3 14 9-7 1-3 7Z"/>',
    grid: '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/>',
    keyboard: '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M5 9h1m3 0h1m3 0h1m3 0h1M5 12h1m3 0h1m3 0h1m3 0h1M7 16h10"/>',
    clipboard: '<rect x="5" y="5" width="14" height="17" rx="2"/><rect x="9" y="2" width="6" height="5" rx="1"/><path d="M9 12h6m-6 4h6"/>',
    power: '<path d="M12 2v10m-6.5-7a9 9 0 1 0 13 0"/>',
  };

  for (const target of document.querySelectorAll("[data-icon]")) {
    const paths = icons[target.dataset.icon];
    if (!paths) continue;
    target.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">' + paths + "</svg>";
  }

  const media = dashboard.querySelector(".media-card");
  // Reuse the original media controls and their existing click listeners.
  document.getElementById("home-media-slot").append(media);
  dashboard.querySelector('[data-page="media"]').remove();

  function showPage(name, scroll = true) {
    if (!pages.some(page => page.dataset.page === name && page.isConnected)) name = "home";
    if (root.classList.contains("pad-expanded") && name !== "control") {
      document.getElementById("expand-pad").click();
    }
    activePage = name;
    for (const page of pages) page.hidden = page.dataset.page !== name;
    const selected = ["home", "screen", "control", "apps"].includes(name) ? name
      : (["keyboard", "clipboard", "power"].includes(name) ? "home" : "home");
    for (const button of document.querySelectorAll("#bottom-nav [data-open-page], #tablet-nav [data-open-page]")) {
      const active = button.dataset.openPage === selected;
      button.classList.toggle("active", active);
      if (active) button.setAttribute("aria-current", "page");
      else button.removeAttribute("aria-current");
    }
    if (scroll) window.scrollTo(0, 0);
  }

  document.addEventListener("click", event => {
    const link = event.target.closest("[data-open-page]");
    if (!link) return;
    showPage(link.dataset.openPage);
  });

  let preference = "system";
  try {
    const saved = localStorage.getItem("pb-appearance");
    if (["light", "dark", "system"].includes(saved)) preference = saved;
  } catch {}
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  function applyTheme() {
    const mode = preference === "system" ? (system.matches ? "dark" : "light") : preference;
    root.dataset.theme = mode;
    root.style.colorScheme = mode;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = mode === "dark" ? "#101114" : "#F5F5F7";
  }
  themeSelect.value = preference;
  themeSelect.addEventListener("change", () => {
    preference = themeSelect.value;
    try { localStorage.setItem("pb-appearance", preference); } catch {}
    applyTheme();
  });
  system.addEventListener?.("change", () => {
    if (preference === "system") applyTheme();
  });
  applyTheme();

  // Read-only DOM state sync; no WebSocket hooks or polling changes.
  const syncConnection = () => {
    document.getElementById("home-laptop-name").textContent = laptop.textContent;
    document.getElementById("home-connection").textContent = connection.textContent;
    indicator.classList.toggle("online", document.getElementById("badge").dataset.state === "online");
    nav.hidden = dashboard.hidden;
    tabletNav.hidden = dashboard.hidden;
  };
  const observer = new MutationObserver(syncConnection);
  observer.observe(dashboard, {attributes:true, attributeFilter:["hidden"]});
  observer.observe(laptop, {childList:true, characterData:true, subtree:true});
  observer.observe(connection, {childList:true, characterData:true, subtree:true});
  observer.observe(document.getElementById("badge"), {attributes:true, attributeFilter:["data-state"]});
  syncConnection();
  showPage(activePage, false);
})();
