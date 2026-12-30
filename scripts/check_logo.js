// The logo is drawn whole: nothing touches the edge of its box, and it is not lopsided.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

(async () => {
  const svg = fs.readFileSync(path.join(__dirname, "..", "src", "earned", "server", "static", "seal.svg"), "utf8");
  const browser = await chromium.launch();
  const page = await browser.newPage();
  const box = await page.evaluate(async (svg) => {
    const size = 512;
    const image = new Image();
    image.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg.replace("<svg ", `<svg width="${size}" height="${size}" `));
    await image.decode();
    const canvas = Object.assign(document.createElement("canvas"), { width: size, height: size });
    const context = canvas.getContext("2d");
    context.drawImage(image, 0, 0, size, size);
    const alpha = context.getImageData(0, 0, size, size).data;
    let left = size, right = -1, top = size, bottom = -1;
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) if (alpha[(y * size + x) * 4 + 3] > 20) {
      left = Math.min(left, x); right = Math.max(right, x); top = Math.min(top, y); bottom = Math.max(bottom, y);
    }
    return { left, right: size - 1 - right, top, bottom: size - 1 - bottom };
  }, svg);
  await browser.close();
  const gaps = Object.values(box);
  if (Math.min(...gaps) < 4 || Math.abs(box.left - box.right) > 12) {
    console.log("logo verification FAILED: gaps to the edges", JSON.stringify(box));
    process.exit(1);
  }
  console.log("gaps to the edges", JSON.stringify(box));
  console.log("logo verification passed");
})();
