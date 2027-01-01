// Headless validation for space/demo.js: the accuracy features (WER helpers,
// model auto-pick) plus the v6 additions — per-sample registry, SRT building,
// and the auto-detected fine-tuned option that only appears when the Hub
// actually serves the -web repo.
// Run: node space/check_demo_ui.js   (plain node, no dependencies)
const fs = require("fs");
const path = require("path");
const { execSync } = require("child_process");
const os = require("os");

const source = fs.readFileSync(path.join(__dirname, "demo.js"), "utf8");
const indexHtml = fs.readFileSync(path.join(__dirname, "index.html"), "utf8");
const workerJs = fs.readFileSync(path.join(__dirname, "worker.js"), "utf8");

function makeEl(value) {
  const el = {
    value: value || "",
    textContent: "",
    innerHTML: "",
    style: {},
    dataset: {},
    disabled: false,
    options: [],
    firstElementChild: { style: {} },
    classList: { add() {}, remove() {}, toggle() {} },
    _handlers: {},
    addEventListener(type, fn) {
      this._handlers[type] = fn;
    },
    onchange: null,
    // download() creates an <a>, sets href/download, then clicks it
    href: "",
    download: "",
    click() {
      globalThis.__lastAnchor = this;
    },
    // <select> stub: insertBefore maintains the options array like the DOM
    insertBefore(newEl, ref) {
      const idx = ref ? this.options.indexOf(ref) : -1;
      if (idx === -1) this.options.push(newEl);
      else this.options.splice(idx, 0, newEl);
      return newEl;
    },
  };
  return el;
}

// ---- static lockstep checks (index.html <-> demo.js <-> worker.js) ----
const staticChecks = [
  [/<select id="sample">[\s\S]*?<\/option>[\s\S]*?<\/option>[\s\S]*?<\/option>/, "sample picker has 3 options"],
  [/id="dl-txt"/, "TXT download button present"],
  [/id="dl-srt"/, "SRT download button present"],
  [/id="dl-vtt"/, "WebVTT download button present"],
  [/id="preview-ref"/, "recorded example has its own reference"],
  [/id="sample-run"/, "sample run button id"],
  [/demo\.js\?v=\d+/, "demo.js cache-busted"],
  [/<option value="Xenova\/whisper-small"/, "multilingual small remains available"],
  [/<option value="armantee\/whisper-base-persian-onnx" selected/, "Persian-tuned CPU default"],
  [/<option value="onnx-community\/whisper-large-v3-turbo"/, "turbo option present"],
  [/<option value="tinyasr-fa"/, "TinyASR option present"],
];
for (const [re, label] of staticChecks) {
  if (!re.test(indexHtml)) {
    console.error("FAIL (index.html):", label);
    process.exit(1);
  }
}
if (!workerJs.includes("Abol0pati/whisper-small-fa-sokhan-web")) {
  console.error("FAIL (worker.js): fine-tuned profile missing");
  process.exit(1);
}
if (!/whisper-small-fa-sokhan-web[\s\S]*?decoder_model_merged: "q8"/.test(workerJs)) {
  console.error("FAIL (worker.js): fine-tuned profile must pin q8 (no q4 file is exported)");
  process.exit(1);
}

