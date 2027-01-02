// Measure the browser demo, not the Python engine: select a real model, feed
// the public fixture through the file picker, and read each finished result.
// Usage: node benchmarks/browser_asr.mjs URL MODEL OUTPUT.json [msedge|chrome]
// Override SOKHAN_BROWSER_MANIFEST only for a fixture you intend the page to
// read. Paths in the pipe-delimited manifest must stay inside its directory.
import { mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { createRequire } from "node:module";
import { resolve, dirname, relative, isAbsolute, sep } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const { chromium } = createRequire(resolve(root, "web/package.json"))("playwright");
const [url, model, output, channel] = process.argv.slice(2);
if (!url || !model || !output) throw new Error("Expected URL MODEL OUTPUT.json [browser channel]");
const manifestPath = resolve(process.env.SOKHAN_BROWSER_MANIFEST || resolve(root, "benchmarks/data/manifest.csv"));
const data = await realpath(dirname(manifestPath));
const manifest = await readFile(manifestPath, "utf8");
const [header, ...lines] = manifest.trim().split(/\r?\n/u);
if (header !== "audio_file|reference" || !lines.length) throw new Error("Expected audio_file|reference rows");
const clips = lines.map(line => {
  const separator = line.indexOf("|");
  if (separator < 1 || !line.slice(separator + 1).trim()) throw new Error("Invalid fixture row");
  return [line.slice(0, separator), line.slice(separator + 1)];
});
const fingerprint = createHash("sha256").update(manifest);

// Ignore typography, but keep the spoken words. Score independently per clip:
// empty output against a nonempty reference counts as all deletions.
function words(text) {
  return text.normalize("NFKC").replace(/[يك]/gu, c => c === "ي" ? "ی" : "ک")
    .replace(/[\u200c\u0640\u064b-\u065f]/gu, "").replace(/\p{P}/gu, " ")
    .trim().split(/\s+/u).filter(Boolean);
}
function edits(reference, hypothesis) {
  let row = Array.from({ length: hypothesis.length + 1 }, (_, j) => j);
  for (const word of reference) {
    const next = [row[0] + 1];
    hypothesis.forEach((other, j) => next.push(Math.min(next[j] + 1, row[j + 1] + 1,
      row[j] + Number(word !== other))));
    row = next;
  }
  return row[hypothesis.length];
}
// A fresh profile cannot borrow the original page's model cache or service worker.
async function checkPortable(browser, page, row) {
  const dir = await mkdtemp(resolve(tmpdir(), "sokhan-portable-"));
  const isolated = await browser.newContext({offline: true, serviceWorkers: "block"});
  try {
    page.once("dialog", dialog => dialog.accept());
    const [download] = await Promise.all([
      page.waitForEvent("download", {timeout: 90000}), page.locator("#portable").click(),
    ]);
    const path = resolve(dir, "sokhan-offline.html");
    await download.saveAs(path);
    const app = await isolated.newPage();
    const external = [];
    isolated.on("request", request => {
      if (/^https?:/u.test(request.url())) external.push(request.url());
    });
    await app.goto(pathToFileURL(path).href, {waitUntil: "domcontentloaded"});
    await app.waitForFunction(() => document.querySelector("#model").disabled);
    await app.locator("#file").setInputFiles(resolve(data, row.audio));
    await app.locator("#dl-txt").waitFor({state: "visible", timeout: 120000});
    if ((await app.locator("#transcript").innerText()) !== row.hypothesis) {
      throw new Error("Portable transcript differed from the online run");
    }
    if (external.length) throw new Error("Portable page attempted a network request");
  } finally {
    await isolated.close();
    await rm(dir, {recursive: true, force: true});
  }
}

// Keep synthetic cue text and edits outside the measured recognition run.
async function checkSubtitleTimeline(page, file) {
  await page.reload({waitUntil: "domcontentloaded"});
  await page.locator("#open-subtitles").setInputFiles({
    name: "edit.vtt", mimeType: "text/vtt",
    buffer: Buffer.from("WEBVTT\n\n00:00.100 --> 00:00.450\nیک\n\n00:00.500 --> 00:00.800\nدو\n"),
  });
  await page.locator("#relink-row").waitFor({state: "visible"});
  await page.locator("#relink").setInputFiles(file);
  await page.locator("#build-wave").click();
  await page.locator("#editor > summary").click();
  const start = page.locator("#trim-from");
  await start.waitFor({state: "visible"});
  await start.press("ArrowRight");
  if (await page.locator("#cue-from").inputValue() !== "0.101") throw new Error("Wrong trim step");
  const line = page.locator("#cue-line");
  await line.press("Control+Enter");
  await line.press("Alt+ArrowDown");
  if (await line.inputValue() !== "دو") throw new Error("Cue navigation lost the selection");
  await page.locator("#zoom").selectOption("6");
  if (await page.locator("#timeline-rows button").count() !== 2) throw new Error("Missing cue blocks");
  await page.locator("#translation").fill("Two");
  await page.locator("#cue-save").click();
  const [download] = await Promise.all([
    page.waitForEvent("download"), page.locator("#dl-srt").click(),
  ]);
  const text = await readFile(await download.path(), "utf8");
  if (!text.includes("دو\nTwo")) throw new Error("Missing second line in SRT");
  if (!text.includes("00:00:00,101 --> 00:00:00,450")) throw new Error("Trim not saved in SRT");
  if (await page.evaluate(() => Boolean(window.asrReply))) throw new Error("Import ran recognition");
  if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) {
    throw new Error("The cue editor overflows the mobile viewport");
  }
}

