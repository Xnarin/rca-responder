// 시간 그래프. 라이브러리 없이 SVG로 그린다. 글자는 모두 textContent로 넣는다.
const NS = "http://www.w3.org/2000/svg";
function s(tag, attrs, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) e.setAttribute(k, v);
  e.append(...kids.filter(k => k != null));
  return e;
}
let gradientId = 0;

export function successGauge(rate, color) {
  const arc = { d:"M5 51A47 47 0 0 1 99 51", fill:"none", "stroke-width":7, pathLength:100 };
  return s("svg", { viewBox:"0 0 104 55", "aria-hidden":"true" },
    s("path", { ...arc, stroke:"#343b43" }),
    s("path", { ...arc, stroke:color, "stroke-dasharray":(rate ?? 0)+" 100" }));
}
/** 지표 고르기 버튼 안의 작은 그래프. lines: [{cls, values}], y는 값을 0~1로 바꾸는 함수 */
export function spark(lines, y) {
  return s("svg", { viewBox:"0 0 100 30", preserveAspectRatio:"none", "aria-hidden":"true" }, ...lines.map(l =>
    s("path", { class:`line ${l.cls}`, "vector-effect":"non-scaling-stroke",
      d:"M" + l.values.map((v, n) => `${(n * 100 / Math.max(1, l.values.length - 1)).toFixed(1)},${(29 - 28 * y(v)).toFixed(1)}`).join("L") })));
}
const PAD = { top: 26, bottom: 24 };

/** lines: [{name, cls, points: [[x, y|null]]}], bands: [{from, to, cls, label}], marks: [{x, label, cls}]
 *  y는 값을 0~1로 바꾸는 함수, tip은 값을 글자로 바꾸는 함수
 *  zone: {to, label} 평소 범위, onset: {x, y, label} 이상이 시작된 곳
 *  flow: 새로 잰 만큼 왼쪽으로 흘린다, reveal: 이 값이 바뀌면 선을 왼쪽부터 다시 그린다 */
export function chart(host, o) {
  if (!host.sized) {
    host.sized = new ResizeObserver(() => host.last && paint(host, host.last));
    host.sized.observe(host);
    host.addEventListener("pointermove", e => hover(host, e));
    host.addEventListener("pointerleave", () => { host.pointer = null; clear(host); });
  }
  host.last = o;
  paint(host, o);
}