const tests = `
const { strict: assert } = await import("node:assert");

// Preserve speech when near-identical stereo channels have opposite polarity.
const voice = Float32Array.from({ length: 48000 }, (_, i) => 0.3 * Math.sin(i * 0.05));
const other = Float32Array.from(voice, (_, i) => 0.3 * Math.sin(i * 0.137));
const zero = new Float32Array(voice.length);
assert.equal(cancelsInMono(voice, Float32Array.from(voice, v => -0.93 * v)), true);
assert.equal(cancelsInMono(voice, voice), false);
assert.equal(cancelsInMono(voice, other), false);
assert.equal(cancelsInMono(voice, zero), false);
assert.equal(cancelsInMono(zero, zero), false);
assert.equal(cancelsInMono(zero.fill(0.3), new Float32Array(voice.length).fill(-0.3)), false);

// ---- 0. orthographic polish: identical to backend/sokhan/core/fa_polish.py ----
assert.ok(POLISH_PARITY.length >= 40, "parity cases loaded");
for (const { input, expected } of POLISH_PARITY) {
  assert.strictEqual(polishTranscript(input), expected, "polish parity: " + JSON.stringify(input));
}
assert.strictEqual(polishTranscript("کرده ایم", false), "کرده ایم", "clitic joining can be switched off");

// ---- 1. pure WER helpers ----
assert.strictEqual(wordLev(["a","b","c"], ["a","b","c"]), 0, "identical");
assert.strictEqual(wordLev(["a","b","c"], ["a","x","c"]), 1, "one sub");
assert.strictEqual(wordLev(["a","b"], ["a","b","c","d"]), 2, "insertions");
assert.strictEqual(wordLev([], ["a"]), 1);

// identical transcript -> 0 WER even with a trailing punctuation mark
const REF0 = SAMPLES[0].ref;
assert.strictEqual(sampleWer(REF0 + ".", REF0), 0, "exact + punct");
// one word missing out of four -> 25% (edit distance / reference words)
assert.strictEqual(sampleWer("معلومه قاطی کردی", REF0), 25, "one word missing");
// gibberish of the same length -> 100%
assert.strictEqual(sampleWer("foo bar baz", REF0), 100, "totally wrong");
// Empty recognition still has a score: every reference word was missed.
assert.strictEqual(sampleWer("", REF0), 100, "all deletions");
assert.strictEqual(sampleWer("سلام", ""), null, "no reference");

// ---- 2. sample registry ----
assert.ok(Array.isArray(SAMPLES) && SAMPLES.length === 3, "three bundled samples");
for (const s of SAMPLES) {
  assert.match(s.id, /^cv_fa_[0-9a-f]+\\.wav$|_wav$|^cv_fa_/, "fixture id shape");
  assert.ok(s.ref && s.ref.trim().length > 5, "each sample has a human reference");
}
assert.ok(SAMPLE_BASE.endsWith("clips/"), "sample base points at the fixture clips");

// ---- 3. SRT builder ----
assert.strictEqual(srtTime(0), "00:00:00,000", "zero timecode");
assert.strictEqual(srtTime(3661.5), "01:01:01,500", "hour/min/sec/ms");
assert.strictEqual(srtTime(-3), "00:00:00,000", "negative clamps to zero");
assert.strictEqual(srtTime(1.9996), "00:00:02,000", "carry rounded milliseconds");
assert.strictEqual(srtTime(59.9996), "00:01:00,000", "carry into next minute");
assert.strictEqual(srtTime(3599.9996), "01:00:00,000", "carry into next hour");
const srt = serializeCaptions(polishedCues([
  { start: 0, end: 2.5, text: "معلومه حسابی قاطی کردی" },
  { start: 2.5, end: 4, text: "خیلی خوب" },
]), "srt");
const lines = srt.split("\\n");
assert.strictEqual(lines[0], "1", "block numbering");
assert.strictEqual(lines[1], "00:00:00,000 --> 00:00:02,500", "timecodes");
assert.ok(lines[2].includes("معلومه"), "polished text included");
assert.ok(srt.trimEnd().includes("2\\n00:00:02,500 --> 00:00:04,000"), "second block");

// The displayed preview must match the checked-in live CPU run for both models.
assert.equal(worker, null, "browsing recorded examples does not start a worker");
for (const [i, sample] of SAMPLES.entries()) {
  sampleSel.value = String(i);
  sampleSel._handlers.change();
  assert.equal($("preview-ref").textContent, sample.ref);
  for (const [model, field] of [["Xenova/whisper-small", "preview-small"],
                                ["armantee/whisper-base-persian-onnx", "preview-fa"]]) {
    const run = SAVED_BENCHMARK.results.find(item => item.model === model && item.device === "wasm");
    const clip = run.per_clip.find(row => row.audio === "clips/" + sample.id + ".wav");
    assert.equal(clip.reference, sample.ref);
    assert.equal($(field).textContent, clip.hypothesis);
  }
}
assert.equal(lastResult, null, "recorded hypotheses never enter live exports");
const cues = captionCues([
  {start: -0.4, end: 1.5, text: "یک\\n\\nدو <الف> & سه"},
  {start: NaN, end: 1, text: "invalid"},
  {start: 2, end: 1, text: "invalid"},
  {start: 2, end: 2.5, text: "  "},
  {start: 3599.9997, end: 3600.0001, text: "پایان"},
], text => text);
assert.equal(cues.length, 2);
assert.equal(cues[0].from, 0);
const vtt = serializeCaptions(cues, "vtt");
assert.ok(vtt.startsWith("WEBVTT\\n\\n1\\n00:00:00.000 --> 00:00:01.500\\n"));
assert.ok(vtt.includes("یک دو &lt;الف&gt; &amp; سه"));
assert.ok(vtt.includes("2\\n01:00:00.000 --> 01:00:00.001"));
assert.ok(serializeCaptions(cues, "srt").includes("یک دو <الف> & سه"));
assert.equal(serializeCaptions([], "vtt"), "");
assert.throws(() => serializeCaptions(cues, "other"), RangeError);

// ---- 4. model auto-pick (incl. fine-tuned injection) ----
const FINETUNED = "Abol0pati/whisper-small-fa-sokhan-web";
function hubReply(body) {
  return { ok: true, json: async () => body };
}
async function pick(storedPick, hasGpu, hubHasFinetuned) {
  globalThis.__stored = storedPick;
  globalThis.__navStub = {
    gpu: hasGpu ? { requestAdapter: async () => ({}) } : undefined,
  };
  globalThis.__fetchReply = hubReply(hubHasFinetuned ? [{ id: FINETUNED }] : []);
  globalThis.__fetchCalls = [];
  // The module captured modelSel/modelHint at load time, so mutate THOSE
  // elements instead of replacing them.
  const el = globalThis.__els["model"];
  el.value = "armantee/whisper-base-persian-onnx";
  el.options = [
    { value: "onnx-community/whisper-large-v3-turbo" },
    { value: "armantee/whisper-base-persian-onnx" },
    { value: "Xenova/whisper-small" },
    { value: "Xenova/whisper-base" },
  ];
  globalThis.__els["model-hint"].textContent = "";
  await applyDefaultModel();
  return { value: el.value, hint: globalThis.__els["model-hint"].textContent, el };
}

// No Hub repo, no WebGPU -> the measured Persian CPU model
let r = await pick(null, false, false);
assert.strictEqual(r.value, "armantee/whisper-base-persian-onnx", "CPU -> Persian-tuned base");
assert.strictEqual(r.el.options.length, 4, "no option injected when probe fails");

// Hub repo present, no WebGPU -> optional model is added but no silent switch
r = await pick(null, false, true);
assert.strictEqual(r.el.options.length, 5, "fine-tuned option injected");
assert.strictEqual(r.el.options[1].value, "Abol0pati/whisper-small-fa-sokhan-web",
  "injected at the second slot (after turbo)");
assert.strictEqual(r.value, "armantee/whisper-base-persian-onnx", "optional model does not change CPU default");

// Hub repo present, WebGPU -> turbo still wins (31.6% WER on 37 clips)
r = await pick(null, true, true);
assert.strictEqual(r.value, "onnx-community/whisper-large-v3-turbo",
  "gpu + published fine-tune -> turbo default");
assert.ok(r.hint.includes("WebGPU"), "hint explains the auto-pick");

// no Hub repo, WebGPU -> turbo, no injected option
r = await pick(null, true, false);
assert.strictEqual(r.value, "onnx-community/whisper-large-v3-turbo",
  "gpu + no fine-tune -> turbo default");
assert.strictEqual(r.el.options.length, 4, "nothing injected when probe fails");

// stored non-turbo pick restores anywhere
r = await pick("Xenova/whisper-base", false, false);
assert.strictEqual(r.value, "Xenova/whisper-base", "stored pick restores");
assert.ok(r.hint.length > 0, "restore hint shown");

// stored fine-tuned pick restores once the option exists
r = await pick("Abol0pati/whisper-small-fa-sokhan-web", false, true);
assert.strictEqual(r.value, "Abol0pati/whisper-small-fa-sokhan-web",
  "stored fine-tuned pick restores");

// stale turbo pick on a WebGPU-less browser falls back to the CPU default
r = await pick("onnx-community/whisper-large-v3-turbo", false, false);
assert.strictEqual(r.value, "armantee/whisper-base-persian-onnx",
  "stale turbo pick falls back to Persian CPU model");
assert.ok(r.hint.includes("WebGPU"), "fallback hint explains itself");

// probe failure must never throw or leak options
globalThis.__fetchReply = { ok: false };
r = await pick(null, false, false);
assert.strictEqual(r.value, "armantee/whisper-base-persian-onnx", "probe failure keeps CPU default");

// the probe asks the Hub's model index (always 200), never /resolve/ on a
// repo that may not exist (401 -> a red console error for every visitor)
assert.ok(globalThis.__fetchCalls.length >= 1, "probe ran");
for (const call of globalThis.__fetchCalls) {
  assert.ok(call.url.startsWith("https://huggingface.co/api/models?"), "probe uses the model index");
  assert.ok(!call.url.includes("/resolve/"), "probe never requests a repo file");
}

// the index search is a substring match: a sibling repo must not count
async function probeWith(reply) {
  const el = globalThis.__els["model"];
  el.options = [{ value: "onnx-community/whisper-large-v3-turbo" }, { value: "armantee/whisper-base-persian-onnx" }];
  globalThis.__fetchReply = reply;
  return ensureFinetunedOption();
}
assert.strictEqual(await probeWith(hubReply([{ id: "Abol0pati/whisper-small-fa-sokhan" }])), false,
  "a similarly named repo is not the browser build");
assert.strictEqual(await probeWith(hubReply({ error: "rate limited" })), false,
  "a non-list body is treated as absent");
assert.strictEqual(await probeWith({ ok: true, json: async () => { throw new Error("bad json"); } }), false,
  "an unreadable body is treated as absent");
assert.strictEqual(await probeWith(hubReply([{ id: FINETUNED }])), true,
  "the exact id is found");

// ---- 3b. the worker profile + the change listener ----
assert.ok(WORKER_SOURCE.includes('"' + FINETUNED + '"'),
  "worker.js carries the fine-tuned load profile");
assert.ok(!INDEX_HTML.includes('value="' + FINETUNED + '"'),
  "index.html stays dynamic: the fine-tuned option is injected by demo.js "
  + "after the Hub probe succeeds, never shipped as a static option");

// change listener persists the pick and clears the hint
let persisted = null;
globalThis.__setStored = (v) => { persisted = v; };
r = await pick("Xenova/whisper-base", true, false);
r.el._handlers.change();
assert.strictEqual(persisted, "Xenova/whisper-base", "change persists choice");
assert.strictEqual(globalThis.__els["model-hint"].textContent, "",
  "hint cleared on change");

// ---- 5. download plumbing ----
const result = { elapsed: 0.1, device: "wasm", windows: 1 };
startWork("test");
finish({ ...result, text: "سلام", segments: [{ start: 0, end: 1, text: "سلام" }] });
assert.strictEqual(dlTxtBtn.style.display, "inline-block");
assert.strictEqual(dlSrtBtn.style.display, "inline-block");
assert.strictEqual(dlVttBtn.style.display, "inline-block");
dlVttBtn.onclick();
assert.equal(globalThis.__lastAnchor.download, "sokhan-transcript.vtt");
assert.strictEqual(copyBtn.style.display, "inline-block");
startWork("test");
sampleRef = REF0;
finish({ ...result, text: "", segments: [] });
assert.ok(transcriptEl.textContent.includes("متنی تشخیص داده نشد"));
assert.ok(refEl.innerHTML.includes(faDigits(100)), "still score all deletions");
for (const button of [dlTxtBtn, dlSrtBtn, dlVttBtn, copyBtn]) {
  assert.strictEqual(button.style.display, "none", "nothing to export after an empty run");
}
let copied = false;
globalThis.__navStub.clipboard = { writeText: async () => { copied = true; } };
globalThis.__lastAnchor = null;
await copyBtn.onclick();
dlTxtBtn.onclick();
dlSrtBtn.onclick();
dlVttBtn.onclick();
assert.strictEqual(copied, false, "never copy placeholder text");
assert.strictEqual(globalThis.__lastAnchor, null, "never download placeholder text or cues");

globalThis.__lastAnchor = null;
download("sokhan.srt", "1\\n00:00:00,000 --> 00:00:02,500\\nمتن\\n");
assert.ok(globalThis.__lastAnchor, "anchor created");
assert.strictEqual(globalThis.__lastAnchor.download, "sokhan.srt", "filename set");
assert.ok(globalThis.__lastAnchor.href.startsWith("blob:"), "blob url set");

// Cancel after the headers but before the body resolves. Even a transport
// that ignores AbortSignal cannot overwrite the replacement run.
let releaseBody;
const delayedBody = new Promise(resolve => { releaseBody = resolve; });
globalThis.__fetchReply = { ok: true, arrayBuffer: () => delayedBody };
const oldSample = sampleBtn.onclick();
await Promise.resolve();
const oldSignal = sampleRequest.signal;
cancelBtn.onclick();
assert.ok(oldSignal.aborted);
startWork("replacement");
const replacementId = runId;
releaseBody(new ArrayBuffer(1));
await oldSample;
assert.equal(runId, replacementId);
assert.equal(statusEl.textContent, "replacement");
assert.equal(busy, true);
endRun();

// Terminated workers cannot write a late result into another run.
spawnWorker();
const previousWorker = worker;
startWork("old");
cancelBtn.onclick();
startWork("new");
previousWorker.onmessage({ data: { type: "result", payload: { ...result, text: "old" } } });
assert.equal(lastResult, null);
assert.equal(busy, true);
endRun();

console.log("all demo UI checks passed");
`;

