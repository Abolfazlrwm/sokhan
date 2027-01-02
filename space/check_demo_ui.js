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
    style: { setProperty(key, value) { this[key] = value; } },
    checkValidity() { return true; },
    dataset: {},
    disabled: false,
    options: [],
    children: [],
    append(...nodes) { this.children.push(...nodes); },
    replaceChildren(...nodes) { this.children = nodes; },
    setAttribute(key, value) { this[key] = value; },
    removeAttribute(key) { delete this[key]; },
    getContext() { return { fillRect() {}, clearRect() {} }; },
    currentTime: 0,
    pause() { this.paused = true; },
    play() { this.paused = false; return Promise.resolve(); },
    load() {},
    scrollIntoView() {},
    focus() {},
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
  [/id="dl-ass"/, "ASS download button present"],
  [/id="dl-vtt"/, "WebVTT download button present"],
  [/id="preview-ref"/, "recorded example has its own reference"],
  [/id="sample-run"/, "sample run button id"],
  [/demo\.js\?v=\d+/, "demo.js cache-busted"],
  [/<option value="Xenova\/whisper-small"/, "multilingual small remains available"],
  [/<option value="tinyasr-fa" selected/, "TinyASR is the default"],
  [/<option value="onnx-community\/whisper-large-v3-turbo"/, "turbo option present"],
  [/<option value="armantee\/whisper-base-persian-onnx"/, "Persian-tuned base remains available"],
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
$("qc-rate").value = "17";
$("qc-length").value = "42";
$("qc-gap").value = "80";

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

const dry = new Float32Array(16000);
assert.match(inspectSignal(dry, 300).warnings.join(), /ساکت/);
assert.match(inspectSignal(dry.fill(0.2), 300).warnings.join(), /ساکت/);
assert.match(inspectSignal(Float32Array.from(voice, v => v / 50), 300).warnings.join(), /ضعیف/);
const clipped = Float32Array.from(voice, v => Math.sign(v));
assert.match(inspectSignal(clipped, 300).warnings.join(), /اشباع/);
const pause = new Float32Array(6 * SAMPLE_RATE);
pause.set(voice.subarray(0, SAMPLE_RATE));
assert.match(inspectSignal(pause, 300).warnings.join(), /مکث/);
assert.deepEqual(inspectSignal(voice, 300).warnings, []);
const impulse = new Float32Array(16000);
impulse[15999] = -0.5;
assert.equal(inspectSignal(impulse, 300).peaks[299], 0.5);
assert.equal(impulse[15999], -0.5, "analysis must not normalize the input");
assert.equal(searchKey("كِتاب 12"), searchKey("کتاب ۱۲"));
assert.equal(searchKey("می‌روم"), searchKey("میروم"));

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

