"use strict";

// Response content is inserted as text, never as HTML.
// The view and its parameters are in the address after '#', so that a
// view can be linked to.

const PAGE = 50;
const $ = id => document.getElementById(id);
let charts = [];
let turn = 0;               // discards responses to superseded requests

// ---------------------------------------------------------------- helpers

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children.filter(child => child !== null && child !== undefined));
  return node;
}

async function api(path, parameters = {}) {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(parameters)) {
    for (const one of Array.isArray(value) ? value : [value]) {
      if (one !== null && one !== undefined && one !== "") query.append(name, one);
    }
  }
  let response;
  try {
    response = await fetch(`api/${path}?${query}`);
  } catch {
    throw new Error("The application is not answering.");
  }
  const answer = await response.json().catch(() => ({}));
  if (response.ok) return answer;
  const detail = answer.detail ?? answer.message ?? `HTTP ${response.status}`;
  throw new Error(typeof detail === "string" ? detail : detail.map(d => d.msg).join("; "));
}

const number = (value, digits = 3) => value === null || value === undefined ? "-" : value.toFixed(digits);
const signed = value => value === null || value === undefined ? "-" : (value > 0 ? "+" : "") + value.toFixed(3);
const range = item => item.low === null ? "-" : `${number(item.low)} to ${number(item.high)}`;
const signedRange = item => item.low === null ? "-" : `${signed(item.low)} to ${signed(item.high)}`;
const unique = values => [...new Set(values)].sort();
const text = value => typeof value === "string" ? value : JSON.stringify(value, null, 2);

function brief(input) {
  const values = Object.values(input ?? {}).map(v => typeof v === "string" ? v : JSON.stringify(v));
  const line = values.join(" | ");
  return line.length > 200 ? line.slice(0, 200) + "..." : line;
}

// columns: [heading, row => string or node, class]
function table(columns, rows, mark = () => false) {
  return element("div", {className: "scroll"}, element("table", {},
    element("thead", {}, element("tr", {}, ...columns.map(([name, , style]) =>
      element("th", {scope: "col", className: style ?? ""}, name)))),
    element("tbody", {}, ...rows.map(row => element("tr", {className: mark(row) ? "chosen" : ""},
      ...columns.map(([, value, style]) => element("td", {className: style ?? ""}, value(row) ?? "-")))))));
}

function choice(name, options, value, change) {
  const select = element("select", {}, ...options.map(option => {
    const [id, title] = Array.isArray(option) ? option : [option, option];
    return element("option", {value: id, selected: id === value}, title);
  }));
  select.addEventListener("change", () => change(select.value));
  return element("label", {}, name, select);
}

const link = (view, parameters, title) =>
  element("a", {href: address(view, parameters)}, title);

function address(view, parameters = {}) {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(parameters)) {
    for (const one of Array.isArray(value) ? value : [value]) if (one) query.append(name, one);
  }
  return `#${view}${query.size ? "?" + query : ""}`;
}

const go = (view, parameters) => { location.hash = address(view, parameters); };
const quiet = message => element("p", {className: "quiet"}, message);
const name = item => `${item.application}: ${item.models}, ${item.score}`
  + (item.limit ? `, limit ${item.limit}` : "") + ` (${item.series.split("/")[1]})`;

function pages(total, offset, change) {
  if (total <= PAGE) return null;
  const step = (title, to, disabled) => {
    const button = element("button", {type: "button", disabled}, title);
    button.addEventListener("click", () => change(to));
    return button;
  };
  return element("div", {className: "controls"},
    step("Previous", offset - PAGE, offset === 0),
    step("Next", offset + PAGE, offset + PAGE >= total),
    element("span", {className: "quiet"}, `${offset + 1} to ${Math.min(total, offset + PAGE)} of ${total}`));
}

// ----------------------------------------------------------------- charts

// The canvas requires resolved colours.
function colour(token) {
  const probe = element("span");
  probe.style.color = `var(--${token})`;
  document.body.append(probe);
  const value = getComputedStyle(probe).color;
  probe.remove();
  return value;
}

function canvas(description, height) {
  const node = element("canvas");
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", description);
  const box = element("div", {className: "chart"}, node);
  box.style.height = `${height}px`;
  return [box, node];
}

// chart.js measures its container: charts are created when the view is in
// the document.
const draw = (node, configuration) => { node.configuration = configuration; };

