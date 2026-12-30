// Renders the explainer scenes frame by frame and joins them with the app
// recording into the launch video. The picture is silent: add the voice and
// music afterwards with  python demo/soundtrack.py
//
//   node demo/render-scenes.js                     render everything and assemble
//   node demo/render-scenes.js --stills bench 4 20  save PNGs of one scene, to look at
const { chromium } = require("playwright");
const { spawn, execFileSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const build = path.join(root, "demo", "build");
const out = path.join(root, "demo", "earned-demo.mp4");
const FPS = 30;
// The app footage is played slightly fast so the whole video stays under X's 140 seconds.
const APP_SPEED = Number(process.env.APP_SPEED || 1.2);
const ORDER_BEFORE = ["hook"];
const ORDER_AFTER = ["test", "example", "bench", "adaptive", "scorecard", "limits", "end"];
// where the app footage sits in the 1920x1080 frame: window.stage in scenes.html draws around this rectangle
const WINDOW = { x: 100, y: 160, width: 1720, height: 900, radius: 20 };
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".woff2": "font/woff2", ".svg": "image/svg+xml" };
const x264 = ["-c:v", "libx264", "-preset", "slow", "-crf", "19", "-pix_fmt", "yuv420p", "-r", String(FPS),
  "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"];
// browser screenshots are full-range BT.601 JPEGs: convert, or the bright colours shift in HD players
const FROM_JPEG = ["-vf", "scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p"];

async function open() {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  const problems = [];
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("requestfailed", (r) => problems.push("failed: " + r.url()));
  await page.route("http://scenes.local/**", (route) => {
    const file = path.join(root, decodeURIComponent(new URL(route.request().url()).pathname));
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file)) return route.fulfill({ status: 404, body: "" });
    route.fulfill({ body: fs.readFileSync(file), contentType: TYPES[path.extname(file)] || "application/octet-stream" });
  });
  await page.goto("http://scenes.local/demo/scenes.html");
  await page.waitForFunction(() => window.scenes);
  await page.evaluate(() => Promise.all([...document.fonts].map((face) => face.load())));
  return { browser, page, problems };
}

// Encodes `seconds` of video from a function that returns the JPEG for time t.
async function encode(seconds, frameAt, file) {
  const encoder = spawn("ffmpeg", ["-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", String(FPS), "-i", "-", ...FROM_JPEG, ...x264, file],
    { stdio: ["pipe", "inherit", "inherit"] });
  const done = new Promise((resolve, reject) => encoder.on("close", (code) => (code ? reject(new Error("ffmpeg failed")) : resolve())));
  for (let i = 0; i < Math.round(seconds * FPS); i++) {
    if (!encoder.stdin.write(await frameAt(i / FPS))) await new Promise((r) => encoder.stdin.once("drain", r));
  }
  encoder.stdin.end();
  await done;
}

const shot = (page) => page.screenshot({ type: "jpeg", quality: 95 });
const render = (page, name, seconds, file) => encode(seconds, async (t) => {
  await page.evaluate(([name, t]) => window.seek(name, t), [name, t]);
  return shot(page);
}, file);

