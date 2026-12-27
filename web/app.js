"use strict";

const $ = id => document.getElementById(id);
const icons = {
  file: "M14 2H5v20h14V7z M14 2v5h5M9 12h6M9 16h5",
  fileCode: "M14 2H5v20h14V7z M14 2v5h5M10 12l-2 2 2 2m4-4 2 2-2 2",
  refresh: "M20 10a8 8 0 0 0-14-3L3 10m0-6v6h6m-5 4a8 8 0 0 0 14 3l3-3m0 6v-6h-6",
  moon: "M20.8 13.6A9 9 0 1 1 10.4 3.2a7.2 7.2 0 0 0 10.4 10.4Z",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0ZM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 4.5 2.6Q12 12.5 12 14M12 17h.01",
  broom: "m20 3-8 8M10 8l6 6M3 15l7-7 6 6-5 7H5l2-3m-4-3 5 3M15 21h6",
  plus: "M5 12h14M12 5v14",
  close: "M6 6l12 12M6 18 18 6",
  search: "M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0ZM16 16l5 5",
  list: "M8 5h13M8 12h13M8 19h13M3 5h.1M3 12h.1M3 19h.1",
  tree: "M3 3h6v5H3zM6 8v11h8M6 13h8M14 10h7v5h-7zM14 17h7v5h-7z",
  asc: "M12 20V4m-6 6 6-6 6 6",
  desc: "M12 4v16m-6-6 6 6 6-6",
  sort: "m8 9 4-4 4 4m-8 6 4 4 4-4",
  terminal: "M4 5l7 7-7 7m9-1h7",
  copy: "M9 9h12v12H9zM5 15H3V3h12v2",
  edit: "m4 16 12-12a2.8 2.8 0 0 1 4 4L8 20l-5 1zM14 6l4 4",
  trash: "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7",
  expand: "m9 5 7 7-7 7",
  allow: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM8 12l3 3 5-6",
  prompt: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v6M12 16h.01",
  forbidden: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM6 6l12 12",
};
function el(tag, cls, value) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value != null) node.textContent = value;
  return node;
}
function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", icons[name]);
  svg.append(path);
  return svg;
}
document.querySelectorAll("[data-icon]").forEach(n => n.append(icon(n.dataset.icon)));

function button(name, title, action) {
  const node = el("button", "icon");
  node.setAttribute("aria-label", title);
  node.title = title;
  node.append(icon(name));
  node.onclick = action;
  return node;
}

const labels = {allow: "允许", prompt: "询问", forbidden: "禁止"};
function badge(decision) {
  const node = el("span", "badge " + decision);
  node.append(icon(decision), labels[decision]);
  node.title = decision;
  return node;
}

let state, selected, filter = "all", tree = false, sort = "line", direction = 1;
const folded = new Set();
const scopes = {
  single: rule => rule.pattern.length === 1,
  redundant: rule => rule.redundant,
};
let scope = null;
const list = $("rows");
const modal = $("modal");
let timer;
function notify(message) {
  clearTimeout(timer);
  $("toast").textContent = message;
  $("toast").hidden = false;
  timer = setTimeout(() => $("toast").hidden = true, 3200);
}