const axis = title => ({
  title: {display: true, text: title, color: colour("quiet")},
  ticks: {color: colour("quiet")}, grid: {color: colour("line")}, border: {display: false},
});

const whiskers = {
  id: "whiskers",
  beforeDatasetsDraw(chart, _, {points, stroke, zero, line}) {
    const {ctx, scales: {x, y}, chartArea} = chart;
    ctx.save();
    if (zero && x.min <= 0 && x.max >= 0) {
      ctx.strokeStyle = line;
      ctx.beginPath();
      ctx.moveTo(x.getPixelForValue(0), chartArea.top);
      ctx.lineTo(x.getPixelForValue(0), chartArea.bottom);
      ctx.stroke();
    }
    ctx.strokeStyle = stroke;
    ctx.lineWidth = 2;
    points.forEach((point, i) => {
      if (point.low === null) return;
      ctx.beginPath();
      ctx.moveTo(x.getPixelForValue(point.low), y.getPixelForValue(i));
      ctx.lineTo(x.getPixelForValue(point.high), y.getPixelForValue(i));
      ctx.stroke();
    });
    ctx.restore();
  },
};

// Means with 95% intervals, one line each. points: {label, mean, low, high}
// everything: points that set the scale, for charts with a shared one.
function intervals(points, title, zero = false, everything = points) {
  points = points.filter(point => point.mean !== null);
  if (!points.length) return null;

  const [box, node] = canvas(`${title}, with 95% intervals. The table has the values.`, 70 + 26 * points.length);
  const ends = everything.filter(p => p.mean !== null).flatMap(p => [p.mean, p.low ?? p.mean, p.high ?? p.mean]).concat(zero ? [0] : []);
  const [least, most] = [Math.min(...ends), Math.max(...ends)];
  const room = (most - least) * .05 || .05;
  const cut = value => value.length > 48 ? "..." + value.slice(-45) : value;

  draw(node, {
    type: "scatter",
    data: {datasets: [{
      data: points.map((p, i) => ({x: p.mean, y: i})),
      backgroundColor: colour("higher"), borderColor: colour("surface"), borderWidth: 2,
      pointRadius: 6, pointHoverRadius: 7, pointHitRadius: 14,
    }]},
    options: {
      animation: false, maintainAspectRatio: false,
      scales: {
        x: {...axis(title), min: least - room, max: most + room,
            ticks: {color: colour("quiet"), includeBounds: false}},
        y: {min: -.5, max: points.length - .5, reverse: true, grid: {display: false}, border: {display: false},
            afterBuildTicks: scale => { scale.ticks = points.map((_, value) => ({value})); },
            ticks: {autoSkip: false, color: colour("text"), callback: value => cut(points[value]?.label ?? "")}},
      },
      plugins: {
        legend: {display: false},
        whiskers: {points, stroke: colour("higher"), zero, line: colour("quiet")},
        tooltip: {callbacks: {label: item => {
          const p = points[item.dataIndex];
          const f = zero ? signed : number;
          return [p.label, `${f(p.mean)} (${p.low === null ? "no interval" : `${f(p.low)} to ${f(p.high)}`})`];
        }}},
      },
    },
    plugins: [whiskers],
  });
  return box;
}

function histogram(bars, select) {
  const [box, node] = canvas("Rows by difference. The table has the rows.", 260);
  draw(node, {
    type: "bar",
    data: {
      labels: bars.map(bar => signed(bar.high > 0 ? bar.high : bar.low)),
      datasets: [{
        data: bars.map(bar => bar.rows),
        backgroundColor: bars.map(bar => colour(bar.high > 0 ? "higher" : "lower")),
        borderRadius: 4, categoryPercentage: 1, barPercentage: .92, minBarLength: 0,
      }],
    },
    options: {
      animation: false, maintainAspectRatio: false,
      interaction: {mode: "index", intersect: false},
      onClick: (_, items) => { if (items.length) select(bars[items[0].index]); },
      onHover: (event, items) => { event.native.target.style.cursor = items.length ? "pointer" : ""; },
      scales: {
        x: {...axis("Difference from the reference, up to"), grid: {display: false}},
        y: {...axis("Rows"), beginAtZero: true, ticks: {color: colour("quiet"), precision: 0}},
      },
      plugins: {legend: {display: false}, tooltip: {callbacks: {
        title: items => `${signed(bars[items[0].dataIndex].low)} to ${signed(bars[items[0].dataIndex].high)}`,
        label: item => `${item.raw} rows`,
      }}},
    },
  });
  return box;
}