// The app footage in its window, with the caption for each moment drawn above it.
async function framed(page, recorded, appCut, speed, file) {
  const stage = path.join(build, "stage.mp4");
  let last = "", image;
  await encode(duration(appCut), async (t) => {
    let k = 0;
    while (k + 1 < recorded.captions.length && recorded.captions[k + 1].at / speed <= t) k++;
    const since = k ? t - recorded.captions[k].at / speed : t;
    const fast = recorded.waits.some((w) => t >= w.from / speed && t < w.to / speed);
    const key = `${k} ${fast} ${since < 0.45 ? since.toFixed(3) : "still"}`;
    if (key !== last) {
      await page.evaluate(([info, since]) => window.stage(info, since), [{ ...recorded.captions[k], fast }, since]);
      image = await shot(page);
      last = key;
    }
    return image;
  }, stage);

  const corners = path.join(build, "corners.png");
  const maker = await page.context().browser().newPage({ viewport: { width: WINDOW.width, height: WINDOW.height } });
  await maker.setContent(`<body style="margin:0;background:#000"><div style="width:100vw;height:100vh;background:#fff;border-radius:${WINDOW.radius}px"></div></body>`);
  await maker.screenshot({ path: corners });
  await maker.close();
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", stage, "-i", appCut, "-loop", "1", "-framerate", String(FPS), "-i", corners,
    "-filter_complex", `[1:v]format=yuva420p[app];[2:v]format=gray[mask];[app][mask]alphamerge[rounded];[0:v][rounded]overlay=${WINDOW.x}:${WINDOW.y}:shortest=1,format=yuv420p`,
    ...x264, file]);
}

const duration = (file) => Number(execFileSync("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file]).toString());

async function main() {
  fs.mkdirSync(build, { recursive: true });
  // on-screen numbers and quotes are rebuilt from the saved benchmark every time
  execFileSync("python3", [path.join(root, "demo", "bench_data.py")], { stdio: "ignore" });
  const { browser, page, problems } = await open();
  const lengths = await page.evaluate(() => window.scenes());
  const stills = process.argv.indexOf("--stills");
  if (stills > -1) {
    const [name, ...times] = process.argv.slice(stills + 1);
    for (const t of times) {
      await page.evaluate(([name, t]) => window.seek(name, t), [name, Number(t)]);
      await page.screenshot({ path: path.join(build, `still-${name}-${t}.png`) });
    }
    await browser.close();
    if (problems.length) throw new Error(problems.join("; "));
    return;
  }

  const app = path.join(build, "app.mp4");
  if (!fs.existsSync(app)) throw new Error("record the app first: node demo/record.js");
  const recorded = JSON.parse(fs.readFileSync(path.join(build, "app.chapters.json")));
  const room = 139 - [...ORDER_BEFORE, ...ORDER_AFTER].reduce((sum, name) => sum + lengths[name], 0);
  const speed = Math.max(APP_SPEED, Math.ceil((duration(app) / room) * 100) / 100);
  const appCut = path.join(build, "app-cut.mp4");
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-i", app, "-vf", `setpts=PTS/${speed},fps=${FPS},format=yuv420p`, "-an", ...x264, appCut]);

  const parts = [];
  const chapters = [];
  let at = 0;
  for (const name of [...ORDER_BEFORE, "app", ...ORDER_AFTER]) {
    let file = path.join(build, "scene-app.mp4");
    if (name === "app") {
      for (const c of recorded.chapters) chapters.push({ name: c.name, at: Number((at + c.at / speed).toFixed(2)) });
      await framed(page, recorded, appCut, speed, file);
    } else {
      file = path.join(build, `scene-${name}.mp4`);
      await render(page, name, lengths[name], file);
      chapters.push({ name, at: Number(at.toFixed(2)) });
    }
    at += duration(file);
    parts.push(`file '${file}'`);
  }
  await browser.close();
  if (problems.length) throw new Error(problems.join("; "));

  const list = path.join(build, "parts.txt");
  fs.writeFileSync(list, parts.join("\n"));
  execFileSync("ffmpeg", ["-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list, ...x264, "-movflags", "+faststart", out]);
  fs.writeFileSync(out.replace(/\.mp4$/, ".chapters.json"), JSON.stringify({ provider: recorded.provider, chapters, waitingSpedUp: recorded.spedUp, appSpeed: speed }, null, 1));
  console.log(`wrote ${out}: ${duration(out).toFixed(1)}s`);
  console.log(chapters.map((c) => `${c.at.toFixed(1)} ${c.name}`).join(" | "));
}

main().catch((error) => {
  console.error("render failed:", error.message);
  process.exit(1);
});