// The displayed preview must match the checked-in CPU run for all three models.
assert.equal(worker, null, "browsing recorded examples does not start a worker");
for (const [i, sample] of SAMPLES.entries()) {
  sampleSel.value = String(i);
  sampleSel._handlers.change();
  assert.equal($("preview-ref").textContent, sample.ref);
  for (const [model, field] of [["tinyasr-fa", "preview-tinyasr"],
                                ["Xenova/whisper-small", "preview-small"],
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
const TINYASR = "tinyasr-fa";
const TURBO = "onnx-community/whisper-large-v3-turbo";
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
  el.value = TINYASR;
  el.options = [
    { value: TINYASR },
    { value: TURBO },
    { value: "armantee/whisper-base-persian-onnx" },
    { value: "Xenova/whisper-small" },
    { value: "Xenova/whisper-base" },
  ];
  globalThis.__els["model-hint"].textContent = "";
  await applyDefaultModel();
  return { value: el.value, hint: globalThis.__els["model-hint"].textContent, el };
}

// No Hub repo, no WebGPU -> TinyASR, the server's default engine
let r = await pick(null, false, false);
assert.strictEqual(r.value, TINYASR, "CPU -> TinyASR");
assert.strictEqual(r.el.options.length, 5, "no option injected when probe fails");

// Hub repo present -> optional model is added but no silent switch
r = await pick(null, false, true);
assert.strictEqual(r.el.options.length, 6, "fine-tuned option injected");
assert.strictEqual(r.el.options[1].value, FINETUNED, "injected at the second slot (after the default)");
assert.strictEqual(r.value, TINYASR, "optional model does not change the default");

// WebGPU no longer switches to turbo: on the same fixture TinyASR scored far lower
r = await pick(null, true, true);
assert.strictEqual(r.value, TINYASR, "gpu + published fine-tune -> TinyASR");
r = await pick(null, true, false);
assert.strictEqual(r.value, TINYASR, "gpu -> TinyASR");
assert.strictEqual(r.el.options.length, 5, "nothing injected when probe fails");
assert.ok(r.hint.includes("TinyASR"), "hint names the default");

// stored picks restore where the browser can run them
r = await pick("Xenova/whisper-base", false, false);
assert.strictEqual(r.value, "Xenova/whisper-base", "stored pick restores");
assert.ok(r.hint.length > 0, "restore hint shown");
r = await pick(TURBO, true, false);
assert.strictEqual(r.value, TURBO, "stored turbo pick restores with WebGPU");

// stored fine-tuned pick restores once the option exists
r = await pick("Abol0pati/whisper-small-fa-sokhan-web", false, true);
assert.strictEqual(r.value, "Abol0pati/whisper-small-fa-sokhan-web",
  "stored fine-tuned pick restores");

// stale turbo pick on a WebGPU-less browser falls back to the default
r = await pick(TURBO, false, false);
assert.strictEqual(r.value, TINYASR, "stale turbo pick falls back to TinyASR");
assert.ok(r.hint.includes("WebGPU"), "fallback hint explains itself");

// probe failure must never throw or leak options
globalThis.__fetchReply = { ok: false };
r = await pick(null, false, false);
assert.strictEqual(r.value, TINYASR, "probe failure keeps the default");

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

startWork("review");
lastAudioSeconds = 3;
openRecording(new Blob([voice]), voice);
finish({ ...result, text: "کتاب اول خانه کتاب دوم", segments: [
  { start: 0.1, end: 0.7, text: "کتاب اول" },
  { start: 0.8, end: 1.1, text: "خانه" },
  { start: 1.4, end: 2.9, text: "کتاب دوم" },
] });
const unchanged = transcriptEl.textContent;
find.value = "كِتاب";
find.oninput();
assert.equal(hits.children.length, 2);
await $("previous").onclick();
assert.equal(player.currentTime, 1.4);
player.ontimeupdate();
assert.equal(hits.children[1]["aria-current"], "time");
await $("next").onclick();
assert.equal(player.currentTime, 0.1);
seek.value = "1.25";
seek.oninput();
player.onseeked();
assert.equal(player.currentTime, 1.25);
assert.ok(hits.children.every(button => !button["aria-current"]));
$("mark-in").onclick();
player.currentTime = 1.45;
$("mark-out").onclick();
assert.equal(loopEnd, null);
player.currentTime = 2.3;
await $("mark-out").onclick();
assert.equal(player.currentTime, 1.25);
assert.equal($("loop-range").hidden, false);
player.currentTime = 2.4;
player.ontimeupdate();
assert.equal(player.currentTime, 1.25);
seek.value = "2.7";
seek.oninput();
assert.equal(loopStart, null);
assert.equal($("loop-range").hidden, true);
find.value = "ناموجود";
find.oninput();
assert.equal(hits.children.length, 0);
assert.ok($("next").disabled);
$("clear-audio").onclick();
assert.equal(recordingURL, null);
assert.ok(player.paused && !player.src && !timedLines.length && !find.value);
assert.equal(transcriptEl.textContent, unchanged);
assert.equal(dlSrtBtn.style.display, "inline-block");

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

assert.equal(milliseconds("۱۲٫۰۳۴"), 12034);
assert.equal(milliseconds("٢,١"), 2100);
assert.throws(() => milliseconds("-1"));
assert.throws(() => milliseconds("1.2345"));
const replacements = parseTerms("گیت = git\\nگیت هاب = GitHub\\nGitHub = سایت\\nکد = code\\nC++ = زبان");
const sampleLines = [{from: 0, to: 900, line: "گیت هاب، گیت، كد و کدام C++"}];
const replaced = previewTerms(sampleLines, replacements);
assert.equal(replaced.updated[0].line, "GitHub، git، code و کدام زبان");
assert.equal(replaced.changes.length, 1);
assert.equal(sampleLines[0].line, "گیت هاب، گیت، كد و کدام C++");
assert.throws(() => parseTerms("کد = code\\nكد = text"));
assert.throws(() => parseTerms("ناتمام ="));

startWork("editor");
lastAudioSeconds = 4;
finish({ ...result, text: "سلام دنیا", segments: [{start: 0, end: 3, text: "سلام دنیا"}] });
const originalText = transcriptEl.textContent;
cueText.value = "سلام دنیا";
cueText.selectionStart = 4;
$("cue-cut").value = "۱٫۲۵";
$("cue-split").onclick();
assert.deepEqual(lastResult.cues.map(cue => [cue.from, cue.to]), [[0,1250],[1250,3000]]);
assert.equal(lastResult.cues[0].line, "سلام");
$("cue-to").value = "1.5";
$("cue-save").onclick();
assert.match(cueStatus.textContent, /هم‌پوشانی/);
assert.equal(lastResult.cues[0].to, 1250);
$("cue-discard").onclick();
$("cue-merge").onclick();
assert.equal(lastResult.cues.length, 1);
assert.equal(lastResult.cues[0].to, 3000);
$("cue-undo").onclick();
assert.equal(lastResult.cues.length, 2);
termsBox.value = "دنیا = سخن";
$("terms-preview").onclick();
assert.equal(lastResult.cues[1].line, "دنیا");
assert.ok(termsStatus.textContent.includes("سخن"));
termsBox.oninput();
assert.equal($("terms-apply").disabled, true);
$("terms-preview").onclick();
$("terms-apply").onclick();
assert.equal(transcriptEl.textContent, "سلام سخن");
assert.match(serializeCaptions(lastResult.cues, "srt"), /00:00:01,250 --> 00:00:03,000/);
assert.match(serializeCaptions(lastResult.cues, "vtt"), /سخن/);
$("cue-reset").onclick();
assert.equal(transcriptEl.textContent, originalText);
assert.equal(lastResult.cues.length, 1);

const opened = [];
const fakeFile = name => ({name, size: 20, arrayBuffer: async () => {
  opened.push(name);
  if (name === "broken") throw new Error("unreadable");
  return new ArrayBuffer(10);
}});
const flush = () => new Promise(resolve => setImmediate(resolve));
decodeTo16k = async () => ({audio: voice, seconds: 3});
fileInput.files = [fakeFile("درس.wav"), fakeFile("broken"), fakeFile("درس.wav"),
  {name:"large", size: 70 * 1024 * 1024}, fakeFile("waiting"), fakeFile("cancelled")];
await fileInput.onchange();
await flush();
assert.deepEqual(opened, ["درس.wav"]);
const complete = text => worker.onmessage({data:{type:"result", payload:{...result, text,
  segments:[{start:0, end:1, text}]}}});
complete("اول");
await flush();
assert.deepEqual(opened, ["درس.wav", "broken", "درس.wav"]);
assert.match(batch[1].status, /unreadable/);
complete("دوم");
await flush();
cancelBtn.onclick();
assert.equal(currentItem, null);
assert.equal(batch[4].status, "لغو شد");
assert.equal(batch[5].status, "لغو شد");
assert.ok(!opened.includes("cancelled"));
assert.equal(batchFiles().length, 8);
assert.equal(batchFiles()[0].name, "01-درس.txt");
assert.equal(batchFiles()[4].name, "03-درس.txt");
$("batch-list").children[0].children[2].onclick();
cueText.value = "اصلاح";
$("cue-save").onclick();
assert.equal(batchFiles()[0].text, "اصلاح");
assert.ok(batchFiles()[1].text.includes("اصلاح"));
assert.ok(!batchFiles()[5].text.includes("اصلاح"));
assert.equal(batchFiles()[3].name, "01-درس.ass");
assert.ok(batchFiles()[3].text.includes("اصلاح"));
const zip = new DataView(await batchArchive(batchFiles()).arrayBuffer());
assert.equal(zip.getUint32(0, true), 0x04034b50);
assert.equal(zip.getUint16(zip.byteLength - 12, true), 8);
assert.equal(zip.getUint32(zip.byteLength - 22, true), 0x06054b50);
const projectJSON = writeProject(projectRows(), lastResult);
const recovered = readProject(projectJSON);
assert.equal(recovered.results.length, 2);
assert.equal(recovered.selected, 0);
assert.equal(recovered.results[0].result.cues[0].line, "اصلاح");
assert.notEqual(recovered.results[0].result.original[0].line, "اصلاح");
assert.equal(recovered.results[1].result.original, recovered.results[1].result.cues);
assert.ok(!projectJSON.includes("blob:") && !projectJSON.includes("history"));
const damaged = JSON.parse(projectJSON);
damaged.items[1].original[0].from = -10;
assert.throws(() => readProject(JSON.stringify(damaged)));
assert.throws(() => readProject('{"format":"sokhan","version":2}'));
const previousResult = lastResult;
await $("open-project").onchange({target:{files:[new Blob(["bad project"])]}});
assert.equal(lastResult, previousResult, "parse failure must leave the current edit intact");
globalThis.window = {confirm: () => true};
await $("open-project").onchange({target:{files:[new Blob([projectJSON])]}});
assert.equal(batch.length, 2);
assert.equal(lastResult.cues[0].line, "اصلاح");
assert.equal(recordingURL, null);
assert.equal(worker, null);
assert.equal($("relink-row").hidden, false);
assert.equal(cueAt(lastResult.cues, 0), 0);
assert.equal(cueAt(lastResult.cues, 1000), -1);
assert.equal(cueAt([], 0), -1);
mediaDuration = async file => file.seconds;
const attach = seconds => $("relink").onchange({target: {files: [{seconds, type: "video/mp4"}]}});
await attach(10);
assert.equal(recordingURL, null);
await attach(3);
assert.equal(player, videoPlayer);
assert.equal($("screen").hidden, false);
assert.equal($("waveform").hidden, true);
assert.equal(worker, null, "relinking should not run inference");
videoPlayer.currentTime = 0.2;
videoPlayer.ontimeupdate();
assert.equal($("caption").textContent, "اصلاح");
cueText.value = "ویرایش روی تصویر";
$("cue-save").onclick();
assert.equal($("caption").textContent, "ویرایش روی تصویر");
$("caption-color").value = "gold";
$("caption-color").onchange();
assert.equal($("subtitles").style.color, "#ffe27a");
assert.equal(readProject(writeProject(projectRows(), lastResult)).results[0].result.style.color, "gold");
videoPlayer.currentTime = 1;
videoPlayer.ontimeupdate();
assert.equal($("subtitles").hidden, true);
closeRecording();
assert.equal($("screen").hidden, true);
assert.equal($("caption").textContent, "");
assert.equal(videoPlayer.src, undefined);
await assert.rejects(checkBudget({size: 21 * 1024 * 1024, seconds: 30}, false));
await assert.rejects(checkBudget({size: 200, seconds: 301}, false));
await checkBudget({size: 20 * 1024 * 1024, seconds: 300}, false);
economy.checked = true;
economy.onchange();
for (let i = 0; i < 7; i++) {
  cueText.value = String(i);
  $("cue-save").onclick();
}
assert.equal(lastResult.history.length, 4);
lastAudioSeconds = 3;
openRecording(new Blob([voice]), voice);
timedLines = Array.from({length: 42}, (_, i) => ({from: i * 50, to: (i+1) * 50, line: "تست", key:"تست"}));
renderMatches();
assert.equal(hits.children.length, 30);
await playMatch(31);
assert.equal(player.currentTime, 1.55);
assert.equal(hits.children.length, 12);
closeRecording();
spawnWorker();
endRun();
assert.equal(worker, null, "the last low-memory job releases the engine");
{
  const segment = { start: 0, end: 2, text: "سلام، خوبی امروز اینجا", words: [
    {text: "سلام", start: 0.1, end: 0.4}, {text: "،", start: 0.4, end: 0.4},
    {text: "خوبي", start: 0.5, end: 0.8}, {text: "امروز", start: 0.8, end: 1.2},
    {text: "اینجا", start: 1.3, end: 1.8},
  ] };
  const build = source => captionCues([source], text => text);
  const cues = build(segment);
  const cue = cues[0];
  assert.equal(cue.words.length, 4);
  assert.equal(captionFrames(cues, false), cues);
  const portrait = captionFrames(cues, true);
  assert.deepEqual(portrait.map(frame => frame.highlight), [-1, 0, -1, 1, 2, -1, 0, -1]);
  assert.equal(portrait[1].line, "سلام، خوبی امروز");
  assert.equal(portrait[6].line, "اینجا");
  assert.equal(portrait[cueAt(portrait, 400)].highlight, -1);
  assert.equal(portrait[cueAt(portrait, 500)].highlight, 1);
  assert.equal(captionFrames([cue, {from: 800, to: 2200, line: "دیگر"}], true)[0], cue);
  for (const invalid of [null, {text: "سلام", start: null, end: 0.4},
      {text: "سلام", start: 0.1, end: 0.6}, {text: "درود", start: 0.1, end: 0.4}]) {
    const fallback = build({...segment, words: [invalid, ...segment.words.slice(1)]});
    assert.equal(fallback[0].words, undefined);
    assert.deepEqual(captionFrames(fallback, true), fallback);
  }
  const draft = {from: 0, to: 2000, text: cue.line};
  assert.equal(editCues(cues, 0, draft, 2000, "save")[0].words, cue.words);
  assert.equal(editCues(cues, 0, {...draft, to: 1900}, 2000, "save")[0].words, undefined);
  assert.equal(previewTerms(cues, parseTerms("امروز=فردا")).updated[0].words, undefined);
  const style = {...defaultStyle, layout: "portrait", color: "gold", position: "top"};
  const result = {text: cue.line, original: cues, cues, style, duration: 2000};
  const stored = JSON.parse(writeProject([{name: "clip", result}], result));
  const restore = () => readProject(JSON.stringify(stored)).results[0].result;
  assert.deepEqual(restore().cues, cues);
  assert.deepEqual(restore().style, style);
  delete stored.items[0].style.layout;
  assert.equal(restore().style.layout, "standard");
  stored.items[0].original[0].words[0].text = "دیگر";
  assert.throws(restore);
  const ass = serializeAss(cues, style);
  const slash = String.fromCharCode(92);
  assert.ok(ass.includes("PlayResX: 1080") && ass.includes("PlayResY: 1920"));
  assert.ok(ass.includes("Vazirmatn,72,&H007AE2FF") && ass.includes(",8,64,64,134,1"));
  assert.ok(ass.includes("0:00:00.10,0:00:00.40"));
  assert.ok(ass.includes("{" + slash + "1c&HE4FFA4&}سلام،{" + slash + "r}"));
  assert.equal(ass.split("Dialogue:").length - 1, portrait.length);
  const literal = serializeAss([{from: 3599998, to: 3600001, line: "{" + slash + "b1}الف"}], defaultStyle);
  assert.ok(literal.includes("1:00:00.00,1:00:00.01") && literal.includes("｛＼b1｝الف"));
  assert.equal(serializeAss([], style), "");
  const limits = {rate: 4, length: 4, gap: 80};
  assert.deepEqual(reviewCues([
    {from: 0, to: 1000, line: "می‌رَم"}, {from: 1020, to: 1520, line: "امروز"},
    {from: 1400, to: 9000, line: "الف"}, {from: 9080, to: 10080, line: "ب"},
  ], limits), [
    {index: 1, reasons: ["فاصلهٔ کوتاه", "متن بلند", "خواندن سریع", "نمایش کوتاه"]},
    {index: 2, reasons: ["هم‌پوشانی", "نمایش طولانی"]},
  ]);
}
{
  const srt = ["1", "00:00:00,100 --> 00:00:01,000", "سلام", "دنیا", "",
    "2", "00:00:01,300 --> 00:00:02,000", "خوبی؟"].join("\\r\\n");
  const cues = readSubtitles("\\uFEFF" + srt, false);
  assert.deepEqual(cues, [{from: 100, to: 1000, line: "سلام دنیا"}, {from: 1300, to: 2000, line: "خوبی؟"}]);
  assert.deepEqual(readSubtitles(serializeCaptions(cues, "srt"), false), cues);
  assert.deepEqual(readSubtitles(serializeCaptions(cues, "vtt"), true), cues);
  const vtt = "WEBVTT\\n\\nNOTE a comment\\n\\nintro\\n00:00.010 --> 00:01.900 align:start\\n<v A><b>سلام</b> &amp; &lt;ب&gt;";
  assert.deepEqual(readSubtitles(vtt, true), [{from: 10, to: 1900, line: "سلام & <ب>"}]);
  assert.throws(() => readSubtitles(vtt.replace("WEBVTT", "VTT"), true));
  assert.throws(() => readSubtitles("WEBVTT\\n00:00.000 --> 00:01.000\\nالف\\n\\n" + vtt, true));
  for (const bad of ["", srt.replace("01,000", "00,100"), srt.replace("02,000", "60,000"),
      srt.replace("00:00:02,000", "00:30:00,001"), srt.replace("01,300", "00,090"),
      srt.replace("\\r\\n\\r\\n", "\\n"), srt.replace("خوبی؟", "")]) {
    assert.throws(() => readSubtitles(bad, false));
  }
  const timed = [{from: 50, to: 350, line: "الف", words: [{from: 70, to: 300, text: "الف"}]}];
  const moved = shiftCues(timed, -50, 500);
  assert.equal(moved[0].words[0].from, 20);
  assert.equal(timed[0].words[0].from, 70);
  const recognized = {text: "یک متن", original: timed, cues: timed};
  assert.equal(resultText({...recognized, cues: moved}), resultText(recognized));
  assert.throws(() => shiftCues(cues, -101, 3000));
  assert.throws(() => shiftCues(cues, 1001, 3000));
  assert.equal(cues[0].from, 100);
  const load = text => $("open-subtitles").onchange({target: {files: [{name: "درس.SRT", size: text.length, text: async () => text}]}});
  const current = lastResult;
  await load("bad");
  assert.equal(lastResult, current);
  window.confirm = () => false;
  await load(srt);
  assert.equal(lastResult, current);
  window.confirm = () => true;
  await load(srt);
  assert.deepEqual(lastResult.cues, cues);
  assert.equal(resultText(lastResult), "سلام دنیا خوبی؟");
  assert.ok(readProject(writeProject(projectRows(), lastResult)).results[0].result.imported);
  const relink = seconds => $("relink").onchange({target: {files: [{seconds, size: 100, type: "audio/wav", arrayBuffer: async () => voice.buffer}]}});
  await relink(1.9);
  assert.equal(recordingURL, null);
  await relink(3);
  assert.equal(lastResult.duration, 3000);
  assert.equal($("trim").hidden, true);
  await $("build-wave").onclick();
  assert.equal($("trim").hidden, false);
  assert.equal(worker, null);
  const key = (key, modifiers = {}) => {
    let handled = false;
    $("cue-panel").onkeydown({key, ...modifiers, preventDefault() { handled = true; }});
    return handled;
  };
  $("trim-to").value = "1550";
  $("trim-to").oninput();
  assert.equal($("cue-to").value, "1.3");
  assert.equal(player.currentTime, 1.3);
  assert.equal(lastResult.cues[0].to, 1000);
  assert.ok(dirty);
  key("ArrowDown", {altKey: true});
  assert.equal(cueIndex.value, "0");
  assert.ok(!key("Enter", {ctrlKey: true, isComposing: true}));
  assert.ok(!key("Enter"));
  assert.ok(key("Escape"));
  assert.equal($("cue-to").value, "1");
  $("trim-from").value = "150";
  $("trim-from").oninput();
  key("Enter", {altKey: true});
  assert.equal(loopStart, 0.15);
  assert.equal(loopEnd, 1);
  key("Enter", {altKey: true});
  assert.equal(loopStart, null);
  key("Enter", {ctrlKey: true});
  assert.equal(lastResult.cues[0].from, 150);
  key("Enter", {ctrlKey: true});
  assert.equal(lastResult.history.length, 1, "unchanged saves must not consume undo history");
  assert.ok(key("ArrowDown", {altKey: true}));
  assert.equal(cueIndex.value, "1");
  $("shift-by").value = "۰٫۲";
  $("shift-direction").value = "earlier";
  $("shift-all").onclick();
  assert.equal(lastResult.history.length, 1);
  $("shift-direction").value = "later";
  $("shift-all").onclick();
  assert.deepEqual(lastResult.cues.map(cue => cue.from), [350, 1500]);
  $("cue-undo").onclick();
  assert.deepEqual(lastResult.cues.map(cue => cue.from), [150, 1300]);
  closeRecording();
  assert.equal($("trim").hidden, true);
  assert.equal($("build-wave").onclick, null);
  await relink(3);
  let readLargeFile = false;
  await rebuildWave({size: 61 * 1024 * 1024, arrayBuffer: () => { readLargeFile = true; }});
  assert.equal(readLargeFile, false);
  assert.equal($("trim").hidden, true);
  const pendingWave = $("build-wave").onclick();
  closeRecording();
  await pendingWave;
  assert.equal(currentPeaks, null);
  assert.equal($("trim").hidden, true);
}
{
  const silent = new Float32Array(50);
  silent.fill(0.2, 10, 40);
  assert.deepEqual(pauseEdges(silent, 1000, 170, 850, 0, 1000), {from: 200, to: 800});
  assert.equal(pauseEdges(silent, 1000, 170, 850, 0, 700), null);
  assert.equal(pauseEdges(new Float32Array(100), 1000, 100, 900, 0, 1000), null);
  assert.equal(pauseEdges(new Float32Array(100).fill(0.1), 1000, 100, 900, 0, 1000), null);
  const a = new Float32Array(32000);
  const b = new Float32Array(32000);
  a.fill(0.2, 0, 16000);
  b.fill(0.2, 16000);
  const votes = channelVotes(a, b, 16000);
  const cues = [{from: 0, to: 1000, line: "الف"}, {from: 1000, to: 2000, line: "ب"}];
  const speakers = channelLabels(cues, votes);
  assert.deepEqual(speakers.map(cue => cue.speaker), [1, 2]);
  assert.equal(cues[0].speaker, undefined);
  assert.equal(channelLabels([{from: 0, to: 2000}], votes)[0].speaker, undefined);
  assert.deepEqual(channelLabels(cues, channelVotes(a, a, 16000)), cues);
  assert.equal(channelLabels([{...cues[0], speaker: 2}], votes)[0].speaker, 2);
  assert.equal(labelled(speakers)[0].line, "گویندهٔ ۱: الف");
  assert.throws(() => editCues(speakers, 0, {from: 0, to: 1000, text: "الف"}, 2100, "merge"));
  assert.equal(previewTerms(speakers, parseTerms("الف=اول")).updated[0].speaker, 1);
  const terms = new Map([["کی", "X$1"]]);
  const phrases = [{line: "كي کیک", from: 0, to: 10}, {line: "کی", from: 20, to: 30}];
  assert.equal(previewTerms(phrases, terms).updated[0].line, "X$1 کیک");
  assert.deepEqual(previewTerms(phrases, terms, false, 0).updated.map(cue => cue.line), ["X$1 X$1ک", "کی"]);
  assert.throws(() => previewTerms(phrases, new Map([["کی", ""]])));
  assert.equal(reviewKey("كی، ۲۳؟"), reviewKey("کي 23"));
  assert.deepEqual(disagreements(cues, [{words: [
    {text: "الف!", start: 0.1, end: 0.3}, {text: "پ", start: 1.1, end: 1.5},
  ]}]), [{index: 1, alternative: "پ"}]);
  assert.equal(disagreements(cues, []).length, 2);
  const beforeReview = lastResult.cues;
  const originalTiny = lastResult.tiny;
  lastResult.tiny = true;
  economy.checked = false;
  openRecording(new Blob([voice]), voice);
  await $("compare-packs").onclick();
  const reviewWorker = comparison.worker;
  reviewWorker.onmessage({data: {type: "result", payload: {text: "دیگر", segments: []}}});
  assert.equal(comparison, null);
  assert.equal($("differences").children.length, beforeReview.length);
  assert.equal(lastResult.cues, beforeReview);
  await $("compare-packs").onclick();
  const stale = comparison.worker;
  $("stop-compare").onclick();
  stale.onmessage({data: {type: "result", payload: {text: "نامرتبط", segments: []}}});
  assert.equal($("differences").children.length, 0);
  closeRecording();
  lastResult.tiny = originalTiny;
  assert.deepEqual(canvasSize(1920, 1080, false), [1280, 720]);
  assert.deepEqual(canvasSize(480, 270, true), [720, 1280]);
  assert.deepEqual(wrapLines({measureText: t => ({width: t.length})}, "یک دو سه", 5), ["یک دو", "سه"]);
  const cache = new Map();
  localStorage.getItem = key => cache.get(key) ?? null;
  localStorage.setItem = (key, value) => cache.set(key, value);
  localStorage.removeItem = key => cache.delete(key);
  saveLocal();
  assert.equal(cache.size, 0);
  autosave.checked = true;
  autosave.onchange();
  assert.equal(cache.size, 1);
  $("speaker").value = "1";
  $("set-speaker").onclick();
  const snapshot = cache.get(recoveryKey);
  assert.equal(readProject(snapshot).results[0].result.cues[Number(cueIndex.value)].speaker, 1);
  assert.ok(!snapshot.includes("blob:") && !snapshot.includes("history"));
  $("look-for").value = "دنیا";
  $("replace-by").value = "ایران";
  $("whole").checked = true;
  $("check-replace").onclick();
  assert.equal(cache.get(recoveryKey), snapshot);
  assert.equal($("apply-replace").disabled, false);
  $("apply-replace").onclick();
  assert.equal(lastResult.cues[0].line, "سلام ایران");
  assert.notEqual(cache.get(recoveryKey), snapshot);
  autosave.checked = false;
  autosave.onchange();
  $("cue-undo").onclick();
  assert.equal(lastResult.cues[0].line, "سلام دنیا");
  await $("restore-local").onclick();
  assert.equal(lastResult.cues[0].line, "سلام ایران");
  autosave.checked = true;
  autosave.onchange();
  cache.set(recoveryKey, "other tab");
  saveLocal();
  assert.equal(autosave.checked, false);
  assert.equal(cache.get(recoveryKey), "other tab");
  $("erase-local").onclick();
  assert.equal(cache.size, 0);
  localStorage.setItem = () => { throw new Error("out of space"); };
  autosave.checked = true;
  autosave.onchange();
  assert.equal(autosave.checked, false);
}
{
  const track = [
    {from: 100, to: 600, line: "سلام", words: [{from: 150, to: 500, text: "سلام"}], speaker: 1},
    {from: 800, to: 1500, line: "خوبی؟", speaker: 2},
    {from: 2000, to: 2200, line: "بله"},
  ];
  const shifted = moveRange(track, 0, 1, 100, 3000);
  assert.deepEqual(shifted.map(c => c.from), [200, 900, 2000]);
  assert.equal(shifted[0].words[0].from, 250);
  assert.throws(() => moveRange(track, 0, 1, 501, 3000));
  assert.throws(() => moveRange(track, 2, 1, 20, 3000));
  const aligned = calibrate(track, 3000, 100, 2100, 200, 2400);
  assert.deepEqual(aligned.map(c => c.from), [200, 970, 2290]);
  assert.equal(aligned[0].words[0].to, 640);
  assert.throws(() => calibrate(track, 3000, 40, 40, 0, 150));
  assert.throws(() => calibrate(track, 3000, 100, 200, 10, 200));
  assert.equal(track[0].words[0].to, 500);
  const translations = track.map((cue, i) => ({...cue, line: ["Hi", "All good?", "Yes"][i]}));
  assert.throws(() => addTranslations(track, translations.slice(1)));
  assert.throws(() => addTranslations(track, [...translations].reverse()));
  const dual = addTranslations(track, translations);
  const named = labelled(dual, ["مینا", "Ali"]);
  assert.equal(named[0].line, "مینا: سلام\\nHi");
  assert.equal(named[0].words, undefined);
  assert.ok(serializeCaptions(named, "srt").includes("مینا: سلام\\nHi"));
  assert.ok(serializeCaptions(named, "vtt").includes("Ali: خوبی؟\\nAll good?"));
  assert.ok(serializeAss(named, presets.reels).includes("مینا: سلام\\\\NHi"));
  assert.equal(previewTerms(dual, parseTerms("سلام=درود")).updated[0].translation, "Hi");
  assert.throws(() => editCues(dual, 0, {from: 100, to: 600, text: "سلام دنیا", cut: 300, cursor: 4}, 3000, "split"));
  lastResult = {text: "سلام خوبی؟ بله", original: track, cues: dual, duration: 3000,
    names: ["مینا", "Ali"], style: {...defaultStyle}, history: []};
  $("zoom").value = "6";
  presentResult(0);
  assert.equal($("timeline-rows").children.length, 3);
  $("timeline-rows").children[1].onclick({shiftKey: true});
  $("range-offset").value = "۰٫۱";
  $("range-next").onclick();
  assert.deepEqual(lastResult.cues.map(c => c.from), [200, 900, 2000]);
  $("cue-undo").onclick();
  assert.equal(lastResult.cues, dual);
  $("preset").value = "reels";
  $("preset").onchange();
  assert.deepEqual(lastResult.style, presets.reels);
  $("speaker-one").value = "ندا";
  $("apply-names").onclick();
  const loaded = readProject(writeProject(projectRows(), lastResult)).results[0].result;
  assert.deepEqual(loaded.names, ["ندا", "Ali"]);
  assert.equal(loaded.cues[0].translation, "Hi");
  assert.equal(loaded.cues[0].words[0].from, 150);
  $("translation").value = "Hello";
  $("translation").oninput();
  $("cue-save").onclick();
  assert.equal(lastResult.cues[0].translation, "Hello");
  assert.equal(lastResult.cues[0].words[0].from, 150);
  $("cue-undo").onclick();
  assert.equal(lastResult.cues[0].translation, "Hi");
}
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
  createTextNode: text => ({ textContent: text }),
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
import { canvasSize, wrapLines } from "./burn.mjs";
const SAVED_BENCHMARK = ${fs.readFileSync(
  path.join(__dirname, "..", "benchmarks", "results", "browser-37-2027-01-01.json"), "utf8"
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
  .replace("./captions.js?v=3", "./captions.mjs")
  .replace("./portable.js?v=1", "./portable.mjs")
  .replace("./burn.js?v=2", "./burn.mjs")
  .replace("./studio.js?v=6", "./studio.mjs")
  .replace(/\napplyDefaultModel\(\);\s*$/, "\n");
const code = `${prelude}\n${sourceUnderTest}\n${harness}`;

// A private directory (mkdtemp, mode 0700) instead of a fixed name in the
// shared temp dir: nobody else can pre-create or swap the file we execute.
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "sokhan-demo-ui-"));
const tmp = path.join(tmpDir, "check.mjs");
try {
  fs.copyFileSync(path.join(__dirname, "captions.js"), path.join(tmpDir, "captions.mjs"));
  fs.copyFileSync(path.join(__dirname, "portable.js"), path.join(tmpDir, "portable.mjs"));
  fs.copyFileSync(path.join(__dirname, "burn.js"), path.join(tmpDir, "burn.mjs"));
  fs.copyFileSync(path.join(__dirname, "studio.js"), path.join(tmpDir, "studio.mjs"));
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
for (const file of [...Object.values(pins.files), vm.runInContext("REVIEW_PACK", tinyScope)]) {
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
  reply.payload.wasmBytes !== (1 << 20) ||
  reply.payload.windows !== 2 ||
  reply.payload.text !== "سلام، خوبی بله" ||
  JSON.stringify(reply.payload.segments) !==
    JSON.stringify([
      { start: 0.5, end: 1.4, text: "سلام، خوبی", words: [
        { start: 0.5, end: 0.9, text: "سلام" }, { start: 0.9, end: 0.9, text: "،" },
        { start: 1, end: 1.4, text: "خوبی" },
      ] },
      { start: 6, end: 6.3, text: "بله", words: [{ start: 6, end: 6.3, text: "بله" }] },
    ])
) {
  failTiny("the result: one segment per piece, joined words, the page's device name");
}
console.log("check_demo_ui: TinyASR worker OK");

async function checkOffline() {
  const assert = require("node:assert/strict");
  const base = "https://demo.example/sokhan/";
  const handlers = {};
  const store = new Map();
  const cache = {
    async addAll(requests) {
      for (const request of requests) {
        const file = new URL(request.url).pathname.slice("/sokhan/".length);
        const wasm = file.endsWith(".wasm");
        const body = wasm ? new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0]) : fs.readFileSync(path.join(__dirname, file));
        store.set(request.url, new Response(body, {headers: {"content-type": "text/javascript"}}));
      }
    },
    async match(url) { return store.get(url)?.clone(); },
  };
  const shell = vm.createContext({
    self: {
      registration: {scope: base},
      addEventListener(type, fn) { handlers[type] = fn; },
      skipWaiting() {},
    },
    URL, Request,
    caches: {open: async () => cache},
    fetch: async () => { throw new Error("offline"); },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "offline.js"), "utf8"), shell);
  let done;
  const waitUntil = task => { done = task; };
  handlers.install({waitUntil});
  await done;
  function intercept(url, mode, method = "GET") {
    let result;
    handlers.fetch({request: {url, method, mode}, respondWith(value) { result = value; }});
    return result;
  }
  assert.equal(await (await intercept(base, "navigate")).text(), indexHtml);
  const offlineUrl = base + "index.html?offline=1";
  assert.equal(await (await intercept(offlineUrl, "navigate")).text(), indexHtml);
  const scripts = [indexHtml.match(/src="(demo.js[^"]+)"/)[1],
    source.match(/"(tinyasr-worker.js[^"]+)"/)[1], source.match(/"\.\/(captions.js[^"]+)"/)[1]];
  scripts.push("portable.js?v=1", "burn.js?v=2", "studio.js?v=6", "app.webmanifest");
  for (const script of scripts) assert.ok(store.has(base + script), script);
  const manifest = await store.get(base + "app.webmanifest").clone().json();
  assert.equal(manifest.display, "standalone");
  assert.equal(new URL(manifest.start_url, base).href, base + "index.html");
  for (const icon of manifest.icons) {
    const bytes = new DataView(await store.get(base + icon.src).clone().arrayBuffer());
    assert.equal(`${bytes.getUint32(16)}x${bytes.getUint32(20)}`, icon.sizes);
  }
  assert.equal(intercept(base + "clip.wav", "cors"), undefined);
  assert.equal(intercept(base + "index.html", "navigate", "POST"), undefined);
  assert.equal(intercept("https://external.example/index.html", "navigate"), undefined);
  const moduleText = fs.readFileSync(path.join(__dirname, "portable.js")).toString("base64");
  const {assembleDesktop, offlineWorker} = await import(`data:text/javascript;base64,${moduleText}`);
  const fake = Buffer.alloc(24579, 123);
  const digest = require("node:crypto").createHash("sha256").update(fake).digest("hex");
  const info = {hub: base, files: [{name: "fixture.gz", sha256: digest}]};
  const cached = {match: name => cache.match(base + name)};
  const packed = {match: async url => url === base + "fixture.gz" ? new Response(fake) : undefined};
  const bundle = await assembleDesktop(cached, packed, info);
  const page = await bundle.text();
  assert.ok(page.includes("connect-src 'none'"));
  assert.ok(!page.includes('rel="manifest"') && !page.includes('src="demo.js'));
  const encoded = page.match(/<script type="module" src="data:text\/javascript;base64,([^"]+)"/u)[1];
  const main = Buffer.from(encoded, "base64").toString();
  assert.ok(!main.includes('from "./'));
  assert.equal(main.match(/from "data:text\/javascript;base64,/gu).length, 4);
  const payload = page.match(/id="desktop-files" type="application\/json">([^<]+)</u)[1];
  assert.deepEqual(Buffer.from(JSON.parse(payload)["fixture.gz"], "base64"), fake);
  const embeddedURL = offlineWorker({textContent: payload});
  const code = await (await fetch(embeddedURL)).text();
  URL.revokeObjectURL(embeddedURL);
  const isolated = vm.createContext({self: {}, atob});
  vm.runInContext(code, isolated);
  const embedded = vm.runInContext('unpackLocal(self.localPack["fixture.gz"])', isolated);
  assert.deepEqual(Buffer.from(embedded), fake);
  await assert.rejects(assembleDesktop(cached, {match: async () => new Response("changed")}, info));
  await assert.rejects(assembleDesktop({match: async () => undefined}, packed, info));
  console.log("check_demo_ui: portable shell, module imports and embedded worker OK");
  store.delete(base + scripts[0]);
  let version;
  handlers.message({data: "verify-shell", ports: [{postMessage(value) { version = value; }}], waitUntil});
  await done;
  assert.ok(store.has(base + scripts[0]));
  assert.equal(version, "19");

  let downloads = 0;
  tinyScope.fetch = () => { downloads++; throw new Error("network not allowed"); };
  await assert.rejects(vm.runInContext("download(TINYASR_FILES.model, () => {}, true)", tinyScope), /حافظه/);
  assert.equal(downloads, 0);
  tinyScope.caches = {open: async () => ({ match: async () => new Response("incomplete") })};
  tinyScope.crypto = require("node:crypto").webcrypto;
  await assert.rejects(vm.runInContext("verifyStoredModel()", tinyScope), /تأیید نشد/);
  console.log("check_demo_ui: offline shell, missing model and incomplete cache OK");
}

checkOffline().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
