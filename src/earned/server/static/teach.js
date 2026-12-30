import { $, api, el, readToken, toast } from "/static/ui.js";

const token = readToken("earned-teacher");
const call = (path, body) => api(token, path, body);
let names = {};

const stat = (value, label) => el("div", { class: "card stat" }, el("strong", {}, String(value)), el("span", {}, label));

function heatmap(data) {
  const skills = data.course.skills;
  const rows = [...data.students].sort((a, b) => Number(a.simulated) - Number(b.simulated) || a.name.localeCompare(b.name));
  return el("table", { class: "heat" },
    el("thead", {}, el("tr", {}, el("th"), skills.map((s) => el("th", { title: s.name }, s.name.slice(0, 6))))),
    el("tbody", {}, rows.map((student) =>
      el("tr", {},
        el("td", { class: "who" }, student.name, student.simulated && el("span", { class: "badge" }, "sim"),
          !student.intact && el("span", { class: "badge" }, "record broken")),
        skills.map((s) => {
          const cell = student.skills[s.id];
          const cls = cell.earned ? "earned" : cell.tries ? "tried" : "";
          const title = `${student.name} · ${s.name}: ${cell.earned ? "proven (" + cell.how + ")" : cell.tries ? cell.tries + " failed attempt(s)" : "not attempted"}`;
          return el("td", { class: `cell ${cls}`, title }, cell.earned ? "" : cell.tries || "");
        })))));
}

function stuck(data) {
  const worst = Math.max(1, ...Object.values(data.stuck).map((s) => s.students));
  return el("div", { class: "stuck" }, data.course.skills.map((s) => {
    const entry = data.stuck[s.id];
    const bar = el("i");
    bar.style.width = `${(100 * entry.students) / worst}%`;
    return el("div", {}, el("span", {}, s.name), el("span", { class: "bar" }, bar), el("span", {}, `${entry.students} stuck`));
  }));
}

function describe(event) {
  const d = event.data;
  if (event.type === "sealed") return `harness sealed ${d.labels.join(" + ").toLowerCase()} (${d.channel === "chat" ? "in chat" : "file write"})`;
  if (event.type === "skill_earned") return `earned ${names[d.skill]?.toLowerCase() || d.skill}`;
  if (event.type === "proof_submitted") return `${d.passed ? "passed" : "failed"} a ${names[d.skill]?.toLowerCase()} proof`;
  return `${d.correct ? "answered" : "missed"} the ${names[d.skill]?.toLowerCase()} question`;
}

function verifier() {
  const out = el("div");
  const input = el("input", { type: "file", accept: "application/json", hidden: true });
  const drop = el("label", { class: "drop" }, "Drop a student's receipt here, or click to choose", input);
  async function check(file) {
    if (!file) return;
    let receipt;
    try {
      receipt = JSON.parse(await file.text());
    } catch {
      return out.replaceChildren(el("div", { class: "result no" }, "That file is not JSON."));
    }
    try {
      const result = await call("teacher/verify", { receipt });
      if (result.problems.length) {
        out.replaceChildren(el("div", { class: "result no" }, el("strong", {}, "Do not trust this receipt. "), result.problems.join("; ")));
      } else {
        const s = result.summary;
        out.replaceChildren(el("div", { class: "result ok" }, el("strong", {}, "Intact and issued by this server. "),
          `${s.student} (account ${s.account}, issued ${new Date(s.issued * 1000).toLocaleString()}): ${s.count} events, ${s.kinds.sealed || 0} sealed, ${s.kinds.proof_submitted || 0} proof attempts. `,
          `Proven: ${s.earned.map((e) => `${names[e.skill] || e.skill} (${e.how})`).join(", ") || "nothing yet"}.`));
      }
    } catch (error) {
      toast(error.message);
    }
  }
  input.addEventListener("change", () => { check(input.files[0]); input.value = ""; });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); check(e.dataTransfer.files[0]); });
  return [drop, out];
}

let verifyBox;

async function load() {
  let data;
  try {
    data = await call("teacher/overview");
  } catch (error) {
    $("#dash").replaceChildren(el("div", { class: "note" }, `${error.message}. Open the instructor link printed when the server started.`));
    return false;
  }
  names = Object.fromEntries(data.course.skills.map((s) => [s.id, s.name]));
  $("#course-code").textContent = data.course.code;
  $("#course-title").textContent = data.course.title;
  const students = data.students;
  const total = (key) => students.reduce((sum, s) => sum + (s.stats[key] || 0), 0);
  const proven = students.reduce((sum, s) => sum + Object.values(s.skills).filter((c) => c.earned && c.how === "proof").length, 0);
  const attempts = Object.values(data.stuck).reduce((sum, s) => sum + s.tries, 0);
  const simulated = students.filter((s) => s.simulated).length;
  verifyBox ||= verifier();
  $("#dash").replaceChildren(
    ...[
      simulated > 0 && el("div", { class: "note" }, `${simulated} of these ${students.length} students are simulated demo data, marked “sim”. They are not real results.`),
      stat(students.length, "students"),
      stat(proven, "skills proven by writing code"),
      stat(total("sealed"), "pieces of code sealed"),
      stat(attempts, "proof attempts"),
      el("div", { class: "card wide" }, el("h2", {}, "Who has proven what"), el("div", { class: "scroll" }, heatmap(data))),
      el("div", { class: "card side" }, el("h2", {}, "Where the class is stuck"), stuck(data),
        el("h2", { style: "margin-top:22px" }, "Check a receipt"), verifyBox),
      el("div", { class: "card wide" }, el("h2", {}, "What just happened"),
        el("ul", { class: "feed" }, data.feed.map((e) => el("li", {}, el("span", {}, el("strong", {}, e.student), e.simulated && el("span", { class: "badge" }, "sim"), " " + describe(e)),
          el("time", {}, new Date(e.ts * 1000).toLocaleTimeString()))))),
    ].filter(Boolean),
  );
  return true;
}

if (await load()) setInterval(load, 5000);