async function api(endpoint, body) {
  const response = await fetch("/api/" + endpoint, body ? {
    method: "POST",
    headers: {"Content-Type": "application/json", "X-Rules-Token": state.token},
    body: JSON.stringify(body),
  } : {});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

function actionButtons(rule) {
  const actions = el("div", "row-actions");
  actions.append(
    button("edit", "编辑 " + rule.command, () => edit(rule)),
    button("trash", "删除 " + rule.command, () => preview({action:"remove", command:rule.command})),
  );
  return actions;
}

function details(rule) {
  selected = rule;
  const target = $("details");
  target.replaceChildren();
  $("copy").hidden = !rule;
  if (!rule) {
    target.append(el("p", "empty", "选择一条规则查看详情"));
    return;
  }
  const name = el("div", "rule-title");
  name.append(el("code", "", rule.command), badge(rule.decision));
  target.append(name);
  if (rule.justification) target.append(el("p", "note", rule.justification));
  if (rule.decision === "allow" && scopes.single(rule)) {
    target.append(el("p", "warning", "这条允许规则匹配该程序的所有参数。更严格的规则仍然优先。"));
  }
  if (rule.redundant) target.append(el("p", "warning", "这条规则已被上级覆盖。"));
  const caption = el("div", "caption", "原始规则");
  caption.append(el("span", "", "第 " + rule.line + " 行"));
  const source = el("pre");
  // Highlight only literal strings. Rule file content is always inserted as text.
  const tokens = rule.source.split(/('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")/g);
  tokens.forEach((s, i) => source.append(i % 2 ? el("span", "", s) : s));
  const probe = el("button", "try", "检查此命令");
  probe.prepend(icon("terminal"));
  probe.onclick = () => {
    $("probe").value = rule.command;
    $("check").requestSubmit();
    $("probe").focus();
  };
  target.append(caption, source, probe);
}

function row(rule, branch, depth = 0, context = false) {
  const node = el("div", "columns rule");
  const prefix = el("div", "prefix");
  if (tree) {
    for (let i = 0; i < Math.min(depth, 6); i++) prefix.append(el("i", "indent"));
    if (branch && branch.children.size) {
      const open = !folded.has(branch.key);
      const toggle = button("expand", (open ? "折叠 " : "展开 ") + branch.command, () => {
        if (open) folded.add(branch.key);
        else folded.delete(branch.key);
        render();
      });
      toggle.setAttribute("aria-expanded", open);
      prefix.append(toggle);
    } else prefix.append(el("i", "spacer"));
  }
  const caption = el("button", "command");
  if (rule) {
    const command = el("code", "", branch ? branch.part : rule.command);
    if (!tree) command.prepend(icon("terminal"));
    caption.append(command);
    caption.title = rule.command;
    caption.setAttribute("aria-label", rule.command);
    if (context) {
      node.classList.add("context");
      caption.append(el("small", "hint", "上级规则 · 筛选范围外"));
    }
    if (rule.justification) caption.append(el("small", "", rule.justification));
    if (rule.redundant) caption.append(el("small", "covered", "已被上级覆盖"));
    caption.setAttribute("aria-pressed", rule === selected);
    caption.onclick = () => {
      list.querySelector(".selected")?.classList.remove("selected");
      list.querySelector('.command[aria-pressed="true"]')?.setAttribute("aria-pressed", false);
      node.classList.add("selected");
      caption.setAttribute("aria-pressed", true);
      details(rule);
      if (matchMedia("(max-width: 900px)").matches) $("details").scrollIntoView({block:"center"});
    };
    if (rule === selected) node.classList.add("selected");
    prefix.append(caption);
    node.append(prefix, badge(rule.decision), el("code", "line", rule.line), actionButtons(rule));
    node.onclick = event => {
      if (!event.target.closest("button")) caption.click();
    };
  } else {
    caption.append(el("code", "", branch.part));
    caption.title = "配置 " + branch.command;
    caption.onclick = () => edit(null, branch.command);
    prefix.append(caption);
    node.classList.add("group");
    node.append(prefix, el("small", "", "未配置"), el("span"),
      button("plus", caption.title, caption.onclick));
  }
  list.append(node);
}

function renderTree(rules) {
  const root = new Map();
  const matching = new Set(rules);
  for (const rule of rules) {
    let siblings = root;
    for (const [i, part] of rule.pattern.entries()) {
      if (!siblings.has(part)) {
        const parts = rule.pattern.slice(0, i + 1);
        const command = parts.map(p => /^[\w@%+=:,./-]+$/.test(p) ? p : "'" + p.replaceAll("'", "'\"'\"'") + "'").join(" ");
        siblings.set(part, {part, command, key: JSON.stringify(parts), children:new Map(), rules:[]});
      }
      const branch = siblings.get(part);
      if (i === rule.pattern.length - 1) branch.rules.push(rule);
      siblings = branch.children;
    }
  }
  // Include configured ancestors as context even if the filter excludes them.
  for (const rule of state.rules) {
    if (matching.has(rule)) continue;
    let branch, siblings = root;
    for (const part of rule.pattern) {
      branch = siblings.get(part);
      if (!branch) break;
      siblings = branch.children;
    }
    if (branch?.children.size) branch.rules.push(rule);
  }
  function visit(siblings, depth) {
    for (const branch of siblings.values()) {
      if (!branch.rules.length) row(null, branch, depth);
      else branch.rules.forEach(r => row(r, branch, depth, !matching.has(r)));
      if (!folded.has(branch.key)) visit(branch.children, depth + 1);
    }
  }
  visit(root, 0);
}

function render(reset = false) {
  if (!state) return;
  if (reset) {
    list.scrollTop = 0;
    folded.clear();
  }
  const tabs = $("filters");
  tabs.replaceChildren();
  for (const [key, label] of Object.entries({all:"全部", ...labels})) {
    const total = state.rules.filter(r => key === "all" || r.decision === key).length;
    const tab = el("button", key, label);
    if (key !== "all") tab.prepend(el("i", "dot"));
    tab.append(el("span", "", total));
    tab.setAttribute("aria-pressed", key === filter);
    tab.onclick = () => {
      filter = key;
      render(true);
      tabs.querySelector('[aria-pressed="true"]').focus();
    };
    tabs.append(tab);
  }
  const q = $("query").value.trim().toLowerCase();
  const rules = state.rules.filter(r => (!scope || scopes[scope](r))
    && (filter === "all" || r.decision === filter)
    && [r.command, r.justification, r.decision].some(s => s?.toLowerCase().includes(q)));
  const byName = (a,b) => a.command.localeCompare(b.command, "zh-CN", {numeric:true});
  rules.sort((a,b) => direction * (sort === "line" ? a.line - b.line : byName(a,b)));
  details(rules.includes(selected) ? selected : rules[0]);
  list.replaceChildren();
  if (tree) renderTree(rules);
  else rules.forEach(rule => row(rule));
  if (!rules.length) {
    const empty = el("div", "empty");
    empty.append(icon("search"), el("p", "", state.rules.length ? "没有符合条件的规则" : "当前文件还没有规则"));
    const retry = el("button", "", state.rules.length ? "清除筛选" : "新建规则");
    retry.onclick = () => {
      if (!state.rules.length) return edit();
      scope = null;
      filter = "all";
      $("query").value = "";
      render(true);
    };
    empty.append(retry);
    list.append(empty);
  }
  $("count").textContent = "显示 " + rules.length + " / " + state.rules.length + " 条规则";
  const single = state.rules.filter(scopes.single).length;
  const redundant = state.rules.filter(scopes.redundant).length;
  $("single").textContent = "仅程序名 " + single;
  $("redundant").textContent = "可整理 " + redundant;
  for (const key of Object.keys(scopes)) {
    $(key).hidden = false;
    $(key).setAttribute("aria-pressed", key === scope);
  }
}

for (const key of Object.keys(scopes)) {
  $(key).onclick = () => {
    scope = scope === key ? null : key;
    render(true);
  };
}

function load(data, focus) {
  const command = focus ?? selected?.command;
  state = data;
  selected = state.rules.find(r => r.command === command);
  if (focus) {
    scope = null;
    filter = "all";
    $("query").value = "";
  }
  $("file").textContent = $("file").title = data.path;
  $("error").hidden = true;
  $("status").textContent = "已连接";
  $("status").className = "ready";
  $("new").disabled = $("organize").disabled = $("check").querySelector("button").disabled = false;
  $("result").hidden = true;
  render(true);
  if (focus) list.querySelector(".selected")?.scrollIntoView({block:"nearest"});
}

async function reload() {
  $("reload").disabled = true;
  try {
    const data = await api("rules");
    if (state) notify("已从文件重新加载规则");
    load(data);
  } catch (err) {
    $("error").textContent = "无法读取规则，请检查文件和本地服务。 " + err.message;
    $("error").hidden = false;
    $("status").className = "";
    $("status").textContent = "读取失败";
    $("new").disabled = $("organize").disabled = $("check").querySelector("button").disabled = true;
    list.replaceChildren();
    $("filters").replaceChildren();
    $("count").textContent = "";
    $("single").hidden = $("redundant").hidden = $("result").hidden = true;
    details(null);
    state = null;
  } finally {
    $("reload").disabled = false;
  }
}

$("query").oninput = () => render(true);
$("reload").onclick = reload;
$("list").onclick = $("tree").onclick = event => {
  tree = event.currentTarget === $("tree");
  $("list").setAttribute("aria-pressed", !tree);
  $("tree").setAttribute("aria-pressed", tree);
  render(true);
};
for (const id of ["sort", "line"]) {
  $(id).onclick = () => {
    direction = sort === id ? -direction : 1;
    sort = id;
    for (const which of ["sort", "line"]) {
      $(which).lastElementChild.replaceChildren(icon(which === sort ? (direction === 1 ? "asc" : "desc") : "sort"));
    }
    render(true);
  };
}
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(selected.source);
    notify("已复制原始规则");
  } catch {
    notify("无法访问剪贴板，请手动复制原始规则");
  }
};

$("probe").oninput = () => $("result").hidden = true;
$("probe").onkeydown = event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("check").requestSubmit();
  }
};
$("check").onsubmit = async event => {
  event.preventDefault();
  const probe = $("probe").value;
  const snapshot = state;
  const target = $("result");
  const submit = $("check").querySelector("button");
  submit.disabled = true;
  target.hidden = false;
  target.textContent = "正在检查…";
  try {
    const data = await api("check", {command:probe, version:snapshot.version});
    if (snapshot !== state || $("probe").value !== probe) return;
    target.replaceChildren(data.decision ? badge(data.decision) : el("strong", "", "未匹配"));
    const matches = data.matchedRules.map(r => r.prefixRuleMatch).filter(Boolean);
    target.append(el("span", "", "命中 " + matches.length + " 条规则"));
    for (const match of matches) {
      const line = el("div");
      line.append(el("code", "", match.matchedPrefix.join(" ")), badge(match.decision));
      target.append(line);
    }
  } catch (err) {
    if (snapshot === state && $("probe").value === probe) target.textContent = err.message;
  } finally {
    submit.disabled = !state;
  }
};