// ------------------------------------------------------------------ views

async function evaluations() {
  const found = await api("evaluations");
  if (!found.length) return [quiet("No evaluations are stored on this host. Start one with: marigold application evaluate <name>")];

  return [table([
    ["Application", e => e.application],
    ["Dataset", e => e.dataset],
    ["Models", e => e.models, "wide"],
    ["State", e => element("span", {className: ["failed", "stopped"].includes(e.state) ? "bad" : ""}, e.state)],
    ["Rows", e => `${e.rows} of ${e.total ?? "?"}`, "number"],
    ["Limit", e => e.limit?.toString(), "number"],
    ["Failed", e => e.failed.toString(), "number"],
    ["Finished", e => e.finished_at?.slice(0, 16).replace("T", " ")],
    ["Run", e => e.run],
    ["Problem", e => e.problem ?? "", "wide"],
  ], found)];
}

async function scores(at) {
  const group = at.get("group") === "model" ? "model" : "dataset";
  let all = await api("scores");
  if (!all.length) return [quiet("No scores are stored on this host.")];

  const models = unique(all.map(s => s.models));
  const uses = models.map(m => all.filter(s => s.models === m).length);
  // Default reference: the models with the most scores.
  const reference = models.includes(at.get("reference")) ? at.get("reference") : models[uses.indexOf(Math.max(...uses))];
  if (group === "model") all = await api("scores", {reference});

  const set = (key, value) => go("scores", {...Object.fromEntries(at), [key]: value});
  const filters = [["application", "Application"], ["dataset", "Dataset"], ["models", "Models"], ["score", "Score"]];
  const shown = all.filter(s => filters.every(([key]) => !at.get(key) || s[key] === at.get(key)));

  const parts = [element("div", {className: "controls"},
    choice("Group by", [["dataset", "Dataset"], ["model", "Models"]], group, value => set("group", value)),
    ...filters.map(([key, title]) =>
      choice(title, [["", "All"], ...unique(all.map(s => s[key]))], at.get(key) ?? "", value => set(key, value))),
    group === "model" ? choice("Reference", models, reference, value => set("reference", value)) : null)];

  const columns = [
    ["Rows", s => s.rows.toString(), "number"],
    ["Errors", s => s.errors.toString(), "number"],
    ["Mean", s => number(s.mean), "number"],
    ["95% interval", range, "number"],
    ["Median time (s)", s => number(s.median_seconds, 2), "number"],
    ["", s => link("rows", {series: s.series}, "Rows")],
    ["", s => link("compare", {reference: s.series}, "Compare")],
  ];
  const several = unique(shown.map(s => s.application)).length > 1;
  const partly = s => (s.limit ? `, limit ${s.limit}` : "") + (s.state === "finished" ? "" : ` (${s.state})`);

  if (!shown.length) parts.push(quiet("No scores match the filters."));

  if (group === "dataset") {
    for (const sha256 of new Set(shown.map(s => s.dataset_sha256))) {
      const rows = shown.filter(s => s.dataset_sha256 === sha256).sort((a, b) => (b.mean ?? -Infinity) - (a.mean ?? -Infinity));
      parts.push(
        element("h2", {}, rows[0].dataset),
        intervals(rows.map(s => ({...s, label: `${several ? s.application + ", " : ""}${s.models}, ${s.score}${partly(s)}`})), "Mean score"),
        table([
          ["Application", s => s.application], ["Models", s => s.models, "wide"],
          ["Score", s => s.score + partly(s)], ...columns,
        ], rows));
    }
  } else {
    parts.push(quiet("Charts show the difference from the reference on the same dataset. Means of different datasets are not comparable."));
    for (const model of unique(shown.map(s => s.models))) {
      const rows = shown.filter(s => s.models === model);
      parts.push(
        element("h2", {}, model + (model === reference ? " (reference)" : "")),
        model === reference ? null : intervals(
          rows.filter(s => s.difference).map(s => ({
            ...s.difference, label: `${s.dataset}, ${several ? s.application + ", " : ""}${s.score}${partly(s)}`,
          })), "Difference from the reference", true, shown.filter(s => s.difference).map(s => s.difference)),
        table([
          ["Dataset", s => s.dataset], ["Application", s => s.application], ["Score", s => s.score + partly(s)],
          ...(model === reference ? [] : [
            ["Difference", s => signed(s.difference?.mean), "number"],
            ["95% interval of difference", s => s.difference ? signedRange(s.difference) : "-", "number"],
          ]),
          ...columns,
        ], rows));
    }
  }
  return parts;
}