// Test the actual WebM bytes after the accuracy artifact is frozen.
async function checkBurnedVideo(page, dir) {
  const source = resolve(dir, "tone.webm");
  try {
    execFileSync("ffmpeg", ["-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=480x270:d=2",
      "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libvpx", "-c:a", "libopus", source]);
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    console.warn("::warning::No ffmpeg on runner; burned WebM audio and pixels not verified");
    return;
  }
  await page.reload({waitUntil: "domcontentloaded"});
  await page.locator("#open-subtitles").setInputFiles({
    name: "title.srt", mimeType: "application/x-subrip",
    buffer: Buffer.from("1\n00:00:00,100 --> 00:00:01,900\nزیرنویس فارسی\n"),
  });
  await page.locator("#relink-row").waitFor({state: "visible"});
  await page.locator("#relink").setInputFiles(source);
  await page.locator("#burn-panel summary").click();
  const [download] = await Promise.all([
    page.waitForEvent("download", {timeout: 20000}), page.locator("#burn-start").click(),
  ]);
  const file = await download.path();
  const frame = execFileSync("ffmpeg", ["-loglevel", "error", "-i", file, "-ss", "1", "-frames:v", "1",
    "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"]);
  if (frame.length !== 480 * 270 || !frame.some(pixel => pixel > 160)) {
    throw new Error("Expected visible caption pixels on the black frame");
  }
  const audio = execFileSync("ffmpeg", ["-loglevel", "error", "-i", file, "-vn", "-ac", "1",
    "-ar", "16000", "-f", "s16le", "pipe:1"]);
  let peak = 0;
  for (let i = 0; i + 1 < audio.length; i += 2) peak = Math.max(peak, Math.abs(audio.readInt16LE(i)));
  if (audio.length < 48000 || peak < 200) throw new Error("Missing or truncated audio in WebM");
}

// A short local screen recording tests the video element independently of
// audio decoding. No user media or benchmark references enter the project.
async function checkVideoPreview(browser, page) {
  const dir = await mkdtemp(resolve(tmpdir(), "sokhan-preview-"));
  try {
    const recording = await browser.newContext({
      viewport: {width: 480, height: 270}, recordVideo: {dir, size: {width: 480, height: 270}},
    });
    const slate = await recording.newPage();
    const video = slate.video();
    await slate.setContent('<body style="background:#0f766e;color:white">Sokhan</body>');
    await slate.waitForTimeout(1600);
    await recording.close();
    const path = await video.path();
    await page.reload({waitUntil: "domcontentloaded"});
    const fixture = {
      format: "sokhan", version: 1, selected: 0,
      items: [{
        name: "preview", text: "بازبینی", duration: 1600, edited: null,
        original: [{from: 100, to: 900, line: "بازبینی", words: [{from: 100, to: 900, text: "بازبینی"}]}],
        style: {typeface: "fa", color: "gold", size: "medium", position: "top"},
      }],
    };
    await page.locator("#open-project").setInputFiles({
      name: "preview.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(fixture)),
    });
    await page.locator("#relink-row").waitFor({state: "visible"});
    await page.locator("#relink").setInputFiles(path);
    await page.locator("#video").waitFor({state: "visible"});
    await page.waitForFunction(() => document.querySelector("#video").readyState >= 1);
    await page.locator("#video").evaluate(video => { video.currentTime = 0.4; });
    const overlay = page.locator("#subtitles");
    await overlay.waitFor({state: "visible"});
    if ((await overlay.innerText()).trim() !== "بازبینی" || await overlay.getAttribute("data-position") !== "top") {
      throw new Error("Saved cue or placement not restored");
    }
    await page.locator("#video-style summary").click();
    await page.locator("#layout").selectOption("portrait");
    await page.locator("#caption mark").waitFor({state: "visible"});
    await page.locator("#caption-position").selectOption("middle");
    if (await overlay.getAttribute("data-position") !== "middle") throw new Error("Video style did not update");
    await page.locator("#video").evaluate(video => { video.currentTime = 1.2; });
    await overlay.waitFor({state: "hidden"});
    await page.locator("#clear-audio").click();
    if (await page.locator("#video").getAttribute("src")) throw new Error("Video URL still attached");
    await checkBurnedVideo(page, dir);
  } finally {
    await rm(dir, {recursive: true, force: true});
  }
}