let draft, original;
for (const key of Object.keys(labels)) {
  const label = el("label", key);
  const input = el("input");
  input.type = "radio";
  input.name = "decision";
  input.value = key;
  label.append(input, icon(key), labels[key], el("code", "", key));
  $("choices").append(label);
}

function show(section, title) {
  $("title").textContent = title;
  for (const id of ["editor", "changes", "guide"]) $(id).hidden = id !== section;
  $("review").hidden = section !== "editor";
  $("apply").hidden = section !== "changes";
  $("dialog-error").hidden = true;
  $("back").textContent = section === "changes" && !draft?.direct ? "返回编辑"
    : section === "guide" ? "知道了" : "取消";
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}

function edit(rule, command = "") {
  draft = null;
  original = rule?.command;
  $("command").value = original ?? command;
  $("reason").value = rule?.justification ?? "";
  $("editor").elements.decision.value = rule?.decision ?? "allow";
  show("editor", original ? "编辑规则" : "新建规则");
  $("command").focus();
}

function dialogError(err) {
  $("dialog-error").textContent = err.message;
  $("dialog-error").hidden = false;
}

async function preview(body) {
  const direct = ["organize", "remove"].includes(body.action);
  const payload = {...body, version:state.version};
  draft = {payload, direct};
  if (direct) {
    show("changes", body.action === "organize" ? "整理规则" : "删除规则");
    $("changes").textContent = "正在预览…";
    $("apply").hidden = true;
  }
  $("review").disabled = true;
  $("dialog-error").hidden = true;
  try {
    const data = await api("preview", payload);
    if (!modal.open || draft?.payload !== payload) return;
    if (!direct) show("changes", "预览变更");
    const changes = $("changes");
    changes.replaceChildren();
    const changed = data.removed.length + data.added.length;
    if (data.warning) changes.append(el("p", "warning", data.warning));
    if (!changed && !data.warning) {
      changes.append(el("p", "", direct ? "没有可以整理的冗余规则。" : "规则内容没有变化。"));
    }
    if (body.action === "organize" && changed) {
      changes.append(el("p", "", "以下规则已被同等或更严格的上级规则覆盖。"));
    }
    if (data.removed.filter(r => r.command === (body.original ?? body.command)).length > 1) {
      changes.append(el("p", "warning", "文件中有多条相同前缀的规则，将一并处理。"));
    }
    if (data.added.some(r => r.decision === "allow" && r.pattern.length === 1)) {
      changes.append(el("p", "warning", "只指定了程序名。允许范围包含该程序的所有子命令和参数。"));
    }
    for (const [name, rules] of [["移除", data.removed], ["写入", data.added]]) {
      if (!rules.length) continue;
      changes.append(el("h3", "", name + " " + rules.length + " 条规则"));
      for (const rule of rules) {
        const item = el("div", "change");
        item.append(badge(rule.decision), el("code", "", rule.command), el("small", "", "第 " + rule.line + " 行"));
        if (rule.justification) item.append(el("p", "", rule.justification));
        if (rules === data.removed) {
          const source = el("details");
          source.append(el("summary", "", "查看原始规则"), el("pre", "", rule.source));
          item.append(source);
        }
        changes.append(item);
      }
    }
    const erase = changed && !data.added.length;
    $("apply").hidden = !changed;
    $("apply").classList.toggle("danger", !!erase);
    $("apply").textContent = erase ? "确认移除" : "确认保存";
    if (direct && !changed) $("back").textContent = "关闭";
  } catch (err) {
    if (!modal.open || draft?.payload !== payload) return;
    if (direct) $("changes").replaceChildren();
    dialogError(err);
  } finally {
    $("review").disabled = false;
  }
}

