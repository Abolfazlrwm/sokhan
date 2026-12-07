// Measure the browser demo, not the Python engine: select a real model, feed
// the public fixture through the file picker, and read each finished result.
// Usage: node benchmarks/browser_asr.mjs URL MODEL OUTPUT.json [msedge|chrome]
import { readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { createHash } from "node:crypto";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const { chromium } = createRequire(resolve(root, "web/package.json"))("playwright");
const [url, model, output, channel] = process.argv.slice(2);
if (!url || !model || !output) throw new Error("Expected URL MODEL OUTPUT.json [browser channel]");
const data = resolve(root, "benchmarks/data");
const manifest = await readFile(resolve(data, "manifest.csv"), "utf8");
const clips = manifest.trim().split(/\r?\n/u).slice(1).map(line => line.split("|"));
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
    const bytes = await readFile(resolve(data, audio));
    fingerprint.update(audio).update(bytes);
    await page.locator("#model").selectOption(model);
    await page.evaluate(() => { window.asrReply = null; });
    await page.locator("#file").setInputFiles(resolve(data, audio));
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
} finally {
  await browser.close();
}