function paint(host, o) {
  const w = host.clientWidth, h = host.clientHeight;
  if (!w || !h) return;
  const compact = w < 510;
  const left = o.left ?? 39, right = o.right ?? 14;
  const bottom = h - (o.overview ? 30 : PAD.bottom);
  const toX = v => left + (v-o.x[0]) / (o.x[1]-o.x[0]) * (w-left-right);
  // 같은 시간대의 이벤트만 서로 다른 줄에 배치한다.
  const lanes = [-Infinity,-Infinity,-Infinity];
  const marks = (o.marks || []).filter(m=>m.x>=o.x[0] && m.x<=o.x[1]).map(m=>{
    const x = toX(m.x), flip = x > w-90;
    const start = flip ? x-72 : x;
    const lane = lanes.findIndex(end=>end < start);
    if (lane >= 0) lanes[lane] = start+76;
    return {...m,x,flip,lane};
  });
  const top = Math.max(PAD.top, 9+17*lanes.filter(Number.isFinite).length);
  const X = toX, Y = v => bottom - o.y(v) * (bottom - top);
  const g = s("svg", { width: w, height: h, role: "img", "aria-label": o.label });
  const move = s("g", {});  // 시간을 따라 흐르는 것: 선, 고장 구간, 표시, 시각
  if (o.zone) g.append(s("rect", { x:left, y:Y(o.zone.to), width:w-left-right, height:bottom-Y(o.zone.to), class:"zone" }),
    text(left+(w-left-right)*.42, Y(o.zone.to)-6, o.zone.label, "zone-label mid"));
  if (o.lines.some(l => l.fill)) {
    host.gradient ??= "area-" + (++gradientId);
    g.append(s("defs", {}, s("linearGradient", {id:host.gradient, x1:0, y1:0, x2:0, y2:1},
      s("stop", {offset:0, "stop-opacity":.36}), s("stop", {offset:1, "stop-opacity":.025}))));
  }
  for (const b of o.bands || []) {
    const a = Math.max(left, X(b.from)), z = Math.min(w - right, X(b.to));
    if (z <= a) continue;
    move.append(s("rect", { x: a, y: top, width: z - a, height: bottom - top, class: `band ${b.cls}` }),
      s("line", { x1: a, x2: a, y1: top, y2: bottom, class: `edge ${b.cls}` }));
    if (b.label && z - a > 72) move.append(text((a + z) / 2, (top + bottom) / 2 + 4, b.label, `band-label mid ${b.cls}`));
  }
  for (const [v, label] of o.yTicks) g.append(s("line", { x1: left, x2: w - right, y1: Y(v), y2: Y(v), class: "grid" }), text(left - 9, Y(v) + 4, label, "tick end"));
  const ticks = compact && o.xTicks.length > 4 ? [o.xTicks[0],o.xTicks[2],o.xTicks.at(-1)] : o.xTicks;
  ticks.forEach(([v, label], n) => move.append(text(X(v), h - 6, label, n === ticks.length - 1 ? "tick end" : n ? "tick mid" : "tick")));
  if (Number.isFinite(o.mean)) {
    const y = Y(o.mean);
    g.append(s("line", {x1:left,x2:w-right,y1:y,y2:y,class:"mean"}));
  }
  const draw = s("g", {}), tags = [];
  g.append(move);
  move.append(draw);
  let peakLabel;
  for (const l of o.lines) {
    const runs = [[]];
    for (const [x, v] of l.points) v == null ? runs.push([]) : runs.at(-1).push(`${X(x).toFixed(1)},${Y(v).toFixed(1)}`);
    const d = runs.filter(r => r.length).map(r => "M" + (r.length > 1 ? r : [r[0], r[0]]).join("L")).join("");
    if (!d) continue;
    if (l.fill) for (const r of runs) if (r.length > 1) draw.append(s("path", { d: `M${r[0].split(",")[0]},${bottom}L${r.join("L")}L${r.at(-1).split(",")[0]},${bottom}Z`, class: `fill ${l.cls}`, fill:`url(#${host.gradient})` }));
    // 빛: 같은 선을 굵고 옅게 겹친다. 흐림 필터보다 훨씬 가볍다
    if (l.glow) for (const width of [13, 8, 4.5]) draw.append(s("path", { d, class: `glow ${l.cls}`, style: `stroke-width:${width}` }));
    draw.append(s("path", { d, class: `line ${l.cls}` }));
    if (l.peak) {
      const peak = l.points.reduce((best, p) => p[1] != null && (!best || p[1] > best[1]) ? p : best, null);
      if (peak) {
        const x = X(peak[0]), y = Y(peak[1]);
        const label = text(0,y-11,o.tip(peak[1]),"peakLabel mid");
        move.append(label);
        peakLabel = {x,y,label};
      }
    }
    const end = l.points.at(-1);
    if (l.tag) {
      const peak = l.points.reduce((best,p)=>p[1]!=null && (!best || p[1]>best[1]) ? p : best,null);
      if (peak) tags.push({x:X(peak[0]),y:Y(peak[1]),label:o.tip(peak[1]),cls:l.cls});
    }
    if (l.head && end?.[1] != null) {
      const at = { cx: X(end[0]), cy: Y(end[1]) };
      if (host.measured && host.measured !== end[0]) move.append(s("circle", { ...at, r: 4, class: `ping ${l.cls}` }));  // 새로 쟀을 때만 한 번
      host.measured = end[0];
      move.append(s("circle", { ...at, r: 3.5, class: `head ${l.cls}` }));
    }
  }
  // 지표별 최고점에 값을 표시한다. 가까운 두 점은 첫 번째 값만 표시한다.
  let previous;
  for (const tag of tags.sort((a,b)=>a.y-b.y)) {
    const {x,y,label,cls} = tag;
    move.append(s("circle",{cx:x,cy:y,r:3.5,class:"point "+cls}));
    if (previous && Math.abs(previous.x-x)<90 && y-previous.y<18) continue;
    const flip = x>w-75;
    move.append(text(x+(flip?-7:7),y-7,label,"value "+cls+(flip?" end":"")));
    previous = tag;
  }
  const labels = [];
  marks.forEach(({x,flip,lane,...m})=>{
    move.append(s("line", { x1: x, x2: x, y1: lane < 0 ? top : 22 + lane * 17, y2: bottom, class: `mark ${m.cls}` }));
    if (lane < 0) return;
    move.append(s("circle",{cx:x,cy:top,r:3.5,class:`event ${m.cls}`}));
    labels.push(text(x + (flip ? -6 : 6), 15 + lane * 17, m.label, `mark-label ${m.cls} ${flip ? "end" : ""}`));
  });
  move.append(...labels);
  if (o.onset) {
    const x = X(o.onset.x), y = Y(o.onset.y), end = x > left + 150;
    move.append(s("g", { class:"onset" }, s("circle", { cx:x, cy:y, r:11, class:"halo" }), s("circle", { cx:x, cy:y, r:4, class:"dot" }),
      text(x + (end ? -13 : 13), y - 9, o.onset.label, "onset-label" + (end ? " end" : ""))));
  }
  if (o.reveal && host.revealed !== o.reveal) { g.classList.add("reveal"); host.revealed = o.reveal; }
  host.replaceChildren(g);
  if (o.flow) flow(host, move, o.x[1], (w - left - right) / (o.x[1] - o.x[0]));
  // 최고점이 가장자리나 이벤트 표시와 겹치지 않게 배치한다.
  if (peakLabel) {
    const {x,y,label} = peakLabel;
    const size = Math.ceil(label.getComputedTextLength())+6;
    const center = Math.max(left+size/2,Math.min(x,w-right-size/2));
    const below = marks.some(m=>m.lane >= 0 && y-22 < 24 + m.lane*17 && Math.abs(m.x-center)<size/2+76);
    label.setAttribute("x",center);
    if (below) label.setAttribute("y",y+18);
    move.append(s("circle",{cx:x,cy:y,r:3.5,fill:"var(--peak)",stroke:"var(--panel)"}),label);
  }
  Object.assign(host, { X, plot: [left, w - right, top, bottom] });
  if (host.pointer) hover(host, host.pointer);
}
const CALM = matchMedia("(prefers-reduced-motion:reduce)"), BEAT = 2000;
/** 방금 보이던 자리에서 새 자리까지 한 박자 동안 민다. 도중에 다시 그려도 이어진다 */
function flow(host, move, end, scale) {
  const f = host.flow, now = performance.now();
  const seen = f ? f.from + (f.to - f.from) * Math.min(1, (now - f.at) / BEAT) : end;
  host.flow = { from: seen, to: end, at: now };
  const gap = end - seen;
  if (gap <= 0 || gap > 5 * BEAT || CALM.matches) return;  // 오래 숨어 있던 창은 바로 새 자리에 둔다
  move.animate([{ transform:`translateX(${gap * scale}px)` }, { transform:"none" }], { duration: BEAT, easing:"linear" });
}
function text(x, y, label, cls) {
  const t = s("text", { x, y, class: cls });
  t.textContent = label || "";
  return t;
}
function clear(host) { host.querySelectorAll(".cross, .tip").forEach(e => e.remove()); }

