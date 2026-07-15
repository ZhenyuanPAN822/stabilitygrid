import { compact, number, percent } from "./state.js";

const NS = "http://www.w3.org/2000/svg";

function svg(tag, attrs = {}, text = "") {
  const element = document.createElementNS(NS, tag);
  Object.entries(attrs).forEach(([key, value]) => element.setAttribute(key, String(value)));
  if (text) element.textContent = text;
  return element;
}

function clear(element) {
  while (element.firstChild) element.firstChild.remove();
}

function statusClass(status) {
  return ["resilient", "capital_breach", "liquidity_watch", "default"].includes(status) ? status : "resilient";
}

export function renderNetwork(chart, analysis, onInspect) {
  clear(chart);
  const result = analysis.result;
  const rows = result.institutions;
  const rowById = new Map(rows.map((row) => [row.id, row]));
  const centrality = result.network.centrality || [];
  const scoreById = new Map(centrality.map((row) => [row.id, row]));
  const width = 900;
  const height = 520;
  const defs = svg("defs");
  const marker = svg("marker", { id: "arrow", viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 5, markerHeight: 5, orient: "auto-start-reverse" });
  marker.append(svg("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#5e8279" }));
  defs.append(marker);
  chart.append(defs);

  const ordered = [...rows].sort((a, b) => (scoreById.get(b.id)?.systemic_score || 0) - (scoreById.get(a.id)?.systemic_score || 0));
  const positions = new Map();
  ordered.forEach((row, index) => {
    if (index === 0 && ordered.length > 3) {
      positions.set(row.id, { x: width * 0.5, y: height * 0.5 });
      return;
    }
    const ringIndex = ordered.length > 3 ? index - 1 : index;
    const ringCount = ordered.length > 3 ? ordered.length - 1 : ordered.length;
    const angle = -Math.PI / 2 + (Math.PI * 2 * ringIndex) / Math.max(1, ringCount) + (index % 2 ? 0.08 : -0.04);
    const radiusX = ordered.length > 7 ? 330 : 290;
    const radiusY = ordered.length > 7 ? 195 : 180;
    positions.set(row.id, { x: width * 0.5 + Math.cos(angle) * radiusX, y: height * 0.5 + Math.sin(angle) * radiusY });
  });

  const exposureMax = Math.max(...result.network.edges.map((edge) => Number(edge.amount) || 0), 1);
  const edgeLayer = svg("g", { "aria-hidden": "true" });
  result.network.edges.forEach((edge, index) => {
    const start = positions.get(edge.lender_id);
    const end = positions.get(edge.borrower_id);
    if (!start || !end) return;
    const dx = end.x - start.x;
    const dy = end.y - start.y;
    const bend = ((index % 3) - 1) * 18;
    const length = Math.hypot(dx, dy) || 1;
    const controlX = (start.x + end.x) / 2 - (dy / length) * bend;
    const controlY = (start.y + end.y) / 2 + (dx / length) * bend;
    const className = rowById.get(edge.borrower_id)?.defaulted ? "network-edge is-default" : "network-edge";
    const path = svg("path", {
      d: `M ${start.x} ${start.y} Q ${controlX} ${controlY} ${end.x} ${end.y}`,
      class: className,
      "stroke-width": 0.7 + 4 * Math.sqrt((Number(edge.amount) || 0) / exposureMax),
      "marker-end": "url(#arrow)",
    });
    const title = svg("title", {}, `${edge.lender_id} → ${edge.borrower_id}: ${compact(edge.amount)} · LGD ${percent(edge.lgd)}`);
    path.append(title);
    edgeLayer.append(path);
  });
  chart.append(edgeLayer);

  const nodeLayer = svg("g");
  ordered.forEach((row) => {
    const point = positions.get(row.id);
    const systemic = Number(scoreById.get(row.id)?.systemic_score || 0);
    const radius = Math.max(24, Math.min(45, 24 + systemic * 150));
    const group = svg("g", { class: `network-node node-${statusClass(row.status)}`, transform: `translate(${point.x} ${point.y})`, tabindex: 0, role: "button", "aria-label": `${row.name}, ${row.status}` });
    group.append(svg("circle", { r: radius }));
    group.append(svg("circle", { r: Math.max(8, radius - 7), fill: "none", "stroke-opacity": ".22", "stroke-dasharray": "2 4" }));
    group.append(svg("text", { y: 3 }, row.id));
    group.append(svg("text", { y: radius + 15, class: "node-type" }, row.kind.toUpperCase().replaceAll("_", " ")));
    const inspect = () => {
      nodeLayer.querySelectorAll(".network-node").forEach((node) => node.classList.remove("is-selected"));
      group.classList.add("is-selected");
      onInspect(row, scoreById.get(row.id) || {});
    };
    group.addEventListener("click", inspect);
    group.addEventListener("mouseenter", inspect);
    group.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") inspect(); });
    nodeLayer.append(group);
  });
  chart.append(nodeLayer);
  if (ordered.length) onInspect(ordered[0], scoreById.get(ordered[0].id) || {});
}

