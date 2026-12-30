"use strict";

const $ = id => document.getElementById(id);
const editor = $("editor");
const sessionKey = "agentsync.launch";
if (location.hash.length > 1) {
  sessionStorage.setItem(sessionKey, location.hash.slice(1));
  history.replaceState(null, "", "/");
}
const token = sessionStorage.getItem(sessionKey);
let language = navigator.language.startsWith("zh") ? "zh" : "en";
let state, selected, report, preview, pending, toastTimer;
let busy = false;
let fullAudit = false;
let showingAudit = false;

const wording = {
  rules: ["规则同步", "Rule sync"], privacy: ["隐私审计", "Privacy audit"],
  workspace: ["规则工作台", "Rule workspace"], local: ["本机运行", "Local session"],
  switchLanguage: ["EN", "中文"], theme: ["切换明暗主题", "Toggle theme"],
  demo: ["演示项目", "Demo project"], refresh: ["重新读取项目", "Reload project"],
  save: ["保存规则", "Save rules"], preview: ["预览同步", "Preview sync"],
  scan: ["全量扫描", "Scan all files"], shared: ["共享规则", "Shared rules"],
  targets: ["同步目标", "Sync targets"], all: ["全选", "Select all"], none: ["取消全选", "Clear all"],
  expand: ["展开或收起编辑器", "Expand or collapse editor"],
  saved: ["已保存", "Saved"], dirty: ["未保存", "Unsaved"],
  position: ["第 {0} 行，第 {1} 列", "Ln {0}, Col {1}"],
  "in-sync": ["已同步", "In sync"], missing: ["待创建", "New"], outdated: ["待更新", "Outdated"],
  modified: ["手动修改", "Modified"], unmanaged: ["未托管", "Unmanaged"],
  details: ["查看审计", "View audit"], clean: ["隐私检查通过", "Privacy check passed"],
  attention: ["有 {0} 项提示需要查看", "{0} findings to review"],
  blocked: ["隐私检查未通过，已阻止写入。", "Privacy check blocked this write."],
  scope: ["已检查 {0} 个规则及配置文件", "Checked {0} rule and configuration files"],
  draft: ["草稿将在预览时检查", "Draft will be checked during preview"],
  onDisk: ["上次磁盘检查", "Last scan on disk"],
  full: ["已检查 {0} 个文件、{1} 条提交", "Checked {0} files and {1} commits"],
  summary: ["高风险 {0}　中风险 {1}　低风险 {2}", "High {0}   ·   Medium {1}   ·   Low {2}"],
  high: ["高风险", "High"], medium: ["中风险", "Medium"], low: ["低风险", "Low"],
  noFindings: ["本次检查未发现风险。", "No findings in this scan."],
  scanError: ["有 {0} 项检查未完成，请在终端运行 audit 查看详情。", "{0} incomplete checks. Run audit in the terminal for details."],
  more: ["仅列出前 200 项。", "Showing the first 200 findings."],
  secret: ["移除凭据，改用环境变量。已泄露的凭据应立即轮换。", "Remove the credential and use an environment variable. Rotate exposed credentials."],
  "local-path": ["改用相对路径或环境变量。", "Use a relative path or an environment variable."],
  "custom-term": ["从共享规则中移除该敏感词。", "Remove the private term from shared rules."],
  "git-email": ["检查提交邮箱，需要隐藏时使用 noreply 地址。", "Review your commit email and use a noreply address for privacy."],
  gitignore: ["检查 .gitignore，补充敏感文件的忽略规则。", "Review .gitignore for missing sensitive file patterns."],
  "tracked-secret-file": ["检查已跟踪的敏感文件，移除公开副本。", "Review the tracked sensitive file and remove any public copy."],
  auditHelp: ["此处检查磁盘上的文件。全量扫描会检查项目文本文件，并按项目配置检查 Git 历史。草稿会在预览时单独检查。", "This view checks files on disk. A full scan checks project text files and the configured Git history. Drafts are checked during preview."],
  footer: ["仅本机访问，规则保存在项目目录", "Local access only. Rules stay in your project."],
  demoNote: ["演示项目会在服务退出后删除", "The demo is discarded when the server stops."],
  close: ["关闭", "Close"], cancel: ["取消", "Cancel"], apply: ["确认同步", "Confirm sync"],
  reviewSave: ["预览规则修改", "Review source changes"], reviewSync: ["预览同步", "Review sync"],
  saveOnly: ["仅保存公共源文件，不更新任何同步目标。", "Only the shared source will be saved. Targets stay unchanged."],
  confirm: ["确认后写入 {0} 个文件。", "This will write {0} files."],
  noChange: ["所选文件均已是最新版本。", "All selected files are up to date."],
  unchanged: ["此文件没有差异。", "No changes in this file."],
  conflict: ["所选文件有手动修改或未托管。请先合并改动或取消勾选冲突文件，本次不会写入。", "Some files are modified or unmanaged. Merge the edits or deselect them before syncing. No files will be written."],
  truncated: ["差异过长，无法完整预览。请使用命令行检查并同步。", "The diff is too large to display in full. Review and sync using the CLI."],
  files: ["切换预览文件", "Choose a file to review"], one: ["仅预览这个目标", "Review just this target"],
  updated: ["已写入 {0} 个文件", "Wrote {0} files"], reloaded: ["已重新读取项目", "Project reloaded"],
  discard: ["重新读取将丢弃未保存的修改，继续吗？", "Discard your unsaved changes and reload?"],
  stale: ["文件或审计结果已变化。请保留草稿，刷新后重新预览。", "Files or audit results changed. Copy your draft, reload and preview again."],
  session: ["本次访问已失效。请使用终端中的完整链接重新打开面板。", "Open the complete link printed by the running server."],
  offline: ["连接已断开，请检查本地服务。", "Disconnected. Check the local server."],
  empty: ["共享规则不能为空。", "Shared rules cannot be empty."],
  invalid: ["请选择有效目标并检查输入。", "Check your inputs and target selection."],
  tooLarge: ["内容过长，请使用命令行处理。", "Content too large. Use the CLI."],
  configuration: ["请检查项目配置、文件权限和引用路径，运行 agentsync-guard status 查看详情。", "Check project configuration, permissions and includes. Run agentsync-guard status for details."],
  noTargets: ["请在 agentsync.yaml 中启用目标。", "Enable targets in agentsync.yaml."],
  working: ["正在检查…", "Checking…"], applying: ["正在写入…", "Writing…"],
  selectFirst: ["请选择目标", "Select targets"]
};
function t(key, ...args) {
  const pair = wording[key];
  return (pair ? pair[language === "zh" ? 0 : 1] : key).replace(/\{(\d+)\}/g, (_, i) => args[i]);
}
function el(tag, cls, text) {
  const item = document.createElement(tag);
  if (cls) item.className = cls;
  if (text !== undefined) item.textContent = text;
  return item;
}
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#i-" + name);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}
function caption(item, key, symbol) {
  item.replaceChildren();
  if (symbol) item.append(icon(symbol));
  if (key) item.append(t(key));
}
const titles = new Map(Object.entries({
  codex: "Codex", claude: "Claude Code", gemini: "Gemini CLI", cursor: "Cursor",
  "cursor-mdc": "Cursor MDC", copilot: "GitHub Copilot", windsurf: "Windsurf",
  cline: "Cline", aider: "Aider", roo: "Roo Code", opencode: "OpenCode"
}));
function mark(name) {
  // All shapes are static. No workspace strings are interpreted as markup.
  const shapes = {
    codex: '<rect x="1" y="1" width="30" height="30" rx="9" fill="#2676ec"/><path d="m8 11 5 5-5 5m8 0h8" fill="none" stroke="white" stroke-width="2.5"/>',
    claude: Array.from({length: 12}, (_, i) => '<path d="M16 3v13" stroke="#d56b46" stroke-width="3.3" transform="rotate('+i*30+' 16 16)"/>').join(""),
    gemini: '<defs><linearGradient id="spark" x2="1" y2="1"><stop stop-color="#e55159"/><stop offset=".33" stop-color="#885de2"/><stop offset=".65" stop-color="#487df1"/><stop offset="1" stop-color="#26c0b3"/></linearGradient></defs><path d="M16 0Q18 14 32 16 18 18 16 32 14 18 0 16 14 14 16 0" fill="url(#spark)"/>',
    cursor: '<path fill="currentColor" d="M16 1 30 9v15l-14 7L2 24V9Z"/><path fill="var(--paper)" d="m4 9 22 1-10 6v12L4 9Zm13 7 11-6v12Z"/>',
    copilot: '<path fill="currentColor" d="M5 13Q4 3 16 3t11 10l3 3v7Q16 34 2 23v-7Z"/><path fill="var(--paper)" d="M6 14q10 4 20 0v9Q16 31 6 23Z"/><g fill="none" stroke="var(--paper)" stroke-width="2"><rect x="7" y="7" width="7" height="6" rx="2"/><rect x="18" y="7" width="7" height="6" rx="2"/></g><path d="M12 18v4m8-4v4" stroke="currentColor" stroke-width="2"/>',
    windsurf: '<path stroke="#159e90" stroke-width="4.5" d="M3 8v10q0 10 7 4l12-12q7-6 7 4v10M4 23 16 10" fill="none"/>'
  };
  const badge = el("span", "mark");
  badge.setAttribute("aria-hidden", "true");
  if (Object.hasOwn(shapes, name)) {
    badge.innerHTML = '<svg viewBox="0 0 32 32">' + shapes[name] + '</svg>';
  } else {
    const glyph = icon("code");
    glyph.classList.add("generic");
    badge.append(glyph);
  }
  return badge;
}
function dirty() { return state && editor.value !== state.text; }
function updateButtons() {
  $("save").disabled = busy || !dirty();
  $("preview").disabled = busy || !selected?.size;
  $("toggleAll").disabled = busy || !state?.targets.length;
  $("refresh").disabled = busy;
  $("scan").disabled = busy || !state;
  $("language").disabled = busy;
  $("apply").disabled = busy || !pending;
  editor.readOnly = busy;
  for (const item of document.querySelectorAll("#targets input, #targets button")) item.disabled = busy;
  caption($("preview"), selected?.size ? "preview" : "selectFirst", "eye");
  if (!state) return;
  $("saved").className = dirty() ? "dirty" : "";
  caption($("saved"), dirty() ? "dirty" : "saved", dirty() ? "time" : "check");
  $("count").textContent = selected.size + " / " + state.targets.length;
  $("toggleAll").textContent = t(selected.size === state.targets.length ? "none" : "all");
}
function paintTargets() {
  const list = $("targets");
  list.replaceChildren();
  if (!state.targets.length) list.append(el("p", "empty", t("noTargets")));
  for (const target of state.targets) {
    const {name, path, status} = target;
    const row = el("div", "targetRow");
    const box = el("input");
    box.type = "checkbox";
    box.checked = selected.has(name);
    box.onchange = () => {
      if (box.checked) selected.add(name); else selected.delete(name);
      updateButtons();
    };
    const label = el("label");
    const info = el("div", "targetInfo");
    info.append(el("b", "", titles.get(name) || name), el("code", "", path));
    info.title = path;
    label.append(box, mark(name), info);
    const [tone, glyph] = {"in-sync": ["good", "check"], outdated: ["warn", "time"], missing: ["neutral", "add"]}[status] || ["bad", "alert"];
    const tag = el("span", "state " + tone);
    caption(tag, status, glyph);
    const file = el("button", "filePreview");
    file.title = t("one") + " · " + name;
    file.setAttribute("aria-label", file.title);
    file.append(icon("chevron"));
    file.onclick = () => review([name]);
    row.append(label, tag, file);
    list.append(row);
  }
  updateButtons();
}
function position() {
  const before = editor.value.slice(0, editor.selectionStart);
  $("position").textContent = t("position", before.split("\n").length, before.length - before.lastIndexOf("\n"));
}
function scrollEditor() {
  $("numbers").scrollTop = $("highlight").scrollTop = editor.scrollTop;
  $("highlight").scrollLeft = editor.scrollLeft;
}
function paintEditor() {
  const lines = editor.value.split("\n");
  const fragment = document.createDocumentFragment();
  $("numbers").textContent = lines.map((_, n) => n + 1).join("\n");
  if (lines.length > 4000) {
    fragment.append(editor.value);
  } else {
    for (const line of lines) {
      if (/^#{1,6} /.test(line)) fragment.append(el("span", "md-title", line));
      else if (/^\s*<!--/.test(line)) fragment.append(el("span", "md-note", line));
      else if (/^[-*] /.test(line)) fragment.append(el("span", "md-bullet", line[0]), line.slice(1));
      else fragment.append(line);
      fragment.append("\n");
    }
  }
  $("highlight").replaceChildren(fragment);
  position();
  scrollEditor();
  updateButtons();
  paintHealth();
}

function count(a) { return a.counts.high + a.counts.medium + a.counts.low; }
function tone(a) { return a.blocked ? "bad" : count(a) ? "warn" : "good"; }
function assessment(a) {
  return a.blocked ? t("blocked") : count(a) ? t("attention", count(a)) : t("clean");
}
function findings(node, a, showEmpty) {
  node.replaceChildren();
  if (a.errors) node.append(el("p", "help", t("scanError", a.errors)));
  if (!a.errors && !count(a) && showEmpty) node.append(el("p", "empty", t("noFindings")));
  for (const finding of a.findings) {
    const line = el("div", "finding");
    const severity = {high: "bad", medium: "warn", low: "neutral"}[finding.severity];
    line.append(el("span", "state " + severity, t(finding.severity)),
      el("b", "", finding.rule), el("code", "", finding.location));
    if (Object.hasOwn(wording, finding.category)) line.append(el("small", "", t(finding.category)));
    node.append(line);
  }
  if (count(a) > a.findings.length) node.append(el("p", "help", t("more")));
}
function paintHealth() {
  const changes = dirty();
  $("seal").className = "seal " + (changes ? "neutral" : tone(report));
  $("health").textContent = changes ? t("draft") : assessment(report);
  $("scope").textContent = changes ? t("onDisk") + " · " + assessment(report) :
    t(fullAudit ? "full" : "scope", report.files, report.commits);
}
function paintReport() {
  const scope = t(fullAudit ? "full" : "scope", report.files, report.commits);
  paintHealth();
  $("auditSummary").className = tone(report);
  const {high, medium, low} = report.counts;
  $("auditSummary").textContent = [scope, t("summary", high, medium, low)].join("  ·  ");
  findings($("findings"), report, true);
}
function view(audit) {
  showingAudit = audit;
  $("heading").textContent = t(audit ? "privacy" : "workspace");
  $("rulesTab").setAttribute("aria-pressed", !audit);
  $("auditTab").setAttribute("aria-pressed", audit);
  $("rulesView").hidden = $("editorActions").hidden = audit;
  $("auditView").hidden = $("scan").hidden = !audit;
}
function translate() {
  document.documentElement.lang = language === "zh" ? "zh-CN" : "en";
  for (const item of document.querySelectorAll("[data-key], [data-icon]")) {
    caption(item, item.dataset.key, item.dataset.icon);
    if (item.dataset.label) {
      item.title = t(item.dataset.label);
      item.setAttribute("aria-label", item.title);
    }
  }
  view(showingAudit);
  if (state) { paintTargets(); paintReport(); position(); }
}
async function api(action, payload = {}) {
  let response;
  try {
    response = await fetch("/api/" + action, {
      method: "POST", headers: {"Content-Type": "application/json", "X-Agentsync-Token": token || ""},
      body: JSON.stringify(payload), cache: "no-store", credentials: "omit"
    });
  } catch {
    $("online").classList.add("off");
    throw Error("offline");
  }
  const data = await response.json();
  if (!response.ok) throw Error(data.error);
  $("online").classList.remove("off");
  return data;
}
function toast(text) {
  clearTimeout(toastTimer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 3200);
}
async function run(fn) {
  if (busy) return;
  busy = true;
  $("toast").hidden = true;
  $("alert").hidden = $("reviewError").hidden = true;
  updateButtons();
  try { await fn(); }
  catch (error) {
    const node = $($("review").open ? "reviewError" : "alert");
    node.textContent = t(Object.hasOwn(wording, error.message) ? error.message : "invalid");
    node.hidden = false;
    if ($("review").open) pending = null;
  } finally {
    busy = false;
    updateButtons();
  }
}
async function load(keepSelection = false) {
  const next = await api("state");
  const names = next.targets.map(item => item.name);
  selected = new Set(keepSelection && selected ? names.filter(name => selected.has(name)) : names);
  state = next;
  fullAudit = false;
  report = next.audit;
  $("name").textContent = next.project;
  $("demo").hidden = $("demoNote").hidden = !next.demo;
  $("path").textContent = $("path").title = next.source;
  editor.value = next.text;
  editor.disabled = false;
  paintEditor();
  paintTargets();
  paintReport();
}
function showDiff() {
  const file = preview.files[$("files").selectedIndex];
  const diff = $("diff");
  diff.replaceChildren();
  let added = 0, removed = 0;
  if (!file.diff) diff.append(el("p", "empty", t("unchanged")));
  else {
    const lines = file.diff.split("\n").slice(2);
    if (lines.at(-1) === "") lines.pop();
    for (const line of lines) {
      let style = "";
      if (line.startsWith("+")) { style = "good"; added++; }
      if (line.startsWith("-")) { style = "bad"; removed++; }
      if (line.startsWith("@@")) style = "range";
      diff.append(el("span", style, line));
    }
  }
  diff.scrollTop = 0;
  $("delta").textContent = "+" + added + "  −" + removed;
}
function review(names) {
  run(async () => {
    const request = {revision: state.revision, text: editor.value, targets: names};
    const button = names.length ? $("preview") : $("save");
    button.textContent = t("working");
    try { preview = await api("preview", request); }
    finally { caption($("save"), "save", "save"); }
    const audit = preview.audit;
    const changes = preview.files.filter(file => file.status !== "in-sync");
    const blocked = preview.conflicts || audit.blocked || preview.truncated;
    const first = preview.files.findIndex(file => ["modified", "unmanaged"].includes(file.status));
    pending = blocked || !changes.length ? null : {...request, ticket: preview.ticket};
    $("reviewTitle").textContent = t(names.length ? "reviewSync" : "reviewSave");
    $("verdict").className = blocked ? "bad" : tone(audit);
    $("verdict").textContent = audit.blocked ? t("blocked") : preview.conflicts ? t("conflict") :
      preview.truncated ? t("truncated") : assessment(audit);
    findings($("reviewFindings"), audit, false);
    $("files").replaceChildren();
    for (const file of preview.files) {
      $("files").append(el("option", "", file.path + " · " + t(file.status)));
    }
    $("diffBox").hidden = audit.blocked;
    if (!audit.blocked) {
      $("files").selectedIndex = first >= 0 ? first : Math.max(0, preview.files.indexOf(changes[0]));
      showDiff();
    }
    $("confirmNote").textContent = blocked ? "" : !changes.length ? t("noChange") :
      !names.length ? t("saveOnly") : t("confirm", changes.length);
    $("apply").textContent = t(names.length ? "apply" : "save");
    $("review").showModal();
  });
}
$("apply").onclick = () => run(async () => {
  if (!pending) return;
  $("apply").textContent = t("applying");
  $("cancel").disabled = $("close").disabled = true;
  let result;
  try { result = await api("apply", pending); }
  finally {
    $("cancel").disabled = $("close").disabled = false;
    $("apply").textContent = t(pending.targets.length ? "apply" : "save");
  }
  $("review").close();
  await load(true);
  toast(t("updated", result.written));
});
$("review").oncancel = e => { if (busy) e.preventDefault(); };
$("review").onclose = () => { pending = null; preview = null; $("diff").replaceChildren(); };
$("cancel").onclick = $("close").onclick = () => $("review").close();
$("files").onchange = showDiff;
$("rulesTab").onclick = () => view(false);
$("auditTab").onclick = $("details").onclick = () => view(true);
$("theme").onclick = () => {
  const dark = document.documentElement.dataset.theme !== "dark";
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").dataset.icon = dark ? "sun" : "moon";
  caption($("theme"), null, $("theme").dataset.icon);
};
$("language").onclick = () => { language = language === "zh" ? "en" : "zh"; translate(); };
$("refresh").onclick = () => {
  if (!dirty() || confirm(t("discard"))) run(async () => { await load(); toast(t("reloaded")); });
};
$("save").onclick = () => review([]);
$("preview").onclick = () => review([...selected]);
$("scan").onclick = () => run(async () => {
  $("scan").textContent = t("working");
  try { report = await api("audit"); fullAudit = true; paintReport(); }
  finally { caption($("scan"), "scan", "shield"); }
});
$("toggleAll").onclick = () => {
  selected = new Set(selected.size === state.targets.length ? [] : state.targets.map(item => item.name));
  paintTargets();
};
function expand() {
  const active = document.body.classList.toggle("focus");
  caption($("expand"), null, active ? "close" : "expand");
  $("expand").setAttribute("aria-pressed", active);
  editor.focus();
}
$("expand").onclick = expand;
editor.oninput = paintEditor;
editor.onscroll = scrollEditor;
document.addEventListener("selectionchange", position);
document.addEventListener("keydown", event => {
  if ($("review").open) return;
  if (event.key === "Escape" && document.body.classList.contains("focus")) expand();
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    if (dirty() && !busy && !showingAudit) review([]);
  }
});
window.addEventListener("beforeunload", event => {
  if (dirty()) { event.preventDefault(); event.returnValue = ""; }
});
translate();
run(load);
