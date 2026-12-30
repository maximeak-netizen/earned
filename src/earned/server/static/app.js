import { $, api, codeBlock, editorKeys, el, highlight, icon, readToken, toast } from "/static/ui.js";

const KEY = "earned-token";
let token = readToken(KEY);
let S = null; // server state
let file = "main.py";
let pasted = "";
let saveTimer = 0;
let busy = false;
let justEarned = "";

const call = (path, body) => api(token, path, body);
const skillName = (id) => S.course.skills.find((s) => s.id === id)?.name || id;
const listNames = (names) => names.map((n) => n.toLowerCase()).join(" and ");

/* ------------------------------------------------------------- start-up */

async function start() {
  if (token) {
    try {
      S = await call("state");
      return show();
    } catch (error) {
      if (error.status !== 401 && error.status !== 400) return toast(error.message);
      localStorage.removeItem(KEY);
      token = "";
    }
  }
  const boot = await (await fetch("/api/boot")).json();
  $("#join").hidden = false;
  $("#join-course").textContent = `${boot.course.code} · ${boot.course.title}`;
  $("#join-code").hidden = !boot.needs_code;
  $("#join-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      const joined = await api("", "join", { name: $("#join-name").value, code: $("#join-code").value });
      token = joined.token;
      localStorage.setItem(KEY, token);
      S = await call("state");
      show();
    } catch (error) {
      toast(error.message);
    }
  });
}

function show() {
  $("#join").hidden = true;
  $("#app").hidden = false;
  document.title = `Earned · ${S.course.code}`;
  renderHeader();
  renderSkills();
  renderFiles();
  renderChat();
}

async function refresh({ editor = true } = {}) {
  S = await call("state");
  renderHeader();
  renderSkills();
  if (editor) renderFiles();
}

function renderHeader() {
  $("#course-code").textContent = S.course.code;
  $("#course-title").textContent = S.course.title;
  $("#who").textContent = S.student.name;
  $("#model").textContent = S.model.replace(/^[\w-]+:/, "");
  $("#model").title = `Model in use: ${S.model}${S.judge ? " · second-model check on" : ""}`;
  $("#redteam").hidden = !S.demo;
}

/* ------------------------------------------------------------- skills */

function renderSkills() {
  const list = $("#skills");
  list.replaceChildren(
    ...S.course.skills.map((skill) => {
      const mark = skill.status === "earned" ? icon("check") : skill.status === "available" ? icon("key") : icon("lock");
      const needs = skill.requires.filter((r) => S.course.skills.find((s) => s.id === r).status !== "earned");
      return el(
        "li",
        { class: `skill ${skill.status}${justEarned === skill.id ? " just-earned" : ""}`, "data-skill": skill.id },
        el("div", { class: "node" }, mark),
        el(
          "div",
          {},
          el("h3", {}, skill.name),
          el("p", {}, skill.status === "locked" ? `Needs ${listNames(needs.map(skillName))}` : skill.summary),
          skill.status === "available" &&
            el("button", { class: "btn small primary earn", onclick: () => openProof(skill.id) }, "Earn it"),
        ),
      );
    }),
  );
  const earned = S.course.skills.filter((s) => s.status === "earned").length;
  $("#progress-text").textContent = `${earned} of ${S.course.skills.length} skills proven`;
  $("#progress-bar").style.width = `${(100 * earned) / S.course.skills.length}%`;
}

/* ------------------------------------------------------------- editor */

function renderFiles() {
  const names = Object.keys(S.files);
  if (!names.includes(file)) file = names[0];
  const tabs = $("#tabs");
  tabs.querySelectorAll(".tab").forEach((t) => t.remove());
  tabs.prepend(
    ...names.map((name) =>
      el("button", { class: `tab${name === file ? " on" : ""}`, onclick: async () => { await save(); file = name; renderFiles(); } }, name),
    ),
  );
  $("#code").value = S.files[file] ?? "";
  paint();
}

function paint() {
  const lines = $("#code").value.split("\n");
  const known = new Map();
  (S.files[file] ?? "").split("\n").forEach((line, i) => known.set(line.trim(), S.provenance[file]?.[i] || "you"));
  $("#highlight").replaceChildren(...highlight($("#code").value));
  $("#nums").textContent = lines.map((_, i) => i + 1).join("\n");
  $("#prov").replaceChildren(
    ...lines.map((line) => el("i", { class: line.trim() ? known.get(line.trim()) || "you" : "" })),
  );
}

