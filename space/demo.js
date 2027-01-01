import { captionCues, serializeCaptions } from "./captions.js?v=1";

// Sokhan demo UI wiring — audio capture (mic / file / bundled sample),
// resampling to 16 kHz mono, and talking to the worker of the chosen model:
// transformers.js in worker.js, TinyASR in tinyasr-worker.js. All inference
// happens client-side.
//
// Reliability notes (this section is the fix for the "eternal processing"
// bug): audio is decoded in an AudioContext at its own rate and then
// resampled offline to 16 kHz. Forcing a 16 kHz context for
// decodeAudioData hangs Chromium on opus/webm (MediaRecorder and Telegram
// voice audio) — the symptom was a demo stuck forever at "preparing
// audio". Every stage now also has: a watchdog, an elapsed timer, per-
// window progress, a hard duration cap, and a cancel button that
// terminates the worker, so no input can ever wedge the UI again.

// Bundled samples come from the benchmark fixture (benchmarks/data/clips),
// each with its human-verified reference, so every sample run ends with its
// word error rate next to the reference text.
const SAMPLE_BASE =
  "https://raw.githubusercontent.com/Abolfazlrwm/sokhan/main/benchmarks/data/clips/";
const SAMPLES = [
  {
    id: "cv_fa_00001501_39aee6016733",
    ref: "معلومه حسابی قاطی کردی",
  },
  {
    id: "cv_fa_00007121_a8da49db59cb",
    ref: "بسیار خوب، این عالیه.",
  },
  {
    id: "cv_fa_00013597_38f0a9579a81",
    ref: "شما نگران زن و بچه این نباش.",
  },
];

// Auto-selected on WebGPU browsers: on the server's 37-clip fixture it scored
// 31.6% WER against 65.0% for small (benchmarks/HISTORY.md); it has not been
// measured against the Persian base in the browser. The Persian-tuned base is
// the CPU default. The user's manual pick is remembered, but only restored
// when the browser can still run it.
const TURBO_MODEL = "onnx-community/whisper-large-v3-turbo";
// TinyASR's Persian pack, the server's default engine, in its WebAssembly
// build (tinyasr-worker.js). Not a Hub repository id: no transformers.js
// pipeline loads it.
const TINYASR_MODEL = "tinyasr-fa";
// The Sokhan fine-tune for the browser (notebook cell 11 publishes it). It
// is NOT listed statically: the option is injected only when the Hub actually
// serves the repo, so an unpublished export can never break the picker. Once
// available it is offered alongside the measured Persian CPU default.
const FINETUNED_MODEL = "Abol0pati/whisper-small-fa-sokhan-web";
// Ask the Hub's model index, not the repo itself: a missing repo answers
// /resolve/... with 401, which every visitor's console shows as a red error,
// while the index answers 200 with an empty list. `search` is a substring
// match, so the exact id is checked below.
const FINETUNED_PROBE =
  "https://huggingface.co/api/models?author=Abol0pati&search=whisper-small-fa-sokhan-web";
const MODEL_STORE_KEY = "sokhan-model";

const SAMPLE_RATE = 16000;
const FILE_CAP_MB = 60; // pre-decode guard; protects RAM on giant uploads
const ABS_MAX_SECONDS = 1800; // hard ceiling even on WebGPU (30 min)
const DECODE_TIMEOUT_MS = 45000; // watchdog: decodeAudioData must resolve

const $ = (id) => document.getElementById(id);
const modelSel = $("model");
const modelHint = $("model-hint");
const micBtn = $("mic");
const sampleBtn = $("sample-run");
const sampleSel = $("sample");
const fileInput = $("file");
const statusEl = $("status");
const barEl = $("bar");
const barFill = barEl.firstElementChild;
const transcriptEl = $("transcript");
const metaEl = $("meta");
const refEl = $("ref");
const badgeEl = $("badge");
const cancelBtn = $("cancel");
const stampChk = $("stamp");
const copyBtn = $("copy");
const dlTxtBtn = $("dl-txt");
const dlSrtBtn = $("dl-srt");
const dlVttBtn = $("dl-vtt");
const stageEls = [...document.querySelectorAll("#stages span")];

// Subset of benchmarks/results/browser-live-37.json. Never treat a recorded
// hypothesis as a transcription, a fresh measurement or an exportable result.
const SAVED_EXAMPLES = {
  "cv_fa_00001501_39aee6016733": {
    "Xenova/whisper-small": "محضوم هصابی قاتی کرده.",
    "armantee/whisper-base-persian-onnx": "معلومه حسابی قاطی کردی."
  },
  "cv_fa_00007121_a8da49db59cb": {
    "Xenova/whisper-small": "و سیار خوبین آلیر.",
    "armantee/whisper-base-persian-onnx": "بسیار خوب این عالیه."
  },
  "cv_fa_00013597_38f0a9579a81": {
    "Xenova/whisper-small": "شوانه گرانه زنوه وچه این نا باشه.",
    "armantee/whisper-base-persian-onnx": "شما نگران زن و بچه این نباش."
  }
};

function selectedSample() {
  return SAMPLES[Number(sampleSel.value)] || SAMPLES[0];
}

function renderExample() {
  const sample = selectedSample();
  const rows = SAVED_EXAMPLES[sample.id];
  $("preview-ref").textContent = sample.ref;
  $("preview-fa").textContent = rows["armantee/whisper-base-persian-onnx"];
  $("preview-small").textContent = rows["Xenova/whisper-small"];
}

