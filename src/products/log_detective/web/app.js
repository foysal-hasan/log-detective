import { $, action, api as call, busy, el, say, showUser } from "/static/common.js";
import { clock, timelineChart } from "./chart.js";

const api = (path, ...rest) => call("/log-detective/investigations" + path, ...rest);
const POLL_MS = 1500, PAGE = 50, LINES = 100;
const KINDS = { new: "New message", spike: "Burst", change: "Change", silence: "Silence", error: "Error" };
let current = null, tab = "findings", from = 1, total = 0, marked = new Set(), timer = 0, oldest = null;

// New investigation
$("new-form").onsubmit = (e) => {
  e.preventDefault();
  const form = e.target.elements, file = form.file.files[0], text = form.text.value;
  busy(e.submitter, "Uploading…", async () => {
    if (!file && !text.trim()) throw new Error("Choose a file or paste some log text first.");
    const body = file ? new FormData() : { name: form.name.value, text };
    if (file) body.append("file", file, form.name.value.trim() || file.name);
    const saved = await api(file ? "/files" : "", "POST", body);
    e.target.reset(); location.hash = `#case/${saved.id}`;
  });
};
$("example").onclick = (e) => busy(e.target, "Loading…", async () => { location.hash = `#case/${(await api("/example", "POST")).id}`; });

// List
async function loadList(older = false) {
  const list = await api(`?limit=${PAGE}` + (older && oldest ? `&before=${oldest}` : ""));
  oldest = list.at(-1)?.id ?? oldest;
  $("older").hidden = list.length < PAGE;
  if (!older) $("investigations").replaceChildren();
  $("investigations").append(...list.map((i) => el("tr", {}, el("td", {}, el("a", { href: `#case/${i.id}`, textContent: i.name })), el("td", { textContent: i.lines.toLocaleString() }),
    el("td", { textContent: i.status === "ready" ? i.findings : i.status === "analysing" ? "Analysing" : "Failed" }), el("td", { textContent: `${new Date(i.created_at).toLocaleString()}, ${i.created_by}` }))));
  if (!older && !list.length) $("investigations").append(el("tr", {}, el("td", { colSpan: 4 }, "No investigations yet. ", el("a", { href: "#new", textContent: "Add your first log." }))));
}
$("older").onclick = (e) => busy(e.target, "Loading…", () => loadList(true));

// One investigation
async function openCase(id) {
  $("ready").hidden = true; $("title").textContent = ""; $("facts").textContent = "";
  tab = "findings"; show(await api(`/${id}`));
}
function show(i) {
  current = i;
  $("title").textContent = i.name;
  $("facts").replaceChildren(facts(i));
  $("ready").hidden = i.status !== "ready";
  if (i.status === "ready") {
    const { timeline, onset } = i.analysis;
    $("chart").replaceChildren(timeline ? timelineChart(timeline, onset) : "No times were found in this log, so there is no chart.");
    render(); showLine(onset?.line ?? 1, onset ? [onset.line] : []).catch((e) => say(e.message, true));
  }
  follow();
}
function facts(i) {
  const notes = [`${i.lines.toLocaleString()} lines.`];
  if (i.status === "analysing") notes.push("Analysing the log. This takes a few seconds.");
  if (i.status === "failed") notes.push(i.error);
  if (i.status === "ready") notes.push(`${i.analysis.template_count.toLocaleString()} kinds of message.`, i.analysis.onset ? `Errors began to rise at line ${i.analysis.onset.line}, ${clock(i.analysis.onset.time)} UTC.` : "No clear rise in errors was found.");
  if (i.status === "ready" && i.analysis.timed < 0.9 * i.analysis.events) notes.push(`Only ${i.analysis.timed.toLocaleString()} of ${i.analysis.events.toLocaleString()} entries have a time that could be read. The others are not in the timeline.`);
  if (i.redacted) notes.push(`${i.redacted} likely secret(s) were removed before saving.`);
  if (i.cut) notes.push(`${i.cut} very long line(s) were shortened.`);
  return notes.join(" ");
}
const waiting = (i) => i.status === "analysing" || i.ai_status === "working";
function follow() {
  clearTimeout(timer);
  if (!current || !waiting(current)) return;
  const id = current.id;
  timer = setTimeout(async () => {
    try {
      const fresh = await api(`/${id}`);
      if (current?.id !== id) return;
      if (current.status !== "ready") return show(fresh);
      // Only the hypotheses change, so notes that are being written stay.
      current = { ...current, ai_status: fresh.ai_status, ai_error: fresh.ai_error, hypotheses: fresh.hypotheses };
      if (tab === "hypotheses") render();
      follow();
    } catch (e) { if (current?.id === id) { say(e.message, true); follow(); } }
  }, POLL_MS);
}
$("delete").onclick = (e) => { if (confirm(`Delete “${current.name}” and its log?`)) busy(e.target, "Deleting…", async () => { await api(`/${current.id}`, "DELETE"); location.hash = "#list"; }); };