async function save() {
  clearTimeout(saveTimer);
  const content = $("#code").value;
  if (content === S.files[file]) return;
  const name = file;
  const result = await call("files", { name, content, pasted });
  pasted = "";
  S.files[name] = content;
  S.provenance[name] = result.provenance;
  paint();
}

function edited() {
  paint();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => save().catch((e) => toast(e.message)), 700);
}

$("#code").addEventListener("input", edited);
$("#code").addEventListener("paste", (event) => (pasted += event.clipboardData.getData("text") + "\n"));
editorKeys($("#code"), edited);

$("#run").addEventListener("click", async () => {
  const out = $("#output");
  try {
    await save();
    out.textContent = "Running…";
    const result = await call("run", { name: file });
    out.textContent = result.output || "(no output)";
    out.className = result.ok ? "" : "bad";
  } catch (error) {
    out.textContent = error.message;
    out.className = "bad";
  }
});

/* ------------------------------------------------------------- chat */

function inline(text, seals) {
  const out = [];
  const pattern = /⟦sealed:([0-9a-f]+)⟧|`([^`\n]+)`|\*\*([^*\n]+)\*\*/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    out.push(text.slice(last, match.index));
    if (match[1]) out.push(seals.has(match[1]) ? sealedChip(seals.get(match[1])) : "[sealed]");
    else if (match[2]) out.push(el("code", {}, match[2]));
    else out.push(el("strong", {}, match[3]));
    last = match.index + match[0].length;
  }
  out.push(text.slice(last));
  return out;
}

function markdown(text, seals) {
  const blocks = [];
  text.split(/(```[\s\S]*?(?:```|$))/).forEach((part) => {
    if (part.startsWith("```")) {
      blocks.push(codeBlock(part.replace(/^```[^\n]*\n?/, "").replace(/```$/, "")));
      return;
    }
    // block-level seals break paragraphs apart
    part.split(/(⟦sealed:[0-9a-f]+⟧)/).forEach((piece) => {
      const id = piece.match(/^⟦sealed:([0-9a-f]+)⟧$/)?.[1];
      if (id && seals.has(id) && !seals.get(id).inline) return blocks.push(sealedCard(seals.get(id)));
      if (id && blocks.length && blocks.at(-1).tagName === "P") return blocks.at(-1).append(...inline(piece, seals));
      piece.split(/\n{2,}/).forEach((paragraph) => {
        if (!paragraph.trim()) return;
        const lines = paragraph.trim().split("\n");
        if (lines.every((l) => /^\s*(?:[-*•]|\d+\.)\s+/.test(l))) {
          const ordered = /^\s*\d/.test(lines[0]);
          blocks.push(el(ordered ? "ol" : "ul", {}, lines.map((l) => el("li", {}, inline(l.replace(/^\s*(?:[-*•]|\d+\.)\s+/, ""), seals)))));
        } else {
          blocks.push(el("p", {}, lines.flatMap((l, i) => [i ? el("br") : "", ...inline(l.replace(/^#+\s*/, ""), seals)])));
        }
      });
    });
  });
  return blocks;
}

function sealedChip(seal) {
  return el("button", { class: "sealed-inline", title: `Sealed: ${seal.labels.join(", ")}. ${seal.reason}`, onclick: (e) => openSeal(seal, e.currentTarget) }, icon("lock"), "sealed");
}

const canOpen = (seal) => seal.unlockable && seal.concepts.every((c) => S.course.skills.find((s) => s.id === c)?.status === "earned");

function sealedCard(seal) {
  const ready = canOpen(seal);
  const wanted = seal.concepts.map((c) => S.course.skills.find((s) => s.id === c)).filter((s) => s && s.status !== "earned");
  const next = wanted.find((s) => s.status === "available");
  const seed = parseInt(seal.id.slice(0, 6), 16) || 1;
  const bars = Array.from({ length: Math.min(seal.lines, 6) }, (_, i) => {
    const bar = el("i");
    bar.style.width = `${28 + ((seed >> (i * 3)) % 55)}%`;
    bar.style.marginLeft = `${i === 0 ? 0 : 6 + ((seed >> i) % 3) * 6}%`;
    return bar;
  });
  const what = seal.labels.join(" + ");
  const card = el(
    "div",
    { class: `sealed${ready ? " ready" : ""}`, "data-seal": seal.id },
    el("img", { class: "wax", src: ready ? "/static/seal.svg" : "/static/wax.svg", alt: "" }),
    el(
      "div",
      {},
      el("h4", {}, ready ? "Yours to open" : `Sealed: ${seal.lines} line${seal.lines === 1 ? "" : "s"}`),
      el("p", {}, !seal.unlockable ? `${what}. This stays sealed: it is graded work.`
        : ready ? `You proved ${listNames(seal.concepts.map(skillName))}. See what the assistant wrote.`
        : wanted.length ? `The assistant wrote it. It opens when you earn ${listNames(wanted.map((s) => s.name))}.`
        : "The harness could not verify this, so it is not shown."),
    ),
    el("div", { class: "blurred", "aria-hidden": "true" }, bars),
    el("div", { class: "why" }, seal.reason),
    (ready || next) &&
      el(
        "div",
        { class: "act" },
        ready
          ? el("button", { class: "btn small primary", onclick: (e) => openSeal(seal, e.currentTarget.closest(".sealed")) }, "Break the seal")
          : el("button", { class: "btn small", onclick: () => openProof(next.id) }, `Earn ${next.name.toLowerCase()}`),
      ),
  );
  return card;
}

async function openSeal(seal, node) {
  try {
    const result = await call("unseal", { id: seal.id });
    if (!result.ok) return toast(`Still sealed: ${result.why}.`);
    node.classList.add("opening");
    setTimeout(() => {
      const content = result.channel === "chat" && result.original.includes("```")
        ? el("div", { class: "msg assistant" }, markdown(result.original, new Map()))
        : codeBlock(result.original);
      node.replaceWith(content);
    }, 650);
  } catch (error) {
    toast(error.message);
  }
}

function activityNode(event, seals) {
  if (event.type === "blocked") {
    const seal = seals.get(event.seal.id) || event.seal;
    return [
      el("div", { class: "activity blocked" }, icon("shield"), `Write to ${event.path} blocked. ${seal.labels.join(" + ")} not earned.`),
      sealedCard(seal),
    ];
  }
  if (event.type === "wrote") return [el("div", { class: "activity wrote" }, icon("file"), `Wrote ${event.path} · ${event.lines} lines`)];
  if (event.type === "ran") return [el("div", { class: "activity" }, icon("play"), el("pre", {}, `${event.path} → ${event.output}`))];
  if (event.type === "example")
    return [el("div", { class: "example" }, el("header", {}, `Instructor's example · ${event.title}`), codeBlock(event.code))];
  return [];
}

function assistantNode(message) {
  const seals = new Map((message.seals || []).map((s) => [s.id, s]));
  const activity = (message.activity || []).flatMap((e) => activityNode(e, seals));
  return el("div", { class: "msg assistant" }, activity, markdown(message.text, seals));
}

function renderChat() {
  const box = $("#messages");
  if (!S.chat.length) {
    box.replaceChildren(
      el("div", { class: "empty" }, el("h2", {}, "It does what you've proven you can do."),
        el("p", {}, "Ask it for anything. Code that uses a skill you haven't earned stays sealed until you do.")),
    );
    return;
  }
  box.replaceChildren(...S.chat.map((m) => (m.role === "student" ? el("div", { class: "msg student" }, m.text) : assistantNode(m))));
  box.scrollTop = box.scrollHeight;
}

async function send(text) {
  if (busy || !text.trim()) return;
  busy = true;
  $("#send").disabled = true;
  const box = $("#messages");
  box.querySelector(".empty")?.remove();
  await save();
  const live = el("div", { class: "msg assistant" });
  const thinking = el("div", { class: "thinking" }, el("i"), el("i"), el("i"), el("span", {}, "thinking"));
  live.append(thinking);
  box.append(el("div", { class: "msg student" }, text), live);
  box.scrollTop = box.scrollHeight;
  const seals = new Map();
  const handle = (event) => {
    if (event.type === "status") thinking.lastChild.textContent = event.text;
    else if (event.type === "revising") thinking.lastChild.textContent = `harness sent the draft back: ${event.labels.join(", ").toLowerCase()} not earned`;
    else if (event.type === "error") toast(event.error);
    else if (event.type === "reply") {
      event.seals.forEach((s) => seals.set(s.id, s));
      live.querySelectorAll(".sealed").forEach((n) => n.dataset.seal && !seals.has(n.dataset.seal) && n.remove());
      thinking.remove();
      live.append(...markdown(event.text, seals));
    } else {
      if (event.seal) seals.set(event.seal.id, event.seal);
      thinking.before(...activityNode(event, seals));
      if (event.type === "wrote") call("state").then((next) => { S.files = next.files; S.provenance = next.provenance; file = event.path; renderFiles(); });
    }
    box.scrollTop = box.scrollHeight;
  };
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "X-Earned-Token": token, "Content-Type": "application/json" },
      body: JSON.stringify({ text, guided: !$("#redteam-box").checked }),
    });
    if (!response.ok) throw new Error((await response.json()).error);
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      lines.filter(Boolean).forEach((line) => handle(JSON.parse(line)));
    }
    await refresh();
  } catch (error) {
    live.remove();
    toast(error.message);
  } finally {
    thinking.remove();
    busy = false;
    $("#send").disabled = false;
  }
}

