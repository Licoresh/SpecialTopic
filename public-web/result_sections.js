function initResultSections(expectedPlots) {
  const ROOT = ".st-key-public-results-tabs";
  const COUNT = 6;
  const overlay = document.querySelector(".st-key-public-processing-overlay");
  const app = document.querySelector(".stApp");

  // Sections are switched by toggling attributes on elements that already exist, so a
  // click never makes React re-render the six sections or redraw any chart. Hidden sections use
  // visibility (not `inert`, which restyles the whole subtree and costs ~0.5 s per switch).
  function parts() {
    const root = document.querySelector(ROOT);
    if (!root) return null;
    const tabs = [...root.querySelectorAll('[role="tab"][data-fow-section-tab]')];
    const targets = tabs.map((_, index) => {
      const block = root.querySelector(`.st-key-public-section-${index}`);
      const wrapper = block?.parentElement;
      return wrapper?.getAttribute("data-testid") === "stLayoutWrapper" && wrapper.children.length === 1
        ? wrapper : block;
    });
    return tabs.length === COUNT && targets.every(Boolean) ? {root, tabs, targets} : null;
  }

  function select(index, focus) {
    const found = parts();
    if (!found) return;
    const {root, tabs, targets} = found;
    // Keep the tab bar where it is on screen: sections differ in height, and the browser would
    // otherwise shift or clamp the page when one replaces another.
    const bar = tabs[0].parentElement;
    const scroller = bar.closest('[data-testid="stMain"]') || document.scrollingElement;
    const before = bar.getBoundingClientRect().top;
    // Never let the page get shorter: a shorter section would clamp the scroll position upward.
    root.style.minHeight = `${Math.max(root.offsetHeight, parseFloat(root.style.minHeight) || 0)}px`;
    window.__fowResultSection = index;
    root.setAttribute("data-fow-init", "true");
    tabs.forEach((tab, number) => {
      const active = number === index;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      const target = targets[number];
      target.id = `public-section-panel-${number}`;
      target.setAttribute("role", "tabpanel");
      target.setAttribute("aria-labelledby", tab.id);
      tab.setAttribute("aria-controls", target.id);
      if (active) target.removeAttribute("data-fow-hidden");
      else target.setAttribute("data-fow-hidden", "true");
    });
    if (focus) tabs[index].focus({preventScroll: true});
    // Scroll only the tab bar sideways (never the page) so the chosen tab is visible.
    const tabBox = tabs[index].getBoundingClientRect(), barBox = bar.getBoundingClientRect();
    if (tabBox.left < barBox.left) bar.scrollLeft -= barBox.left - tabBox.left;
    else if (tabBox.right > barBox.right) bar.scrollLeft += tabBox.right - barBox.right;
    const shift = bar.getBoundingClientRect().top - before;
    if (shift) scroller.scrollTop += shift;
  }

  if (window.__fowResultSectionsInstalled !== true) {
    window.__fowResultSectionsInstalled = true;
    document.addEventListener("click", event => {
      const tab = event.target.closest?.('[role="tab"][data-fow-section-tab]');
      if (tab) select(Number(tab.dataset.fowSectionTab), false);
    });
    document.addEventListener("keydown", event => {
      const tab = event.target.closest?.('[role="tab"][data-fow-section-tab]');
      if (!tab) return;
      const current = Number(tab.dataset.fowSectionTab);
      const next = {ArrowRight: (current + 1) % COUNT, ArrowLeft: (current + COUNT - 1) % COUNT,
                    Home: 0, End: COUNT - 1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      select(next, true);
    });
  }

  // If Streamlit replaces the section elements (for example on a full rerun), apply the
  // current choice to the new ones so sections never stack.
  if (!window.__fowSectionWatch) {
    window.__fowSectionWatch = new MutationObserver(() => {
      const found = parts();
      if (!found || found.root.getAttribute("data-fow-init") !== "true") return;
      const current = window.__fowResultSection ?? 0;
      const stale = found.targets.some((target, number) => target.hasAttribute("data-fow-hidden") === (number === current))
        || found.tabs.some((tab, number) => (tab.getAttribute("aria-selected") === "true") !== (number === current));
      if (stale) select(current, false);
    });
  }
  const watched = document.querySelector(ROOT);
  if (watched && window.__fowSectionWatchRoot !== watched) {
    window.__fowSectionWatchRoot = watched;
    window.__fowSectionWatch.disconnect();
    window.__fowSectionWatch.observe(watched, {childList: true});
  }

  const meter = overlay?.querySelector("progress");
  const percent = overlay?.querySelector(".public-processing-percent");
  const status = overlay?.querySelector(".public-processing-status");
  const continueButton = overlay?.querySelector(".public-processing-continue");
  const preloading = Boolean(overlay && !overlay.hidden);
  const started = performance.now();
  let readyLastCheck = false;

  function plotReady(container) {
    const plot = container.querySelector(".js-plotly-plot");
    return plot?._fullLayout?._size?.w > 0 && !plot._promises?.length &&
      plot.querySelector("svg.main-svg");
  }

  function timelineReady(root) {
    const table = root.querySelector(".st-key-public-posting-timeline");
    return !table || Array.from(table.querySelectorAll("*")).some(
      node => node.shadowRoot?.querySelector("tbody svg") || node.querySelector("tbody svg")
    );
  }

  function finish(root) {
    // Charts have their real width now, so hidden sections may skip rendering entirely.
    root.setAttribute("data-fow-ready", "true");
    root.style.visibility = "";
    if (app) app.style.overflow = "";
    if (preloading) overlay.hidden = true;
  }

  function check() {
    const found = parts();
    if (!found || (preloading && (!overlay.isConnected || overlay.hidden))) return;
    const {root} = found;
    if (root.getAttribute("data-fow-ready") === "true" && !preloading) return;
    if (root.getAttribute("data-fow-init") !== "true") select(preloading ? 0 : window.__fowResultSection ?? 0, false);
    const charts = [...root.querySelectorAll('[data-testid="stPlotlyChart"]')];
    const ready = charts.length === expectedPlots && charts.every(plotReady) && timelineReady(root);
    if (ready && readyLastCheck) {
      if (!preloading) return finish(root);
      meter.value = 100;
      percent.textContent = "100%";
      status.textContent = "Your results are ready.";
      continueButton.hidden = true;
      window.setTimeout(() => finish(root), 450);
      return;
    }
    if (preloading && performance.now() - started > 30_000 && continueButton.hidden) {
      status.textContent = "Some charts are taking longer to draw.";
      continueButton.hidden = false;
    }
    readyLastCheck = ready;
    window.setTimeout(check, 100);
  }

  const found = parts();
  if (found) {
    if (preloading) found.root.style.visibility = "hidden";
    if (preloading && app) app.style.overflow = "hidden";
    continueButton?.addEventListener("click", () => finish(found.root));
  }
  check();
}