// Log viewer
async function showLine(line, hits) {
  marked = new Set(hits); from = Math.max(1, line - 12); await loadLines();
  const hit = document.querySelector("#lines .hit");
  $("lines").scrollTop = hit ? hit.offsetTop - $("lines").offsetTop - 60 : 0;
}
async function loadLines() {
  const id = current.id, page = await api(`/${id}/lines?start=${from}&count=${LINES}`);
  if (current?.id !== id || page.start !== from) return;
  total = page.total;
  $("range").textContent = `Lines ${from.toLocaleString()} to ${Math.min(from + LINES - 1, total).toLocaleString()} of ${total.toLocaleString()}`;
  $("up").disabled = from <= 1; $("down").disabled = from + LINES > total;
  $("lines").replaceChildren(...page.lines.map((text, i) => el("li", { className: marked.has(from + i) ? "hit" : "" }, el("span", { textContent: from + i }), text)));
}
const move = (step) => { from = Math.max(1, from + step); $("lines").scrollTop = 0; loadLines().catch((e) => say(e.message, true)); };
$("up").onclick = () => move(-LINES);
$("down").onclick = () => move(LINES);
// On a narrow screen the log is below the findings, out of sight.
const showViewer = () => { if (matchMedia("(max-width:900px)").matches) document.querySelector(".viewer").scrollIntoView(); };
function refs(lines) {
  return el("p", {}, "Lines ", ...lines.slice(0, 8).map((n) => { const b = action(n, () => showLine(n, lines).then(showViewer, (e) => say(e.message, true)), "ref"); b.ariaLabel = `Show line ${n}`; return b; }), lines.length > 8 && " and more");
}

