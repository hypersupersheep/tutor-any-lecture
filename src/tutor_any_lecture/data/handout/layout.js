/* Runs once inside the handout's page, in the browser pass that dumps the finished DOM
   (--dump-dom). What it leaves behind needs no script: what was measured can be printed as it stands.

   1. sets every formula with KaTeX,
   2. loads every declared font face and fails when one is missing (sizes are measured),
   3. places each map: nodes from their grid cell, then edges, then relation words,
   4. places the side notes of every content page and draws the dot grid around them,
   5. measures everything and writes #report (JSON) and #status ("done ..." or "error: ...").

   Every problem is {line, text}: the line of handout.md that caused it and one sentence
   that says what to change. The lengths in G are in mm. */
(async function () {
  const MM = 96 / 25.4;
  const mm = (px) => +(px / MM).toFixed(1);
  const say = (t) => { document.getElementById("status").textContent = String(t).replace(/\s+/g, " "); };
  const CFG = JSON.parse(document.getElementById("handout-config").textContent);
  const report = { problems: [], warnings: [], maps: [], pages: [] };
  const charMm = { title: 2.95, "top line": 1.15, other: 1.6 };   // how wide a character is; measured in both themes, a title's at its widest
  const lineOf = (el) => { const h = el && el.closest ? el.closest("[data-line]") : null; return h ? +h.dataset.line : 0; };
  const seen = new Set();
  const problem = (line, text, list) => { const k = line + "|" + text; if (!seen.has(k)) { seen.add(k); (list || report.problems).push({ line, text }); } };

  // ---------- constants (mm) ----------
  const G = {
    nodeMax: { 1: 64, 2: 64, 3: 64, 4: 56, 5: 43 },   // widest node, by number of columns
    relMax: 24,                                       // a relation word wraps beyond this width
    minColGap: 14, maxColGap: 40,                     // room between two columns
    minRowGap: 10, maxRowGap: 24,                     // room between two rows
    stub: 4.4,        // line that must show on each side of a relation word
    port: 4.2,        // distance between two edges that leave one side
    tipGap: 0.7,      // air between an arrow tip and the node it points at
    clear: 1.4,       // air an edge keeps from a node it does not belong to
    arcMin: 9, arcMax: 20, // least and greatest reach of an arc round a skipped cell
    beside: 1.1,      // air between a curve and the relation word set beside it
    noteGap: 2.2,     // between the side notes of two blocks
    noteDrop: 4,      // a note pushed further than this below its block is a problem
    textMin: 70,      // least width of the text beside a right element
    qedGap: 1,        // least room between the last word of a proof and its square
    tol: 0.3,         // tolerance of every "sticks out" test
  };
  Object.keys(G).forEach((k) => { if (typeof G[k] === "number") G[k] *= MM; });
  const HEAD = { main: [2.9 * MM, 1.25 * MM], other: [2.2 * MM, 0.85 * MM] }; // arrow head: length, half width
  const NRM = { R: [1, 0], L: [-1, 0], T: [0, -1], B: [0, 1] };
  const WIDE = /[\u1100-\u115f\u2e80-\ua4cf\uac00-\ud7a3\uf900-\ufaff\uff01-\uff60]/;   // the characters of CJK, as wide as two others
  const sum = (a) => a.reduce((s, x) => s + x, 0);

  // ---------- geometry ----------
  const inRect = (p, r, pad) => p[0] > r.x - pad && p[0] < r.x + r.w + pad && p[1] > r.y - pad && p[1] < r.y + r.h + pad;
  function segSeg(a, b, c, d) {
    const x = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
    const d1 = x(c, d, a), d2 = x(c, d, b), d3 = x(a, b, c), d4 = x(a, b, d);
    return ((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0));
  }
  function segRect(a, b, r, pad) {
    const R = { x: r.x - pad, y: r.y - pad, w: r.w + 2 * pad, h: r.h + 2 * pad };
    if (inRect(a, R, 0) || inRect(b, R, 0)) return true;
    const c = [[R.x, R.y], [R.x + R.w, R.y], [R.x + R.w, R.y + R.h], [R.x, R.y + R.h]];
    for (let i = 0; i < 4; i++) if (segSeg(a, b, c[i], c[(i + 1) % 4])) return true;
    return false;
  }
  const rectRect = (a, b, pad) => a.x < b.x + b.w + pad && b.x < a.x + a.w + pad && a.y < b.y + b.h + pad && b.y < a.y + a.h + pad;
  function bez(p0, c0, c1, p1, t) {
    const u = 1 - t;
    return [u * u * u * p0[0] + 3 * u * u * t * c0[0] + 3 * u * t * t * c1[0] + t * t * t * p1[0],
            u * u * u * p0[1] + 3 * u * u * t * c0[1] + 3 * u * t * t * c1[1] + t * t * t * p1[1]];
  }
  function inked(el) {                // where the ink of an element stands: a box for each run of text and each part of a formula
    const rects = [];
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let t = walk.nextNode(); t; t = walk.nextNode()) {
      if (!t.nodeValue.trim() || t.parentElement.closest(".katex")) continue;
      const r = document.createRange(); r.selectNodeContents(t); rects.push(...r.getClientRects());
    }
    // a formula is measured by its KaTeX bases: helper spans inside them have boxes that hold no ink
    (el.matches(".katex-html") ? [...el.children] : [...el.querySelectorAll(".katex-html > *")]).forEach((b) => rects.push(b.getBoundingClientRect()));
    return rects.filter((q) => q.width > 0.2 && q.height > 0.2);
  }
  function ink(el) {                  // the ink of an element (its text and formulas), not its box
    const rects = inked(el);
    if (!rects.length) return null;
    return { left: Math.min(...rects.map((q) => q.left)), right: Math.max(...rects.map((q) => q.right)),
             top: Math.min(...rects.map((q) => q.top)), bottom: Math.max(...rects.map((q) => q.bottom)) };
  }
  function linesOf(el) {              // how many lines of text an element holds
    const cs = getComputedStyle(el), lh = parseFloat(cs.lineHeight) || 1;
    const h = el.getBoundingClientRect().height - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    return Math.max(1, Math.round(h / lh - 0.15));
  }
  const content = (el) => {
    const b = el.getBoundingClientRect(), cs = getComputedStyle(el);
    return { left: b.left + parseFloat(cs.paddingLeft), right: b.right - parseFloat(cs.paddingRight), top: b.top, bottom: b.bottom };
  };

  if (!window.katex) { say("error: KaTeX did not load"); return; }
  try {
    // KaTeX leaves the text of a formula more than once: a title and a node's top line are reported as they were before
    const titles = new Map([...document.querySelectorAll("h1")].map((h1) => [h1, h1.textContent]));
    const topLines = new Map([...document.querySelectorAll(".node .kick")].map((k) => [k,
      [...k.querySelectorAll(".ty, .of")].map((part) => part.textContent.trim()).join(" ")]));

    // ---------- 1. formulas ----------
    const macros = {
      "\\why": "\\mathrel{\\overset{\\htmlClass{why}{\\textsf{#1}}\\rule[-0.28em]{0em}{0.28em}}{#2}}",
      "\\fix": "\\htmlClass{wrong}{#1}\\htmlClass{pen}{\\text{#2}}",
      "\\f@x": "\\htmlClass{wrong}{#1}\\htmlClass{symbol}{#2}",
    };
    // \f@x is written \fix in handout.md. The two are of one length, so that a position KaTeX names is right; its excerpt
    // can underline the name (U+0332 after each letter) or cut it at either end.
    const written = (t) => t.replace(/(\\\u0332?f\u0332?|…f?)@(?=\u0332?x|…)/g, "$1i");
    document.querySelectorAll(".math").forEach((el) => {
      const tex = el.textContent;
      try {
        katex.render(tex, el, { displayMode: el.classList.contains("display"), throwOnError: true,
          trust: (c) => c.command === "\\htmlClass", strict: false, macros: Object.assign({}, macros) });
      } catch (e) {
        problem(lineOf(el), "formula " + written(tex).slice(0, 40) + ": " + written(String(e.message || e)).replace(/^KaTeX parse error: /, ""));
      }
    });

    // ---------- 2. fonts ----------
    for (const [family, weight, style, sample] of CFG.faces) {
      let got = [];
      try { got = await document.fonts.load(`${style} ${weight} 16px "${family}"`, sample); } catch (e) { got = []; }
      if (!got.length) problem(0, `font not loaded: ${family} ${weight} ${style}`);
    }
    for (let i = 0; i < 3; i++) { void document.body.offsetHeight; await document.fonts.ready; await new Promise((r) => setTimeout(r, 50)); }
    [...document.fonts].filter((f) => f.status === "error").forEach((f) => problem(0, "font failed to load: " + f.family.replace(/["']/g, "")));
    if (document.querySelector(".katex") && ![...document.fonts].some((f) => f.status === "loaded" && /KaTeX_Main/.test(f.family))) problem(0, "font not loaded: KaTeX_Main");

    // ---------- 3. the map ----------
    function spread(sizes, minGaps, total, maxGap) {
      const need = sum(sizes) + sum(minGaps);
      const over = need > total + 0.5;
      const gaps = minGaps.slice();
      if (!over && gaps.length) {       // share the spare room; no gap grows beyond maxGap, or beyond its own least size
        let spare = total - need;
        for (let pass = 0; pass < 6 && spare > 0.5; pass++) {
          const open = gaps.map((g, i) => (g < Math.max(minGaps[i], maxGap) - 0.01 ? i : -1)).filter((i) => i >= 0);
          if (!open.length) break;
          const add = spare / open.length;
          open.forEach((i) => { const g = Math.min(gaps[i] + add, Math.max(minGaps[i], maxGap)); spare -= g - gaps[i]; gaps[i] = g; });
        }
      }
      let at = over ? 0 : (total - sum(sizes) - sum(gaps)) / 2;
      const pos = sizes.map((s, i) => { const p = at; at += s + (gaps[i] || 0); return p; });
      return { pos, over, need, gaps };
    }

    function layoutMap(root) {
      const out = { id: root.id, problems: [], warnings: [] };
      const line = +root.dataset.line || 0;
      const bad = (text) => problem(line, text, out.problems);
      const W = root.clientWidth, H = root.clientHeight;
      const data = JSON.parse(root.querySelector(".map-data").textContent);
      const els = [...root.querySelectorAll(".node")];
      const ncol = Math.max(...els.map((el) => +el.dataset.col)) + 1, nrow = Math.max(...els.map((el) => +el.dataset.row)) + 1;
      root.style.setProperty("--node-max", (G.nodeMax[ncol] || G.nodeMax[5]) + "mm");
      root.style.setProperty("--rel-max", G.relMax / MM + "mm");
      const N = {}, list = [];
      const pushed = (p) => p.classList.contains("kick") || p.classList.contains("sub");   // two pieces at the two ends of a line
      const pieces = (p) => sum([...p.children].map((k) => k.getBoundingClientRect().width)) + (p.children.length > 1 ? 4 * MM : 0);
      const snug = (el, parts) => {     // a box whose text wrapped is as wide as its limit: shrink it to its ink
        const c = content(el), right = Math.max(...parts.map((p) => {
          if (p.classList.contains("nfig")) return p.firstElementChild.getBoundingClientRect().right;
          if (pushed(p)) return c.left + pieces(p);   // what they need, not where they stand
          return (ink(p) || { right: c.left }).right;
        }));
        if (right < c.right - 0.5) el.style.width = el.getBoundingClientRect().width - (c.right - right) + 0.5 + "px";
      };
      const widest = (parts) => {        // what makes a node as wide as it is, and the words of its top line
        const width = (p) => {
          if (p.classList.contains("nfig")) return p.firstElementChild.getBoundingClientRect().width;
          const k = pushed(p) ? null : ink(p);
          return pushed(p) ? pieces(p) : k ? k.right - k.left : 0;
        };
        const p = parts.reduce((best, q) => (width(q) > width(best) + 0.5 ? q : best));
        const kind = p.classList.contains("kick") ? "top line" : p.classList.contains("lab") ? "label" : p.classList.contains("nfig") ? "figure" : "detail";
        return { kind, name: `its ${kind}` + (kind === "top line" ? ` "${topLines.get(p)}"` : "") };
      };
      els.forEach((el) => {
        const parts = [...el.querySelectorAll(".lab, .kick, .sub, .nfig, :scope > .det")];
        snug(el, parts);
        const b = el.getBoundingClientRect();
        const n = { id: el.dataset.id, el, ci: +el.dataset.col, ri: +el.dataset.row, w: b.width, h: b.height, parts };
        N[n.id] = n; list.push(n);
        const c = content(el);        // what is written in a node must stay inside it
        [["lab", "label"], ["det", "detail"], ["kick", "top line"], ["nfig", "figure"]].forEach(([cls, word]) => {
          const cure = cls === "kick" ? "shorten the NAME or PRINCIPLE of its block, or use fewer columns" : "shorten it";
          el.querySelectorAll("." + cls).forEach((part) => {
            const k = cls === "nfig" ? part.firstElementChild.getBoundingClientRect() : ink(part);
            if (!k) return;
            const over = getComputedStyle(part).direction === "rtl" ? c.left - k.left : k.right - c.right;
            if (over > G.tol) bad(`node ${n.id}: its ${word} is ${mm(over)} mm wider than a node may be with ${ncol} columns; ${cure}`);
            if ((cls === "lab" || cls === "det") && linesOf(part) > 2) bad(`node ${n.id}: its ${word} takes ${linesOf(part)} lines; two is the limit`);
          });
        });
      });
      const colW = [], colMin = [], rowH = [], rowMin = [];
      for (let c = 0; c < ncol; c++) { const ws = list.filter((n) => n.ci === c).map((n) => n.w); colW.push(Math.max(...ws)); colMin.push(Math.min(...ws)); }
      for (let r = 0; r < nrow; r++) { const hs = list.filter((n) => n.ri === r).map((n) => n.h); rowH.push(Math.max(...hs)); rowMin.push(Math.min(...hs)); }

      // relation words are measured before the grid is sized: a gap must hold the words that cross it
      const E = data.edges.map((e, i) => {
        const el = root.querySelector(`.rel[data-i="${i}"]`);
        snug(el, [el]);
        const b = el.getBoundingClientRect();
        if (linesOf(el) > 2) bad(`the relation "${el.textContent}" of ${e.from} -> ${e.to} takes ${linesOf(el)} lines; shorten it to two`);
        return { i, a: N[e.from], b: N[e.to], kind: e.kind, el, lw: b.width, lh: b.height, verb: el.textContent };
      });
      const gapX = Array(Math.max(0, ncol - 1)).fill(G.minColGap), gapY = Array(Math.max(0, nrow - 1)).fill(G.minRowGap);
      const gapBy = gapX.map(() => null);
      E.forEach((e) => {
        const dc = Math.abs(e.a.ci - e.b.ci), dr = Math.abs(e.a.ri - e.b.ri);
        const c0 = Math.min(e.a.ci, e.b.ci), r0 = Math.min(e.a.ri, e.b.ri);
        const want = dr === 0 && dc === 1 ? e.lw + 2 * G.stub : dc === 1 && dr >= 1 ? e.lw + G.stub : 0;
        if (want > gapX[c0]) { gapX[c0] = want; gapBy[c0] = e; }
        if (dc === 0 && dr === 1) gapY[r0] = Math.max(gapY[r0], e.lh + 2 * G.stub);
      });
      const X = spread(colW, gapX, W, G.maxColGap), Y = spread(rowH, gapY, H, G.maxRowGap);
      out.columns_mm = colW.map(mm); out.column_gaps_mm = X.gaps.map(mm); out.rows_mm = rowH.map(mm); out.row_gaps_mm = Y.gaps.map(mm);
      out.spare_width_mm = mm(W - X.need); out.spare_height_mm = mm(H - Y.need);
      if (X.over) {
        const wide = colW.map((w, c) => list.find((m) => m.ci === c && m.w === w)), why = wide.map((n) => widest(n.parts));
        const cols = wide.map((n, c) => `${n.id} (${mm(n.w)} mm, ${why[c].name})`);
        const over = X.need - W, each = sum(why.map((w) => charMm[w.kind] || charMm.other)) / why.length, many = Math.ceil(over / MM / each);
        const gaps = gapBy.map((e, c) => (e ? `"${e.verb}" (${mm(gapX[c])} mm)` : `${mm(gapX[c])} mm`));
        bad(`the map is ${mm(over)} mm too wide: its columns are as wide as ${cols.join(", ")} and the gaps between them hold ${gaps.join(", ")}; shorten these by about ${many} character${many === 1 ? "" : "s"} in all, or use fewer columns`);
      }
      if (Y.over) {
        const rows = rowH.map((h, r) => { const n = list.find((m) => m.ri === r && m.h === h); return `${n.id} (${mm(h)} mm)`; });
        bad(`the map is ${mm(Y.need - H)} mm too tall: its rows are as tall as ${rows.join(", ")}; shorten a detail, drop a figure or use fewer rows`);
      }
      list.forEach((n) => {
        n.x = X.pos[n.ci]; n.y = Y.pos[n.ri];              // left edge of the column, top edge of the row
        n.el.style.left = n.x + "px"; n.el.style.top = n.y + "px";
      });

      // --- edges: every edge has a short list of routes; the one with the least trouble wins ---
      const axisY = (r) => Y.pos[r] + rowMin[r] / 2;       // one y for the straight edges of a row
      const spineX = (c) => X.pos[c] + colMin[c] / 2;      // one x for the straight edges of a column
      const used = {};
      const sideOf = (n, s) => used[n.id + s] || (used[n.id + s] = []);
      const anchor = (n, s, off) => s === "R" ? [n.x + n.w, n.y + n.h / 2 + off] : s === "L" ? [n.x, n.y + n.h / 2 + off]
        : s === "T" ? [n.x + n.w / 2 + off, n.y] : [n.x + n.w / 2 + off, n.y + n.h];
      const routed = [];
      // 13 and 41 pieces: both are prime, so no point of a sample lies at a simple fraction of its edge. Two
      // symmetrical edges meet at one, and segSeg does not count two pieces that meet in an end point.
      const sample = (r) => {
        const pts = [];
        if (!r.c0) for (let k = 0; k <= 13; k++) pts.push([r.p0[0] + (r.p1[0] - r.p0[0]) * k / 13, r.p0[1] + (r.p1[1] - r.p0[1]) * k / 13]);
        else for (let k = 0; k <= 41; k++) pts.push(bez(r.p0, r.c0, r.c1, r.p1, k / 41));
        return pts;
      };
      function hits(e, pts) {
        const nodes = list.filter((n) => n !== e.a && n !== e.b && pts.some((p, k) => k && segRect(pts[k - 1], p, n, G.clear))).map((n) => n.id);
        const own = [e.a, e.b].filter((n) => pts.slice(4, -4).some((p) => inRect(p, n, -1))).map((n) => n.id);
        const edges = routed.filter((o) => {
          for (let k = 1; k < pts.length; k++) for (let j = 1; j < o.pts.length; j++) if (segSeg(pts[k - 1], pts[k], o.pts[j - 1], o.pts[j])) return true;
          return false;
        });
        const outside = pts.some((p) => p[0] < -1 || p[0] > W + 1 || p[1] < -1 || p[1] > H + 1);
        return { nodes: nodes.concat(own), edges, outside };
      }
      function routes(e) {
        const { a, b } = e, out = [];
        const curve = (sa, sb, p0, p1, r0, r1) => ({ sa, sb, p0, p1, c0: [p0[0] + NRM[sa][0] * r0, p0[1] + NRM[sa][1] * r0], c1: [p1[0] + NRM[sb][0] * r1, p1[1] + NRM[sb][1] * r1] });
        const arcs = (sides, span, at) => sides.forEach((s) => [1, 1.7].forEach((k) => {
          const lift = k * Math.max(G.arcMin, Math.min(G.arcMax, 0.2 * span));
          out.push(curve(s, s, at(a, s, 1), at(b, s, -1), lift, lift));
        }));
        if (a.ri === b.ri) {
          const d = a.ci < b.ci ? 1 : -1, y = axisY(a.ri);
          out.push({ sa: d > 0 ? "R" : "L", sb: d > 0 ? "L" : "R", p0: [d > 0 ? a.x + a.w : a.x, y], p1: [d > 0 ? b.x : b.x + b.w, y] });
          arcs(["T", "B"], Math.abs(b.x - a.x), (n, s, to) => anchor(n, s, to * d * n.w / 4));   // over or under the row
        } else if (a.ci === b.ci) {
          const d = a.ri < b.ri ? 1 : -1, x = spineX(a.ci);
          out.push({ sa: d > 0 ? "B" : "T", sb: d > 0 ? "T" : "B", p0: [x, d > 0 ? a.y + a.h : a.y], p1: [x, d > 0 ? b.y : b.y + b.h] });
          arcs(["R", "L"], Math.abs(b.y - a.y), (n, s, to) => anchor(n, s, to * d * n.h / 4));   // right or left of the column
        } else {
          const dx = Math.sign(b.ci - a.ci), dy = Math.sign(b.ri - a.ri);
          const aH = dx > 0 ? "R" : "L", aV = dy > 0 ? "B" : "T", bH = dx > 0 ? "L" : "R", bV = dy > 0 ? "T" : "B";
          [[aH, bH], [aV, bH], [aH, bV], [aV, bV]].forEach(([sa, sb]) => {
            const place = (n, s, toward) => {
              const taken = sideOf(n, s), horiz = s === "L" || s === "R";
              const mid = horiz ? n.y + n.h / 2 : n.x + n.w / 2, half = (horiz ? n.h : n.w) / 2 - 1.5 * MM;
              if (!taken.length) return 0;
              const base = toward > 0 ? Math.max(...taken) : Math.min(...taken);
              return Math.max(-half, Math.min(half, base + toward * G.port - mid));
            };
            const p0 = anchor(a, sa, place(a, sa, sa === "L" || sa === "R" ? dy : dx));
            const p1 = anchor(b, sb, place(b, sb, sb === "L" || sb === "R" ? -dy : -dx));
            const ax = Math.abs(p1[0] - p0[0]), ay = Math.abs(p1[1] - p0[1]);
            const same = (sa === "L" || sa === "R") === (sb === "L" || sb === "R");
            const reach = (s) => (s === "L" || s === "R" ? ax : ay) * (same ? 0.5 : 0.62);
            out.push(curve(sa, sb, p0, p1, reach(sa), reach(sb)));
          });
        }
        return out;
      }
      const near = (e) => Math.abs(e.a.ci - e.b.ci) + Math.abs(e.a.ri - e.b.ri) === 1;
      const skew = (e) => e.a.ci !== e.b.ci && e.a.ri !== e.b.ri;
      const order = E.slice().sort((p, q) => (q.kind === "main") - (p.kind === "main") || near(q) - near(p) || skew(p) - skew(q) || p.i - q.i);
      order.forEach((e) => {
        let best = null;
        routes(e).forEach((r, idx) => {
          const pts = sample(r), h = hits(e, pts);
          const cost = 1000 * h.nodes.length + 300 * h.edges.length + (h.outside ? 5000 : 0) + 20 * (sideOf(e.a, r.sa).length + sideOf(e.b, r.sb).length) + idx;
          if (!best || cost < best.cost) best = Object.assign({}, r, { pts, h, cost });
        });
        Object.assign(e, best);
        sideOf(e.a, e.sa).push(e.sa === "R" || e.sa === "L" ? e.p0[1] : e.p0[0]);
        sideOf(e.b, e.sb).push(e.sb === "R" || e.sb === "L" ? e.p1[1] : e.p1[0]);
        [...new Set(e.h.nodes)].forEach((id) => bad(id === e.a.id || id === e.b.id
          ? `edge ${e.a.id} -> ${e.b.id} has no clear route: move ${e.a.id} or ${e.b.id} in the grid, or drop the edge`
          : `edge ${e.a.id} -> ${e.b.id} passes through ${id}: move ${e.a.id}, ${id} or ${e.b.id} in the grid, or drop the edge`));
        e.h.edges.forEach((o) => bad(`edges ${o.a.id} -> ${o.b.id} and ${e.a.id} -> ${e.b.id} cross: swap two of these nodes in the grid, or drop one edge`));
        if (e.h.outside && !e.h.nodes.length) bad(`edge ${e.a.id} -> ${e.b.id} has no route inside the map: move ${e.a.id} or ${e.b.id} in the grid, or drop the edge`);
        routed.push(e);
      });

      // --- draw ---
      const NS = "http://www.w3.org/2000/svg";
      const svg = document.createElementNS(NS, "svg");
      svg.setAttribute("class", "wires"); svg.setAttribute("width", W); svg.setAttribute("height", H);
      root.insertBefore(svg, root.firstChild);
      const f = (v) => v.toFixed(2);
      E.forEach((e) => {
        const [len, half] = e.kind === "main" ? HEAD.main : HEAD.other;
        const n = NRM[e.sb];                                  // outward normal of the side the edge arrives at
        const tip = [e.p1[0] + n[0] * G.tipGap, e.p1[1] + n[1] * G.tipGap];
        const base = [tip[0] + n[0] * len, tip[1] + n[1] * len];
        const end = [tip[0] + n[0] * len * 0.85, tip[1] + n[1] * len * 0.85];
        const path = document.createElementNS(NS, "path");
        path.setAttribute("class", "wire " + e.kind);
        path.setAttribute("d", e.c0
          ? `M${f(e.p0[0])},${f(e.p0[1])} C${f(e.c0[0])},${f(e.c0[1])} ${f(e.c1[0] + (end[0] - e.p1[0]))},${f(e.c1[1] + (end[1] - e.p1[1]))} ${f(end[0])},${f(end[1])}`
          : `M${f(e.p0[0])},${f(e.p0[1])} L${f(end[0])},${f(end[1])}`);
        svg.appendChild(path);
        const head = document.createElementNS(NS, "polygon");
        head.setAttribute("class", "head-a " + e.kind);
        head.setAttribute("points", [tip, [base[0] + n[1] * half, base[1] + n[0] * half], [base[0] - n[1] * half, base[1] - n[0] * half]].map((p) => f(p[0]) + "," + f(p[1])).join(" "));
        svg.appendChild(head);
      });

      // --- relation words: on a straight edge (on a paper ground), beside a curve; clear of everything else ---
      const placed = [];
      const free = (r, e, own) => {
        const n = list.find((m) => rectRect(r, m, 0.6 * MM));
        if (n) return `node ${n.id}`;
        if (placed.some((p) => rectRect(r, p, 0.8 * MM))) return "another relation";
        if (r.x < 0 || r.y < 0 || r.x + r.w > W || r.y + r.h > H) return "the edge of the map";
        const o = routed.find((q) => (own || q !== e) && q.pts.some((p, k) => k && segRect(q.pts[k - 1], p, r, 0.4 * MM)));
        return o ? `edge ${o.a.id} -> ${o.b.id}` : "";
      };
      order.forEach((e) => {
        const tries = [];
        if (!e.c0) {
          const horiz = e.sa === "R" || e.sa === "L";
          let c = [(e.p0[0] + e.p1[0]) / 2, (e.p0[1] + e.p1[1]) / 2];
          if (!horiz && Math.abs(e.a.ri - e.b.ri) === 1) {       // one baseline for all the words between two rows
            const r0 = Math.min(e.a.ri, e.b.ri);
            c = [c[0], (Y.pos[r0] + rowH[r0] + Y.pos[r0 + 1]) / 2];
          }
          const len = horiz ? Math.abs(e.p1[0] - e.p0[0]) : Math.abs(e.p1[1] - e.p0[1]);
          [0, -0.12, 0.12, -0.24, 0.24].forEach((s) => {
            const q = horiz ? [c[0] + s * len, c[1]] : [c[0], c[1] + s * len];
            tries.push({ r: { x: q[0] - e.lw / 2, y: q[1] - e.lh / 2, w: e.lw, h: e.lh }, own: false });
          });
        } else {
          [0.5, 0.4, 0.6, 0.3, 0.7].forEach((t) => [1, -1].forEach((side) => {
            const q = bez(e.p0, e.c0, e.c1, e.p1, t), q2 = bez(e.p0, e.c0, e.c1, e.p1, t + 0.01);
            const L = Math.hypot(q2[0] - q[0], q2[1] - q[1]) || 1;
            const nx = -(q2[1] - q[1]) / L, ny = (q2[0] - q[0]) / L;
            const d = Math.abs(nx) * e.lw / 2 + Math.abs(ny) * e.lh / 2 + G.beside;
            tries.push({ r: { x: q[0] + side * nx * d - e.lw / 2, y: q[1] + side * ny * d - e.lh / 2, w: e.lw, h: e.lh }, own: true });
          }));
        }
        let pick = null, why = "";
        for (const t of tries) { const w = free(t.r, e, t.own); if (!w) { pick = t.r; break; } why = why || w; }
        if (!pick) { pick = tries[0].r; bad(`the relation "${e.verb}" of ${e.a.id} -> ${e.b.id} has no free place (it touches ${why}): shorten it or move one of the two nodes`); }
        placed.push(pick);
        e.el.style.left = pick.x + "px"; e.el.style.top = pick.y + "px"; e.el.style.width = e.lw + "px";
        if (e.c0) e.el.classList.add("beside");
      });
      out.nodes = list.length; out.edges = E.length; out.curves = E.filter((e) => e.c0).length;
      return out;
    }
    document.querySelectorAll(".mapc").forEach((m) => {
      const r = layoutMap(m);
      report.problems.push(...r.problems); report.warnings.push(...r.warnings);
      delete r.problems; delete r.warnings; report.maps.push(r);
    });

    // ---------- 4. content pages: side notes, dot grid, measurements ----------
    const BOXES = ".note, .rt, .bl, .bb, .blk, .proof, .rem, .figure, .tblwrap, .code, .node, .rel, .head, .foot";
    document.querySelectorAll(".page").forEach((pg) => {
      const pline = +pg.dataset.line || 0, h1 = pg.querySelector("h1"), title = titles.get(h1);
      const row = { page: +pg.dataset.page, title };
      const pr = pg.getBoundingClientRect();
      const fit = Math.floor(h1.clientWidth / MM / charMm.title / 10) * 10, counted = WIDE.test(title) ? "; a Chinese, Japanese or Korean character counts as two" : "";
      if (linesOf(h1) > 1) problem(pline, `the page title "${title}" takes ${linesOf(h1)} lines; about ${fit} characters fit on one${counted}`);
      const cited = pg.querySelector(".src"), src = cited.getBoundingClientRect(), lec = pg.querySelector(".lec").getBoundingClientRect();
      if (src.width && src.left < lec.right + 4 * MM) problem(lineOf(cited), "the source line runs into the lecture label; shorten one of them");

      let tooLow = false;                 // the page's content or its notes end below it, which is said once
      const col = pg.querySelector(".col");
      if (col) {
        // the square that ends a proof moves below what stands in its place
        col.querySelectorAll(".qed").forEach((square) => {
          const text = square.parentElement, q = square.getBoundingClientRect();
          const taken = [...inked(text), ...[...text.querySelectorAll(".figure > svg, .code")].map((el) => el.getBoundingClientRect())];
          if (taken.some((r) => r.right > q.left - G.qedGap && r.left < q.right + G.qedGap && r.bottom > q.top && r.top < q.bottom)) text.classList.add("below");
        });
        const room = pg.querySelector(".body").clientHeight, top = col.getBoundingClientRect().top;
        const blocks = [...col.children];
        // side notes: level with their block, never above the end of the notes before
        let floor = 0;
        const notes = [];
        pg.querySelectorAll(".side > .s").forEach((s) => {
          const m = col.querySelector(`.m[data-k="${s.dataset.for}"]`), mb = m.getBoundingClientRect();
          const lead = m.firstElementChild.classList.contains("blk") ? CFG.noteLead * MM : 0;   // level with the block's first line
          const want = mb.top - top + lead, at = Math.max(want, floor);
          s.style.top = at + "px";
          const h = s.getBoundingClientRect().height, own = mb.height - lead;
          if (at - want > G.noteDrop) {
            const prev = notes[notes.length - 1];
            problem(lineOf(s), `this side note starts ${mm(at - want)} mm below its block, because the notes at line ${prev.line} are ${mm(prev.h - prev.own)} mm taller than their block; shorten one of them`);
          }
          notes.push({ line: lineOf(s), top: at, h, own });
          floor = at + h + G.noteGap;
        });
        const used = blocks.length ? blocks[blocks.length - 1].getBoundingClientRect().bottom - top : 0;
        const notesEnd = notes.length ? Math.max(...notes.map((n) => n.top + n.h)) : 0;
        row.used_mm = mm(used); row.room_mm = mm(room); row.notes_end_mm = mm(notesEnd);
        tooLow = used > room + 1 || notesEnd > room + 1;
        if (used > room + 1) {
          const first = blocks.find((b) => b.getBoundingClientRect().bottom - top > room + 1);
          const tall = `what starts at line ${lineOf(first)} is taller than a page; `;
          const cure = first.getBoundingClientRect().height <= room + 1 ? `start a new page (## TITLE) before line ${lineOf(first)}`
            : first === blocks[0] ? tall + "split it in two, the second part on a new page (## TITLE)"
            : tall + "start a new page (## TITLE) before it and split it in two, the second part on one more page";
          problem(pline, `page ${row.page} "${title}" is ${mm(used - room)} mm too tall: ${cure}, or cut text`);
        } else if (notesEnd > room + 1) {
          const last = notes.find((n) => n.top + n.h > room + 1);
          problem(last.line, `the side notes of page ${row.page} end ${mm(notesEnd - room)} mm below the page; shorten the notes from this line on`);
        }
        // a right element must leave room for the text beside it
        pg.querySelectorAll(".blk.split").forEach((bb) => {
          const left = bb.querySelector(".bl").getBoundingClientRect().width;
          if (left < G.textMin) problem(lineOf(bb.querySelector(".rt")), `the element at the right leaves ${mm(left)} mm for the text; ${mm(G.textMin)} mm is the least. Make it narrower or set it on its own line`);
        });
        // the dot grid of the writing column: one path of small squares, left out behind the notes
        const d = [], D = CFG.dots;
        const rows = notes.map((n) => [(top - pr.top + n.top) / MM - D.clear, (top - pr.top + n.top + n.h) / MM + D.clear]);
        for (let y = D.y0; y <= D.y1; y += D.step) {
          if (rows.some(([a, b]) => y > a && y < b)) continue;
          for (let x = D.x0; x <= D.x1; x += D.step) d.push(`M${x - D.size / 2} ${y - D.size / 2}h${D.size}v${D.size}h-${D.size}z`);
        }
        pg.querySelector(".dots path").setAttribute("d", d.join(""));
      }

      // nothing may stick out of the box it is written in
      const stick = (el, k, what) => {
        const host = el.nodeType === 1 ? el : el.parentElement, box = host.closest(BOXES);
        if (!box || !k) return;
        const c = content(box), over = Math.max(k.right - c.right, c.left - k.left);
        // a formula can have a line of its own in the text of a block, and nowhere else
        const cure = what !== "this formula" ? "shorten it" : host.closest(".blk p, .proof p") ? "split it, shorten it or set it on its own line ($$...$$)" : "split it or shorten it";
        if (over > G.tol) problem(lineOf(host), `${what} is ${mm(over)} mm wider than the place it stands in; ${cure}`);
        if (k.right > pr.right + G.tol || (!tooLow && k.bottom > pr.bottom + G.tol)) problem(lineOf(host), `${what} runs off the page`);
      };
      pg.querySelectorAll(".katex-html").forEach((el) => { if (!el.closest(".node")) stick(el, ink(el), "this formula"); });
      pg.querySelectorAll("table.tbl").forEach((el) => stick(el.parentElement, el.getBoundingClientRect(), "this table"));
      pg.querySelectorAll("pre").forEach((el) => stick(el, ink(el), "this line of code"));
      pg.querySelectorAll("svg.fig").forEach((el) => {
        if (!el.closest(".node")) stick(el.parentElement, el.getBoundingClientRect(), "this figure");
        const s = el.getBoundingClientRect();
        el.querySelectorAll("text").forEach((t) => {
          const b = t.getBoundingClientRect();
          if (b.right > s.right + 1 || b.left < s.left - 1 || b.bottom > s.bottom + 1 || b.top < s.top - 1) problem(lineOf(el), `the text "${t.textContent}" sticks out of its figure`);
        });
      });
      pg.querySelectorAll(".rt").forEach((el) => stick(el.parentElement, el.getBoundingClientRect(), "the element at the right"));
      const walker = document.createTreeWalker(pg, NodeFilter.SHOW_TEXT);
      for (let t = walker.nextNode(); t; t = walker.nextNode()) {
        if (!t.nodeValue.trim() || t.parentElement.closest(".katex, svg, pre, .node, .map-data, .math, .lang, .cq.hang")) continue;
        const r = document.createRange(); r.selectNodeContents(t);
        const q = r.getBoundingClientRect();
        if (q.width) stick(t, q, "this text");
      }
      report.pages.push(row);
    });

    report.doc_width_mm = mm(document.documentElement.scrollWidth);
    if (report.doc_width_mm > 297.5) problem(0, `something sticks out of a page: the document is ${report.doc_width_mm} mm wide`);
    document.getElementById("report").textContent = JSON.stringify(report);
    say(`done pages=${report.pages.length} problems=${report.problems.length}`);
  } catch (e) {
    say("error: " + (e && e.stack ? e.stack.split("\n").slice(0, 2).join(" ") : e));
  }
})();
