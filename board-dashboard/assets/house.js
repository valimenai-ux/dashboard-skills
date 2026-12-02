/* board-dashboard house.js
 * The only code that touches the chart library. Every colour, font and size
 * comes from the embedded tokens (T); every number shown was computed and
 * formatted by build.py. Do not edit: check.py verifies this file byte for byte.
 */
var house = (function () {
  "use strict";

  var P = window.Plotly;
  try { delete window.Plotly; } catch (ignore) { window.Plotly = undefined; }

  var HALF = 1 / 2;
  var SVG_NS = "http://www.w3.org/2000/svg";
  var T = null;
  var D = null;
  var state = null;
  var customViews = {};
  var KEYS = ["view", "basis", "window", "set", "gsib", "banks", "fit", "unit", "ma", "selftest"];
  var PNG_FUNCTIONS = ["rankBars", "trendLine", "bridge", "stack", "ratioStrip"];

  /* ---------------------------------------------------------------- utilities */

  function all(selector, root) { return Array.prototype.slice.call((root || document).querySelectorAll(selector)); }
  function one(selector, root) { return (root || document).querySelector(selector); }
  function readJSON(id) { return JSON.parse(document.getElementById(id).textContent); }
  function isObject(x) { return x !== null && typeof x === "object" && !Array.isArray(x); }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }
  function given(x) { return x !== null && x !== undefined; }
  function last(list) { return list[list.length - 1]; }
  function bold(text) { return "<b>" + text + "</b>"; }
  function px(n) { return n + T.css.unit; }
  function indexes(list) { return list.map(function (ignore, i) { return i; }); }

  function merge(a, b) {
    var out = isObject(a) ? clone(a) : {};
    Object.keys(b || {}).forEach(function (k) {
      out[k] = (isObject(b[k]) && isObject(out[k])) ? merge(out[k], b[k]) : b[k];
    });
    return out;
  }

  function resolveTokens(raw) {
    function look(path) { return path.split(".").reduce(function (node, part) { return node[part]; }, raw); }
    function walk(node) {
      if (Array.isArray(node)) { return node.map(walk); }
      if (isObject(node)) {
        var out = {};
        Object.keys(node).forEach(function (k) { out[k] = walk(node[k]); });
        return out;
      }
      if (typeof node === "string" && node.charAt(0) === "@") { return walk(look(node.slice(1))); }
      return node;
    }
    return walk(raw);
  }

  function lastIndex(ys, upTo) {
    var i = given(upTo) ? upTo : ys.length - 1;
    for (; i >= 0; i -= 1) { if (given(ys[i])) { return i; } }
    return -1;
  }

  function make(tag, className, text) {
    var el = document.createElement(tag);
    if (className) { el.className = className; }
    if (given(text)) { el.textContent = text; }
    return el;
  }

  function svg(tag, attrs) {
    var el = document.createElementNS(SVG_NS, tag);
    Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
    return el;
  }

  function wrapText(text, chars) {
    var lines = [];
    var current = "";
    String(text).split(" ").forEach(function (word) {
      if (current && current.length + 1 + word.length > chars) { lines.push(current); current = word; }
      else { current = current ? current + " " + word : word; }
    });
    if (current) { lines.push(current); }
    return lines;
  }

  function charsFor(width, fontSize) { return Math.max(1, Math.floor(width / (fontSize * T.chart.label.char_em))); }

  /* ---------------------------------------------------------------- state and routing */

  function parseHash() {
    var out = {};
    location.hash.replace(/^#/, "").split("&").forEach(function (pair) {
      var i = pair.indexOf("=");
      if (i > 0) { out[decodeURIComponent(pair.slice(0, i))] = decodeURIComponent(pair.slice(i + 1)); }
    });
    return out;
  }

  function allowedValues(key) {
    if (key === "view") { return D.views.map(function (v) { return v.id; }); }
    if (key === "gsib" || key === "banks" || key === "fit" || key === "selftest") { return ["0", "1"]; }
    if (key === "unit") { return ["share", "usd"]; }
    if (key === "ma") { return ["out", "in"]; }
    var found = null;
    D.meta.controls.forEach(function (c) { if (c.id === key) { found = c.options.map(function (o) { return o.value; }); } });
    return found;
  }

  function readState() {
    var fromHash = parseHash();
    var s = clone(D.meta.defaults);
    s.view = D.views[0].id;
    s.selftest = "0";
    KEYS.forEach(function (k) {
      var ok = allowedValues(k);
      if (given(fromHash[k]) && ok && ok.indexOf(fromHash[k]) >= 0) { s[k] = fromHash[k]; }
    });
    return s;
  }

  function hashFor(s) {
    var parts = ["view=" + encodeURIComponent(s.view)];
    KEYS.forEach(function (k) {
      if (k !== "view" && k !== "selftest" && s[k] !== D.meta.defaults[k]) { parts.push(k + "=" + encodeURIComponent(s[k])); }
    });
    return "#" + parts.join("&");
  }

  function go(change) {
    var target = hashFor(merge(state, change));
    if (location.hash === target) { route(); } else { location.hash = target; }
  }

  function currentView() {
    var found = D.views[0];
    D.views.forEach(function (v) { if (v.id === state.view) { found = v; } });
    return found;
  }

  function keyOf(depends) { return depends.map(function (d) { return state[d]; }).join("|"); }

  function variantOf(fid) {
    var f = D.figures[fid];
    var v = f.variants[keyOf(f.depends)];
    if (!v) { throw new Error("no data for figure " + fid + " in this state"); }
    return v;
  }

  function requireMeta(v, fid) {
    // House functions refuse to draw a figure that does not say what it shows.
    ["title", "subtitle", "source"].forEach(function (k) {
      if (!v[k]) { throw new Error("figure " + fid + " has no " + k); }
    });
    if (!v.meta || !v.meta.unit || !v.meta.period) { throw new Error("figure " + fid + " lacks unit or period"); }
  }

  function route() {
    state = readState();
    var view = currentView();
    all(".view").forEach(function (el) { el.hidden = el.getAttribute("data-view") !== view.id; });
    all(".tab").forEach(function (el) {
      var id = el.getAttribute("data-tab");
      el.setAttribute("aria-selected", id === view.id ? "true" : "false");
      el.setAttribute("href", hashFor(merge(state, {view: id})));
    });
    all(".seg").forEach(function (el) {
      var k = el.getAttribute("data-control") || el.getAttribute("data-toggle");
      el.setAttribute("aria-pressed", state[k] === el.getAttribute("data-value") ? "true" : "false");
    });
    var section = document.getElementById("view-" + view.id);
    var key = keyOf(view.depends);
    var titleEl = one("[data-bd-role=view-title]", section);
    if (titleEl) { titleEl.textContent = view.titles[key]; }
    var headEl = one("[data-bd-role=headline]", section);
    if (headEl && view.headlines) { headEl.textContent = view.headlines[key]; }
    document.documentElement.removeAttribute("data-bd-selftest");
    Promise.resolve().then(function () { return renderView(view, section); }).then(function () {
      if (state.selftest === "1") { return selftest(view, section); }
      return null;
    }).catch(function (error) {
      window.__bd.errors.push("render: " + (error && error.message ? error.message : String(error)));
      if (state.selftest === "1") { publish({view: view.id, failed: true}); }
    });
  }

  function renderView(view, section) {
    var jobs = all(".panel", section).map(function (panel) {
      var fid = panel.getAttribute("data-figure");
      var f = D.figures[fid];
      var v = variantOf(fid);
      requireMeta(v, fid);
      one("[data-bd-role=title]", panel).textContent = v.title;
      one("[data-bd-role=subtitle]", panel).textContent = v.subtitle;
      one("[data-bd-role=source]", panel).textContent = v.source;
      one("[data-bd-role=notes]", panel).textContent = notesFor(v).join(" ");
      return DRAW[f.fn](one("[data-bd-role=plot]", panel), v, f);
    });
    if (customViews[view.id]) {
      customViews[view.id](FACADE, {figures: D.figures, state: clone(state)}, all("[data-bd-role=plot]", section));
    }
    return Promise.all(jobs);
  }

  function notesFor(v) {
    var notes = (v.notes || []).slice();
    if (state.fit === "1" && v.note_fit) { notes.push(v.note_fit); }
    return notes;
  }

  /* ---------------------------------------------------------------- chart plumbing */

  function plot(el, fig) {
    var layout = merge(T.chart.template.layout, fig.layout);
    layout.autosize = true;
    return P.react(el, fig.data, layout, {displayModeBar: false, responsive: false, doubleClick: false, showTips: false, scrollZoom: false});
  }

  function sizeOf(el) { return {w: el.clientWidth, h: el.clientHeight, extra: {l: 0, r: 0, t: 0, b: 0}}; }

  function margins(base, size) {
    return {l: base.l + size.extra.l, r: base.r + size.extra.r, t: base.t + size.extra.t, b: base.b + size.extra.b};
  }

  function axisTicks(tick) { return {tickformat: tick.tickformat, tickprefix: tick.tickprefix, ticksuffix: tick.ticksuffix, hoverformat: tick.tickformat}; }

  // Direct labels: keep each beside its mark, push apart only as far as needed.
  function placeLabels(labels, range, plotHeight) {
    var lo = range[0];
    var hi = range[1];
    var gap = T.chart.label.gap;
    var i;
    function room(a, b) { return ((a.lines || 1) + (b.lines || 1)) * gap * HALF; }
    labels.forEach(function (l) {
      if (l.y < lo || l.y > hi) { l.text += " (off axis)"; }
      l.yc = Math.min(hi, Math.max(lo, l.y));
      l.want = (1 - (l.yc - lo) / (hi - lo)) * plotHeight;
      l.px = l.want;
    });
    labels.sort(function (a, b) { return a.px - b.px; });
    for (i = 1; i < labels.length; i += 1) {
      if (labels[i].px - labels[i - 1].px < room(labels[i], labels[i - 1])) { labels[i].px = labels[i - 1].px + room(labels[i], labels[i - 1]); }
    }
    if (labels.length && last(labels).px > plotHeight) {
      last(labels).px = plotHeight;
      for (i = labels.length - 2; i >= 0; i -= 1) {
        if (labels[i + 1].px - labels[i].px < room(labels[i], labels[i + 1])) { labels[i].px = labels[i + 1].px - room(labels[i], labels[i + 1]); }
      }
    }
    return labels.map(function (l) {
      return {xref: "x", yref: "y", x: l.x, y: l.yc, xanchor: "left", yanchor: "middle", xshift: l.shift,
              yshift: l.want - l.px, text: l.text, showarrow: false, align: "left"};
    });
  }

  function timeAxis(v, n, padded) {
    return {range: padded ? [-HALF, n - HALF] : [0, n - 1], tickmode: "array", tickvals: v.ticks_x,
            ticktext: v.ticks_x.map(function (i) { return v.x[i]; })};
  }

  /* ---------------------------------------------------------------- rankBars */

  function buildRank(v, size) {
    var C = T.chart;
    var m = margins(C.margin.rank, size);
    var idx = indexes(v.labels);
    var mid = (v.range[0] + v.range[1]) * HALF;
    var data = [{
      type: "bar", orientation: "h", x: v.values, y: idx, text: v.labels, customdata: v.texts, textposition: "none",
      marker: {color: v.roles.map(function (r) { return r === "subject" ? T.color.subject : T.color.peer; })},
      hovertemplate: "%{text}: %{customdata}<extra></extra>", cliponaxis: false
    }];
    var annotations = v.texts.map(function (text, i) {
      return {xref: "paper", yref: "y", x: 1, y: i, xanchor: "right", yanchor: "middle", xshift: C.margin.rank.r,
              text: v.roles[i] === "subject" ? bold(text) : text, showarrow: false};
    });
    var shapes = [];
    function reference(stat, style, top) {
      shapes.push({type: "line", xref: "x", yref: "paper", x0: stat.value, x1: stat.value, y0: 0, y1: 1, line: style});
      annotations.push({xref: "x", yref: "paper", x: stat.value, y: top ? 1 : 0, yanchor: top ? "bottom" : "top",
                        xanchor: stat.value > mid ? "right" : "left",
                        xshift: stat.value > mid ? C.label.median_shift : -C.label.median_shift,
                        yshift: top ? C.label.median_shift : -C.label.median_shift, text: stat.text, showarrow: false});
    }
    if (v.median) { reference(v.median, C.line.median, true); }
    if (v.gsib && state.gsib === "1") { reference(v.gsib, C.line.gsib, false); }
    return {data: data, layout: {
      margin: m, annotations: annotations, shapes: shapes,
      xaxis: {range: v.range, showticklabels: false, showline: false, zeroline: true, zerolinecolor: T.color.rule, zerolinewidth: T.layout.hairline},
      yaxis: {autorange: "reversed", showgrid: false, tickmode: "array", tickvals: idx,
              ticktext: v.labels.map(function (l, i) { return v.roles[i] === "subject" ? bold(l) : l; }),
              tickfont: {color: T.color.ink}, ticklabelstandoff: C.label.axis_gap}
    }};
  }

  function drawRank(el, v) {
    el.style.height = px(v.labels.length * T.chart.height.bar_slot + T.chart.height.bar_pad);
    return plot(el, buildRank(v, sizeOf(el)));
  }

  /* ---------------------------------------------------------------- trendLine */

  function buildTrend(v, size) {
    var C = T.chart;
    var m = margins(C.margin.trend, size);
    var n = v.x.length;
    var idx = indexes(v.x);
    var rng = state.fit === "1" ? v.range.fit : ((v.gsib && state.gsib === "1") ? v.range.all_gsib : v.range.all);
    var f = v.forecast_from;
    var data = [];
    var labels = [];
    var shapes = [];
    var annotations;

    function line(series, style, ys) {
      return {type: "scatter", mode: "lines", x: idx, y: ys || series.y, name: series.name, text: v.x, line: style,
              hovertemplate: "%{text}: %{y}<extra>" + series.name + "</extra>", connectgaps: false};
    }
    function label(series, strong, upTo) {
      var i = lastIndex(series.y, upTo);
      if (i >= 0) { labels.push({x: i, y: series.y[i], shift: C.label.shift, text: strong ? bold(series.end) : series.end}); }
    }

    if (v.band) {
      data.push({type: "scatter", mode: "lines", x: idx, y: v.band.lo, line: C.line.hidden, hoverinfo: "skip"});
      data.push({type: "scatter", mode: "lines", x: idx, y: v.band.hi, line: C.line.hidden, fill: "tonexty", fillcolor: C.fill.band, hoverinfo: "skip"});
    }
    if (state.banks === "1") { v.banks.forEach(function (b) { data.push(line(b, C.line.bank)); }); }
    if (v.median) { data.push(line(v.median, C.line.median)); label(v.median, false); }
    if (v.gsib && state.gsib === "1") { data.push(line(v.gsib, C.line.gsib)); label(v.gsib, false); }
    if (v.second) { data.push(line(v.second, C.line.second)); label(v.second, false, given(f) ? f : null); }
    if (given(f)) {
      data.push(line(v.subject, C.line.subject, v.subject.y.map(function (y, i) { return i <= f ? y : null; })));
      data.push(line(v.subject, merge(C.line.subject, {dash: C.line.forecast_dash}), v.subject.y.map(function (y, i) { return i >= f ? y : null; })));
      shapes.push({type: "line", xref: "x", yref: "paper", x0: f, x1: f, y0: 0, y1: 1, line: C.line.divider});
    } else {
      data.push(line(v.subject, C.line.subject));
    }
    var end = lastIndex(v.subject.y, given(f) ? f : null);
    if (end >= 0) {
      data.push({type: "scatter", mode: "markers", x: [end], y: [v.subject.y[end]], marker: C.marker.end, hoverinfo: "skip"});
    }
    label(v.subject, true, given(f) ? f : null);
    annotations = placeLabels(labels, rng.range, size.h - m.t - m.b);
    if (given(f)) {
      annotations.push({xref: "x", yref: "paper", x: f, y: 1, xanchor: "right", yanchor: "bottom", xshift: -C.label.median_shift, text: D.meta.words.actual, showarrow: false});
      annotations.push({xref: "x", yref: "paper", x: f, y: 1, xanchor: "left", yanchor: "bottom", xshift: C.label.median_shift, text: D.meta.words.forecast, showarrow: false});
    }
    return {data: data, layout: {
      margin: m, annotations: annotations, shapes: shapes,
      xaxis: timeAxis(v, n, true),
      yaxis: merge(axisTicks(v.tick), {range: rng.range, tickmode: "array", tickvals: rng.ticks})
    }};
  }

  function drawTrend(el, v) { return plot(el, buildTrend(v, sizeOf(el))); }

  /* ---------------------------------------------------------------- bridge */

  function buildBridge(v, size) {
    var C = T.chart;
    var B = C.bridge;
    var m = margins(C.margin.bridge, size);
    var n = v.x.length;
    var idx = indexes(v.x);
    var half = (1 - B.bargap) * HALF;
    var shapes = [];
    var data = [{
      type: "bar", x: idx, y: v.height, base: v.base, text: v.x, customdata: v.texts, textposition: "none",
      marker: {color: v.roles.map(function (r) { return T.color[r]; })},
      hovertemplate: "%{text}: %{customdata}<extra></extra>"
    }];
    var annotations = v.texts.map(function (text, i) {
      return {xref: "x", yref: "y", x: i, y: v.tops[i], yanchor: "bottom", yshift: C.label.bridge_shift,
              text: v.roles[i] === "total" ? bold(text) : text, showarrow: false};
    });
    idx.forEach(function (i) {
      if (i < n - 1) {
        shapes.push({type: "line", xref: "x", yref: "y", x0: i + half, x1: i + 1 - half, y0: v.run[i], y1: v.run[i], line: C.line.connector});
      }
    });
    if (v.broken) {
      [0, n - 1].forEach(function (i) {
        var xs = [i - B.break_half, i - B.break_half * HALF, i, i + B.break_half * HALF, i + B.break_half];
        var path = xs.map(function (x, k) { return (k === 0 ? "M" : "L") + x + "," + (k % 2 === 0 ? B.break_lo : B.break_hi); }).join(" ");
        shapes.push({type: "path", xref: "x", yref: "paper", path: path, line: C.line.break, layer: "above"});
      });
    }
    return {data: data, layout: {
      margin: m, bargap: B.bargap, annotations: annotations, shapes: shapes,
      xaxis: {range: [-HALF, n - HALF], tickmode: "array", tickvals: idx, ticktext: v.x, tickfont: {color: T.color.ink}},
      yaxis: {visible: false, range: [v.ymin, v.ymax]}
    }};
  }

  function drawBridge(el, v, f, panel) {
    var host = el.parentNode;
    var old = one("[data-bd-role=recon]", host);
    if (old) { host.removeChild(old); }
    var table = make("table", "recon");
    table.setAttribute("data-bd-role", "recon");
    table.appendChild(make("caption", "", v.table.caption));
    var head = make("tr");
    v.table.columns.forEach(function (c) { head.appendChild(make("th", "", c)); });
    var thead = make("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    var body = make("tbody");
    v.table.rows.forEach(function (r) {
      var tr = make("tr", r.kind === "row" ? "" : r.kind);
      r.cells.forEach(function (c) { tr.appendChild(make("td", "", c)); });
      body.appendChild(tr);
    });
    table.appendChild(body);
    host.insertBefore(table, one("[data-bd-role=notes]", host));
    return plot(el, buildBridge(v, sizeOf(el)));
  }

  /* ---------------------------------------------------------------- stack */

  function bandColour(role) {
    var parts = role.split(":");
    if (parts[0] === "ramp") { return T.color.ramp[Number(parts[1])]; }
    if (parts[0] === "cat") { return T.color.categorical[Number(parts[1])]; }
    return T.color.other;
  }

  function buildStack(v, size) {
    var C = T.chart;
    var m = margins(C.margin.stack, size);
    var n = v.x.length;
    var idx = indexes(v.x);
    var area = v.mode === "area";
    var plotWidth = size.w - m.l - m.r;
    var shift = C.label.shift + (area ? 0 : (plotWidth / n) * (1 - C.stack.bargap) * HALF);
    var up = 0;
    var down = 0;
    var labels = [];
    var data = v.bands.map(function (b) {
      var colour = bandColour(b.role);
      var y = last(b.y) || 0;
      var centre = y >= 0 ? up + y * HALF : down + y * HALF;
      if (y >= 0) { up += y; } else { down += y; }
      labels.push({x: n - 1, y: centre, shift: shift, lines: b.end.length,
                   text: "<span style=\"color:" + colour + "\">\u25A0</span> " + b.end.join("<br>")});
      if (area) {
        return {type: "scatter", mode: "lines", stackgroup: "s", x: idx, y: b.y, name: b.name, text: v.x, line: C.line.area_edge,
                fillcolor: colour, hovertemplate: "%{text}: %{y}<extra>" + b.name + "</extra>"};
      }
      return {type: "bar", x: idx, y: b.y, name: b.name, text: v.x, textposition: "none", marker: {color: colour, line: C.marker.segment},
              hovertemplate: "%{text}: %{y}<extra>" + b.name + "</extra>"};
    });
    return {data: data, layout: {
      margin: m, barmode: "relative", bargap: C.stack.bargap,
      annotations: placeLabels(labels, v.range.range, size.h - m.t - m.b),
      xaxis: timeAxis(v, n, !area),
      yaxis: merge(axisTicks(v.tick), {range: v.range.range, tickmode: "array", tickvals: v.range.ticks})
    }};
  }

  function drawStack(el, v) { return plot(el, buildStack(v, sizeOf(el))); }

  /* ---------------------------------------------------------------- ratioStrip */

  function drawStrip(el, v) {
    el.textContent = "";
    var strip = make("div", "strip");
    v.items.forEach(function (item) {
      var cell = make("div", "strip-item");
      cell.appendChild(make("p", "strip-label", item.label));
      cell.appendChild(make("p", "strip-figure", item.value));
      item.lines.forEach(function (text) { cell.appendChild(make("p", "strip-line", text)); });
      strip.appendChild(cell);
    });
    el.appendChild(strip);
    return Promise.resolve();
  }

  // The strip as a figure, used only for PNG export: same words, same tokens.
  function buildStrip(v, size) {
    var n = v.items.length;
    var lh = T.type.line_height;
    var cellWidth = (size.w - size.extra.l - size.extra.r) / n;
    var inner = cellWidth - T.space.s4 - T.space.s4;
    var annotations = [];
    var shapes = [];
    var tallest = 0;
    v.items.forEach(function (item, i) {
      var y = T.space.s2;
      var x = i / n;
      function put(text, size_, colour, strong) {
        wrapText(text, charsFor(inner, size_)).forEach(function (lineText) {
          annotations.push({xref: "paper", yref: "paper", x: x, y: 1, xanchor: "left", yanchor: "top", xshift: i === 0 ? 0 : T.space.s4,
                            yshift: -y, text: strong ? bold(lineText) : lineText, showarrow: false, align: "left",
                            font: {size: size_, color: colour}});
          y += size_ * lh;
        });
      }
      put(item.label, T.type.body, T.color.text2, false);
      y += T.space.s1;
      put(item.value, T.type.strip_figure, T.color.ink, true);
      y += T.space.s1;
      item.lines.forEach(function (text) { put(text, T.type.small, T.color.text2, false); });
      tallest = Math.max(tallest, y + T.space.s3);
      if (i > 0) { shapes.push({type: "line", xref: "paper", yref: "paper", x0: x, x1: x, y0: 0, y1: 1, line: T.chart.line.connector}); }
    });
    shapes.push({type: "line", xref: "paper", yref: "paper", x0: 0, x1: 1, y0: 0, y1: 0, line: T.chart.line.connector});
    return {data: [], height: tallest, layout: {
      margin: {l: size.extra.l, r: size.extra.r, t: size.extra.t, b: size.extra.b}, annotations: annotations, shapes: shapes,
      xaxis: {visible: false, range: [0, 1]}, yaxis: {visible: false, range: [0, 1]}
    }};
  }

  /* ---------------------------------------------------------------- keyRatioTable */

  function sparkline(values) {
    var L = T.layout;
    var w = L.spark_w;
    var h = L.spark_h;
    var pad = L.dot + 1;
    var el = svg("svg", {"class": "spark", width: w, height: h, viewBox: "0 0 " + w + " " + h, role: "img", "aria-label": "trend"});
    var present = values.filter(given);
    if (present.length < 2) { return el; }
    var lo = Math.min.apply(null, present);
    var hi = Math.max.apply(null, present);
    var span = (hi - lo) || 1;
    var points = [];
    values.forEach(function (value, i) {
      if (given(value)) {
        points.push([pad + (w - 2 * pad) * i / (values.length - 1), pad + (h - 2 * pad) * (1 - (value - lo) / span)]);
      }
    });
    el.appendChild(svg("polyline", {points: points.map(function (p) { return p.join(","); }).join(" "), fill: "none",
                                    stroke: T.color.subject, "stroke-width": T.chart.line.second.width}));
    el.appendChild(svg("circle", {cx: last(points)[0], cy: last(points)[1], r: L.dot, fill: T.color.subject}));
    return el;
  }

  function rangeStrip(r) {
    var L = T.layout;
    var w = L.range_w;
    var h = L.range_h;
    var pad = L.dot + 1;
    var el = svg("svg", {"class": "range", width: w, height: h, viewBox: "0 0 " + w + " " + h, role: "img", "aria-label": "peer range"});
    if (!r) { return el; }
    var lo = Math.min(r.lo, r.subject);
    var hi = Math.max(r.hi, r.subject);
    var span = (hi - lo) || 1;
    function at(value) { return pad + (w - 2 * pad) * (value - lo) / span; }
    var mid = h * HALF;
    el.appendChild(svg("line", {x1: at(r.lo), x2: at(r.hi), y1: mid, y2: mid, stroke: T.color.peer, "stroke-width": L.heavy_rule}));
    el.appendChild(svg("line", {x1: at(r.median), x2: at(r.median), y1: mid - L.tick_h * HALF, y2: mid + L.tick_h * HALF,
                                stroke: T.color.median, "stroke-width": L.heavy_rule}));
    el.appendChild(svg("circle", {cx: at(r.subject), cy: mid, r: L.dot, fill: T.color.subject}));
    return el;
  }

  function drawTable(el, v) {
    el.textContent = "";
    var showGsib = state.gsib === "1" && v.rows.some(function (r) { return r.gsib; });
    var GSIB_COLUMN = 2 + 1;
    var table = make("table", "ratios");
    var head = make("tr");
    v.columns.forEach(function (c, i) {
      if (i === GSIB_COLUMN && !showGsib) { return; }
      head.appendChild(make("th", i === GSIB_COLUMN + 1 ? "left" : "", c));
    });
    var thead = make("thead");
    thead.appendChild(head);
    table.appendChild(thead);
    var body = make("tbody");
    v.rows.forEach(function (r) {
      var tr = make("tr");
      tr.appendChild(make("td", "", r.label));
      var value = make("td", "", r.value);
      if (r.second) { value.appendChild(make("span", "second", r.second)); }
      tr.appendChild(value);
      tr.appendChild(make("td", "", r.median));
      if (showGsib) { tr.appendChild(make("td", "", r.gsib)); }
      tr.appendChild(make("td", "left", r.rank));
      var spark = make("td");
      spark.appendChild(sparkline(r.spark));
      tr.appendChild(spark);
      var range = make("td");
      range.appendChild(rangeStrip(r.range));
      tr.appendChild(range);
      body.appendChild(tr);
    });
    table.appendChild(body);
    el.appendChild(table);
    return Promise.resolve();
  }

  /* ---------------------------------------------------------------- checksTable */

  function drawChecks(el, v) {
    el.textContent = "";
    el.appendChild(make("p", "checks-count", v.summary + "."));
    if (v.rows.length) {
      var table = make("table", "checks");
      var head = make("tr");
      ["Group", "Check", "Status", "Detail"].forEach(function (c) { head.appendChild(make("th", "left", c)); });
      var thead = make("thead");
      thead.appendChild(head);
      table.appendChild(thead);
      var body = make("tbody");
      v.rows.forEach(function (r) {
        var tr = make("tr");
        tr.appendChild(make("td", "left", r.group));
        tr.appendChild(make("td", "left", r.label));
        tr.appendChild(make("td", "left" + (r.status === "fail" ? " status-fail" : ""), r.status));
        tr.appendChild(make("td", "left", r.detail));
        body.appendChild(tr);
      });
      table.appendChild(body);
      el.appendChild(table);
    }
    function block(title, items) {
      if (!items.length) { return; }
      var wrap = make("div", "checks-block");
      wrap.appendChild(make("h4", "", title));
      var list = make("ul");
      items.forEach(function (text) { list.appendChild(make("li", "", text)); });
      wrap.appendChild(list);
      el.appendChild(wrap);
    }
    block("Left out of pooled statistics", v.exclusions.map(function (e) {
      return e.bank + ": M&A discontinuity in " + e.periods + ". Left out of every peer median and band while the period shown includes it (" + e.windows + "); still shown and ranked.";
    }));
    block("Skipped rows and series", v.skipped.map(function (s) { return s.what + ": " + s.item + " (" + s.reason + ")"; }));
    block("Waived rules", v.waivers.map(function (w) { return w + " waived in spec.json"; }));
    block("Inputs", v.inputs.map(function (i) { return i.file + ": " + i.rows + " rows"; }));
    block("Run log", v.runlog);
    return Promise.resolve();
  }

  var DRAW = {rankBars: drawRank, trendLine: drawTrend, bridge: drawBridge, stack: drawStack,
              ratioStrip: drawStrip, keyRatioTable: drawTable, checksTable: drawChecks};
  var BUILD = {rankBars: buildRank, trendLine: buildTrend, bridge: buildBridge, stack: buildStack, ratioStrip: buildStrip};

  /* ---------------------------------------------------------------- byte helpers
   * PNG density tag, checksums and colour parsing. Byte arithmetic only: no style lives here. */
  /* bd:bytes-begin */
  var CRC_TABLE = (function () {
    var table = [];
    var c, n, k;
    for (n = 0; n < 256; n += 1) {
      c = n;
      for (k = 0; k < 8; k += 1) { c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1); }
      table[n] = c >>> 0;
    }
    return table;
  }());

  function crc32(bytes, start, end) {
    var c = 0xFFFFFFFF;
    for (var i = start; i < end; i += 1) { c = CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8); }
    return (c ^ 0xFFFFFFFF) >>> 0;
  }

  function readU32(bytes, offset) {
    return ((bytes[offset] << 24) | (bytes[offset + 1] << 16) | (bytes[offset + 2] << 8) | bytes[offset + 3]) >>> 0;
  }

  function writeU32(bytes, offset, value) {
    bytes[offset] = (value >>> 24) & 0xFF;
    bytes[offset + 1] = (value >>> 16) & 0xFF;
    bytes[offset + 2] = (value >>> 8) & 0xFF;
    bytes[offset + 3] = value & 0xFF;
  }

  function dataUrlBytes(url) {
    var raw = atob(url.slice(url.indexOf(",") + 1));
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) { bytes[i] = raw.charCodeAt(i); }
    return bytes;
  }

  function pixelsPerMetre() { return Math.round(T.export.css_px_per_inch * T.export.scale / 0.0254); }

  // Insert a pHYs chunk after IHDR so slide software places the image at the stated inches.
  function withDensity(png) {
    var HEAD = 33;                       // signature (8) + IHDR chunk (25)
    var chunk = new Uint8Array(21);      // length 4 + type 4 + data 9 + crc 4
    var ppm = pixelsPerMetre();
    writeU32(chunk, 0, 9);
    chunk[4] = 0x70; chunk[5] = 0x48; chunk[6] = 0x59; chunk[7] = 0x73;   // "pHYs"
    writeU32(chunk, 8, ppm);
    writeU32(chunk, 12, ppm);
    chunk[16] = 1;                       // unit: metre
    writeU32(chunk, 17, crc32(chunk, 4, 17));
    var out = new Uint8Array(png.length + chunk.length);
    out.set(png.subarray(0, HEAD), 0);
    out.set(chunk, HEAD);
    out.set(png.subarray(HEAD), HEAD + chunk.length);
    return out;
  }

  function pngInfo(png) {
    var info = {w: readU32(png, 16), h: readU32(png, 20), ppm: 0};
    var offset = 8;
    while (offset + 8 <= png.length) {
      var length = readU32(png, offset);
      var type = String.fromCharCode(png[offset + 4], png[offset + 5], png[offset + 6], png[offset + 7]);
      if (type === "pHYs") { info.ppm = readU32(png, offset + 8); }
      if (type === "IDAT" || type === "IEND") { break; }
      offset += 12 + length;
    }
    return info;
  }

  // A computed colour string to an upper-case hex code; null when fully transparent or not a colour.
  function colourHex(text) {
    var m = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)(?:[,\s\/]+([\d.]+))?\s*\)$/.exec(String(text).trim());
    if (!m || (m[4] !== undefined && Number(m[4]) === 0)) { return null; }
    return "#" + [m[1], m[2], m[3]].map(function (part) {
      var hex = Number(part).toString(16).toUpperCase();
      return hex.length < 2 ? "0" + hex : hex;
    }).join("");
  }
  /* bd:bytes-end */

  /* ---------------------------------------------------------------- export */

  function exportFigure(fid, which) {
    var f = D.figures[fid];
    var v = variantOf(fid);
    var E = T.export;
    var lh = T.type.line_height;
    var w = E.sizes[which].w_in * E.css_px_per_inch;
    var h = E.sizes[which].h_in * E.css_px_per_inch;
    var textWidth = w - E.pad.l - E.pad.r;
    var titleLines = wrapText(v.title, charsFor(textWidth, T.type.panel_title));
    var subLines = wrapText(v.subtitle, charsFor(textWidth, T.type.chart));
    var footLines = [];
    notesFor(v).concat([v.source]).forEach(function (text) { footLines = footLines.concat(wrapText(text, charsFor(textWidth, T.type.small))); });
    var titleHeight = titleLines.length * T.type.panel_title * lh;
    var subHeight = subLines.length * T.type.chart * lh;
    var footHeight = footLines.length * T.type.small * lh;
    var strip = f.fn === "ratioStrip";
    var extra = {l: strip ? E.pad.l : 0, r: strip ? E.pad.r : 0,
                 t: E.pad.t + titleHeight + subHeight + T.space.s3, b: E.pad.b + footHeight + T.space.s3};
    var built = BUILD[f.fn](v, {w: w, h: h, extra: extra});
    if (strip) { h = Math.ceil(built.height + extra.t + extra.b); }
    var layout = merge(T.chart.template.layout, built.layout);
    var m = layout.margin;
    var left = strip ? 0 : E.pad.l - m.l;
    layout.autosize = false;
    layout.width = w;
    layout.height = h;
    layout.annotations = (layout.annotations || []).concat([
      {xref: "paper", yref: "paper", x: 0, y: 1, xanchor: "left", yanchor: "top", xshift: left, yshift: m.t - E.pad.t,
       text: bold(titleLines.join("<br>")), showarrow: false, align: "left", font: {size: T.type.panel_title, color: T.color.ink}},
      {xref: "paper", yref: "paper", x: 0, y: 1, xanchor: "left", yanchor: "top", xshift: left, yshift: m.t - E.pad.t - titleHeight,
       text: subLines.join("<br>"), showarrow: false, align: "left", font: {size: T.type.chart, color: T.color.text2}},
      {xref: "paper", yref: "paper", x: 0, y: 0, xanchor: "left", yanchor: "bottom", xshift: left, yshift: E.pad.b - m.b,
       text: footLines.join("<br>"), showarrow: false, align: "left", font: {size: T.type.small, color: T.color.text2}}
    ]);
    return {figure: {data: built.data, layout: layout}, w: w, h: h, name: v.file + "_" + which + ".png"};
  }

  function pngFor(fid, which) {
    var spec = exportFigure(fid, which);
    return P.toImage(spec.figure, {format: "png", width: spec.w, height: spec.h, scale: T.export.scale}).then(function (url) {
      return {name: spec.name, bytes: withDensity(dataUrlBytes(url))};
    });
  }

  function csvFor(fid) {
    var v = variantOf(fid);
    function cell(value) {
      if (!given(value)) { return ""; }
      if (typeof value === "number") { return String(value); }
      var text = String(value);
      if (/^[=+\-@]/.test(text)) { text = "'" + text; }
      return "\"" + text.replace(/"/g, "\"\"") + "\"";
    }
    var lines = [v.csv.columns.map(cell).join(",")].concat(v.csv.rows.map(function (row) { return row.map(cell).join(","); }));
    return {name: v.file + ".csv", text: "\uFEFF" + lines.join("\r\n") + "\r\n", rows: v.csv.rows.length};
  }

  function download(name, parts, type) {
    var url = URL.createObjectURL(new Blob(parts, {type: type}));
    var a = make("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, T.export.revoke_ms);
  }

  function onExport(button) {
    var panel = button.closest(".panel");
    var fid = panel.getAttribute("data-figure");
    var kind = button.getAttribute("data-export");
    if (kind === "csv") {
      var csv = csvFor(fid);
      download(csv.name, [csv.text], "text/csv;charset=utf-8");
      return;
    }
    pngFor(fid, kind === "png-full" ? "full" : "half").then(function (png) {
      download(png.name, [png.bytes], "image/png");
    }).catch(function (error) { window.__bd.errors.push("export: " + error.message); });
  }

  /* ---------------------------------------------------------------- self-test (read by check.py) */

  function publish(result) {
    // Blocked requests are reported a moment after they are attempted: let them arrive first.
    setTimeout(function () {
      result.errors = window.__bd.errors.slice();
      result.blocked = window.__bd.blocked.slice();
      result.requests = window.__bd.requests.slice();
      document.documentElement.setAttribute("data-bd-selftest", JSON.stringify(result));
      window.__bd.done = true;
    }, T.export.settle_ms);
  }

  function observe(section) {
    var colours = {};
    var fonts = {};
    var smallest = null;
    var smallestWhere = "";
    var roots = [one(".page-head"), one(".tabs"), one(".controls"), section, one(".page-foot")];
    roots.forEach(function (root) {
      all("*", root).concat([root]).forEach(function (el) {
        var cs = getComputedStyle(el);
        if (cs.display === "none" || cs.visibility === "hidden" || Number(cs.opacity) === 0) { return; }
        if (el.closest && el.closest("defs,clipPath")) { return; }
        var hasText = Array.prototype.some.call(el.childNodes, function (node) { return node.nodeType === Node.TEXT_NODE && node.textContent.trim(); });
        var isSvg = el instanceof SVGElement;
        if (hasText) {
          var size = parseFloat(cs.fontSize);
          if (smallest === null || size < smallest) { smallest = size; smallestWhere = el.tagName.toLowerCase() + "." + (el.getAttribute("class") || ""); }
          fonts[cs.fontFamily] = true;
        }
        var seen = [];
        if (isSvg) {
          if (el.tagName !== "svg" && el.tagName !== "g" && el.tagName !== "defs" && el.tagName !== "clipPath") {
            // A stroked line has a default fill that never paints; count a fill only where one is set or always shows.
            var explicitFill = el.style.fill || el.getAttribute("fill");
            var alwaysFilled = el.tagName === "text" || el.tagName === "tspan" || el.tagName === "rect" || el.tagName === "circle";
            if (Number(cs.fillOpacity) !== 0 && (explicitFill || alwaysFilled)) { seen.push(cs.fill); }
            if (Number(cs.strokeOpacity) !== 0 && parseFloat(cs.strokeWidth) > 0) { seen.push(cs.stroke); }
          }
        } else {
          if (hasText) { seen.push(cs.color); }
          seen.push(cs.backgroundColor);
          if (parseFloat(cs.borderTopWidth) > 0) { seen.push(cs.borderTopColor); }
          if (parseFloat(cs.borderBottomWidth) > 0) { seen.push(cs.borderBottomColor); }
          if (parseFloat(cs.borderLeftWidth) > 0) { seen.push(cs.borderLeftColor); }
        }
        seen.forEach(function (value) {
          var hex = colourHex(value);
          if (hex && !colours[hex]) { colours[hex] = el.tagName.toLowerCase() + "." + (el.getAttribute("class") || ""); }
        });
      });
    });
    var plots = all(".js-plotly-plot", section).map(function (gd) {
      return {traces: gd.data.map(function (t) { return t.type; }),
              yaxes: Object.keys(gd._fullLayout).filter(function (k) { return /^yaxis\d*$/.test(k); }).length,
              legend: gd._fullLayout.showlegend === true};
    });
    return {colours: Object.keys(colours).sort(), colour_where: colours, fonts: Object.keys(fonts).sort(), min_text_px: smallest, min_text_where: smallestWhere,
            plots: plots, panels: all(".panel", section).length, headings: all("h2", section).length,
            controls: all(".controls .control").length, toggles: all(".toggles .control", section).length,
            scroll_width: document.documentElement.scrollWidth, client_width: document.documentElement.clientWidth,
            page_height: document.body.scrollHeight};
  }

  function selftest(view, section) {
    var result = {view: view.id, state: clone(state), observed: observe(section), exports: {}};
    var chain = Promise.resolve();
    all(".panel", section).forEach(function (panel) {
      var fid = panel.getAttribute("data-figure");
      var entry = {csv_rows: csvFor(fid).rows};
      result.exports[fid] = entry;
      if (PNG_FUNCTIONS.indexOf(D.figures[fid].fn) >= 0) {
        ["full", "half"].forEach(function (which) {
          chain = chain.then(function () { return pngFor(fid, which); }).then(function (png) { entry[which] = pngInfo(png.bytes); });
        });
      }
    });
    return chain.then(function () { publish(result); });
  }

  /* ---------------------------------------------------------------- custom views and start */

  // What a custom view script may use: the seven house functions, nothing else.
  var FACADE = {
    rankBars: function (slot, v) { requireMeta(v, "custom"); return drawRank(slot, v); },
    trendLine: function (slot, v) { requireMeta(v, "custom"); return drawTrend(slot, v); },
    bridge: function (slot, v) { requireMeta(v, "custom"); return drawBridge(slot, v); },
    stack: function (slot, v) { requireMeta(v, "custom"); return drawStack(slot, v); },
    ratioStrip: function (slot, v) { requireMeta(v, "custom"); return drawStrip(slot, v); },
    keyRatioTable: function (slot, v) { requireMeta(v, "custom"); return drawTable(slot, v); },
    checksTable: function (slot, v) { requireMeta(v, "custom"); return drawChecks(slot, v); }
  };

  function start() {
    T = resolveTokens(readJSON("bd-tokens"));
    D = readJSON("bd-data");
    document.addEventListener("click", function (event) {
      var el = event.target.closest ? event.target.closest("[data-control],[data-toggle],[data-export]") : null;
      if (!el) { return; }
      if (el.hasAttribute("data-control") || el.hasAttribute("data-toggle")) {
        var change = {};
        change[el.getAttribute("data-control") || el.getAttribute("data-toggle")] = el.getAttribute("data-value");
        go(change);
      } else {
        onExport(el);
      }
    });
    var queued = false;
    window.addEventListener("resize", function () {
      if (queued) { return; }
      queued = true;
      requestAnimationFrame(function () { queued = false; route(); });
    });
    window.addEventListener("hashchange", route);
    route();
  }

  return {
    start: start,
    custom: function (viewId, fn) { customViews[viewId] = fn; }
  };
}());
