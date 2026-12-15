// Keep Plotly's formatting, but place its hover details in one HTML tooltip.
(() => {
  const version = "__FOW_APP_VERSION__";
  if (window.__fowHtmlHoverVersion === version) return;
  const chartSelector = '[data-testid="stPlotlyChart"]';
  const plotSelector = `${chartSelector} .js-plotly-plot`;
  const plots = [...document.querySelectorAll(plotSelector)];
  // The retired cleanup used off(); Plotly exposes removeListener() instead.
  const bridges = plots.filter(plot => !plot.off && typeof plot.removeListener === "function");
  bridges.forEach(plot => { plot.off = plot.removeListener; });
  try {
    window.__fowChartHoverCleanup?.();
  } finally {
    bridges.forEach(plot => { delete plot.off; });
    delete window.__fowChartHoverCleanup;
  }
  // A scan queued by the retired handler must not bind itself again.
  plots.forEach(plot => { plot.dataset.fowStableHoverV2098Bound = "true"; });
  document.querySelectorAll(
    '[data-testid="stPlotlyChart"] [data-fow-retained-hover], ' +
    '[data-testid="stPlotlyChart"] svg[data-fow-sticky-tooltip="true"]'
  ).forEach(overlay => overlay.remove());

  const tooltip = document.createElement("div");
  tooltip.className = "fow-chart-tooltip";
  tooltip.setAttribute("role", "tooltip");
  tooltip.hidden = true;
  document.body.appendChild(tooltip);
  const bindings = new Map();
  let active, content = "", width = 0, height = 0;
  const hide = () => {
    if (!active && tooltip.hidden) return;
    active = undefined;
    tooltip.hidden = true;
  };
  const position = event => {
    const x = Math.max(12, Math.min(event.clientX + 14, window.innerWidth - width - 12));
    const y = Math.max(12, event.clientY + 14 + height <= window.innerHeight - 12
      ? event.clientY + 14 : event.clientY - height - 14);
    tooltip.style.left = `${x}px`;
    tooltip.style.top = `${y}px`;
  };
  const textLines = text => {
    if (!text) return [];
    const lines = [...text.querySelectorAll("tspan.line")];
    return (lines.length ? lines.map(line => line.textContent) : [text.textContent])
      .map(line => line.trim()).filter(Boolean);
  };
  // Selections stay in the public dashboard and never change the source data.
  const selections = new Map();
  function clearSelection(plot) {
    const selected = selections.get(plot);
    if (!selected) return;
    selected.mark?.classList.remove("fow-picked");
    selected.outline?.remove();
    delete plot.dataset.fowHighlight;
    selections.delete(plot);
  }
  function highlight(plot, point) {
    if (!point) return;
    const type = point.fullData.type;
    const key = [type, point.curveNumber, point.pointNumber].join(":");
    const toggle = selections.get(plot)?.key === key;
    clearSelection(plot);
    if (toggle) return;
    if (type === "heatmap") {
      // Plotly renders the cells as one image. Use the axes to outline the clicked cell.
      const layer = plot.querySelector(".heatmaplayer");
      if (!layer || !Array.isArray(point.pointNumber)) return;
      const [row, col] = point.pointNumber;
      const outline = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      for (const [axis, index, pos, size] of [[point.xaxis, col, "x", "width"], [point.yaxis, row, "y", "height"]]) {
        const a = axis.l2p(index - .5), b = axis.l2p(index + .5);
        outline.setAttribute(pos, Math.min(a, b) + 1.5);
        outline.setAttribute(size, Math.max(1, Math.abs(b - a) - 3));
      }
      outline.setAttribute("class", "fow-cell-outline");
      layer.appendChild(outline);
      selections.set(plot, {key, outline});
    } else if (type === "bar" || type === "scatter") {
      // Plotly stores the trace on the first datum, not on every individual mark.
      const selector = type === "bar" ? ".barlayer .trace" : ".scatterlayer .trace";
      const trace = [...plot.querySelectorAll(selector)].find(node =>
        node.__data__?.[0]?.trace?.index === point.curveNumber);
      const mark = trace && [...trace.querySelectorAll(".point")].find(node =>
        node.__data__?.i === point.pointNumber);
      if (!mark) return;
      mark.classList.add("fow-picked");
      selections.set(plot, {key, mark});
    } else return;
    plot.dataset.fowHighlight = type;
  }
  function bind(plot) {
    const previous = bindings.get(plot);
    if (previous && previous.on === plot.on) return;
    if (previous) unbind(plot, previous);
    if (typeof plot.on !== "function" || typeof plot.removeListener !== "function") return;
    plot.dataset.fowStableHoverV2098Bound = "true";
    const leave = () => { if (active === plot) hide(); };
    const move = event => { if (active === plot) position(event); };
    const hover = data => {
      const event = data?.event?.touches?.[0] || data?.event;
      const groups = plot.querySelectorAll('.hoverlayer:not([data-fow-retained-hover]) g.hovertext');
      const lines = [...groups].flatMap(group => [
        ...textLines(group.querySelector("text.nums")), ...textLines(group.querySelector("text.name"))
      ]);
      if (!lines.length || !Number.isFinite(event?.clientX) || !Number.isFinite(event?.clientY)) {
        delete plot.dataset.fowHtmlHover;
        hide();
        return;
      }
      const next = lines.join("\n");
      const changed = next !== content;
      if (changed) {
        tooltip.replaceChildren(...lines.map(line => {
          const row = document.createElement("div");
          row.textContent = line;
          return row;
        }));
        content = next;
      }
      tooltip.hidden = false;
      if (active !== plot || changed) {
        const bounds = tooltip.getBoundingClientRect();
        width = bounds.width;
        height = bounds.height;
      }
      active = plot;
      plot.dataset.fowHtmlHover = "true";
      position(event);
    };
    const pick = event => highlight(plot, event.points?.[0]);
    const reset = () => clearSelection(plot);
    if (plot.closest?.(".st-key-public-results-tabs")) {
      plot.on("plotly_click", pick);
      plot.on("plotly_afterplot", reset);
    }
    plot.on("plotly_hover", hover);
    plot.on("plotly_unhover", leave);
    plot.addEventListener("pointermove", move, {passive: true});
    plot.addEventListener("mouseleave", leave);
    // Plotly.purge deletes its public event methods before the DOM is removed.
    bindings.set(plot, {pick, reset, hover, leave, move, on: plot.on, removeListener: plot.removeListener.bind(plot)});
  }
  function unbind(plot, handlers) {
    clearSelection(plot);
    handlers.removeListener("plotly_click", handlers.pick);
    handlers.removeListener("plotly_afterplot", handlers.reset);
    handlers.removeListener("plotly_hover", handlers.hover);
    handlers.removeListener("plotly_unhover", handlers.leave);
    plot.removeEventListener("pointermove", handlers.move);
    plot.removeEventListener("mouseleave", handlers.leave);
    delete plot.dataset.fowHtmlHover;
    if (active === plot) hide();
    bindings.delete(plot);
  }
  plots.forEach(bind);
  // Discover new chart roots; SVG hover mutations never trigger chart scans.
  const svgNamespace = "http://www.w3.org/2000/svg";
  const observer = new MutationObserver(records => {
    const candidates = new Set();
    let removed = false;
    for (const record of records) {
      if (record.target.namespaceURI === svgNamespace || tooltip.contains(record.target)) continue;
      const chart = record.target.closest?.(chartSelector);
      if (chart) chart.querySelectorAll(".js-plotly-plot").forEach(plot => candidates.add(plot));
      for (const node of record.addedNodes) {
        if (node.nodeType !== 1 || node.namespaceURI === svgNamespace) continue;
        if (node.matches(plotSelector)) candidates.add(node);
        else node.querySelectorAll(plotSelector).forEach(plot => candidates.add(plot));
      }
      removed ||= [...record.removedNodes].some(node => node.nodeType === 1 && node.namespaceURI !== svgNamespace);
    }
    candidates.forEach(bind);
    if (removed) for (const [plot, handlers] of bindings) if (!plot.isConnected) unbind(plot, handlers);
  });
  observer.observe(document.body, {childList: true, subtree: true});
  const escape = event => {
    if (event.key !== "Escape") return;
    hide();
    for (const plot of selections.keys()) clearSelection(plot);
  };
  window.addEventListener("scroll", hide, {capture: true, passive: true});
  window.addEventListener("resize", hide);
  document.addEventListener("keydown", escape);
  window.__fowHtmlHoverVersion = version;
  window.__fowChartHoverCleanup = () => {
    observer.disconnect();
    for (const [plot, handlers] of bindings) unbind(plot, handlers);
    window.removeEventListener("scroll", hide, true);
    window.removeEventListener("resize", hide);
    document.removeEventListener("keydown", escape);
    tooltip.remove();
    delete window.__fowHtmlHoverVersion;
    delete window.__fowChartHoverCleanup;
  };
})();