async function compare(at) {
  const all = await api("scores");
  if (!all.length) return [quiet("No scores are stored on this host.")];

  // Default reference: the first with another score on its dataset.
  const reference = all.find(s => s.series === at.get("reference"))
    ?? all.find(s => all.some(o => o !== s && o.dataset_sha256 === s.dataset_sha256)) ?? all[0];
  const possible = all.filter(s => s.dataset_sha256 === reference.dataset_sha256 && s !== reference);
  const chosen = at.getAll("series").filter(id => possible.some(s => s.series === id));

  const boxes = possible.map(s => element("input", {type: "checkbox", value: s.series, checked: chosen.includes(s.series)}));
  boxes.forEach(box => box.addEventListener("change", () =>
    go("compare", {reference: reference.series, series: boxes.filter(b => b.checked).map(b => b.value)})));

  const parts = [
    element("div", {className: "controls"}, choice("Reference",
      all.map(s => [s.series, `${s.dataset}: ${name(s)}`]), reference.series,
      value => go("compare", {reference: value, series: all.find(s => s.series === value).dataset_sha256 === reference.dataset_sha256 ? chosen : []}))),
    possible.length
      ? element("fieldset", {}, element("legend", {}, `Compare with, on ${reference.dataset}`),
          ...possible.map((s, i) => element("label", {}, boxes[i], " ", name(s))))
      : quiet("No other scores are stored for this dataset."),
  ];
  if (!chosen.length) return parts;

  const found = await api("compare", {reference: reference.series, series: chosen});
  const shown = found.find(c => c.series === at.get("shown")) ?? found[0];
  const label = c => name(all.find(s => s.series === c.series));
  const set = more => go("compare", {reference: reference.series, series: chosen, shown: shown.series, ...more});

  parts.push(
    element("h2", {}, "Overview"),
    quiet("Difference: score minus the reference, for each row scored in both."),
    intervals(found.map(c => ({label: label(c), mean: c.difference, low: c.low, high: c.high})), "Mean difference", true),
    table([
      ["Compared", c => found.length > 1 ? link("compare", {reference: reference.series, series: chosen, shown: c.series}, label(c)) : label(c), "wide"],
      ["Pairs", c => c.pairs.toString(), "number"],
      ["Unpaired", c => c.unpaired.toString(), "number"],
      ["Reference mean", c => number(c.reference_mean), "number"],
      ["Mean", c => number(c.mean), "number"],
      ["Difference", c => signed(c.difference), "number"],
      ["95% interval", signedRange, "number"],
      ["Higher", c => c.higher.toString(), "number"],
      ["Equal", c => c.equal.toString(), "number"],
      ["Lower", c => c.lower.toString(), "number"],
      ["Notices", c => c.notices.join("; "), "wide"],
    ], found, c => found.length > 1 && c === shown),
    element("h2", {}, `Rows that differ: ${label(shown)}`));

  if (!shown.histogram.length) {
    parts.push(quiet(`No differences: all ${shown.equal} pairs have equal scores.`));
    return parts;
  }

  const bar = at.has("low") && at.has("high") ? {low: at.get("low"), high: at.get("high")} : {};
  const show = at.get("show") || "different";
  const offset = Number(at.get("offset") ?? 0);
  const rows = await api("differences", {reference: reference.series, series: shown.series, show, ...bar, limit: PAGE, offset});

  parts.push(
    quiet(`${shown.higher} higher, ${shown.lower} lower. ${shown.equal} equal, not drawn. Select a bar to list its rows.`),
    histogram(shown.histogram, chosenBar => set({low: String(chosenBar.low), high: String(chosenBar.high)})),
    element("div", {className: "controls"},
      choice("Show", [["different", "Different"], ["higher", "Higher"], ["lower", "Lower"], ["equal", "Equal"]], show, value => set({show: value})),
      bar.low === undefined ? null : element("span", {}, `Difference ${signed(Number(bar.low))} to ${signed(Number(bar.high))} `, link("compare", {reference: reference.series, series: chosen, shown: shown.series}, "Show all"))),
    table([
      ["Row", r => opener(r.id, shown.series)],
      ["Input", r => brief(r.input), "wide"],
      ["Reference", r => number(r.reference), "number"],
      ["Compared", r => number(r.value), "number"],
      ["Difference", r => signed(r.difference), "number"],
    ], rows.items),
    pages(rows.total, offset, to => set({show, ...bar, offset: String(to)})));
  return parts;
}

