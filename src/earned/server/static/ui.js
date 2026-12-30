// Small DOM helpers. Text from students or models only ever goes in as text nodes.

export const $ = (selector, root = document) => root.querySelector(selector);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === false || value === null || value === undefined) continue;
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export function icon(name) {
  const paths = {
    lock: "M7 11V8a5 5 0 0 1 10 0v3M6 11h12v9H6z",
    check: "M5 12.5l4.5 4.5L19 7.5",
    key: "M9 2.5a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM9 10.5V21.5h7M9 15.5h5.5",
    shield: "M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6zM9 12h6",
    file: "M7 3h7l4 4v14H7zM14 3v4h4",
    play: "M8 5l11 7-11 7z",
  };
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}

const TOKEN = /(#[^\n]*)|([rbfu]{0,2}(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|\b(def|class)(\s+)([A-Za-z_]\w*)|\b(False|None|True|and|as|assert|async|await|break|continue|del|elif|else|except|finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b|\b(print|len|range|int|str|float|list|dict|set|tuple|sum|min|max|abs|input|enumerate|zip|sorted|isinstance)\b(?=\s*\()|\b(\d+(?:\.\d+)?)\b/g;

export function highlight(code) {
  const out = [];
  let last = 0;
  const span = (cls, text) => el("span", { class: cls }, text);
  for (const match of code.matchAll(TOKEN)) {
    if (match.index > last) out.push(code.slice(last, match.index));
    const [all, comment, string, defining, space, name, keyword, builtin, number] = match;
    if (comment) out.push(span("tk-c", all));
    else if (string) out.push(span("tk-s", all));
    else if (defining) out.push(span("tk-k", defining), space, span("tk-d", name));
    else if (keyword) out.push(span("tk-k", all));
    else if (builtin) out.push(span("tk-b", all));
    else if (number) out.push(span("tk-n", all));
    last = match.index + all.length;
  }
  out.push(code.slice(last) + "\n");
  return out;
}

export function codeBlock(code) {
  return el("pre", {}, el("code", {}, highlight(code.replace(/\n+$/, ""))));
}

export function editorKeys(area, onChange) {
  area.addEventListener("keydown", (event) => {
    const { selectionStart: start, selectionEnd: end, value } = area;
    if (event.key === "Tab" && !event.shiftKey) {
      event.preventDefault();
      area.setRangeText("    ", start, end, "end");
      onChange();
    } else if (event.key === "Enter" && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      const line = value.slice(value.lastIndexOf("\n", start - 1) + 1, start);
      const indent = line.match(/^\s*/)[0] + (/:\s*(#.*)?$/.test(line) ? "    " : "");
      area.setRangeText("\n" + indent, start, end, "end");
      onChange();
    }
  });
}

export function toast(message) {
  document.querySelectorAll(".toast").forEach((t) => t.remove());
  const node = el("div", { class: "toast", role: "status" }, message);
  document.body.append(node);
  setTimeout(() => node.remove(), 3800);
}

export function readToken(key) {
  const match = location.hash.match(/token=([\w.\-]+)/);
  if (match) {
    localStorage.setItem(key, match[1]);
    history.replaceState(null, "", location.pathname + location.search);
  }
  return localStorage.getItem(key) || "";
}

export async function api(token, path, body) {
  const response = await fetch("/api/" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: { "X-Earned-Token": token, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({ error: response.statusText }));
  if (!response.ok) throw Object.assign(new Error(data.error || response.statusText), { status: response.status });
  return data;
}