sampleSel.addEventListener("change", renderExample);
renderExample();

// Persian orthographic polish
// Deterministic port of backend/sokhan/core/fa_polish.py: repairs ZWNJ
// placement ("می کنی" / "میکنی" -> "می‌کنی", "جادههای" -> "جاده‌های",
// "کرده ایم" -> "کرده‌ایم"), split imperatives ("بی پوش" -> "بپوش"), Arabic
// look-alike code points and Latin digits. It never rewords. Both versions
// are held to backend/tests/data/fa_polish_parity.json (check_demo_ui.js).

const _ZWNJ = "\u200c";
const POLISH_ARABIC_CHARS = {
  "ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه", "\u0640": "",
  "٠": "۰", "١": "۱", "٢": "۲", "٣": "۳", "٤": "۴",
  "٥": "۵", "٦": "۶", "٧": "۷", "٨": "۸", "٩": "۹",
};

function polishChars(text) {
  let out = "";
  for (const ch of text) {
    if (ch in POLISH_ARABIC_CHARS) out += POLISH_ARABIC_CHARS[ch];
    else if (ch >= "0" && ch <= "9") out += String.fromCharCode(0x06f0 + (ch.charCodeAt(0) - 48));
    else out += ch;
  }
  return out;
}

// می/نمی verb forms Whisper writes without the ZWNJ, generated from stems
// and person endings exactly as fa_polish.py does (same lists, same
// exclusions: میدانی, میدوی, میخونه, میشی are other words too).
const POLISH_PRESENT_STEMS = [
  "کن", "شو", "گوی", "خواه", "دان", "ده", "بر", "رو", "آی", "شنو", "بین", "توان",
  "زن", "گیر", "خور", "رس", "نویس", "خوان", "گذار", "ساز", "پرس", "فهم", "کش",
  "گرد", "نشین", "پذیر", "فرست", "رسان", "شناس", "ترس", "خند", "دو", "آور", "خر",
  "فروش", "پوش", "بند", "شکن", "ریز", "سوز", "افت", "اندیش", "مان", "گذر", "خواب",
];
const POLISH_PRESENT_ENDINGS = ["م", "ی", "د", "یم", "ید", "ند"];
const POLISH_COLLOQUIAL_STEMS = [
  "گ", "د", "ر", "دون", "تون", "خون", "ش", "ذار", "کن", "زن", "گیر", "خور", "رس",
  "بین", "پرس", "فهم", "کش", "شنو", "نویس", "خواب", "پوش", "خر", "ساز", "فرست",
  "ترس", "خند", "شناس", "گرد", "بند", "ریز", "افت", "بر",
];
const POLISH_COLLOQUIAL_ENDINGS = ["م", "ی", "ه", "یم", "ین", "ن"];
const POLISH_PAST_STEMS = [
  "کرد", "شد", "گفت", "خواست", "دانست", "رفت", "آمد", "اومد", "داد", "برد", "زد",
  "گرفت", "خورد", "رسید", "نوشت", "خواند", "خوند", "توانست", "تونست", "دونست",
  "دید", "شنید", "گذاشت", "ذاشت", "ساخت", "پرسید", "فهمید", "کشید", "گشت", "نشست",
  "پذیرفت", "فرستاد", "رساند", "شناخت", "ترسید", "خندید", "دوید", "آورد", "خرید",
  "فروخت", "پوشید", "بست", "شکست", "ریخت", "سوخت", "افتاد", "ماند", "موند", "گذشت",
  "خوابید",
];
const POLISH_PAST_ENDINGS = ["م", "ی", "", "یم", "ید", "ند", "ین", "ن"];
const POLISH_COLLOQUIAL_WANT = ["خوام", "خوای", "خواد", "خوایم", "خواین", "خوان"];
// Impersonal forms without a person ending: می‌توان ("one can"), می‌بایست.
const POLISH_IMPERSONAL = ["توان", "بایست"];
const POLISH_NOT_VERBS = new Set(["میدانی", "میدوی", "میخونه", "میشی"]);

const POLISH_ZWNJ_WORDS = (() => {
  const forms = [...POLISH_COLLOQUIAL_WANT, ...POLISH_IMPERSONAL];
  const groups = [
    [POLISH_PRESENT_STEMS, POLISH_PRESENT_ENDINGS],
    [POLISH_COLLOQUIAL_STEMS, POLISH_COLLOQUIAL_ENDINGS],
    [POLISH_PAST_STEMS, POLISH_PAST_ENDINGS],
  ];
  for (const [stems, endings] of groups) {
    for (const stem of stems) for (const ending of endings) forms.push(stem + ending);
  }
  const words = new Set();
  for (const prefix of ["می", "نمی"]) {
    for (const form of forms) {
      if (!POLISH_NOT_VERBS.has(prefix + form)) words.add(prefix + form);
    }
  }
  return words;
})();

// A suffix glued to a final ه: "جادههای" -> "جاده‌های", "سادهتر" -> "ساده‌تر"
// (comparatives need a three-letter stem, so بهتر stays whole).
const POLISH_GLUED_PLURAL = /^(.+ه)(ها|های|هایی|هایم|هایت|هایش|هایمان|هایتان|هایشان)$/u;
const POLISH_GLUED_COMPARATIVE = /^(.{2,}ه)(تر|ترین)$/u;