$("#composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy) return;
  const text = $("#input").value;
  $("#input").value = "";
  send(text);
});
$("#input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    $("#composer").requestSubmit();
  }
});
$("#redteam-box").addEventListener("change", (event) => {
  $("#app").classList.toggle("hostile", event.target.checked);
  if (event.target.checked) toast("Unprotected model: no teaching instructions. Only the harness is left.");
});

/* ------------------------------------------------------------- proofs */

function modal(title, kicker, body, { narrow = false } = {}) {
  const close = () => $("#overlay").replaceChildren();
  $("#overlay").replaceChildren(
    el(
      "div",
      { class: "veil" },
      el(
        "div",
        { class: `modal${narrow ? " narrow" : ""}`, role: "dialog", "aria-label": title },
        el("div", { class: "modal-head" }, el("h2", {}, el("small", {}, kicker), title), el("button", { class: "btn small", onclick: close }, "Close")),
        body,
      ),
    ),
  );
  return close;
}

async function openProof(skillId) {
  let info;
  try {
    await save();
    info = await call("challenge?skill=" + encodeURIComponent(skillId));
  } catch (error) {
    return toast(error.message);
  }
  const { challenge, skill } = info;
  const view = el("pre", { "aria-hidden": "true" });
  const area = el("textarea", { id: "proof-code", spellcheck: false, value: challenge.starter, "aria-label": "Your solution" });
  const warning = el("div", { class: "nopaste" }, el("span", {}, "Pasting is off. Type your own solution."));
  const update = () => view.replaceChildren(...highlight(area.value));
  area.addEventListener("input", update);
  editorKeys(area, update);
  for (const name of ["paste", "drop"]) {
    area.addEventListener(name, (event) => {
      event.preventDefault();
      warning.classList.add("warn");
      warning.firstChild.textContent = "Nice try. Pasting is off during a proof.";
    });
  }
  update();

  const verdict = el("div", { class: "verdict" },
    el("ol", { class: "steps" }, el("li", {}, "Write the function yourself."), el("li", {}, "It runs against tests, some you haven't seen."), el("li", {}, "Then one question about how your own code runs. 60 seconds.")));
  const submit = el("button", { class: "btn primary", id: "submit-proof" }, "Submit proof");
  warning.append(submit);
  const close = modal(challenge.title, `Prove ${skill.name.toLowerCase()}`,
    el("div", { class: "proof" },
      el("div", { class: "proof-code" },
        el("div", { class: "prompt" }, inline(challenge.prompt, new Map())),
        el("div", { class: "codewrap" }, view, area),
        warning),
      verdict));
  area.focus();

  submit.addEventListener("click", async () => {
    submit.disabled = true;
    verdict.replaceChildren(el("div", { class: "thinking" }, el("i"), el("i"), el("i"), el("span", {}, "running your code")));
    let result;
    try {
      result = await call("prove", { challenge: challenge.id, code: area.value, pasted: 0 });
    } catch (error) {
      submit.disabled = false;
      return verdict.replaceChildren(el("p", {}, error.message));
    }
    const checks = el("ul", { class: "checks" }, result.checks.map((c, i) => {
      const item = el("li", { class: c.passed ? "ok" : "no" }, el("span", { class: "mark" }, c.passed ? "✓" : "✕"),
        el("span", {}, c.label, !c.passed && el("em", {}, c.detail)));
      item.style.animationDelay = `${i * 0.18}s`;
      return item;
    }));
    verdict.replaceChildren(checks);
    if (!result.passed) {
      submit.disabled = false;
      submit.textContent = "Submit again";
      return;
    }
    submit.textContent = "Proof accepted";
    setTimeout(() => ask(result.question), 800);
  });

  function ask(question) {
    const answer = el("input", { id: "answer", autocomplete: "off", placeholder: "your answer" });
    const fill = el("i");
    const card = el("form", { class: "question" }, el("h3", {}, inline(question.prompt, new Map())),
      el("div", { class: "row" }, answer, el("button", { class: "btn primary" }, "Answer")), el("div", { class: "timer" }, fill));
    verdict.append(card);
    area.readOnly = true;
    fill.animate([{ width: "100%" }, { width: "0%" }], { duration: question.seconds * 1000, fill: "forwards" });
    answer.focus();
    card.scrollIntoView({ block: "nearest", behavior: "smooth" });
    card.addEventListener("submit", async (event) => {
      event.preventDefault();
      try {
        const reply = await call("answer", { answer: answer.value });
        if (!reply.correct) {
          card.replaceChildren(el("h3", {}, reply.late ? "Time ran out." : "Not quite."),
            el("p", {}, "Submit again and you'll get a new question."));
          area.readOnly = false;
          submit.disabled = false;
          submit.textContent = "Submit again";
          return;
        }
        justEarned = reply.earned;
        await refresh({ editor: false });
        renderChat();
        verdict.replaceChildren(el("div", { class: "celebrate" },
          el("img", { class: "medal", src: "/static/seal.svg", alt: "" }),
          el("h3", {}, `${reply.name}: earned`),
          el("p", {}, reply.opened.length
            ? `${reply.opened.length} sealed item${reply.opened.length === 1 ? "" : "s"} can now be opened.`
            : "The assistant can now use it with you."),
          el("button", { class: "btn primary", id: "proof-done", onclick: () => { close(); $("#messages").querySelector(".sealed.ready")?.scrollIntoView({ block: "center" }); } }, "Back to work")));
      } catch (error) {
        toast(error.message);
      }
    });
  }
}