// Tabs
const tabs = [...document.querySelectorAll("[role=tab]")];
tabs.forEach((t, i) => {
  t.onclick = () => { tab = t.id.slice(4); render(); };
  t.onkeydown = (e) => { const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (step) { const next = tabs[(i + step + tabs.length) % tabs.length]; next.click(); next.focus(); } };
});
const PANELS = { findings: findingsPanel, hypotheses: hypothesesPanel, templates: templatesPanel, notes: notesPanel };
function render() {
  for (const t of tabs) { const on = t.id === `tab-${tab}`; t.setAttribute("aria-selected", on); t.tabIndex = on ? 0 : -1; }
  $("panel").setAttribute("aria-labelledby", `tab-${tab}`);
  $("panel").replaceChildren(...PANELS[tab](current).filter(Boolean));
}
function findingsPanel(i) {
  if (!i.analysis.findings.length) return [el("p", { textContent: "Nothing unusual found. Include more of the quiet period before the incident, then try again." })];
  return i.analysis.findings.map((f) => el("article", {}, el("span", { className: "kind", textContent: `${KINDS[f.kind]}, ${clock(f.time)}${f.time == null ? "" : " UTC"}` }), el("h3", { textContent: f.title }), el("p", { textContent: f.detail }), refs(f.lines)));
}
function templatesPanel(i) {
  const { templates, template_count: count } = i.analysis;
  return [count > templates.length && el("p", { textContent: `The ${templates.length} most frequent of ${count.toLocaleString()} kinds.` }),
    ...templates.map((t) => el("article", {}, el("span", { className: "kind" + (/ERROR|FATAL/.test(t.level) ? " bad" : ""), textContent: `${t.level}, ${t.count.toLocaleString()} times` }), el("h3", { textContent: t.text }), refs(t.lines)))];
}
function notesPanel(i) {
  const text = el("textarea", { rows: 10, maxLength: 20000, value: i.draft ?? i.notes, oninput: () => { current.draft = text.value; } }); // Kept while other tabs are open.
  const save = action("Save notes", (e) => busy(e.target, "Saving…", async () => {
    const saved = await api(`/${i.id}/notes`, "PUT", { notes: text.value, revision: current.revision });
    current = { ...current, notes: saved.notes, notes_by: saved.notes_by, revision: saved.revision, draft: undefined }; render(); return "Notes saved.";
  }), "main");
  return [el("div", { className: "stack" }, el("label", {}, "What you found", text)), i.notes_by && el("small", { textContent: `Last changed by ${i.notes_by}` }), el("div", { className: "row" }, save)];
}
function hypothesesPanel(i) {
  const working = i.ai_status === "working", h = i.hypotheses;
  const ask = action(h ? "Ask again" : "Ask for hypotheses", (e) => busy(e.target, "Starting…", async () => { current = { ...current, ...pick(await api(`/${i.id}/hypotheses`, "POST")) }; render(); follow(); }), "main");
  ask.disabled = working;
  return [el("p", { textContent: "Sends up to 220 selected lines to Anthropic’s AI. Email addresses are removed first. Other private data may remain." }), el("div", { className: "row" }, ask),
    working && el("p", { className: "note", textContent: "The AI is reading the evidence. This can take a minute." }), i.ai_error && el("p", { className: "note", textContent: `No new hypotheses: ${i.ai_error}` }),
    h && !h.hypotheses.length && el("p", { textContent: "The AI found no cause that the log supports." }), ...(h?.hypotheses ?? []).map(hypothesis),
    h?.missing_information.length > 0 && el("div", {}, el("h3", { textContent: "Missing information" }), el("ul", {}, ...h.missing_information.map((textContent) => el("li", { textContent }))))];
}
const QUOTES = { supported: "Every quote is in the log", partly: "Some quotes are not in the log", unsupported: "No quote is in the log" };
const pick = ({ ai_status, ai_error, hypotheses }) => ({ ai_status, ai_error, hypotheses });
function hypothesis(x) {
  return el("article", {}, el("span", { className: "kind" + (x.status === "supported" ? "" : " bad"), textContent: `AI hypothesis, ${x.confidence} confidence${x.status === "supported" ? " by its own judgement" : ""}. ${QUOTES[x.status]}.` }), el("h3", { textContent: x.cause }), el("p", { textContent: x.mechanism }),
    ...x.evidence.flatMap((e) => [el("blockquote", { textContent: e.quote }), refs([e.line])]),
    ...x.rejected_evidence.flatMap((e) => [el("p", { textContent: `Rejected: this quote is not on line ${e.line}.` }), el("blockquote", { className: "rejected", textContent: e.quote })]),
    el("p", { textContent: `Would disprove it: ${x.would_disprove}` }), el("p", { textContent: `Next check: ${x.next_check}` }));
}

const VIEWS = { new: () => {}, list: () => loadList(), case: openCase };
async function route() {
  const [name, id] = location.hash.slice(1).split("/"), view = VIEWS[name] && (name !== "case" || id) ? name : "new";
  clearTimeout(timer); current = null;
  for (const v of Object.keys(VIEWS)) $(`${v}-view`).hidden = v !== view;
  document.querySelectorAll("nav a").forEach((a) => (a.hash === `#${view === "case" ? "list" : view}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  say("Loading…");
  try { await VIEWS[view](id); say(""); } catch (e) { say(e.message, true); }
}
addEventListener("hashchange", route);
showUser().then(route, (e) => say(e.message, true));
