// Lines per time slot, stacked: errors at the bottom, all other lines on top. The same numbers are in a table.
import { $, el } from "/static/common.js";

const H = 180, L = 48, R = 6, T = 16, B = 22;
export const clock = (t) => (t == null ? "no time" : new Date(t * 1000).toISOString().slice(0, 19).replace("T", " "));
function svg(tag, attrs, text) { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in attrs) n.setAttribute(k, attrs[k]); if (text != null) n.textContent = text; return n; }

export function timelineChart(timeline, onset) {
  const buckets = timeline.buckets, top = Math.max(...buckets.map((b) => b.total));
  const picture = svg("svg", { role: "img", "aria-label": "Lines and errors over time. Values are in the table below." });
  const rows = buckets.map((b) => el("tr", {}, el("td", { textContent: clock(b.start) }), el("td", { textContent: b.total - b.errors }), el("td", { textContent: b.errors })));
  const draw = () => {
    const W = picture.clientWidth || 600, slot = (W - L - R) / buckets.length, y = (v) => H - B - (v / top) * (H - T - B);
    picture.setAttribute("viewBox", `0 0 ${W} ${H}`); picture.replaceChildren();
    for (const v of [0, top]) picture.append(svg("line", { class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v) }), svg("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, v.toLocaleString()));
    picture.append(svg("text", { x: L, y: H - 5 }, clock(buckets[0].start).slice(5, 16)), svg("text", { x: W - R, y: H - 5, "text-anchor": "end" }, clock(buckets.at(-1).start).slice(5, 16)));
    buckets.forEach((b, i) => {
      const x = L + i * slot, width = Math.min(24, Math.max(slot - 2, 1)), left = x + (slot - width) / 2, gap = b.errors && b.total > b.errors ? 2 : 0;
      if (b.errors) picture.append(svg("rect", { class: "errors", x: left, width, y: y(b.errors), height: H - B - y(b.errors) }));
      if (b.total > b.errors) picture.append(svg("rect", { class: "lines", x: left, width, y: y(b.total), height: Math.max(y(b.errors) - y(b.total) - gap, 1) }));
      const over = svg("rect", { class: "over", x, width: slot, y: T, height: H - T - B });
      over.onpointermove = (e) => { const tip = $("tip"); tip.textContent = `${clock(b.start)} UTC\nErrors: ${b.errors}\nOther lines: ${b.total - b.errors}`; tip.hidden = false; tip.style.left = `${Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8)}px`; tip.style.top = `${e.clientY + 14}px`; };
      over.onpointerleave = () => { $("tip").hidden = true; };
      picture.append(over);
    });
    if (onset) {
      const x = L + ((onset.time - buckets[0].start) / timeline.width) * slot, end = x > W / 2;
      picture.append(svg("line", { class: "onset", x1: x, x2: x, y1: 4, y2: H - B }), svg("text", { x: end ? x - 5 : x + 5, y: 12, "text-anchor": end ? "end" : "start" }, "Errors begin to rise"));
    }
  };
  new ResizeObserver(draw).observe(picture);
  return el("figure", {}, el("h2", { textContent: `Lines per ${Math.round(timeline.width)} seconds (UTC)` }), el("div", { className: "legend" }, el("span", {}, el("i", { className: "errors" }), "Errors"), el("span", {}, el("i", { className: "lines" }), "Other lines")), picture,
    el("details", {}, el("summary", { textContent: "Show as table" }), el("div", { className: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ...["Start", "Other lines", "Errors"].map((textContent) => el("th", { scope: "col", textContent })))), el("tbody", {}, ...rows)))));
}