const browser = await chromium.launch({channel, headless: true, args: ["--disable-gpu", "--disable-webgpu"]});
try {
  const page = await browser.newPage();
  // Observe the actual worker reply; this avoids scoring UI placeholders
  // or mistaking a previous transcript for a new one. No inference is mocked.
  await page.addInitScript(() => {
    const NativeWorker = window.Worker;
    window.Worker = class extends NativeWorker {
      constructor(...args) {
        super(...args);
        this.addEventListener("message", ({data}) => {
          if (data.type === "result" || data.type === "error") window.asrReply = data;
        });
      }
    };
  });
  const response = await page.goto(url, {waitUntil: "domcontentloaded", timeout: 60000});
  if (!response.ok()) throw new Error(`Demo returned HTTP ${response.status()}`);
  const rows = [];
  for (const [audio, reference] of clips) {
    const file = await realpath(resolve(data, audio));
    const local = relative(data, file);
    if (local === ".." || local.startsWith(`..${sep}`) || isAbsolute(local)) throw new Error("Clip outside fixture");
    const bytes = await readFile(file);
    fingerprint.update(audio).update(bytes);
    await page.locator("#model").selectOption(model);
    await page.evaluate(() => { window.asrReply = null; });
    await page.locator("#file").setInputFiles(file);
    const timer = setInterval(async () => {
      try {
        console.log(await page.locator("#status").innerText({timeout: 2000}));
      } catch {
        // A busy inference thread may delay the status; never abort on that.
      }
    }, 60000);
    try {
      await page.waitForFunction(() => window.asrReply || document.querySelector("#status").textContent.startsWith("خطا"), null, {timeout: 1200000});
    } finally {
      clearInterval(timer);
    }
    const reply = await page.evaluate(() => window.asrReply);
    if (reply?.type !== "result") throw new Error(await page.locator("#status").innerText());
    const {device, text, elapsed} = reply.payload;
    if (device !== "wasm") throw new Error(`Expected CPU/WASM, received ${device}`);
    const hypothesis = text.trim() ? await page.locator("#transcript").innerText() : "";
    const ref = words(reference);
    const errors = edits(ref, words(hypothesis));
    rows.push({audio, reference, hypothesis, errors, ref_words: ref.length, elapsed});
    console.log(`${model} ${audio}: ${errors}/${ref.length}  ${hypothesis}`);
  }
  const errors = rows.reduce((total, row) => total + row.errors, 0);
  const refWords = rows.reduce((total, row) => total + row.ref_words, 0);
  const result = {url, model, device:"wasm", browser:browser.version(), fixture_sha256:fingerprint.digest("hex"),
    normalization:"NFKC, Arabic yeh/kaf folding, remove ZWNJ/harakat/tatweel, punctuation as word boundaries",
    errors, ref_words:refWords, wer:errors / refWords, per_clip:rows};
  await writeFile(output, JSON.stringify(result, null, 2) + "\n");
  console.log(`Corpus WER: ${(100 * result.wer).toFixed(1)}% (${errors}/${refWords})`);

  // Repeat the first input in a fresh document, outside the measured run.
  // The worker, WebAssembly and both model files must survive a cold page load.
  if (model === "tinyasr-fa" && process.env.TARGET === "checkout") {
    if (await page.locator("#second-pass").isVisible()) {
      await page.locator("#second-pass summary").click();
      await page.locator("#compare-packs").click();
      await page.locator("#stop-compare").waitFor({state: "hidden", timeout: 120000});
      if (!(await page.locator("#compare-note").innerText()).includes("متن اولیه")) {
        throw new Error(await page.locator("#compare-note").innerText());
      }
      const unchanged = await page.locator("#transcript").innerText();
      if (unchanged !== rows.at(-1).hypothesis) throw new Error("Second pass replaced the transcript");
    }
    await page.locator("#prepare").click();
    const link = page.locator("#offline-link");
    await link.waitFor({state: "visible", timeout: 90000});
    await checkPortable(browser, page, rows[0]);
    const offlineURL = new URL(await link.getAttribute("href"), page.url());
    await page.context().setOffline(true);
    const response = await page.goto(offlineURL.href, {waitUntil: "domcontentloaded"});
    if (!response?.fromServiceWorker()) throw new Error("Offline navigation missed the shell cache");
    if (await page.locator("#model").isEnabled()) throw new Error("Offline model must be fixed");
    await page.locator("#economy").check();
    await page.locator("#file").setInputFiles(resolve(data, rows[0].audio));
    await page.waitForFunction(() => window.asrReply, null, {timeout: 120000});
    const replay = await page.evaluate(() => window.asrReply);
    if (replay.type !== "result" || replay.payload.device !== "wasm") {
      throw new Error(await page.locator("#status").innerText());
    }
    if (!(replay.payload.wasmBytes > 0)) throw new Error("Missing WebAssembly memory reading");
    console.log(`TinyASR linear memory at the end of offline replay: ${replay.payload.wasmBytes} bytes`);
    const text = replay.payload.text.trim() ? await page.locator("#transcript").innerText() : "";
    if (text !== rows[0].hypothesis) throw new Error("Offline transcript changed");
    if (replay.payload.segments.length) {
      const first = page.locator("#hits button").first();
      await first.click();
      await page.waitForFunction(() => {
        const audio = document.querySelector("#player");
        return audio.currentTime > 0 && (!audio.paused || audio.ended);
      });
    }
    await page.locator("#clear-audio").click();
    if (await page.locator("#player").getAttribute("src")) throw new Error("Recording still attached");
    console.log("Offline TinyASR replay matched the first online transcript.");

    // Exercise editing on a separate batch after freezing the accuracy artifact.
    if (rows.length >= 2) {
      await page.locator("#file").setInputFiles(rows.slice(0, 2).map(row => resolve(data, row.audio)));
      await page.waitForFunction(() => document.querySelectorAll("#batch-list button:enabled").length === 2,
        null, {timeout: 120000});
      await page.locator("#batch-list button").first().click();
      await page.locator("#editor > summary").click();
      const line = page.locator("#cue-line");
      const original = await line.inputValue();
      await line.fill("نمونهٔ آزمایشی");
      await page.locator("#cue-save").click();
      if (await line.inputValue() !== "نمونهٔ آزمایشی" || await page.locator("#cue-undo").isDisabled()) {
        throw new Error("Failed to commit a local cue edit");
      }
      await page.locator("#cue-undo").click();
      if (await line.inputValue() !== original) throw new Error("Undo changed the original cue");
      const [archive] = await Promise.all([
        page.waitForEvent("download"), page.locator("#batch-download").click(),
      ]);
      if (await archive.failure() || archive.suggestedFilename() !== "sokhan.zip") {
        throw new Error("Missing offline batch archive");
      }
      const [project] = await Promise.all([
        page.waitForEvent("download"), page.locator("#save-project").click(),
      ]);
      const bytes = await readFile(await project.path());
      await page.reload({waitUntil: "domcontentloaded"});
      await page.locator("#open-project").setInputFiles({
        name: "session.json", mimeType: "application/json", buffer: bytes,
      });
      await page.locator("#relink-row").waitFor({state: "visible"});
      if (await line.inputValue() !== original) throw new Error("Project did not restore the selected cue");
      await page.locator("#relink").setInputFiles(resolve(data, rows[0].audio));
      await page.locator("#player").waitFor({state: "visible"});
      if (await page.evaluate(() => Boolean(window.asrReply))) throw new Error("Restoring started inference");
      await page.setViewportSize({width: 360, height: 740});
      await page.locator("#theme").click();
      if (await page.evaluate(() => document.documentElement.scrollWidth > innerWidth)) {
        throw new Error("The mobile studio scrolls horizontally");
      }
      await checkSubtitleTimeline(page, resolve(data, rows[0].audio));
      await checkVideoPreview(browser, page);
    }
  }
} finally {
  await browser.close();
}