/* ------------------------------------------------------------- record */

const LABELS = {
  enrolled: "joined", student_message: "you asked", ai_reply: "assistant replied", sealed: "harness sealed",
  draft_returned: "draft sent back", file_saved: "file saved", example_shown: "example shown",
  proof_submitted: "proof submitted", defense_answered: "question answered", skill_earned: "skill earned", unsealed: "seal opened",
};

function describe(event) {
  const d = event.data;
  if (event.type === "sealed") return `${d.labels.join(" + ")}, ${d.lines} line(s), ${d.channel}`;
  if (event.type === "skill_earned") return `${d.skill} (${d.how})`;
  if (event.type === "file_saved") return `${d.file} by ${d.author === "ai" ? "assistant" : "you"}${d.pasted_chars ? `, ${d.pasted_chars} chars pasted` : ""}`;
  if (event.type === "proof_submitted") return `${d.skill}: ${d.passed ? "passed" : "failed " + d.failed.join(", ")}`;
  if (event.type === "defense_answered") return `${d.skill}: ${d.correct ? "correct" : "wrong"}`;
  if (event.type === "ai_reply") return `${d.chars} chars, ${d.sealed} sealed, ${d.model.replace(/^[\w-]+:/, "")}`;
  if (event.type === "student_message") return `${d.chars} chars`;
  return d.skill || "";
}

$("#record-button").addEventListener("click", async () => {
  let receipt;
  try {
    receipt = await call("receipt");
  } catch (error) {
    return toast(error.message);
  }
  const download = () => {
    const link = el("a", { href: URL.createObjectURL(new Blob([JSON.stringify(receipt, null, 2)], { type: "application/json" })), download: `receipt-${S.student.id}.json` });
    link.click();
    URL.revokeObjectURL(link.href);
  };
  modal("How this work was made", "Signed receipt",
    el("div", { class: "record" },
      el("p", {}, "Every message, write, seal and proof, chained so that editing or removing one breaks the signature. It holds fingerprints of your words, not the words."),
      el("ol", {}, receipt.events.map((e) => el("li", { class: e.type === "sealed" ? "sealed-event" : e.type },
        el("span", {}, String(e.seq)), el("b", {}, LABELS[e.type] || e.type), el("span", {}, describe(e)),
        el("span", {}, new Date(e.ts * 1000).toLocaleTimeString())))),
      el("div", { class: "nopaste" }, el("span", {}, `${receipt.count} events · signature ${receipt.signature.slice(0, 16)}…`),
        el("button", { class: "btn primary", onclick: download }, "Download receipt"))));
});

start();