$("editor").onsubmit = event => {
  event.preventDefault();
  preview({action:original ? "edit" : "add", original, command:$("command").value,
    justification:$("reason").value, decision:$("editor").elements.decision.value});
};
$("apply").onclick = async () => {
  $("apply").disabled = $("back").disabled = $("close").disabled = true;
  try {
    const next = await api("apply", draft.payload);
    const added = next.rules.find(r => !state.rules.some(old => old.source === r.source));
    load(next, added?.command);
    modal.close();
    notify("已保存到规则文件");
  } catch (err) {
    dialogError(err);
  } finally {
    $("apply").disabled = $("back").disabled = $("close").disabled = false;
  }
};
$("organize").onclick = () => preview({action:"organize"});
$("new").onclick = () => edit();
$("help").onclick = () => show("guide", "使用帮助");
$("back").onclick = () => {
  if (!$("changes").hidden && !draft.direct) {
    show("editor", original ? "编辑规则" : "新建规则");
    $("command").focus();
  } else modal.close();
};
$("close").onclick = () => modal.close();
modal.oncancel = event => { if ($("apply").disabled) event.preventDefault(); };
modal.onclose = () => draft = null;
document.addEventListener("keydown", event => {
  if (modal.open || event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key === "/" && !event.target.matches("input, textarea")) {
    event.preventDefault();
    $("query").focus();
  }
});

function theme(name) {
  document.documentElement.dataset.theme = name;
  $("theme").replaceChildren(icon(name === "dark" ? "sun" : "moon"));
}
theme(localStorage.getItem("theme") || "light");
$("theme").onclick = () => {
  const name = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("theme", name);
  theme(name);
};
reload();