// The imperative "ب" mis-heard as the real word "بی": "بی پوش" -> "بپوش".
const POLISH_SPLIT_IMPERATIVES = {
  "پوش": "بپوش", "بین": "ببین", "بینم": "ببینم", "بینی": "ببینی",
  "بینید": "ببینید", "بینند": "ببینند", "خواب": "بخواب", "خور": "بخور",
  "شین": "بشین", "نشین": "بنشین", "گیر": "بگیر", "گو": "بگو",
  "گوی": "بگو", "بخش": "ببخش",
};

const POLISH_PREFIXES = new Set(["می", "نمی"]);
const POLISH_SUFFIXES = new Set(["ها", "های", "هایی", "تر", "ترین"]);
// Clitics written apart after a final ه: "خسته ام" -> "خسته‌ام".
const POLISH_CLITICS = new Set(["ام", "ای", "ایم", "اید", "اند", "ی"]);
const POLISH_PUNCT_EDGES = "،؛:.!?؟…«»()\"'-–—,";
const POLISH_CLOSING_PUNCT = "،؛:.!?؟…»)";
const POLISH_LETTER = /\p{L}/u;

function polishSplitEdges(token) {
  // Mirror Python's str.strip(chars): peel edge punctuation both sides.
  let start = 0;
  let end = token.length;
  while (start < end && POLISH_PUNCT_EDGES.includes(token[start])) start++;
  while (end > start && POLISH_PUNCT_EDGES.includes(token[end - 1])) end--;
  if (start === end) return [token, "", ""];
  return [token.slice(0, start), token.slice(start, end), token.slice(end)];
}

function polishZwnjInWord(word) {
  if (word.startsWith("نمی") && word.length > 3) return "نمی" + _ZWNJ + word.slice(3);
  if (word.startsWith("می") && word.length > 2) return "می" + _ZWNJ + word.slice(2);
  return word;
}

function polishZwnjAfterFinalHeh(word) {
  const match = POLISH_GLUED_PLURAL.exec(word) || POLISH_GLUED_COMPARATIVE.exec(word);
  return match ? match[1] + _ZWNJ + match[2] : word;
}

function polishJoinsClitic(previous, token) {
  const [leading, core] = polishSplitEdges(token);
  if (leading || !POLISH_CLITICS.has(core)) return false;
  const [, previousCore, previousTrailing] = polishSplitEdges(previous);
  return (
    previousCore.length >= 3 &&
    previousCore.endsWith("ه") &&
    !previousCore.endsWith("اه") &&
    !previousTrailing
  );
}

function polishFuse(tokens, joinClitics) {
  const out = [];
  for (let i = 0; i < tokens.length; i++) {
    const tok = tokens[i];
    const [leading, core] = polishSplitEdges(tok);
    if (POLISH_PREFIXES.has(tok) && i + 1 < tokens.length) {
      out.push(tok + _ZWNJ + tokens[i + 1]);
      i++;
      continue;
    }
    if (
      out.length &&
      !leading &&
      POLISH_LETTER.test(out[out.length - 1].slice(-1)) &&
      (POLISH_SUFFIXES.has(core) || (joinClitics && polishJoinsClitic(out[out.length - 1], tok)))
    ) {
      out[out.length - 1] += _ZWNJ + tok;
      continue;
    }
    out.push(tok);
  }
  return out.join(" ");
}

function polishTokens(text, joinClitics) {
  const tokens = text.split(/\s+/).filter(Boolean);
  const fixed = [];
  for (const token of tokens) {
    const [leading, core, trailing] = polishSplitEdges(token);
    if (!core) { fixed.push(token); continue; }
    const repaired = POLISH_ZWNJ_WORDS.has(core) ? polishZwnjInWord(core) : polishZwnjAfterFinalHeh(core);
    fixed.push(leading + repaired + trailing);
  }
  const fused = polishFuse(fixed, joinClitics).split(/\s+/).filter(Boolean);
  const repaired = [];
  for (const token of fused) {
    const [leading, core, trailing] = polishSplitEdges(token);
    if (Object.hasOwn(POLISH_SPLIT_IMPERATIVES, core) && !leading && repaired.length) {
      const [previousLeading, previousCore, previousTrailing] = polishSplitEdges(repaired[repaired.length - 1]);
      if ((previousCore === "بی" || previousCore === "به") && !previousTrailing) {
        // "«بی پوش،" -> "«بپوش،": the marks around the pair survive.
        repaired[repaired.length - 1] = previousLeading + POLISH_SPLIT_IMPERATIVES[core] + trailing;
        continue;
      }
    }
    repaired.push(token);
  }
  return repaired.join(" ");
}

function polishSpacing(text) {
  text = text.split(_ZWNJ + " ").join(_ZWNJ).split(" " + _ZWNJ).join(_ZWNJ);
  let out = "";
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (POLISH_CLOSING_PUNCT.includes(ch) && out.endsWith(" ")) out = out.slice(0, -1);
    out += ch;
    const nxt = text[i + 1] || "";
    if (POLISH_CLOSING_PUNCT.includes(ch) && nxt && !POLISH_CLOSING_PUNCT.includes(nxt) && nxt !== " ") {
      // 3.5 / ۱۲٫۵ / ۱۲،۵ keep the mark glued to both digits
      const prevCh = out.length >= 2 ? out[out.length - 2] : "";
      const digitClass = /\p{Nd}/u;
      const isDecimal = (ch === "." || ch === "،") && digitClass.test(prevCh) && digitClass.test(nxt);
      if (!isDecimal) out += " ";
    }
  }
  return out;
}

function polishTranscript(text, joinClitics = true) {
  if (!text || !text.trim()) return text;
  return polishSpacing(polishTokens(polishChars(text), joinClitics)).trim();
}