function hover(host, e) {
  const o = host.last, [a, z, top, bottom] = host.plot, at = e.clientX - host.getBoundingClientRect().left;
  host.pointer = e;
  clear(host);
  if (at < a || at > z) return;
  const x = o.x[0] + (at - a) / (z - a) * (o.x[1] - o.x[0]);
  const near = o.lines.map(l => [l, l.points.reduce((best, p) => !best || Math.abs(p[0] - x) < Math.abs(best[0] - x) ? p : best, null)]).filter(p => p[1]);
  if (!near.length) return;
  near.sort((p, q) => (q[1][1] ?? 1e9) - (p[1][1] ?? 1e9));
  host.firstChild.append(s("line", { x1: at, x2: at, y1: top, y2: bottom, class: "cross" }));
  const tip = document.createElement("div");
  tip.className = "tip";
  const line = (tag, t, cls = "") => { const n = document.createElement(tag); n.textContent = t; n.className = cls; return n; };
  tip.append(line("b", o.when(near[0][1][0])), ...near.slice(0, 5).flatMap(([l, p]) => [line("span", l.name, l.cls), line("span", o.tip(p[1]))]));
  tip.style.cssText = at > (a + z) / 2 ? `right:${host.clientWidth - at + 12}px` : `left:${at + 12}px`;
  host.append(tip);
  if (tip.offsetWidth + 16 > Math.max(at, host.clientWidth - at)) tip.style.cssText = "left:0;top:0";
}