const prelude = `
globalThis.__els = {};
globalThis.__stored = null;
globalThis.__navStub = { gpu: undefined };
globalThis.__fetchReply = { ok: false };
globalThis.__fetchCalls = [];
globalThis.__makeEl = ${makeEl.toString()};
globalThis.__setStored = () => {};
globalThis.__lastAnchor = null;
const document = {
  getElementById: (id) => (globalThis.__els[id] ??= globalThis.__makeEl()),
  querySelectorAll: () => [],
  createElement: () => globalThis.__makeEl(),
};
const localStorage = {
  getItem: () => globalThis.__stored,
  setItem: (_k, v) => globalThis.__setStored(v),
};
const fetch = (url, init) => {
  globalThis.__fetchCalls.push({ url, init: init || {} });
  return Promise.resolve(globalThis.__fetchReply);
};
const URL = { createObjectURL: () => "blob:stub", revokeObjectURL: () => {} };
const Worker = class { constructor() {} terminate() {} postMessage() {} };
Object.defineProperty(globalThis, "navigator", {
  configurable: true,
  get: () => globalThis.__navStub,
});
function makeEl(value) {
  return globalThis.__makeEl(value);
}
`;

const harness = `
import { srtTime } from "./captions.mjs";
const SAVED_BENCHMARK = ${fs.readFileSync(
  path.join(__dirname, "..", "benchmarks", "results", "browser-live-37.json"), "utf8"
)};
// the space files are read here, in the CommonJS host, and injected as
// string literals — the assembled temp module must stay dependency-free
const INDEX_HTML = ${JSON.stringify(fs.readFileSync(path.join(__dirname, "index.html"), "utf8"))};
const WORKER_SOURCE = ${JSON.stringify(fs.readFileSync(path.join(__dirname, "worker.js"), "utf8"))};
// fa_polish.py's outputs: the port must reproduce every one of them.
const POLISH_PARITY = ${fs.readFileSync(
  path.join(__dirname, "..", "backend", "tests", "data", "fa_polish_parity.json"),
  "utf8",
)};
globalThis.__run = async () => {
${tests.trim()}
};
globalThis.__run()
  .then(() => process.exit(0))
  .catch((err) => { console.error("FAIL:", err.message); process.exit(1); });
`;