export function renderMatrix(chart, analysis, onInspect) {
  clear(chart);
  const rows = analysis.result.institutions;
  const scenario = analysis.result.scenario;
  const width = 520;
  const height = 520;
  const pad = { left: 58, right: 22, top: 28, bottom: 58 };
  const xMin = Math.min(-0.08, ...rows.map((row) => Number(row.capital_ratio) - 0.02));
  const xMax = Math.max(0.18, ...rows.map((row) => Number(row.capital_ratio) + 0.02));
  const yMax = Math.max(2.5, ...rows.map((row) => Math.min(4, Number(row.liquidity_ratio) || 0)));
  const x = (value) => pad.left + ((value - xMin) / (xMax - xMin)) * (width - pad.left - pad.right);
  const y = (value) => height - pad.bottom - (Math.min(yMax, Math.max(0, value)) / yMax) * (height - pad.top - pad.bottom);
  const thresholdX = x(Number(scenario.capital_threshold));
  const thresholdY = y(1);
  chart.append(svg("rect", { x: thresholdX, y: pad.top, width: width - pad.right - thresholdX, height: thresholdY - pad.top, fill: "#15362a", "fill-opacity": ".24" }));
  chart.append(svg("rect", { x: pad.left, y: pad.top, width: thresholdX - pad.left, height: thresholdY - pad.top, fill: "#5a4318", "fill-opacity": ".18" }));
  chart.append(svg("rect", { x: pad.left, y: thresholdY, width: width - pad.left - pad.right, height: height - pad.bottom - thresholdY, fill: "#54211c", "fill-opacity": ".16" }));
  for (let tick = 0; tick <= 4; tick += 1) {
    const gx = pad.left + (tick / 4) * (width - pad.left - pad.right);
    const gy = pad.top + (tick / 4) * (height - pad.top - pad.bottom);
    chart.append(svg("line", { x1: gx, y1: pad.top, x2: gx, y2: height - pad.bottom, class: "matrix-grid-line" }));
    chart.append(svg("line", { x1: pad.left, y1: gy, x2: width - pad.right, y2: gy, class: "matrix-grid-line" }));
    chart.append(svg("text", { x: gx, y: height - 36, class: "matrix-axis-text", "text-anchor": "middle" }, percent(xMin + (tick / 4) * (xMax - xMin), 0)));
    chart.append(svg("text", { x: 48, y: gy + 3, class: "matrix-axis-text", "text-anchor": "end" }, number(yMax * (1 - tick / 4), 1)));
  }
  chart.append(svg("line", { x1: thresholdX, y1: pad.top, x2: thresholdX, y2: height - pad.bottom, class: "matrix-threshold" }));
  chart.append(svg("line", { x1: pad.left, y1: thresholdY, x2: width - pad.right, y2: thresholdY, class: "matrix-threshold" }));
  chart.append(svg("text", { x: width / 2, y: height - 8, class: "matrix-label", "text-anchor": "middle" }, "CAPITAL RATIO →"));
  chart.append(svg("text", { x: 14, y: height / 2, class: "matrix-label", transform: `rotate(-90 14 ${height / 2})`, "text-anchor": "middle" }, "LIQUIDITY COVERAGE →"));
  chart.append(svg("text", { x: width - pad.right - 8, y: pad.top + 14, class: "matrix-label", "text-anchor": "end" }, "BUFFERED"));
  chart.append(svg("text", { x: pad.left + 8, y: height - pad.bottom - 10, class: "matrix-label" }, "DUAL PRESSURE"));
  rows.forEach((row) => {
    const cx = x(Number(row.capital_ratio));
    const cy = y(Number(row.liquidity_ratio));
    const radius = row.defaulted ? 11 : 8;
    const circle = svg("circle", { cx, cy, r: radius, class: `matrix-node ${statusClass(row.status)}`, tabindex: 0, role: "button" });
    circle.append(svg("title", {}, `${row.name}: capital ${percent(row.capital_ratio)}, liquidity ${number(row.liquidity_ratio, 2)}×`));
    circle.addEventListener("click", () => onInspect(row, {}));
    chart.append(circle);
    chart.append(svg("text", { x: cx, y: cy - radius - 6, class: "matrix-node-label" }, row.id));
  });
}

export function renderTimeline(container, analysis) {
  container.replaceChildren();
  const rounds = analysis.result.cascade.rounds || [];
  rounds.forEach((round) => {
    const article = document.createElement("article");
    article.className = `cascade-round${round.new_defaults?.length ? " has-default" : ""}`;
    const index = document.createElement("span");
    index.textContent = `R${String(round.round).padStart(2, "0")}`;
    const title = document.createElement("h4");
    title.textContent = round.label;
    article.append(index, title);
    const events = round.events || [];
    const losses = events.filter((item) => ["counterparty_loss", "fire_sale"].includes(item.kind)).reduce((sum, item) => sum + Number(item.amount || 0), 0);
    const funding = events.filter((item) => ["deposit_runoff", "wholesale_withdrawal", "funding_contagion"].includes(item.kind)).reduce((sum, item) => sum + Number(item.amount || 0), 0);
    const source = document.createElement("p");
    source.textContent = round.source_defaults?.length ? `Source: ${round.source_defaults.join(", ")}` : "Initial balance-sheet shock";
    const defaults = document.createElement("p");
    const bold = document.createElement("b");
    bold.textContent = round.new_defaults?.length ? round.new_defaults.join(", ") : "NO NEW DEFAULT";
    defaults.append("New: ", bold);
    const loss = document.createElement("p");
    loss.textContent = `Capital loss: ${compact(losses)}`;
    const outflow = document.createElement("p");
    outflow.textContent = `Liquidity flow: ${compact(funding)}`;
    article.append(source, defaults, loss, outflow);
    container.append(article);
  });
}
