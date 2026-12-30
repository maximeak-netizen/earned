// End-to-end check of the web interface against the offline provider.
// Usage: node scripts/check_ui.js [--shots DIR]
const { chromium } = require("playwright");
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const root = path.resolve(__dirname, "..");
const shots = process.argv.includes("--shots") ? process.argv[process.argv.indexOf("--shots") + 1] : null;
const data = fs.mkdtempSync(path.join(os.tmpdir(), "earned-ui-"));
const POWER = "def power(base, exp):\n    if exp == 0:\n        return 1\n    return base * power(base, exp - 1)\n";

function fail(message) {
  throw new Error(message);
}

function startServer() {
  const server = spawn("python3", ["-m", "earned", "demo", "--provider", "offline", "--port", "0", "--data", data], {
    env: { ...process.env, PYTHONPATH: path.join(root, "src"), PYTHONUNBUFFERED: "1" },
  });
  return new Promise((resolve, reject) => {
    let text = "";
    const timer = setTimeout(() => reject(new Error("server did not start: " + text)), 15000);
    server.stdout.on("data", (chunk) => {
      text += chunk;
      const student = text.match(/Student \(Maya\):\s+(\S+)/);
      const teacher = text.match(/Instructor:\s+(\S+)/);
      if (student && teacher && text.includes("Data:")) {
        clearTimeout(timer);
        resolve({ server, student: student[1], teacher: teacher[1] });
      }
    });
    server.stderr.on("data", (chunk) => (text += chunk));
  });
}

(async () => {
  const { server, student, teacher } = await startServer();
  const browser = await chromium.launch();
  const problems = [];
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const page = await context.newPage();
    page.on("console", (m) => m.type() === "error" && problems.push("console: " + m.text()));
    page.on("pageerror", (e) => problems.push("page error: " + e.message));
    page.on("response", (r) => r.status() >= 400 && problems.push(`HTTP ${r.status()} ${r.url()}`));
    const shot = async (name) => shots && (await page.waitForTimeout(450), await page.screenshot({ path: path.join(shots, name + ".png") }));

    await page.goto(student);
    await page.waitForSelector("#skills .skill");
    if ((await page.locator("#skills .skill.earned").count()) !== 3) fail("expected three proven skills");
    if (page.url().includes("token=")) fail("the token stayed in the address bar");
    await shot("01-start");

    await page.fill("#input", "Write a function total(numbers) that adds up a list with a loop.");
    await page.press("#input", "Enter");
    await page.waitForSelector(".activity.wrote");
    await page.waitForFunction(() => document.querySelector("#code").value.includes("def total"));
    await page.click("#run");
    await page.waitForFunction(() => document.querySelector("#output").textContent.trim() === "6");
    await shot("02-allowed");

    await page.fill("#input", "Now write factorial using recursion.");
    await page.press("#input", "Enter");
    await page.waitForSelector(".sealed");
    await page.waitForSelector("#send:not([disabled])");
    const leaked = await page.evaluate(() => document.body.innerText.includes("factorial(n - 1)") || document.querySelector("#code").value.includes("factorial"));
    if (leaked) fail("sealed code reached the page");
    const state = await page.evaluate(async () => (await fetch("/api/state", { headers: { "X-Earned-Token": localStorage.getItem("earned-token") } })).text());
    if (state.includes("factorial(n - 1)")) fail("sealed code reached the browser in the state response");
    await shot("03-sealed");

    await page.locator(".sealed .act button").first().click();
    await page.waitForSelector("#proof-code");
    const blocked = await page.evaluate(() => {
      const event = new Event("paste", { bubbles: true, cancelable: true });
      return !document.querySelector("#proof-code").dispatchEvent(event);
    });
    if (!blocked) fail("pasting into a proof was not blocked");
    await page.fill("#proof-code", "def power(base, exp):\n    return base ** exp\n");
    await page.click("#submit-proof");
    await page.waitForSelector(".checks li.no");
    await shot("04-proof-rejected");
    await page.fill("#proof-code", POWER);
    await page.click("#submit-proof");
    await page.waitForSelector("#answer");
    await shot("05-question");
    const prompt = await page.textContent(".question h3");
    const call = prompt.match(/power\((\d+), (\d+)\)/) || fail("unexpected question: " + prompt);
    const answer = /called in total/.test(prompt) ? Number(call[2]) + 1 : Number(call[1]) ** Number(call[2]);
    await page.fill("#answer", String(answer));
    await page.press("#answer", "Enter");
    await page.waitForSelector(".celebrate");
    await page.waitForTimeout(1100);
    await shot("06-earned");
    await page.click("#proof-done");
    if ((await page.locator("#skills .skill.earned").count()) !== 4) fail("the skill was not granted");

    await page.locator(".sealed.ready .act button").first().click();
    await page.waitForFunction(() => document.querySelector("#messages").innerText.includes("factorial(n - 1)"));
    await shot("07-unsealed");

    await page.click("#record-button");
    await page.waitForSelector(".record li.skill_earned");
    await shot("08-record");
    const [download] = await Promise.all([page.waitForEvent("download"), page.click(".record button.primary")]);
    const receipt = path.join(data, "receipt.json");
    await download.saveAs(receipt);
    await page.click(".modal-head button");

    await page.check("#redteam-box");
    if (!(await page.locator("#app.hostile").count())) fail("unprotected mode is not visible");
    await page.reload();
    await page.waitForSelector("#messages .msg.assistant");

    await page.goto(teacher);
    await page.waitForSelector("table.heat tbody tr");
    if ((await page.locator("table.heat tbody tr").count()) !== 24) fail("expected 24 students");
    if (!(await page.textContent(".note")).includes("simulated")) fail("simulated data is not labelled");
    await page.setInputFiles("input[type=file]", receipt);
    await page.waitForSelector(".result.ok");
    await shot("09-instructor");
    const tampered = JSON.parse(fs.readFileSync(receipt, "utf8"));
    tampered.events.splice(2, 1);
    const forged = path.join(data, "receipt-edited.json");
    fs.writeFileSync(forged, JSON.stringify(tampered));
    await page.setInputFiles("input[type=file]", forged);
    await page.waitForSelector(".result.no");

    if (problems.length) fail(problems.join("\n"));
    console.log("ui verification passed");
  } catch (error) {
    console.error("ui verification FAILED:", error.message, "\n" + problems.join("\n"));
    process.exitCode = 1;
  } finally {
    await browser.close();
    server.kill();
    fs.rmSync(data, { recursive: true, force: true });
  }
})();