const sourceUnderTest = source
  .replace("./captions.js?v=1", "./captions.mjs")
  .replace(/\napplyDefaultModel\(\);\s*$/, "\n");
const code = `${prelude}\n${sourceUnderTest}\n${harness}`;

// A private directory (mkdtemp, mode 0700) instead of a fixed name in the
// shared temp dir: nobody else can pre-create or swap the file we execute.
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "sokhan-demo-ui-"));
const tmp = path.join(tmpDir, "check.mjs");
try {
  fs.copyFileSync(path.join(__dirname, "captions.js"), path.join(tmpDir, "captions.mjs"));
  fs.writeFileSync(tmp, code, { mode: 0o600 });
  execSync(`node "${tmp}"`, { stdio: "inherit" });
} finally {
  fs.rmSync(tmpDir, { recursive: true, force: true });
}
// Exercise the real window collector with controlled decoder replies. These
// contract checks do not measure accuracy; browser_asr.mjs uses real weights.
const vm = require("node:vm");
const scope = vm.createContext({ self: {}, console, env: {} });
vm.runInContext(workerJs.replace(/^import .+$/m, ""), scope);
vm.runInContext(`(async () => {
  currentModelId = "armantee/whisper-base-persian-onnx";
  let calls = 0;
  asr = async (_, options) => {
    calls++;
    return options.return_timestamps ? {text: "", chunks: []} : {text: "سلام"};
  };
  const audible = Float32Array.from({length: 16000}, (_, i) => 0.1 * Math.sin(i * 0.17));
  const [span] = await transcribeWindow(audible, 0, true, true);
  if (calls !== 2 || !span?.coarse || span.text !== "سلام" || span.start !== 0 || span.end !== 1) {
    throw Error("missing single-clip text fallback or incorrect cue bounds");
  }
  calls = 0;
  await transcribeWindow(new Float32Array(16000), 0, true, true);
  await transcribeWindow(audible, 20, false, true);
  if (calls !== 1) throw Error("skip digital silence; no untimed fallback for overlapping windows");

  let modes = [];
  asr = async (_, options) => {
    modes.push(options.return_timestamps);
    return options.return_timestamps
      ? { text: "درود", chunks: [{timestamp: [0.1, 0.8], text: "درود"}] }
      : { text: "سلام" };
  };
  const [textFirst] = await transcribeWindow(audible, 0, true, true, false);
  if (modes.join() !== "false" || textFirst.text !== "سلام" || !textFirst.textFirst ||
      !textFirst.coarse || textFirst.start !== 0 || textFirst.end !== 1) {
    throw Error("short text mode should use one plain decode and exactly one full-clip cue");
  }
  modes = [];
  const [timed] = await transcribeWindow(audible, 0, true, true, true);
  if (modes.join() !== "true" || timed.start !== 0.1 || timed.end !== 0.8 || timed.coarse) {
    throw Error("requesting phrase times must keep the original timed output");
  }
  modes = [];
  await transcribeWindow(new Float32Array(16000).fill(0.3), 0, true, true, false);
  if (modes.length) throw Error("a constant DC signal is not speech");
  const long = Float32Array.from({length: 160001}, (_, i) => audible[i % audible.length]);
  await transcribeWindow(long, 0, true, true, false);
  await transcribeWindow(audible, 20, false, true, false);
  currentModelId = "Xenova/whisper-small";
  await transcribeWindow(audible, 0, true, true, false);
  if (modes.join() !== "true,true,true") throw Error("long, overlapping or other-model input changed");
  currentModelId = "armantee/whisper-base-persian-onnx";
  modes = [];
  asr = async (_, options) => {
    modes.push(options.return_timestamps);
    return { text: "", chunks: [] };
  };
  const empty = await transcribeWindow(audible, 0, true, true, false);
  if (modes.join() !== "false,true" || empty.length) throw Error("empty passes should stop after one retry");
})()`, scope).then(() => console.log("check_demo_ui: OK"))
  .catch(error => { console.error(error); process.exitCode = 1; });