function polishTranscriptParagraph(text) {
  return text.split("\n").map((line) => polishTranscript(line)).join("\n");
}

// Persian punctuation restoration
// Same rule family as backend/sokhan/core/punctuation.py (the worker
// pipeline's post-pass), ported verbatim so the browser demo shows the
// transcript in the same publishable shape the product ships: Latin
// marks become their Persian counterparts, spacing is fixed, and every
// sentence gets a terminal mark — ؟ when it reads as a question, .
// otherwise. Deterministic, no model call.

const LATIN_TO_PERSIAN = { ",": "،", "?": "؟", ";": "؛" };
const PUNCT_CHARS = "،؛:.!?؟…";
const QUESTION_WORDS = new Set([
  "آیا", "چرا", "چطور", "چطوره", "چگونه", "چقدر", "کی", "کیه", "کِی",
  "کجا", "کجاست", "کجای", "کدام", "کدوم", "چیه",
]);

// Punctuation and quote marks are stripped from token edges inside
// isQuestion's regex, so "چطوره،" and «کی؟» still count as question words.
function isQuestion(text) {
  return text
    .split(/\s+/)
    .some((token) => QUESTION_WORDS.has(token.replace(/^[،؛:.!?؟…«»()"'،]+|[،؛:.!?؟…«»()"'،]+$/g, "")));
}

function restorePunctuation(text) {
  let cleaned = text.replace(/[,?;]/g, (ch) => LATIN_TO_PERSIAN[ch] || ch).trim();
  cleaned = cleaned.replace(/\s+([،؛:.!?؟…])/g, "$1");
  cleaned = cleaned.replace(/([،؛؟!…])(?=[^\s،؛:.!?؟…])/g, "$1 ");
  cleaned = cleaned.replace(/\s{2,}/g, " ").trim();
  if (!cleaned || PUNCT_CHARS.includes(cleaned[cleaned.length - 1])) return cleaned;
  return cleaned + (isQuestion(cleaned) ? "؟" : ".");
}

function restorePunctuationParagraph(text) {
  // Apply per line so a multi-segment transcript keeps its sentence bounds.
  return text
    .split("\n")
    .map((line) => restorePunctuation(line))
    .join("\n");
}

// Model auto-pick
// Use turbo with WebGPU, Persian-tuned base otherwise. Restore a deliberate
// earlier selection when supported. The optional Sokhan checkpoint remains
// available for comparison if published.

async function gpuAvailable() {
  try {
    if (!navigator.gpu) return false;
    const adapter = await navigator.gpu.requestAdapter();
    return !!adapter;
  } catch {
    return false;
  }
}

async function finetunedOnHub() {
  try {
    const res = await fetch(FINETUNED_PROBE, { cache: "no-store" });
    if (!res.ok) return false;
    const models = await res.json();
    return Array.isArray(models) && models.some((m) => m && m.id === FINETUNED_MODEL);
  } catch {
    return false;
  }
}

async function ensureFinetunedOption() {
  const present = [...modelSel.options].some((o) => o.value === FINETUNED_MODEL);
  if (present) return true;
  if (!(await finetunedOnHub())) return false;
  const opt = document.createElement("option");
  opt.value = FINETUNED_MODEL;
  opt.textContent =
    "فاین‌تیون‌شدهٔ سخن (small-fa) — آموزش‌دیده روی فارسی، دانلود ~۲۵۰ مگابایت";
  // second slot: after the WebGPU-only turbo, before the plain models
  modelSel.insertBefore(opt, modelSel.options[1] || null);
  return true;
}

let modelChoiceRevision = 0;

async function applyDefaultModel() {
  const revision = modelChoiceRevision;
  const hasFinetuned = await ensureFinetunedOption();
  let stored = null;
  try {
    stored = localStorage.getItem(MODEL_STORE_KEY);
  } catch {
    // A browser can disallow storage for embedded Spaces. The picker still works.
  }
  const valid = [...modelSel.options].some((o) => o.value === stored);
  const gpu = await gpuAvailable();
  if (revision !== modelChoiceRevision || busy || modelSel.disabled) return;
  if (stored && valid && (stored !== TURBO_MODEL || gpu)) {
    modelSel.value = stored;
    modelHint.textContent =
      stored === TURBO_MODEL
        ? "انتخاب قبلی شما (large-v3-turbo) بازیابی شد."
        : stored === FINETUNED_MODEL
          ? "انتخاب قبلی شما (فاین‌تیون‌شدهٔ سخن) بازیابی شد."
          : "انتخاب قبلی شما بازیابی شد.";
    return;
  }
  if (gpu) {
    modelSel.value = TURBO_MODEL;
    modelHint.textContent = hasFinetuned
      ? "WebGPU شناسایی شد و large-v3-turbo انتخاب شد؛ نسخهٔ ریزتنظیم‌شدهٔ سخن و بقیهٔ مدل‌ها در فهرست هستند."
      : "WebGPU شناسایی شد و large-v3-turbo انتخاب شد؛ مدل‌های سبک‌تر در فهرست هستند.";
  } else {
    modelSel.value = "armantee/whisper-base-persian-onnx";
    modelHint.textContent = stored === TURBO_MODEL
      ? "large-v3-turbo به WebGPU نیاز دارد؛ مدل «گفتار فارسی» روی CPU انتخاب شد."
      : "مدل «گفتار فارسی» روی CPU اجرا می‌شود؛ مدل‌های دیگر هم برای مقایسه در فهرست‌اند.";
  }
}

modelSel.addEventListener("change", () => {
  modelChoiceRevision += 1;
  try {
    localStorage.setItem(MODEL_STORE_KEY, modelSel.value);
  } catch {
    // Keep this tab's choice even when it cannot be persisted.
  }
  modelHint.textContent = "";
});

// Sample WER (one clip, approximate)
// Each bundled sample carries a human-verified reference, so after it is
// transcribed we can show an honest per-run word error rate. Both sides go
// through the same polish pass, punctuation is ignored — the same
// normalization philosophy as benchmarks/benchmark_wer.py, minus jiwer.

const WER_PUNCT = /[،؛:.!?؟…«»()"'،\-–—,]/g;

function werWords(text) {
  return polishTranscript(text)
    .replace(WER_PUNCT, " ")
    .split(/\s+/)
    .filter(Boolean);
}

function wordLev(a, b) {
  // DP edit distance over word lists (both tiny: <= 30 words).
  const prev = new Array(b.length + 1);
  for (let j = 0; j <= b.length; j++) prev[j] = j;
  for (let i = 1; i <= a.length; i++) {
    let diag = prev[0];
    prev[0] = i;
    for (let j = 1; j <= b.length; j++) {
      const above = prev[j];
      prev[j] = Math.min(
        prev[j] + 1,
        prev[j - 1] + 1,
        diag + (a[i - 1] === b[j - 1] ? 0 : 1)
      );
      diag = above;
    }
  }
  return prev[b.length];
}

function sampleWer(hypText, refText) {
  const ref = werWords(refText);
  const hyp = werWords(hypText);
  if (!ref.length) return null; // an empty hypothesis is all deletions, not a missing score
  return Math.round((wordLev(ref, hyp) / ref.length) * 100);
}

// Transcript downloads (TXT / SRT / WebVTT)
function polishedCues(segments) {
  return captionCues(segments, text => restorePunctuation(polishTranscript(text)));
}

function download(filename, content, mime = "text/plain") {
  const blob = new Blob([content], { type: `${mime};charset=utf-8` });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

// Small formatting helpers

const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";
const faDigits = (s) => String(s).replace(/\d/g, (d) => FA_DIGITS[d]);

function mmss(t) {
  const s = Math.max(0, Math.floor(t));
  const m = Math.floor(s / 60);
  return `${faDigits(String(m).padStart(2, "0"))}:${faDigits(String(s % 60).padStart(2, "0"))}`;
}

const DEVICE_LABELS = { webgpu: "WebGPU", wasm: "CPU (WASM)" };

// Stage pills

function setStage(n) {
  stageEls.forEach((el, i) => {
    el.classList.toggle("active", i + 1 === n);
    el.classList.toggle("done", n > i + 1);
  });
}

// Worker plumbing

let worker = null;
let workerScript = null; // which of the two workers `worker` runs
let busy = false;
let sampleRequest = null;
let runId = 0; // generation counter: any late async callback from a
               // cancelled/stale run is dropped instead of touching the UI
let tickerHandle = null;
let baseStatus = "";
let lastAudioSeconds = 0;
let lastResult = null; // { text, segments } for the timestamp toggle
let sampleRef = null; // reference text when the run is a bundled sample

const downloads = new Map(); // file -> { loaded, total }

function onWorkerMessage(event) {
  const { type, payload } = event.data;
  if (type === "progress") {
    setStage(2);
    downloads.set(payload.file, payload);
    const loaded = [...downloads.values()].reduce((s, d) => s + d.loaded, 0);
    const total = [...downloads.values()].reduce((s, d) => s + d.total, 0);
    if (total > 0) {
      const pct = Math.round((loaded / total) * 100);
      barEl.style.display = "block";
      barFill.style.width = `${pct}%`;
      setBaseStatus(`در حال دانلود مدل … ${faDigits(pct)}٪`);
    }
  } else if (type === "device") {
    badgeEl.textContent = `روی ${DEVICE_LABELS[payload] || payload}`;
    badgeEl.style.display = "inline-block";
  } else if (type === "status" && payload === "ready") {
    setStage(3);
    barEl.style.display = "none";
    setBaseStatus("مدل آماده است — در حال پیاده‌سازی …");
  } else if (type === "status") {
    setBaseStatus(payload);
  } else if (type === "chunk-progress") {
    const { done, total, elapsed } = payload;
    const pct = Math.min(99, Math.round((done / Math.max(1, total)) * 100));
    barEl.style.display = "block";
    barFill.style.width = `${pct}%`;
    let eta = "";
    if (done >= 1 && done < total) {
      const per = elapsed / done;
      const remain = Math.round((total - done) * per);
      if (remain > 3) eta = ` — تخمین پایان: ~${faDigits(remain)} ثانیه`;
    }
    setBaseStatus(
      `در حال پیاده‌سازی — قطعهٔ ${faDigits(done)} از ${faDigits(total)} (${faDigits(pct)}٪)${eta}`
    );
  } else if (type === "result") {
    finish(payload);
  } else if (type === "error") {
    fail("خطا: " + payload);
  }
}

function wireWorker() {
  const current = worker;
  current.onmessage = (event) => {
    if (current === worker && busy) onWorkerMessage(event);
  };
  current.onerror = (e) => {
    if (current !== worker) return;
    console.error(e);
    if (busy) {
      runId += 1;
      fail("خطای worker: " + (e.message || "نامشخص"));
    }
    current.terminate();
    worker = null;
  };
}

function workerScriptFor(modelId) {
  return modelId === TINYASR_MODEL ? "tinyasr-worker.js?v=1" : "worker.js?v=7";
}

function spawnWorker(script = workerScriptFor(modelSel.value)) {
  worker = new Worker(script, { type: "module" });
  workerScript = script;
  wireWorker();
}

function setBaseStatus(text) {
  baseStatus = text;
  statusEl.textContent = text;
}

function tick() {
  const startedAt = Number(statusEl.dataset.started || 0);
  if (!startedAt) return;
  const sec = Math.round((Date.now() - startedAt) / 1000);
  if (sec >= 5) statusEl.textContent = `${baseStatus} — ${faDigits(sec)} ثانیه گذشته`;
}

function startTicker() {
  stopTicker();
  statusEl.dataset.started = String(Date.now());
  tickerHandle = setInterval(tick, 1000);
}

function stopTicker() {
  if (tickerHandle) clearInterval(tickerHandle);
  tickerHandle = null;
  delete statusEl.dataset.started;
}

function setStatus(text) {
  // One-shot status (not part of the ticking base line).
  stopTicker();
  baseStatus = text;
  statusEl.textContent = text;
}

function startWork(message) {
  // Each entry point owns its run id. Reset all results before the first await.
  busy = true;
  lock();
  downloads.clear();
  refEl.style.display = "none";
  badgeEl.style.display = "none";
  transcriptEl.textContent = "(در حال پردازش…)";
  metaEl.textContent = "";
  copyBtn.style.display = "none";
  dlTxtBtn.style.display = "none";
  dlSrtBtn.style.display = "none";
  dlVttBtn.style.display = "none";
  lastAudioSeconds = 0;
  lastResult = null;
  sampleRef = null;
  barEl.style.display = "none";
  barFill.style.width = "0%";
  cancelBtn.style.display = "inline-block";
  setBaseStatus(message);
  startTicker();
}

function endRun() {
  busy = false;
  stopTicker();
  unlock();
  cancelBtn.style.display = "none";
  barEl.style.display = "none";
}

function fail(message) {
  endRun();
  setStage(0);
  statusEl.textContent = message;
  transcriptEl.textContent = "(پردازش انجام نشد.)";
}

function finish(payload) {
  lastResult = { text: (payload.text || "").trim(), segments: payload.segments || [] };
  endRun();
  setStage(4);
  setStatus("تمام شد — می‌توانید کلیپ دیگری امتحان کنید.");
  renderTranscript();
  const device = DEVICE_LABELS[payload.device] || payload.device || "";
  metaEl.textContent =
    `زمان پردازش: ${faDigits(payload.elapsed.toFixed(1))} ثانیه` +
    (lastAudioSeconds ? ` برای ${faDigits(lastAudioSeconds.toFixed(1))} ثانیه صدا` : "") +
    (payload.windows > 1 ? ` در ${faDigits(payload.windows)} قطعه` : "") +
    (device ? ` روی ${device}` : "") +
    " — کاملاً روی دستگاه شما." +
    (lastResult.segments.some(s => s.textFirst)
      ? " حالت متن: زیرنویس یک بازه برای کل پیام دارد. برای استخراج زمان عبارت‌ها، «خط‌به‌خط با زمان» را پیش از اجرای دوباره فعال کنید."
      : lastResult.segments.some(s => s.coarse) ? " زمان‌کد دقیق تشخیص داده نشد؛ بازهٔ کل کلیپ نمایش داده می‌شود." : "");
  if (sampleRef) {
    // startWork hid the reference box while processing; bring it back so the
    // human transcript AND the per-run WER are both visible at the end.
    refEl.innerHTML = `<b>متن مرجع (انسان):</b> ${sampleRef}`;
    refEl.style.display = "block";
    const wer = sampleWer(lastResult.text, sampleRef);
    sampleRef = null;
    if (wer !== null) {
      const cls = wer <= 20 ? "var(--ok)" : wer >= 60 ? "var(--err)" : "inherit";
      refEl.innerHTML +=
        `<br>خطای واژه‌ای این اجرا روی همان کلیپ: <b style="color:${cls}">` +
        `${faDigits(wer)}٪</b> (کمتر بهتر — یک کلیپ، تقریبی)`;
    }
  }
  // Keep the empty-state message and its score visible, but never export the
  // message as if it were recognized speech. startWork already hid the actions.
  if (!lastResult.text) {
    lastResult = null;
    return;
  }
  copyBtn.style.display = "inline-block";
  if (polishedCues(lastResult.segments).length) {
    dlSrtBtn.style.display = "inline-block";
    dlVttBtn.style.display = "inline-block";
  }
  dlTxtBtn.style.display = "inline-block";
}

function renderTranscript() {
  if (!lastResult) return;
  if (stampChk.checked && lastResult.segments.length) {
    const lines = polishedCues(lastResult.segments).map(
      ({ from, to, line }) => `[${mmss(from / 1000)}–${mmss(to / 1000)}] ${line}`
    );
    if (lines.length) {
      transcriptEl.textContent = lines.join("\n");
      return;
    }
  }
  transcriptEl.textContent =
    restorePunctuationParagraph(polishTranscriptParagraph(lastResult.text)) ||
    "(متنی تشخیص داده نشد — شاید صدا کوتاه یا نویزی بود.)";
}

function lock() {
  micBtn.disabled = true;
  sampleBtn.disabled = true;
  sampleSel.disabled = true;
  fileInput.disabled = true;
  modelSel.disabled = true;
}

function unlock() {
  micBtn.disabled = false;
  sampleBtn.disabled = false;
  sampleSel.disabled = false;
  fileInput.disabled = false;
  modelSel.disabled = false;
}

// Audio -> 16 kHz mono Float32

// Check both stereo channels before the browser downmixes them. A recorder
// or adapter can put the same voice on L and R with opposite polarity. The
// usual Web Audio stereo-to-mono average then erases the voice entirely.
// Sample short blocks across the file rather than one frame at a fixed stride
// (which aliases periodic signals). Cap the work even for a long recording.
function cancelsInMono(left, right) {
  if (!left.length || left.length !== right.length) return false;
  const width = Math.min(128, left.length);
  const blocks = Math.min(256, Math.ceil(left.length / width));
  let sumL = 0, sumR = 0, sumLL = 0, sumRR = 0, sumLR = 0;
  for (let i = 0; i < blocks; i++) {
    const start = blocks === 1 ? 0 : Math.floor((left.length - width) * i / (blocks - 1));
    for (let j = start; j < start + width; j++) {
      const l = left[j], r = right[j];
      sumL += l;
      sumR += r;
      sumLL += l * l;
      sumRR += r * r;
      sumLR += l * r;
    }
  }
  // Ignore DC offsets. Only repair near-copies for which mixing would lose
  // almost all the speech energy; independent speakers keep the normal mix.
  const count = width * blocks;
  const powerL = sumLL - sumL * sumL / count;
  const powerR = sumRR - sumR * sumR / count;
  const cross = sumLR - sumL * sumR / count;
  return powerL > count * 1e-12 && powerR > count * 1e-12 &&
    cross < -0.98 * Math.sqrt(powerL * powerR) &&
    powerL + powerR + 2 * cross < 0.08 * (powerL + powerR);
}

async function decodeTo16k(arrayBuffer) {
  // Decode at the context's natural rate (never a forced 16 kHz context —
  // Chromium can hang forever on opus/webm there), then resample offline
  // to exactly 16 kHz mono. A watchdog turns a wedged decode into a
  // visible error instead of an eternal spinner.
  const decodeCtx = new AudioContext();
  let decoded;
  try {
    decoded = await Promise.race([
      decodeCtx.decodeAudioData(arrayBuffer),
      new Promise((_, reject) =>
        setTimeout(
          () => reject(new Error("زمان زیادی برای رمزگشایی صدا گذشت")),
          DECODE_TIMEOUT_MS
        )
      ),
    ]);
  } finally {
    decodeCtx.close().catch(() => {});
  }
  const frames = Math.max(1, Math.ceil(decoded.duration * SAMPLE_RATE));
  const offline = new OfflineAudioContext(1, frames, SAMPLE_RATE);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  if (decoded.numberOfChannels === 2 &&
      cancelsInMono(decoded.getChannelData(0), decoded.getChannelData(1))) {
    const split = offline.createChannelSplitter(2);
    source.connect(split);
    // Restore right-channel polarity, then average. Neither channel is
    // discarded, including passages recorded on only one side.
    for (const [channel, weight] of [[0, 0.5], [1, -0.5]]) {
      const gain = offline.createGain();
      gain.gain.value = weight;
      split.connect(gain, channel);
      gain.connect(offline.destination);
    }
  } else {
    source.connect(offline.destination);
  }
  source.start();
  const rendered = await offline.startRendering();
  // slice(): detach from the OfflineAudioContext's internal buffer so the
  // Float32Array's own buffer is transferable to the worker.
  return { audio: rendered.getChannelData(0).slice(), seconds: decoded.duration };
}

function tooLong(seconds) {
  return (
    `این صدا ${faDigits(Math.round(seconds / 60))} دقیقه است؛ دموی مرورگری برای ` +
    `کلیپ‌های تا ${faDigits(ABS_MAX_SECONDS / 60)} دقیقه طراحی شده (روی CPU سقف کمتر است). ` +
    "برای فایل‌های بلندتر، نسخهٔ سلف‌هاست را اجرا کنید: " +
    "github.com/Abolfazlrwm/sokhan/tree/main/deploy"
  );
}

async function transcribeBlob(blob, sourceLabel) {
  if (busy || recorder) return;
  const id = ++runId;
  startWork("در حال خواندن صدا …");
  setStage(1);
  try {
    const bytes = await blob.arrayBuffer();
    if (id !== runId) return;
    await transcribeRaw(bytes, sourceLabel);
  } catch (err) {
    if (id === runId) fail("خواندن صدا ناموفق بود: " + err.message);
  }
}

// Core flow without the busy guard — for callers that manage `busy`
// themselves (the sample button fetches first, then starts the pipeline).
// `ref` is the bundled sample's human reference; non-sample callers pass
// nothing and the WER line stays hidden.
async function transcribeRaw(arrayBuffer, sourceLabel, ref) {
  const id = ++runId;
  startWork(`در حال آماده‌سازی صدا (${sourceLabel}) …`);
  sampleRef = ref || null;
  setStage(1);
  try {
    const { audio, seconds } = await decodeTo16k(arrayBuffer);
    if (id !== runId) return; // cancelled while decoding
    if (seconds < 0.3) {
      endRun();
      setStage(0);
      transcriptEl.textContent = "(صدا خیلی کوتاه است.)";
      setStatus("صدا خیلی کوتاه است — حداقل ۰٫۳ ثانیه لازم است.");
      return;
    }
    lastAudioSeconds = seconds;
    if (seconds > ABS_MAX_SECONDS) {
      endRun();
      setStage(0);
      transcriptEl.textContent = "(فایل بیش از حد بلند است.)";
      setStatus(tooLong(seconds));
      return;
    }
    setStage(3); // worker will drop back to stage 2 if the model needs downloading
    setBaseStatus("در حال آماده‌سازی مدل روی این دستگاه …");
    // Transfer the buffer: the audio is not needed on this thread anymore.
    // A model of the other worker replaces the current one; the
    // transformers.js models it held are reloaded from the browser's cache.
    const script = workerScriptFor(modelSel.value);
    if (worker && workerScript !== script) {
      worker.terminate();
      worker = null;
    }
    if (!worker) spawnWorker(script);
    worker.postMessage(
      { kind: "transcribe", audio, modelId: modelSel.value, seconds, detailedTimes: stampChk.checked },
      [audio.buffer]
    );
  } catch (err) {
    console.error(err);
    if (id !== runId) return;
    fail(
      "خطا در خواندن فایل صوتی: " + err.message +
        " — اگر فایل OGG است، سافاری از آن پشتیبانی نمی‌کند؛ Chrome یا فایل MP3/WAV را امتحان کنید."
    );
  }
}

// Inputs

sampleBtn.onclick = async () => {
  if (busy || recorder) return;
  const sample = selectedSample();
  const id = ++runId;
  const request = new AbortController();
  sampleRequest = request;
  startWork("در حال دریافت کلیپ نمونه …");
  setStage(1);
  try {
    const res = await fetch(`${SAMPLE_BASE}${sample.id}.wav`, { signal: request.signal });
    if (id !== runId) return;
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const ab = await res.arrayBuffer();
    // A cancel or a new run can happen while reading the response body.
    if (id !== runId) return;
    sampleRequest = null;
    await transcribeRaw(ab, "نمونه", sample.ref);
  } catch (err) {
    if (id !== runId) return;
    fail("دریافت نمونه ناموفق بود: " + err.message);
  } finally {
    if (sampleRequest === request) sampleRequest = null;
  }
};

let recorder = null;
let recordChunks = [];

micBtn.onclick = async () => {
  if (busy) return;
  if (recorder) {
    if (recorder.state === "recording") recorder.stop();
    return;
  }
  let stream;
  lock();
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordChunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (e) => recordChunks.push(e.data);
    recorder.onstop = async () => {
      stream.getTracks().forEach((t) => t.stop());
      micBtn.textContent = "ضبط با میکروفن";
      micBtn.classList.remove("recording");
      const blob = new Blob(recordChunks, { type: recorder.mimeType });
      recorder = null;
      unlock();
      if (blob.size > FILE_CAP_MB * 1024 * 1024) {
        setStatus(`ضبط شما ${faDigits(Math.round(blob.size / 1048576))} مگابایت است؛ سقف دمو ${faDigits(FILE_CAP_MB)} مگابایت است.`);
        return;
      }
      await transcribeBlob(blob, "ضبط میکروفن");
    };
    recorder.start();
    micBtn.disabled = false;
    micBtn.textContent = "پایان ضبط";
    micBtn.classList.add("recording");
    setStatus("در حال ضبط — دکمه را دوباره بزنید تا تمام شود.");
  } catch (err) {
    stream?.getTracks().forEach((track) => track.stop());
    recorder = null;
    unlock();
    setStatus("ضبط شروع نشد: " + err.message);
  }
};

fileInput.onchange = async () => {
  const file = fileInput.files && fileInput.files[0];
  if (!file) return;
  fileInput.value = "";
  if (file.size > FILE_CAP_MB * 1024 * 1024) {
    setStatus(
      `فایل ${faDigits(Math.round(file.size / 1048576))} مگابایت است؛ سقف دمو ` +
        `${faDigits(FILE_CAP_MB)} مگابایت است — کلیپ را کوتاه‌تر کنید.`
    );
    return;
  }
  await transcribeBlob(file, "فایل");
};

// Cancel / copy / timestamp toggle

cancelBtn.onclick = () => {
  runId += 1;
  sampleRequest?.abort();
  sampleRequest = null;
  worker?.terminate();
  worker = null; // delay creating another worker until audio is ready
  endRun();
  setStage(0);
  setStatus("پردازش لغو شد. می‌توانید دوباره اجرا کنید یا فایل دیگری انتخاب کنید.");
  transcriptEl.textContent = "(لغو شد.)";
};

copyBtn.onclick = async () => {
  if (!lastResult) return;
  try {
    await navigator.clipboard.writeText(transcriptEl.textContent);
    copyBtn.textContent = "کپی شد";
    setTimeout(() => {
      copyBtn.textContent = "کپی متن";
    }, 1500);
  } catch (err) {
    setStatus("کپی ناموفق بود: " + err.message);
  }
};

stampChk.onchange = renderTranscript;

dlTxtBtn.onclick = () => {
  if (!lastResult) return;
  download("sokhan-transcript.txt", transcriptEl.textContent);
};

function exportCaptions(format) {
  if (!lastResult) return;
  const text = serializeCaptions(polishedCues(lastResult.segments), format);
  if (!text) return;
  download(`sokhan-transcript.${format}`, text, format === "vtt" ? "text/vtt" : "text/plain");
}

dlSrtBtn.onclick = () => exportCaptions("srt");
dlVttBtn.onclick = () => exportCaptions("vtt");

applyDefaultModel();