async function rows(at) {
  const all = await api("scores");
  if (!all.length) return [quiet("No scores are stored on this host.")];

  const series = all.find(s => s.series === at.get("series")) ?? all[0];
  const offset = Number(at.get("offset") ?? 0);
  const fields = ["show", "minimum", "maximum", "text"];
  const now = Object.fromEntries(fields.map(field => [field, at.get(field) ?? ""]));
  const set = more => go("rows", {series: series.series, ...now, ...more});
  const found = await api("rows", {series: series.series, ...now, limit: PAGE, offset});

  const entry = (field, title, type) => {
    const input = element("input", {type, value: now[field], step: "any"});
    input.addEventListener("change", () => set({[field]: input.value}));
    return element("label", {}, title, input);
  };

  return [
    element("div", {className: "controls"},
      choice("Scores", all.map(s => [s.series, `${s.dataset}: ${name(s)}`]), series.series, value => set({series: value})),
      choice("Show", [["", "All"], ["scored", "Scored"], ["errors", "Errors"]], now.show, value => set({show: value})),
      entry("minimum", "Lowest score", "number"), entry("maximum", "Highest score", "number"),
      entry("text", "Text", "search")),
    quiet(`${found.total} rows`),
    table([
      ["Row", r => opener(r.id, series.series)],
      ["Input", r => brief(r.input), "wide"],
      ["Score", r => number(r.score), "number"],
      ["Time (s)", r => number(r.seconds, 2), "number"],
      ["Error", r => element("span", {className: "bad"}, r.error ?? ""), "wide"],
    ], found.items),
    pages(found.total, offset, to => set({offset: String(to)})),
  ];
}

function opener(id, series) {
  const button = element("button", {type: "button", className: "link"}, id);
  button.addEventListener("click", async () => {
    let parts;
    try {
      const row = await api("row", {series, id});
      parts = [
        element("h2", {}, `${row.dataset}: ${row.id}`),
        element("h3", {}, "Input"), element("pre", {}, text(row.input)),
        element("h3", {}, "Expected"), element("pre", {}, text(row.expected)),
        ...row.results.flatMap(result => [
          element("h3", {}, `${result.application}: ${result.models} (${result.run})`),
          element("p", {}, Object.entries(result.scores).map(([score, value]) => `${score} ${number(value)}`).join(", ")),
          result.error ? element("p", {className: "bad"}, result.error) : element("pre", {}, text(result.output)),
        ]),
      ];
    } catch (error) {
      parts = [element("p", {className: "bad"}, error.message)];
    }
    $("detail").replaceChildren(...parts);
    if (!$("row").open) $("row").showModal();
  });
  return button;
}

// ---------------------------------------------------------------- routing

const views = {evaluations, scores, compare, rows};

async function show() {
  const [name, query] = location.hash.slice(1).split("?");
  const view = Object.hasOwn(views, name) ? name : "evaluations";
  const mine = ++turn;

  document.querySelectorAll("nav a").forEach(a =>
    a.getAttribute("href") === "#" + view ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));

  let parts;
  try {
    parts = await views[view](new URLSearchParams(query));
  } catch (error) {
    parts = [element("p", {className: "bad", role: "alert"}, error.message)];
  }
  if (mine !== turn) return;

  charts.forEach(chart => chart.destroy());
  const place = view === $("view").dataset.view ? scrollY : 0;
  $("view").dataset.view = view;
  $("view").replaceChildren(...parts.filter(Boolean));
  charts = [...$("view").querySelectorAll("canvas")].map(node => new Chart(node, node.configuration));
  scrollTo(0, place);
}

$("close").addEventListener("click", () => $("row").close());
addEventListener("hashchange", show);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", show);
show();