// TinyASR's worker: the pins the server checks, and the messages demo.js
// reads, with a stand-in for the WebAssembly exports. browser_asr.mjs runs
// the real build.
const tinyWorkerJs = fs.readFileSync(path.join(__dirname, "tinyasr-worker.js"), "utf8");
const serverEngine = fs.readFileSync(
  path.join(__dirname, "..", "backend", "sokhan", "core", "tinyasr.py"),
  "utf8",
);
function failTiny(message) {
  console.error("FAIL (tinyasr-worker.js):", message);
  process.exit(1);
}
const posted = [];
const tinyScope = vm.createContext({
  self: {
    postMessage: (message) => posted.push(message),
    location: { origin: "https://demo.example", href: "https://demo.example/tinyasr-worker.js" },
  },
  console,
  performance,
  TextDecoder,
  TextEncoder,
});
vm.runInContext(tinyWorkerJs, tinyScope);
const pins = vm.runInContext("({ revision: TINYASR_REVISION, files: TINYASR_FILES, beam: BEAM })", tinyScope);
if (pins.revision !== /^PINNED_REVISION = "([0-9a-f]{40})"/m.exec(serverEngine)[1]) {
  failTiny("the Hub commit differs from the server's PINNED_REVISION");
}
for (const file of Object.values(pins.files)) {
  const pinned = new RegExp(`"${file.name}": "([0-9a-f]{64})"`).exec(serverEngine);
  if (!pinned || pinned[1] !== file.sha256) failTiny(`${file.name}: SHA-256 differs from the server's`);
}
if (pins.beam !== Number(/^BEAM = (\d+)/m.exec(serverEngine)[1])) failTiny("beam differs from the server's");

const calls = vm.runInContext(`(() => {
  const memory = { buffer: new ArrayBuffer(1 << 20) };
  let top = 1024;
  const queue = [];
  const calls = { pushed: 0, freed: false, language: null, beam: null };
  const allocate = (n) => {
    const pointer = top;
    top += Math.ceil(n / 16) * 16;
    return pointer;
  };
  const writeString = (text) => {
    const bytes = new TextEncoder().encode(text + "\\0");
    const pointer = allocate(bytes.length);
    new Uint8Array(memory.buffer).set(bytes, pointer);
    return pointer;
  };
  tiny = {
    memory,
    tinyasr_alloc: allocate,
    tinyasr_dealloc: () => {},
    tinyasr_file_new: (_models, language, beam) => {
      calls.language = readString(language);
      calls.beam = beam;
      return 7;
    },
    tinyasr_file_push: (_file, _pointer, n) => {
      calls.pushed += n;
      if (calls.pushed === 5 * 16000) {
        queue.push([
          { text: "سلام", start: 0.5, end: 0.9 },
          { text: "،", start: 0.9, end: 0.9, join: true },
          { text: "خوبی", start: 1, end: 1.4 },
        ]);
      }
    },
    tinyasr_file_next: () => (queue.length ? writeString(JSON.stringify(queue.shift())) : 0),
    tinyasr_file_finish: () => queue.push([{ text: "بله", start: 6, end: 6.3 }]),
    tinyasr_file_free: () => {
      calls.freed = true;
    },
  };
  models = 1;
  transcribe(new Float32Array(7 * 16000));
  return calls;
})()`, tinyScope);
if (calls.language !== "fa" || calls.beam !== 4) failTiny("decodes Persian with the server's beam");
if (calls.pushed !== 7 * 16000 || !calls.freed) failTiny("pushes every sample and frees the file");
const progress = posted.filter((message) => message.type === "chunk-progress");
if (progress.length !== 2 || progress[1].payload.done !== 2 || progress[1].payload.total !== 2) {
  failTiny("one progress message per 5-second block");
}
const reply = posted[posted.length - 1];
if (
  reply.type !== "result" ||
  reply.payload.device !== "wasm" ||
  reply.payload.windows !== 2 ||
  reply.payload.text !== "سلام، خوبی بله" ||
  JSON.stringify(reply.payload.segments) !==
    JSON.stringify([
      { start: 0.5, end: 1.4, text: "سلام، خوبی" },
      { start: 6, end: 6.3, text: "بله" },
    ])
) {
  failTiny("the result: one segment per piece, joined words, the page's device name");
}
console.log("check_demo_ui: TinyASR worker OK");
