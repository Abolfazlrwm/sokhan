import { assembleDesktop, offlineWorker } from "./portable.js?v=1";
import { burnVideo } from "./burn.js?v=2";
import { captionCues, serializeCaptions, canHighlight, captionFrames, reviewCues, serializeAss } from "./captions.js?v=3";
import {
  calibrate, moveRange, addTranslations, presets,
  disagreements, reviewKey, channelVotes, channelLabels, labelled, pauseEdges,
  termKey, milliseconds, readSubtitles, shiftCues, editCues, parseTerms, previewTerms, batchArchive,
  PROJECT_LIMIT, defaultStyle, readProject, writeProject, cueAt,
} from "./studio.js?v=6";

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

// WebGPU only, offered for comparison: on the server's 37-clip fixture it
// scored 31.6% WER (benchmarks/HISTORY.md).
const TURBO_MODEL = "onnx-community/whisper-large-v3-turbo";
// The default on every device: TinyASR's Persian pack, the server's default
// engine, in its WebAssembly build (tinyasr-worker.js). Not a Hub repository
// id: no transformers.js pipeline loads it. The user's manual pick is
// remembered, but only restored when the browser can still run it.
const TINYASR_MODEL = "tinyasr-fa";
// The Sokhan fine-tune for the browser (notebook cell 11 publishes it). It
// is NOT listed statically: the option is injected only when the Hub actually
// serves the repo, so an unpublished export can never break the picker. Once
// available it is offered next to the default.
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
const desktopFiles = globalThis.document?.getElementById("desktop-files");
const offlineOnly = Boolean(desktopFiles) || globalThis.location?.search === "?offline=1" || navigator.onLine === false;
const prepare = $("prepare");
const offlineState = $("offline-state");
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
const dlAssBtn = $("dl-ass");
const stageEls = [...document.querySelectorAll("#stages span")];

// Subset of benchmarks/results/browser-37-2027-01-01.json. Never treat a
// recorded hypothesis as a transcription, a fresh measurement or an
// exportable result.
const SAVED_EXAMPLES = {
  "cv_fa_00001501_39aee6016733": {
    "tinyasr-fa": "مردم حسابی قاطی کردی.",
    "Xenova/whisper-small": "محضوم هصابی قاتی کرده.",
    "armantee/whisper-base-persian-onnx": "معلومه حسابی قاطی کردی."
  },
  "cv_fa_00007121_a8da49db59cb": {
    "tinyasr-fa": "بسیار خوب، این عالیه.",
    "Xenova/whisper-small": "و سیار خوبین آلیر.",
    "armantee/whisper-base-persian-onnx": "بسیار خوب این عالیه."
  },
  "cv_fa_00013597_38f0a9579a81": {
    "tinyasr-fa": "شما نگران زن و بچه این نباش.",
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
  $("preview-tinyasr").textContent = rows[TINYASR_MODEL];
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
  // second slot: after the default, before the others
  modelSel.insertBefore(opt, modelSel.options[1] || null);
  return true;
}

let modelChoiceRevision = 0;

async function applyDefaultModel() {
  if (offlineOnly) {
    $("status").textContent = "برای شروع، یک فایل محلی انتخاب کنید یا صدا ضبط کنید.";
    if (desktopFiles) {
      $("standalone").hidden = $("prepare").hidden = $("install-help").hidden = true;
      $("model-hint").textContent = "نسخهٔ قابل‌حمل · مدل فارسی داخل همین فایل است.";
    }
    modelSel.value = TINYASR_MODEL;
    modelSel.disabled = sampleBtn.disabled = prepare.disabled = true;
    offlineState.textContent = "حالت آفلاین · یک فایل محلی انتخاب کنید یا صدا ضبط کنید. نمونه‌های اینترنتی و مدل‌های دیگر غیرفعال‌اند.";
    return;
  }
  const revision = modelChoiceRevision;
  const hasFinetuned = await ensureFinetunedOption();
  let stored = null;
  try {
    stored = localStorage.getItem(MODEL_STORE_KEY);
  } catch {
    // A browser can disallow storage for embedded Spaces. The picker still works.
  }
  const valid = [...modelSel.options].some((o) => o.value === stored);
  const gpu = stored === TURBO_MODEL && (await gpuAvailable());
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
  modelSel.value = TINYASR_MODEL;
  modelHint.textContent = stored === TURBO_MODEL
    ? "large-v3-turbo به WebGPU نیاز دارد؛ TinyASR انتخاب شد."
    : hasFinetuned
      ? "TinyASR، موتور پیش‌فرض سرور، روی CPU اجرا می‌شود؛ نسخهٔ ریزتنظیم‌شدهٔ سخن و مدل‌های دیگر برای مقایسه در فهرست‌اند."
      : "TinyASR، موتور پیش‌فرض سرور، روی CPU اجرا می‌شود؛ مدل‌های دیگر برای مقایسه در فهرست‌اند.";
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

// Transcript downloads
function polishedCues(segments) {
  return captionCues(segments, text => restorePunctuation(polishTranscript(text)));
}

function download(filename, content, mime = "text/plain") {
  const blob = content instanceof Blob ? content : new Blob([content], { type: `${mime};charset=utf-8` });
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

const audioPlayer = $("player");
const videoPlayer = $("video");
let player = audioPlayer;
const economy = $("economy");
const projectStatus = $("project-status");
const styleFields = { layout: $("layout"), typeface: $("typeface"), size: $("caption-size"), color: $("caption-color"), position: $("caption-position") };
let activeHit = -1;
let firstHit = 0;
let videoFrame = null;
let currentName = "سخن";

function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").setAttribute("aria-pressed", String(dark));
  $("theme").textContent = dark ? "حالت روشن" : "حالت تاریک";
  if (recordingURL) drawWave();
}

let frames = [];
let shownFrame = null;

function useStyle(style) {
  const portrait = style.layout === "portrait";
  const display = labelled(lastResult.cues, lastResult.names);
  frames = captionFrames(display, portrait);
  shownFrame = null;
  $("screen").dataset.layout = style.layout;
  const timed = display.filter(canHighlight).length;
  $("timing-note").textContent = portrait
    ? `${faDigits(timed)} از ${faDigits(lastResult.cues.length)} بخش برای برجسته‌سازی واژه‌ها آماده‌اند. حداکثر ۳ واژه با هم نمایش داده می‌شوند. بخش‌های بدون زمان معتبر، کامل و بدون تأکید می‌مانند.`
    : "نمایش جملهٔ کامل؛ رنگ، قلم و جای متن در خروجی ASS ثبت می‌شود.";
  for (const [key, field] of Object.entries(styleFields)) field.value = style[key];
  const overlay = $("subtitles");
  overlay.dataset.position = style.position;
  overlay.style.setProperty("--word-accent", style.color === "gold" ? "#a4ffe4" : "#ffe27a");
  if (recordingURL) paintSubtitle(player.currentTime);
  overlay.style.color = { white: "#fff", gold: "#ffe27a", mint: "#a4ffe4" }[style.color];
  overlay.style.fontFamily = { fa: "Vazirmatn, Tahoma, sans-serif", sans: "system-ui, sans-serif", serif: "serif" }[style.typeface];
  overlay.style.fontSize = { small: "clamp(12px,3cqw,24px)", medium: "clamp(15px,4cqw,32px)", large: "clamp(18px,5cqw,42px)" }[style.size];
}

for (const [key, field] of Object.entries(styleFields)) {
  field.onchange = () => {
    if (!lastResult) return;
    $("preset").value = "";
    lastResult.style[key] = field.value;
    useStyle(lastResult.style);
    saveLocal();
  };
}

function paintSubtitle(time) {
  if (player !== videoPlayer || !lastResult) return;
  const frame = frames[cueAt(frames, time * 1000)];
  if (shownFrame === frame) return;
  shownFrame = frame;
  const label = $("caption");
  $("subtitles").hidden = !frame;
  if (!frame || !(frame.highlight >= 0)) {
    label.textContent = frame?.line ?? "";
    return;
  }
  label.replaceChildren();
  frame.line.split(" ").forEach((word, index) => {
    if (index) label.append(document.createTextNode(" "));
    if (index === frame.highlight) {
      const mark = document.createElement("mark");
      mark.textContent = word;
      label.append(mark);
    } else label.append(document.createTextNode(word));
  });
}

function watchVideo() {
  if (player !== videoPlayer || !player.requestVideoFrameCallback || videoFrame !== null) return;
  videoFrame = videoPlayer.requestVideoFrameCallback((_, frame) => {
    videoFrame = null;
    paintSubtitle(frame.mediaTime);
    if (!videoPlayer.paused && !videoPlayer.ended) watchVideo();
  });
}
const seek = $("seek");
const find = $("find");
const hits = $("hits");
let recordingURL = null;
let timedLines = [];
let matches = [];
let selected = -1;
let loopStart = null;
let loopEnd = null;
const loopHint = $("loop-state").textContent;

function clearLoop() {
  loopStart = loopEnd = null;
  $("loop-range").hidden = true;
  $("mark-out").disabled = $("clear-loop").disabled = true;
  $("loop-state").textContent = loopHint;
}

function loopTime(seconds) {
  return `${mmss(seconds)}٫${faDigits(Math.floor(seconds * 10) % 10)}`;
}

$("mark-in").onclick = () => {
  clearLoop();
  loopStart = player.currentTime;
  $("mark-out").disabled = $("clear-loop").disabled = false;
  $("loop-state").textContent = `شروع: ${loopTime(loopStart)} · پایان بازه را روی موج انتخاب کنید.`;
};
$("mark-out").onclick = () => {
  if (loopStart === null) return;
  if (player.currentTime - loopStart < 0.5) {
    $("loop-state").textContent = "پایان را دست‌کم نیم ثانیه بعد از شروع انتخاب کنید.";
    return;
  }
  return repeatRange(loopStart, player.currentTime);
};

function repeatRange(start, end) {
  loopStart = start;
  loopEnd = end;
  const range = $("loop-range");
  range.style.left = `${100 * loopStart / lastAudioSeconds}%`;
  range.style.width = `${100 * (loopEnd - loopStart) / lastAudioSeconds}%`;
  range.hidden = false;
  $("mark-out").disabled = true;
  $("loop-state").textContent = `تکرار از ${loopTime(loopStart)} تا ${loopTime(loopEnd)}`;
  return playFrom(loopStart);
}
$("clear-loop").onclick = clearLoop;

function inspectSignal(audio, bins) {
  const peaks = new Float32Array(bins);
  const frame = SAMPLE_RATE / 10;
  let quiet = 0;
  let longest = 0;
  let loudest = 0;
  let clipped = 0;
  for (let start = 0; start < audio.length; start += frame) {
    const end = Math.min(start + frame, audio.length);
    let sum = 0;
    let squares = 0;
    for (let i = start; i < end; i++) {
      const sample = audio[i];
      const absolute = Math.abs(sample);
      const bar = Math.floor(i * bins / audio.length);
      if (absolute > peaks[bar]) peaks[bar] = absolute;
      if (absolute >= 0.999) clipped++;
      sum += sample;
      squares += sample * sample;
    }
    // Ignore DC when measuring level: a constant offset is not speech.
    const count = end - start;
    const power = Math.max(0, squares / count - (sum / count) ** 2);
    loudest = Math.max(loudest, power);
    quiet = power < 1e-6 ? quiet + count : 0;
    longest = Math.max(longest, quiet);
  }
  const warnings = [];
  if (loudest < 1e-6) warnings.push("صدا تقریباً ساکت است. ورودی میکروفن را بررسی کنید.");
  else {
    if (loudest < 1e-4) warnings.push("صدا ضعیف است. نزدیک‌تر به میکروفن صحبت کنید.");
    if (longest >= 5 * SAMPLE_RATE) warnings.push("مکث طولانی پیدا شد. بخش‌های بی‌صدا را بررسی کنید.");
  }
  if (clipped >= audio.length * 0.005) warnings.push("احتمال اشباع صدا وجود دارد. سطح ضبط را کمتر کنید.");
  return { peaks, warnings };
}

function searchKey(text) {
  return polishTranscript(text.normalize("NFKC")).toLowerCase()
    .replace(/[\u064b-\u065f\u0670\u200c\u200d]/gu, "")
    .replace(/[\s\p{P}]+/gu, " ").trim();
}

function closeRecording() {
  if (!recordingURL) return;
  clearLoop();
  if (videoFrame !== null) videoPlayer.cancelVideoFrameCallback(videoFrame);
  videoFrame = null;
  $("caption").textContent = "";
  shownFrame = null;
  $("screen").hidden = $("subtitles").hidden = true;
  player.pause();
  player.removeAttribute("src");
  player.load();
  URL.revokeObjectURL(recordingURL);
  recordingURL = null;
  currentPeaks = null;
  stereo = null;
  mediaFile = null;
  rendering?.abort();
  $("burn-panel").hidden = true;
  stopComparison();
  $("second-pass").hidden = true;
  $("channels").disabled = true;
  $("burn-status").textContent = "";
  $("speaker-note").textContent = "برای تفکیک خودکار، فایل استریو را متصل کنید و موج را بسازید.";
  $("build-wave").onclick = null;
  $("build-wave").hidden = $("trim").hidden = true;
  $("cue-loop").disabled = true;
  $("cut-peaks").getContext("2d")?.clearRect(0, 0, 1200, 144);
  $("timeline-wave").getContext("2d")?.clearRect(0, 0, 1200, 120);
  $("timeline-clock").hidden = true;
  activeHit = -1;
  $("relink-row").hidden = !lastResult;
  $("cue-play").disabled = true;
  timedLines = [];
  matches = [];
  selected = -1;
  hits.replaceChildren();
  $("peaks").getContext("2d")?.clearRect(0, 0, 1200, 120);
  $("signal").textContent = "";
  find.value = "";
  $("listen").hidden = true;
  $("lookup").hidden = true;
}

function updateClock() {
  const time = player.currentTime;
  timelineClock(time * 1000);
  seek.value = String(time);
  seek.setAttribute("aria-valuetext", mmss(time));
  $("cursor").style.left = `${Math.min(100, time * 100 / lastAudioSeconds)}%`;
  $("clock").textContent = `${mmss(time)} / ${mmss(lastAudioSeconds)}`;
  paintSubtitle(time);
  const hit = cueAt(matches, time * 1000);
  if (activeHit !== hit) {
    hits.children[activeHit - firstHit]?.removeAttribute("aria-current");
    hits.children[hit - firstHit]?.setAttribute("aria-current", "time");
    activeHit = hit;
  }
}

let currentPeaks = null;
let stereo = null;
let mediaFile = null;
function drawPeaks(canvas, from, to) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!currentPeaks) return;
  ctx.fillStyle = document.documentElement?.dataset.theme === "dark" ? "#66cfb8" : "#157f70";
  const perMs = currentPeaks.length / (lastAudioSeconds * 1000);
  const step = (to - from) * perMs / 300;
  for (let i = 0; i < 300; i++) {
    const first = from * perMs + i * step;
    const end = Math.min(currentPeaks.length, Math.ceil(first + step));
    let peak = 0;
    for (let bin = Math.floor(first); bin < end; bin++) peak = Math.max(peak, currentPeaks[bin]);
    const height = Math.max(2, Math.min(1, peak) * canvas.height);
    ctx.fillRect(i * 4, (canvas.height - height) / 2, 3, height);
  }
}

function drawWave() {
  drawPeaks($("peaks"), 0, lastAudioSeconds * 1000);
  if (visibleSpan) drawPeaks($("timeline-wave"), visibleSpan.start, visibleSpan.end);
  if (!$("trim").hidden) drawPeaks($("cut-peaks"), Number($("trim-from").min), Number($("trim-to").max));
}

function setPeaks(audio, votes) {
  stereo = votes ?? null;
  $("channels").disabled = dirty || !stereo;
  $("speaker-note").textContent = stereo ? "کانال‌ها آماده‌اند. برچسب‌ها را پس از اعمال بازبینی کنید." : "صدای تک‌کاناله یا چندکانالهٔ غیر استریو؛ گوینده را دستی انتخاب کنید.";
  const bins = Math.max(300, Math.ceil(audio.length * 50 / SAMPLE_RATE));
  const {peaks, warnings} = inspectSignal(audio, bins);
  currentPeaks = peaks;
  $("waveform").hidden = false;
  $("signal").textContent = warnings.join(" ");
  $("signal").classList.toggle("warn", warnings.length > 0);
  drawWave();
}

async function rebuildWave(blob) {
  const url = recordingURL;
  const button = $("build-wave");
  button.disabled = true;
  $("signal").textContent = "در حال ساخت موج روی دستگاه…";
  try {
    if (blob.size > FILE_CAP_MB * 1024 * 1024) {
      throw new Error(`برای ساخت موج، فایل باید حداکثر ${faDigits(FILE_CAP_MB)} مگابایت باشد.`);
    }
    if (economy.checked) await checkBudget(blob, false);
    if (recordingURL !== url) return;
    const bytes = await blob.arrayBuffer();
    if (recordingURL !== url) return;
    const {audio, seconds, votes} = await decodeTo16k(bytes);
    if (recordingURL !== url) return;
    if (Math.abs(seconds - lastAudioSeconds) > 0.1) {
      throw new Error("مدت صدای خوانده‌شده با زمان پخش رسانه یکسان نیست.");
    }
    setPeaks(audio, votes);
    button.hidden = true;
    button.onclick = null;
    refreshTrim();
    setStatus("موج صدا آماده است. مرزها را در ویرایشگر تنظیم کنید.");
  } catch (error) {
    if (recordingURL === url) $("signal").textContent = `${error.message} زمان‌ها را دستی وارد کنید یا یک فایل WAV متصل کنید.`;
  } finally {
    if (recordingURL === url) button.disabled = false;
  }
}

function isVideo(blob) {
  return blob.type?.startsWith("video/") || (!blob.type && /\.(mp4|webm|mov|m4v)$/iu.test(blob.name || ""));
}

function openRecording(blob, audio, votes) {
  mediaFile = blob;
  $("waveform").hidden = !audio;
  const button = $("build-wave");
  button.hidden = Boolean(audio);
  button.disabled = false;
  button.onclick = audio ? null : () => rebuildWave(blob);
  if (audio) setPeaks(audio, votes);
  player = isVideo(blob) ? videoPlayer : audioPlayer;
  audioPlayer.hidden = player !== audioPlayer;
  $("screen").hidden = player !== videoPlayer;
  $("relink-row").hidden = true;
  $("play-error").textContent = "";
  $("listen").hidden = false;
  seek.max = String(lastAudioSeconds);
  recordingURL = URL.createObjectURL(blob);
  player.src = recordingURL;
  updateClock();
}

function renderMatches() {
  const query = searchKey(find.value);
  matches = timedLines.filter(cue => cue.key.includes(query));
  selected = -1;
  showMatches(0);
  $("previous").disabled = $("next").disabled = !matches.length;
}

function showMatches(start) {
  firstHit = start;
  activeHit = -1;
  hits.replaceChildren();
  const end = Math.min(firstHit + (economy.checked ? 30 : 100), matches.length);
  for (let index = firstHit; index < end; index++) {
    const cue = matches[index];
    const button = document.createElement("button");
    button.dataset.index = String(index);
    const stamp = document.createElement("bdi");
    stamp.dir = "ltr";
    stamp.textContent = mmss(cue.from / 1000);
    button.append(stamp, document.createTextNode(cue.line));
    button.onclick = () => playMatch(index);
    hits.append(button);
  }
  $("matches").textContent = matches.length
    ? `بخش ${faDigits(firstHit + 1)} تا ${faDigits(end)} از ${faDigits(matches.length)} · برای پخش، یک بخش را انتخاب کنید.`
    : "بخشی پیدا نشد. عبارت کوتاه‌تری بنویسید.";
  updateClock();
}

async function playMatch(index) {
  if (!matches.length) return;
  selected = (index + matches.length) % matches.length;
  if (selected < firstHit || selected >= firstHit + hits.children.length) {
    const size = economy.checked ? 30 : 100;
    showMatches(Math.floor(selected / size) * size);
  }
  const button = hits.children[selected - firstHit];
  button.scrollIntoView({ block: "nearest" });
  clearLoop();
  return playFrom(matches[selected].from / 1000);
}

async function playFrom(seconds) {
  const url = recordingURL;
  try {
    player.currentTime = seconds;
    await player.play();
  } catch (error) {
    if (recordingURL === url && error.name !== "AbortError") {
      $("play-error").textContent = "پخش شروع نشد. دکمهٔ پخش را بزنید یا فایل WAV انتخاب کنید.";
    }
  }
}

$("clear-audio").onclick = closeRecording;
for (const media of [audioPlayer, videoPlayer]) {
  media.ontimeupdate = () => {
    if (!recordingURL || player !== media) return;
    if (loopEnd !== null && !media.paused && !media.seeking && media.currentTime >= loopEnd) {
      media.currentTime = loopStart;
    }
    updateClock();
  };
  media.onended = () => {
    if (player !== media || !recordingURL) return;
    if (loopEnd !== null) void playFrom(loopStart);
    else {
      shownFrame = null;
      $("subtitles").hidden = true;
    }
  };
  media.onseeked = () => {
    if (!recordingURL || media !== player) return;
    if (loopEnd !== null && (media.currentTime < loopStart || media.currentTime > loopEnd)) clearLoop();
    updateClock();
  };
  media.onplaying = () => {
    if (media !== player) return;
    $("play-error").textContent = "";
    watchVideo();
  };
  media.onerror = () => {
    if (recordingURL && media === player) $("play-error").textContent = "پخش این قالب پشتیبانی نمی‌شود. نسخهٔ MP4 یا WAV را امتحان کنید.";
  };
}
seek.oninput = () => {
  if (loopEnd !== null) clearLoop();
  player.currentTime = Number(seek.value);
  updateClock();
};
find.oninput = renderMatches;
find.onkeydown = event => {
  if (event.key === "Enter" && !event.isComposing) {
    event.preventDefault();
    playMatch(event.shiftKey ? (selected < 0 ? -1 : selected - 1) : selected + 1);
  }
};
$("next").onclick = () => playMatch(selected + 1);
$("previous").onclick = () => playMatch(selected < 0 ? -1 : selected - 1);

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
let lastResult = null;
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
      setBaseStatus(`در حال بارگذاری مدل … ${faDigits(pct)}٪`);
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
    current.terminate();
    worker = null;
    if (busy) {
      runId += 1;
      fail("موتور متوقف شد. فایل را دوباره امتحان کنید.");
    }
  };
}

let localWorkerURL = null;
function workerScriptFor(modelId) {
  if (desktopFiles) {
    localWorkerURL ??= offlineWorker(desktopFiles);
    return localWorkerURL;
  }
  return modelId === TINYASR_MODEL ? "tinyasr-worker.js?v=6" : "worker.js?v=7";
}

function spawnWorker(script = workerScriptFor(modelSel.value)) {
  worker = new Worker(script, { type: "module" });
  workerScript = script;
  wireWorker();
}

let preparation = null;

async function prepareShell() {
  const registration = await navigator.serviceWorker.register("./offline.js", { scope: "./" });
  const service = registration.installing || registration.waiting || registration.active;
  if (!service) throw new Error("No offline worker");
  if (service.state !== "activated") {
    await new Promise((resolve, reject) => {
      service.onstatechange = () => {
        if (service.state === "activated") resolve();
        if (service.state === "redundant") reject(new Error("Offline installation failed"));
      };
    });
  }
  const channel = new MessageChannel();
  const version = await new Promise(resolve => {
    const timeout = setTimeout(() => resolve(null), 10000);
    channel.port1.onmessage = event => {
      clearTimeout(timeout);
      resolve(event.data);
    };
    service.postMessage("verify-shell", [channel.port2]);
  });
  channel.port1.close();
  if (version !== "19") throw new Error("Incomplete offline shell");
}

prepare.onclick = async () => {
  if (busy || recorder || offlineOnly) return;
  if (window.self !== window.top || !("serviceWorker" in navigator) || !("caches" in window)) {
    offlineState.textContent = "برای ذخیره، صفحهٔ مستقل را در مرورگری با دسترسی به حافظهٔ محلی باز کنید.";
    return;
  }
  busy = true;
  lock();
  const id = ++runId;
  $("portable").hidden = $("offline-link").hidden = true;
  cancelBtn.style.display = "inline-block";
  offlineState.textContent = "در حال ذخیرهٔ برنامه و بررسی فایل‌های موتور…";
  let preparing;
  preparation = new AbortController();
  const { signal } = preparation;
  const interrupted = new Promise((_, reject) => {
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  });
  try {
    await Promise.race([prepareShell(), interrupted]);
    if (id !== runId) return;
    const script = workerScriptFor(TINYASR_MODEL);
    if (worker && workerScript !== script) {
      worker.terminate();
      worker = null;
    }
    if (!worker) spawnWorker(script);
    preparing = worker;
    const storing = new Promise((resolve, reject) => {
      preparing.onmessage = ({ data }) => {
        if (signal.aborted || id !== runId) return;
        if (data.type === "stored") resolve(data.payload);
        if (data.type === "error") reject(new Error(data.payload));
        if (data.type === "progress") {
          const { loaded, total, file } = data.payload;
          offlineState.textContent = `ذخیرهٔ ${file} · ${faDigits(Math.floor(100 * loaded / total))}٪`;
        }
      };
      preparing.onerror = () => reject(new Error("Worker failed"));
      preparing.postMessage({ kind: "prepare" });
    });
    const info = await Promise.race([storing, interrupted]);
    if (id !== runId) return;
    $("offline-link").hidden = false;
    $("portable").hidden = !info?.files;
    $("portable").onclick = async () => {
      if (busy || recorder || desktopFiles) return;
      if (!window.confirm("یک فایل محلی بزرگ‌تر از ۵۰ مگابایت از حافظهٔ همین مرورگر ساخته شود؟ متن و رسانهٔ شما در فایل قرار نمی‌گیرد.")) return;
      $("portable").disabled = true;
      offlineState.textContent = "در حال ساخت نسخهٔ قابل‌حمل از فایل‌های ذخیره‌شده…";
      try {
        const scope = new URL("./", location.href).href;
        const shell = await caches.open(`sokhan-shell:${scope}:19`);
        const packed = await caches.open(info.cache);
        const output = await assembleDesktop(shell, packed, info);
        download("sokhan-offline.html", output);
        offlineState.textContent = "فایل را در Chrome یا Edge باز و بدون اینترنت آزمایش کنید. این نسخه فقط مدل فارسی را دارد.";
      } catch (error) {
        offlineState.textContent = error.message;
      } finally {
        $("portable").disabled = false;
      }
    };
    offlineState.textContent = "نسخهٔ آفلاین آماده است. پیوند آن را نشانک‌گذاری کنید. پاک‌کردن داده‌های مرورگر این نسخه را حذف می‌کند.";
  } catch {
    if (id !== runId) return;
    offlineState.textContent = signal.aborted
      ? "آماده‌سازی متوقف شد. می‌توانید دوباره امتحان کنید."
      : "آماده‌سازی کامل نشد. اتصال و فضای آزاد مرورگر را بررسی کنید و دوباره بزنید.";
    preparing?.terminate();
    if (worker === preparing) worker = null;
  } finally {
    if (id === runId) {
      preparation = null;
      if (worker) wireWorker();
      endRun();
    }
  }
};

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

const cueIndex = $("cue-index");
const cueText = $("cue-line");
const cueStatus = $("cue-status");
const termsBox = $("terms");
const termsStatus = $("terms-status");
const termsKey = "sokhan-personal-terms";
let preview = null;
let dirty = false;

let searchPreview = null;
function clearSearchPreview() {
  searchPreview = null;
  $("apply-replace").disabled = true;
  $("replace-note").textContent = "";
}
for (const id of ["look-for", "replace-by", "whole", "only-current"]) $(id).oninput = clearSearchPreview;
$("check-replace").onclick = () => {
  clearSearchPreview();
  const note = $("replace-note");
  const query = termKey($("look-for").value.trim());
  if (!query || dirty) {
    note.textContent = dirty ? "ابتدا پیش‌نویس را ثبت یا لغو کنید." : "عبارت جست‌وجو را بنویسید.";
    return;
  }
  try {
    const terms = new Map([[query, $("replace-by").value.trim()]]);
    const selected = $("only-current").checked ? Number(cueIndex.value) : null;
    searchPreview = previewTerms(lastResult.cues, terms, $("whole").checked, selected);
    const {changes} = searchPreview;
    note.textContent = changes.length ? `${faDigits(changes.length)} بخش تغییر می‌کند.\n` + changes.map(
      item => `${faDigits(item.index + 1)} · ${item.before} ← ${item.after}`
    ).join("\n") : "تغییری پیدا نشد.";
    $("apply-replace").disabled = !changes.length;
  } catch (error) {
    note.textContent = error.message;
  }
};
$("apply-replace").onclick = () => {
  if (!searchPreview?.changes.length || dirty) return;
  commitCues(searchPreview.updated, searchPreview.changes[0].index);
  $("replace-note").textContent = "تغییرها ثبت شدند. برای لغو، «برگرداندن» را بزنید.";
};

function invalidatePreview() {
  clearSearchPreview();
  preview = null;
  $("terms-apply").disabled = true;
  termsStatus.textContent = "";
}

let comparison = null;
function stopComparison(message = "") {
  comparison?.worker?.terminate();
  comparison = null;
  $("compare-packs").disabled = false;
  $("stop-compare").hidden = true;
  $("differences").replaceChildren();
  $("compare-note").textContent = message;
}
$("stop-compare").onclick = () => stopComparison("بررسی لغو شد.");
$("compare-packs").onclick = async () => {
  if (busy || comparison || !mediaFile || !lastResult?.tiny) return;
  if (dirty) return stopComparison("ابتدا پیش‌نویس را ثبت یا لغو کنید.");
  if (rendering) return stopComparison("ابتدا ساخت ویدیو را تمام یا لغو کنید.");
  const file = mediaFile;
  if (file.size > FILE_CAP_MB * 1024 * 1024) return stopComparison("یک فایل کوتاه‌تر انتخاب کنید.");
  stopComparison("در حال خواندن فایل…");
  const job = {};
  comparison = job;
  $("compare-packs").disabled = true;
  $("stop-compare").hidden = false;
  try {
    releaseEngine();
    if (economy.checked) await checkBudget(file, false);
    if (comparison !== job) return;
    const bytes = await file.arrayBuffer();
    if (comparison !== job) return;
    const {audio} = await decodeTo16k(bytes);
    if (comparison !== job) return;
    job.worker = new Worker(workerScriptFor(TINYASR_MODEL), {type: "module"});
    job.worker.onerror = () => {
      if (comparison === job) stopComparison("مدل دوم اجرا نشد. مرورگر را به‌روزرسانی کنید.");
    };
    job.worker.onmessage = ({data}) => {
      if (comparison !== job) return;
      if (data.type === "error") return stopComparison(data.payload);
      if (data.type === "status") $("compare-note").textContent = "در حال اجرای مدل دوم…";
      if (data.type !== "result") return;
      const changes = disagreements(lastResult.cues, data.payload.segments);
      const same = reviewKey(lastResult.text) === reviewKey(data.payload.text);
      stopComparison(`متن اولیه و مدل دوم ${same ? "هم‌خوان‌اند" : "تفاوت دارند"}. ${faDigits(changes.length)} بخش از متن فعلی برای بازشنوی؛ تفاوت زمان‌بندی هم می‌تواند هشدار بسازد.`);
      for (const {index, alternative} of changes) {
        const button = document.createElement("button");
        button.textContent = `${faDigits(index + 1)} · ${lastResult.cues[index].line} ← ${alternative || "بدون واژهٔ هم‌زمان"}`;
        button.onclick = () => {
          if (dirty) return;
          $("editor").open = true;
          navigateCue(index);
          cueText.focus();
          void playFrom(lastResult.cues[index].from / 1000);
        };
        $("differences").append(button);
      }
    };
    job.worker.postMessage({kind: "review", offlineOnly, audio}, [audio.buffer]);
  } catch (error) {
    if (comparison === job) stopComparison(error.message);
  }
};

function updateReview() {
  const list = $("quality-list");
  list.replaceChildren();
  if (!lastResult?.cues.length) return;
  const limits = {};
  for (const key of ["rate", "length", "gap"]) {
    const field = $("qc-" + key);
    if (!field.value || !field.checkValidity()) {
      $("quality-count").textContent = "حد نامعتبر";
      $("quality-status").textContent = "برای هر معیار عددی در محدودهٔ مجاز وارد کنید.";
      return;
    }
    limits[key] = Number(field.value);
  }
  const issues = reviewCues(lastResult.cues, limits);
  $("quality-count").textContent = `${faDigits(issues.length)} بخش`;
  $("quality-status").textContent = issues.length
    ? "هم‌پوشانی و زمان نمایش کمتر از ۰٫۷ یا بیشتر از ۷ ثانیه هم بررسی می‌شوند."
    : "با این حدود هشداری پیدا نشد.";
  for (const {index, reasons} of issues) {
    const button = document.createElement("button");
    const cue = lastResult.cues[index];
    button.textContent = `${faDigits(index + 1)} · ${mmss(cue.from / 1000)} · ${reasons.join("، ")}`;
    button.onclick = () => {
      if (!canLeaveDraft()) return;
      $("editor").open = true;
      chooseCue(index);
      if (recordingURL) {
        clearLoop();
        player.pause();
        player.currentTime = cue.from / 1000;
      }
      cueText.focus();
    };
    list.append(button);
  }
}
for (const key of ["rate", "length", "gap"]) $("qc-" + key).oninput = updateReview;

function clearReview() {
  visibleSpan = anchorResult = null;
  $("timeline-rows").replaceChildren();
  $("translation").value = $("speaker-one").value = $("speaker-two").value = "";
  frames = [];
  shownFrame = null;
  $("quality-list").replaceChildren();
  $("replace-box").hidden = $("video-style").hidden = $("quality").hidden = true;
}

function paintTrim(from, to) {
  const start = Number($("trim-from").min);
  const span = Number($("trim-from").max) - start;
  $("trim-from").value = String(from);
  $("trim-to").value = String(to);
  $("cut-region").style.left = `${100 * (from - start) / span}%`;
  $("cut-region").style.width = `${100 * (to - from) / span}%`;
  $("trim-time").textContent = faDigits(`${(from / 1000).toFixed(3)} – ${(to / 1000).toFixed(3)}`);
}

function refreshTrim() {
  $("trim").hidden = true;
  if (!currentPeaks || !lastResult?.cues.length) return;
  let from, to;
  try {
    from = milliseconds($("cue-from").value);
    to = milliseconds($("cue-to").value);
  } catch {
    return;
  }
  if (from >= to || to > lastResult.duration) return;
  const start = Math.max(0, from - 1500);
  const end = Math.min(lastResult.duration, to + 1500);
  for (const field of [$("trim-from"), $("trim-to")]) {
    field.min = String(start);
    field.max = String(end);
  }
  $("trim").hidden = false;
  drawPeaks($("cut-peaks"), start, end);
  paintTrim(from, to);
}

function draftRange() {
  const from = milliseconds($("cue-from").value);
  const to = milliseconds($("cue-to").value);
  if (from >= to || to > lastResult.duration) throw new Error("زمان شروع و پایان بخش را بررسی کنید.");
  return {from, to};
}

for (const edge of ["from", "to"]) {
  const field = $("trim-" + edge);
  field.oninput = () => {
    const index = Number(cueIndex.value);
    const {from, to} = draftRange();
    const left = edge === "from";
    const min = left ? (lastResult.cues[index - 1]?.to ?? 0) : from + 1;
    const max = left ? to - 1 : (lastResult.cues[index + 1]?.from ?? lastResult.duration);
    if (min > max || min > Number(field.max) || max < Number(field.min)) {
      paintTrim(from, to);
      cueStatus.textContent = "مرز بخش کناری را ابتدا اصلاح کنید.";
      return;
    }
    const value = Math.min(max, Math.max(min, Number(field.value)));
    $("cue-" + edge).value = String(value / 1000);
    markDraft();
    paintTrim(left ? value : from, left ? to : value);
    clearLoop();
    player.pause();
    player.currentTime = value / 1000;
  };
}

let visibleSpan = null;
let anchorResult = null;

function timelineClock(time) {
  const cursor = $("timeline-clock");
  cursor.hidden = !recordingURL || !visibleSpan || time < visibleSpan.start || time > visibleSpan.end;
  if (!cursor.hidden) cursor.style.left = `${100 * (time - visibleSpan.start) / (visibleSpan.end - visibleSpan.start)}%`;
}

function rangeEnd() {
  const value = $("range-end").value.trim().replace(/[۰-۹٠-٩]/gu, d => String(d.charCodeAt(0) & 15));
  return /^\d+$/u.test(value) ? Number(value) - 1 : -1;
}

function drawTimeline(index) {
  const cues = lastResult?.cues;
  if (!cues?.[index]) return;
  const extent = recordingURL ? lastResult.duration : cues.reduce((max, cue) => Math.max(max, cue.to), 0);
  const span = Math.min(extent, Number($("zoom").value) * 1000 || extent);
  const middle = (cues[index].from + cues[index].to) / 2;
  const start = Math.max(0, Math.min(extent - span, middle - span / 2));
  const end = start + span;
  visibleSpan = {start, end};
  $("timeline-interval").textContent = `${loopTime(start / 1000)} – ${loopTime(end / 1000)}`;
  drawPeaks($("timeline-wave"), start, end);
  const rows = $("timeline-rows");
  rows.replaceChildren();
  const through = rangeEnd();
  cues.forEach((cue, i) => {
    if (cue.to <= start || cue.from >= end) return;
    const button = document.createElement("button");
    button.dir = "auto";
    button.textContent = `${faDigits(i + 1)} · ${cue.line}`;
    button.title = button.textContent;
    button.style.left = `${100 * (Math.max(cue.from, start) - start) / span}%`;
    button.style.width = `${100 * (Math.min(cue.to, end) - Math.max(start, cue.from)) / span}%`;
    button.style.top = i % 2 ? "111px" : "63px";
    if (i === index) button.setAttribute("aria-current", "true");
    else if (index < i && i <= through) button.classList.add("in-range");
    button.onclick = event => {
      if (dirty) return;
      if (event.shiftKey && i >= index) {
        $("range-end").value = String(i + 1);
        drawTimeline(index);
        $("range-end").focus();
      } else {
        navigateCue(i);
        cueText.focus();
      }
    };
    rows.append(button);
  });
  timelineClock(player.currentTime * 1000);
}
$("zoom").onchange = $("range-end").oninput = () => drawTimeline(Number(cueIndex.value));
for (const id of ["range-back", "range-next"]) {
  $(id).onclick = () => {
    if (dirty) return;
    try {
      const index = Number(cueIndex.value);
      const offset = milliseconds($("range-offset").value) * (id === "range-back" ? -1 : 1);
      const through = rangeEnd();
      commitCues(moveRange(lastResult.cues, index, through, offset, lastResult.duration), index);
      $("range-end").value = String(through + 1);
      drawTimeline(index);
    } catch (error) {
      cueStatus.textContent = error.message;
    }
  };
}
for (const point of ["a", "b"]) {
  $("anchor-" + point).onclick = () => {
    if (dirty) return;
    $("origin-" + point).value = $("cue-from").value;
    if (recordingURL) $("target-" + point).value = player.currentTime.toFixed(3);
  };
}
$("align-two").onclick = () => {
  if (dirty) return;
  try {
    const points = ["origin-a", "origin-b", "target-a", "target-b"].map(id => milliseconds($(id).value));
    const aligned = calibrate(lastResult.cues, lastResult.duration, ...points);
    const message = `شروع اولین بخش: ${loopTime(aligned[0].from / 1000)}، پایان آخرین بخش: ${loopTime(aligned.at(-1).to / 1000)}. زمان همهٔ بخش‌ها اصلاح شود؟`;
    if (!window.confirm(message)) return;
    anchorResult = null;
    commitCues(aligned, Number(cueIndex.value));
  } catch (error) {
    cueStatus.textContent = error.message;
  }
};
$("preset").onchange = () => {
  const preset = presets[$("preset").value];
  if (!lastResult || !preset) return;
  lastResult.style = {...preset};
  useStyle(lastResult.style);
  saveLocal();
};
$("apply-names").onclick = () => {
  const names = [$("speaker-one").value.trim(), $("speaker-two").value.trim()];
  if (names.some(name => /[<>\n\r\0]/u.test(name) || name.length > 50)) {
    cueStatus.textContent = "نام کوتاه و بدون نشانه‌های زاویه‌دار بنویسید.";
    return;
  }
  lastResult.names = names;
  useStyle(lastResult.style);
  renderTranscript();
  saveLocal();
  cueStatus.textContent = "نام‌ها برای بخش‌های برچسب‌دار ثبت شدند.";
};
$("translation-file").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (busy || !file || dirty || !lastResult) return;
  const result = lastResult;
  const original = result.cues;
  try {
    if (file.size > PROJECT_LIMIT || !/\.(srt|vtt)$/iu.test(file.name)) throw new Error("فایل SRT یا WebVTT تا ۴ مگابایت انتخاب کنید.");
    const source = await file.text();
    if (busy || lastResult !== result || result.cues !== original || dirty) return;
    const paired = addTranslations(original, readSubtitles(source, /\.vtt$/iu.test(file.name)));
    if (window.confirm(`خط دوم ${faDigits(paired.length)} بخش جایگزین شود؟`)) {
      commitCues(paired, Number(cueIndex.value));
    }
  } catch (error) {
    if (lastResult === result) cueStatus.textContent = error.message;
  }
};

function chooseCue(index) {
  clearSearchPreview();
  const cue = lastResult.cues[index];
  cueIndex.value = String(index);
  cueText.value = cue.line;
  $("translation").value = cue.translation ?? "";
  $("range-end").value = String(index + 1);
  drawTimeline(index);
  $("speaker").value = String(cue.speaker ?? 0);
  $("cue-from").value = String(cue.from / 1000);
  $("cue-to").value = String(cue.to / 1000);
  $("cue-cut").value = String(Math.floor((cue.from + cue.to) / 2) / 1000);
  $("cue-merge").disabled = index + 1 === lastResult.cues.length;
  $("cue-undo").disabled = !lastResult.history.length;
  $("cue-reset").disabled = lastResult.cues === lastResult.original;
  $("cue-play").disabled = $("cue-loop").disabled = !recordingURL;
  $("set-speaker").disabled = false;
  $("channels").disabled = !stereo;
  $("cue-prev").disabled = index === 0;
  $("cue-next").disabled = index + 1 === lastResult.cues.length;
  refreshTrim();
  cueStatus.textContent = "";
  cueIndex.disabled = false;
  dirty = false;
}

function presentResult(index = 0) {
  if (anchorResult !== lastResult.cues) {
    for (const id of ["origin-a", "origin-b", "target-a", "target-b"]) $(id).value = "";
    anchorResult = lastResult.cues;
  }
  invalidatePreview();
  $("save-project").disabled = false;
  $("relink-row").hidden = Boolean(recordingURL);
  stopComparison();
  $("burn-panel").hidden = !recordingURL || player !== videoPlayer || !lastResult.cues.length;
  $("second-pass").hidden = Boolean(desktopFiles) || !lastResult.tiny || !mediaFile || !lastResult.cues.length;
  $("replace-box").hidden = $("video-style").hidden = $("quality").hidden = !lastResult.cues.length;
  saveLocal();
  $("speaker-one").value = lastResult.names?.[0] ?? "";
  $("speaker-two").value = lastResult.names?.[1] ?? "";
  $("preset").value = "";
  useStyle(lastResult.style);
  renderTranscript();
  dlTxtBtn.style.display = copyBtn.style.display = "inline-block";
  const cues = lastResult.cues;
  $("editor").hidden = !cues.length;
  dlSrtBtn.style.display = dlVttBtn.style.display = dlAssBtn.style.display = cues.length ? "inline-block" : "none";
  if (!cues.length) return;
  cueIndex.replaceChildren();
  cues.forEach((cue, i) => {
    const option = document.createElement("option");
    option.value = String(i);
    option.textContent = `${faDigits(i + 1)} · ${mmss(cue.from / 1000)} · ${cue.line.slice(0, 55)}`;
    cueIndex.append(option);
  });
  chooseCue(Math.min(index, cues.length - 1));
  updateReview();
  if (recordingURL) {
    timedLines = cues.map(cue => ({ ...cue, key: searchKey(cue.line) }));
    $("lookup").hidden = false;
    renderMatches();
  }
}

function commitCues(cues, index) {
  lastResult.history.push({ cues: lastResult.cues, index });
  if (lastResult.history.length > (economy.checked ? 4 : 20)) lastResult.history.shift();
  lastResult.cues = cues;
  clearLoop();
  presentResult(index);
  cueStatus.textContent = "تغییر ثبت شد. خروجی‌ها را دوباره دریافت کنید.";
}

function markDraft() {
  dirty = true;
  cueIndex.disabled = true;
  $("cue-prev").disabled = $("cue-next").disabled = $("set-speaker").disabled = $("channels").disabled = true;
  $("cue-undo").disabled = $("cue-reset").disabled = true;
  invalidatePreview();
  cueStatus.textContent = "پیش از تغییر بخش، ویرایش را ثبت یا لغو کنید.";
}

cueText.oninput = $("translation").oninput = markDraft;
for (const field of [$("cue-from"), $("cue-to")]) {
  field.oninput = () => {
    markDraft();
    refreshTrim();
  };
}

$("snap").onclick = () => {
  const index = Number(cueIndex.value);
  const cues = lastResult.cues;
  const {from, to} = draftRange();
  const proposal = pauseEdges(currentPeaks, lastResult.duration, from, to,
    cues[index - 1]?.to ?? 0, cues[index + 1]?.from ?? lastResult.duration);
  if (!proposal) {
    cueStatus.textContent = "مکث مناسبی نزدیک مرزها پیدا نشد. زمان را دستی تنظیم کنید.";
    return;
  }
  $("cue-from").value = String(proposal.from / 1000);
  $("cue-to").value = String(proposal.to / 1000);
  clearLoop();
  markDraft();
  refreshTrim();
  cueStatus.textContent = "زمان پیشنهادی در پیش‌نویس است. قبل از ثبت، آن را گوش کنید.";
};
$("set-speaker").onclick = () => {
  if (dirty) return;
  const index = Number(cueIndex.value);
  const cues = lastResult.cues.slice();
  const value = Number($("speaker").value);
  if (value === (cues[index].speaker ?? 0)) return;
  cues[index] = {...cues[index]};
  if (value) cues[index].speaker = value;
  else delete cues[index].speaker;
  commitCues(cues, index);
};
$("channels").onclick = () => {
  if (dirty || !stereo) return;
  const cues = channelLabels(lastResult.cues, stereo);
  const count = cues.filter((cue, i) => cue !== lastResult.cues[i]).length;
  if (count && window.confirm(`برچسب پیشنهادی برای ${faDigits(count)} بخش ثبت شود؟`)) {
    commitCues(cues, Number(cueIndex.value));
    $("speaker-note").textContent = `${faDigits(count)} بخش برچسب گرفت. نتیجه را گوش کنید یا تغییر را برگردانید.`;
  } else if (!count) $("speaker-note").textContent = "بخش بدون برچسب با کانال غالب پیدا نشد.";
};

function navigateCue(index) {
  if (dirty || !lastResult.cues[index]) return;
  chooseCue(index);
  if (!recordingURL) return;
  clearLoop();
  player.pause();
  player.currentTime = lastResult.cues[index].from / 1000;
}

cueIndex.onchange = () => navigateCue(Number(cueIndex.value));
$("cue-prev").onclick = () => navigateCue(Number(cueIndex.value) - 1);
$("cue-next").onclick = () => navigateCue(Number(cueIndex.value) + 1);
$("cue-discard").onclick = () => {
  clearLoop();
  chooseCue(Number(cueIndex.value));
};
for (const action of ["save", "split", "merge"]) {
  $("cue-" + action).onclick = () => {
    try {
      const index = Number(cueIndex.value);
      const draft = {
        from: milliseconds($("cue-from").value),
        to: milliseconds($("cue-to").value),
        text: cueText.value, translation: $("translation").value,
        cursor: cueText.selectionStart,
        cut: action === "split" ? milliseconds($("cue-cut").value) : null,
      };
      const cues = editCues(lastResult.cues, index, draft, lastResult.duration, action);
      if (cues[index] === lastResult.cues[index]) {
        chooseCue(index);
        cueStatus.textContent = "تغییری برای ثبت وجود ندارد.";
        return;
      }
      commitCues(cues, index);
    } catch (error) {
      cueStatus.textContent = error.message;
    }
  };
}
$("cue-play").onclick = () => {
  try {
    const {from} = draftRange();
    clearLoop();
    return playFrom(from / 1000);
  } catch (error) {
    cueStatus.textContent = error.message;
  }
};
$("cue-loop").onclick = () => {
  if (!recordingURL) return;
  try {
    const {from, to} = draftRange();
    if (loopStart === from / 1000 && loopEnd === to / 1000 && !player.paused) {
      player.pause();
      clearLoop();
      return;
    }
    if (to - from < 500) throw new Error("برای تکرار، بخش باید دست‌کم نیم ثانیه باشد.");
    return repeatRange(from / 1000, to / 1000);
  } catch (error) {
    cueStatus.textContent = error.message;
  }
};
$("shift-all").onclick = () => {
  if (dirty) {
    cueStatus.textContent = "ابتدا پیش‌نویس را ثبت یا لغو کنید.";
    return;
  }
  try {
    const sign = $("shift-direction").value === "earlier" ? -1 : 1;
    const offset = sign * milliseconds($("shift-by").value);
    const cues = shiftCues(lastResult.cues, offset, lastResult.duration);
    const index = Number(cueIndex.value);
    commitCues(cues, index);
    navigateCue(index);
    cueStatus.textContent = `زمان ${faDigits(cues.length)} بخش تغییر کرد. برای لغو، «برگرداندن» را بزنید.`;
  } catch (error) {
    cueStatus.textContent = error.message;
  }
};
$("cue-panel").onkeydown = event => {
  if (busy || event.isComposing || event.defaultPrevented || event.shiftKey) return;
  const control = event.ctrlKey || event.metaKey;
  let action;
  if (control && !event.altKey && event.key === "Enter") action = "cue-save";
  if (event.altKey && !control && event.target?.tagName !== "SELECT") {
    if (event.key === "ArrowUp") action = "cue-prev";
    if (event.key === "ArrowDown") action = "cue-next";
    if (event.key === "Enter") action = "cue-loop";
  }
  if (dirty && !control && !event.altKey && event.key === "Escape") action = "cue-discard";
  if (!action || $(action).disabled) return;
  event.preventDefault();
  if (!event.repeat) $(action).onclick();
};
$("cue-undo").onclick = () => {
  if (dirty) return;
  const previous = lastResult.history.pop();
  if (!previous) return;
  lastResult.cues = previous.cues;
  clearLoop();
  presentResult(previous.index);
  cueStatus.textContent = "آخرین تغییر برگردانده شد.";
};
$("cue-reset").onclick = () => {
  if (!dirty && lastResult.cues !== lastResult.original) commitCues(lastResult.original, 0);
};

try {
  termsBox.value = localStorage.getItem(termsKey) || "";
} catch {
  // The dictionary can still be used in memory inside an embedded Space.
}
termsBox.oninput = invalidatePreview;
$("terms-preview").onclick = () => {
  invalidatePreview();
  if (!lastResult?.cues.length || dirty) {
    termsStatus.textContent = dirty ? "ابتدا ویرایش بخش را ثبت یا لغو کنید." : "ابتدا یک فایل را به متن زمان‌دار تبدیل کنید.";
    return;
  }
  try {
    preview = previewTerms(lastResult.cues, parseTerms(termsBox.value));
    termsStatus.textContent = preview.changes.map(change =>
      `بخش ${faDigits(change.index + 1)}\n${change.before}\n← ${change.after}`
    ).join("\n\n") || "موردی برای جایگزینی پیدا نشد.";
    $("terms-apply").disabled = !preview.changes.length;
  } catch (error) {
    termsStatus.textContent = error.message;
  }
};
$("terms-apply").onclick = () => {
  if (!preview?.changes.length || dirty) return;
  const count = preview.changes.length;
  commitCues(preview.updated, preview.changes[0].index);
  termsStatus.textContent = `${faDigits(count)} بخش تغییر کرد. از ویرایشگر می‌توانید تغییر را برگردانید.`;
};
$("terms-store").onclick = () => {
  invalidatePreview();
  try {
    parseTerms(termsBox.value);
    localStorage.setItem(termsKey, termsBox.value);
    termsStatus.textContent = "واژه‌نامه در همین مرورگر ذخیره شد.";
  } catch (error) {
    termsStatus.textContent = error instanceof DOMException ? "ذخیره نشد. دسترسی مرورگر به حافظه را بررسی کنید." : error.message;
  }
};
$("terms-clear").onclick = () => {
  invalidatePreview();
  termsBox.value = "";
  try {
    localStorage.removeItem(termsKey);
    termsStatus.textContent = "واژه‌نامه پاک شد. متن تغییری نکرد.";
  } catch {
    termsStatus.textContent = "حذف نسخهٔ ذخیره‌شده تأیید نشد. داده‌های سایت را بررسی کنید.";
  }
};

function resultText(result) {
  if (result.cues.some(cue => cue.speaker || cue.translation)) return labelled(result.cues, result.names).map(cue => cue.line).join("\n");
  const sameText = result.cues === result.original || (result.cues.length === result.original.length
    && result.cues.every((cue, i) => cue.line === result.original[i].line));
  if (!result.imported && sameText) return restorePunctuationParagraph(polishTranscriptParagraph(result.text));
  return result.cues.map(cue => cue.line).join(" ");
}

function startWork(message) {
  clearReview();
  invalidatePreview();
  dirty = false;
  $("editor").hidden = true;
  cueIndex.replaceChildren();
  cueText.value = "";
  closeRecording();
  // Each entry point owns its run id. Reset all results before the first await.
  busy = true;
  lock();
  downloads.clear();
  refEl.style.display = "none";
  badgeEl.style.display = "none";
  transcriptEl.removeAttribute("data-empty");
  $("relink-row").hidden = true;
  projectStatus.textContent = "";
  $("memory-stats").textContent = "";
  transcriptEl.textContent = "(در حال پردازش…)";
  metaEl.textContent = "";
  copyBtn.style.display = "none";
  dlTxtBtn.style.display = "none";
  dlSrtBtn.style.display = "none";
  dlVttBtn.style.display = dlAssBtn.style.display = "none";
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
  if (economy.checked && (!currentItem || !batch.some(item => item.file))) releaseEngine();
  busy = false;
  stopTicker();
  unlock();
  cancelBtn.style.display = "none";
  barEl.style.display = "none";
}

function fail(message) {
  closeRecording();
  endRun();
  setStage(0);
  statusEl.textContent = message;
  transcriptEl.textContent = "(پردازش انجام نشد.)";
  settleItem(message);
}

function finish(payload) {
  const segments = payload.segments || [];
  const cues = polishedCues(segments);
  lastResult = {
    text: (payload.text || "").trim(), cues, original: cues, history: [], tiny: modelSel.value === TINYASR_MODEL,
    duration: Math.round(lastAudioSeconds * 1000), style: { ...defaultStyle },
  };
  endRun();
  setStage(4);
  setStatus("تمام شد — می‌توانید کلیپ دیگری امتحان کنید.");
  if (Number.isSafeInteger(payload.wasmBytes)) {
    $("memory-stats").textContent = `حافظهٔ خطی TinyASR در پایان تبدیل: ${payload.wasmBytes.toLocaleString("fa-IR")} بایت. این عدد کل حافظهٔ مرورگر نیست.`;
  }
  const device = DEVICE_LABELS[payload.device] || payload.device || "";
  metaEl.textContent =
    `زمان پردازش: ${faDigits(payload.elapsed.toFixed(1))} ثانیه` +
    (lastAudioSeconds ? ` برای ${faDigits(lastAudioSeconds.toFixed(1))} ثانیه صدا` : "") +
    (payload.windows > 1 ? ` در ${faDigits(payload.windows)} قطعه` : "") +
    (device ? ` روی ${device}` : "") +
    " — کاملاً روی دستگاه شما." +
    (segments.some(s => s.textFirst)
      ? " حالت متن: زیرنویس یک بازه برای کل پیام دارد. برای استخراج زمان عبارت‌ها، «خط‌به‌خط با زمان» را پیش از اجرای دوباره فعال کنید."
      : segments.some(s => s.coarse) ? " زمان‌کد دقیق تشخیص داده نشد؛ بازهٔ کل کلیپ نمایش داده می‌شود." : "");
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
        `<br>خطای واژه‌ای خروجی اولیه، پیش از ویرایش: <b style="color:${cls}">` +
        `${faDigits(wer)}٪</b> (کمتر بهتر — یک کلیپ، تقریبی)`;
    }
  }
  // Keep the empty-state message and its score visible, but never export the
  // message as if it were recognized speech. startWork already hid the actions.
  if (!lastResult.text) {
    renderTranscript();
    lastResult = null;
    settleItem("گفتاری تشخیص داده نشد");
    return;
  }
  presentResult();
  settleItem("آماده", lastResult);
}

function renderTranscript() {
  if (!lastResult) return;
  if (stampChk.checked && lastResult.cues.length) {
    const lines = labelled(lastResult.cues, lastResult.names).map(
      ({ from, to, line }) => `[${mmss(from / 1000)}–${mmss(to / 1000)}] ${line}`
    );
    if (lines.length) {
      transcriptEl.textContent = lines.join("\n");
      return;
    }
  }
  transcriptEl.textContent =
    resultText(lastResult) ||
    "(متنی تشخیص داده نشد — شاید صدا کوتاه یا نویزی بود.)";
}

function lock() {
  micBtn.disabled = true;
  sampleBtn.disabled = true;
  sampleSel.disabled = true;
  fileInput.disabled = true;
  modelSel.disabled = true;
  prepare.disabled = true;
  economy.disabled = true;
  $("open-subtitles").disabled = $("open-project").disabled = $("save-project").disabled = $("relink").disabled = true;
  if (batch.length) renderBatch();
}

function unlock() {
  micBtn.disabled = false;
  sampleBtn.disabled = offlineOnly;
  sampleSel.disabled = false;
  fileInput.disabled = false;
  modelSel.disabled = offlineOnly;
  prepare.disabled = offlineOnly;
  economy.disabled = false;
  $("open-subtitles").disabled = $("open-project").disabled = $("relink").disabled = false;
  $("save-project").disabled = !lastResult && !batch.some(item => item.result);
  if (batch.length) renderBatch();
}

function releaseEngine() {
  worker?.terminate();
  worker = null;
  workerScript = null;
}

function limitHistory() {
  if (recordingURL) renderMatches();
  if (!economy.checked) return;
  if (lastResult) lastResult.history = lastResult.history.slice(-4);
  for (const item of batch) {
    if (item.result) item.result.history = item.result.history.slice(-4);
  }
  if (!busy) releaseEngine();
}

economy.onchange = limitHistory;

function mediaDuration(blob) {
  return new Promise((resolve, reject) => {
    const probe = document.createElement(isVideo(blob) ? "video" : "audio");
    const url = URL.createObjectURL(blob);
    const timer = setTimeout(() => finishProbe(null), 12000);
    function finishProbe(seconds) {
      clearTimeout(timer);
      probe.onloadedmetadata = probe.onerror = null;
      probe.removeAttribute("src");
      probe.load();
      URL.revokeObjectURL(url);
      if (Number.isFinite(seconds) && seconds > 0) resolve(seconds);
      else reject(new Error("زمان فایل خوانده نشد. قالب دیگری انتخاب کنید."));
    }
    probe.preload = "metadata";
    probe.onloadedmetadata = () => finishProbe(probe.duration);
    probe.onerror = () => finishProbe(null);
    probe.src = url;
  });
}

async function checkBudget(blob, recorded) {
  if (blob.size > 20 * 1024 * 1024) throw new Error("در حالت کم‌حافظه فایل باید حداکثر ۲۰ مگابایت باشد.");
  // MediaRecorder WebM may not carry duration metadata. Its timer caps capture.
  if (recorded) return;
  const seconds = await mediaDuration(blob);
  if (seconds > 300) throw new Error("در حالت کم‌حافظه فایل باید حداکثر ۵ دقیقه باشد.");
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
  let timeout;
  try {
    decoded = await Promise.race([
      decodeCtx.decodeAudioData(arrayBuffer),
      new Promise((_, reject) => {
        timeout = setTimeout(() => reject(new Error("زمان خواندن صدا تمام شد")), DECODE_TIMEOUT_MS);
      }),
    ]);
  } finally {
    clearTimeout(timeout);
    decodeCtx.close().catch(() => {});
  }
  if (decoded.duration > (economy.checked ? 300 : ABS_MAX_SECONDS)) {
    throw new Error(economy.checked ? "حداکثر زمان در حالت کم‌حافظه ۵ دقیقه است." : tooLong(decoded.duration));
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
  source.disconnect();
  // slice(): detach from the OfflineAudioContext's internal buffer so the
  // Float32Array's own buffer is transferable to the worker.
  const votes = decoded.numberOfChannels === 2
    ? channelVotes(decoded.getChannelData(0), decoded.getChannelData(1), decoded.sampleRate) : null;
  return { audio: rendered.getChannelData(0).slice(), seconds: decoded.duration, votes };
}

function tooLong(seconds) {
  return (
    `این صدا ${faDigits(Math.round(seconds / 60))} دقیقه است؛ دموی مرورگری برای ` +
    `کلیپ‌های تا ${faDigits(ABS_MAX_SECONDS / 60)} دقیقه طراحی شده (روی CPU سقف کمتر است). ` +
    "برای فایل‌های بلندتر، نسخهٔ سلف‌هاست را اجرا کنید: " +
    "github.com/Abolfazlrwm/sokhan/tree/main/deploy"
  );
}

async function transcribeBlob(blob, sourceLabel, recorded = false) {
  if (busy || recorder) return;
  const id = ++runId;
  currentName = blob.name || sourceLabel;
  startWork("در حال خواندن صدا …");
  setStage(1);
  try {
    if (economy.checked) {
      await checkBudget(blob, recorded);
      if (id !== runId) return;
    }
    const bytes = await blob.arrayBuffer();
    if (id !== runId) return;
    await transcribeRaw(bytes, sourceLabel, null, blob);
  } catch (err) {
    if (id === runId) fail("خواندن صدا ناموفق بود: " + err.message);
  }
}

// Core flow without the busy guard — for callers that manage `busy`
// themselves (the sample button fetches first, then starts the pipeline).
// `ref` is the bundled sample's human reference; non-sample callers pass
// nothing and the WER line stays hidden.
async function transcribeRaw(arrayBuffer, sourceLabel, ref, blob) {
  const id = ++runId;
  startWork(`در حال آماده‌سازی صدا (${sourceLabel}) …`);
  sampleRef = ref || null;
  if (ref) currentName = sourceLabel;
  setStage(1);
  try {
    const { audio, seconds, votes } = await decodeTo16k(arrayBuffer);
    if (id !== runId) return; // cancelled while decoding
    if (seconds < 0.3) {
      endRun();
      setStage(0);
      transcriptEl.textContent = "(صدا خیلی کوتاه است.)";
      setStatus("صدا خیلی کوتاه است — حداقل ۰٫۳ ثانیه لازم است.");
      settleItem("کمتر از ۰٫۳ ثانیه");
      return;
    }
    lastAudioSeconds = seconds;
    if (seconds > ABS_MAX_SECONDS) {
      endRun();
      setStage(0);
      transcriptEl.textContent = "(فایل بیش از حد بلند است.)";
      setStatus(tooLong(seconds));
      settleItem("بیش از حد طولانی");
      return;
    }
    const skipPlayback = economy.checked && currentItem && batch.some(item => item.file);
    if (!skipPlayback) openRecording(blob, audio, votes);
    setStage(3);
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
      { kind: "transcribe", audio, offlineOnly, modelId: modelSel.value, seconds, detailedTimes: stampChk.checked },
      [audio.buffer]
    );
  } catch (err) {
    console.error(err);
    if (id !== runId) return;
    const hint = isVideo(blob)
      ? "صدای ویدیو را جداگانه به متن تبدیل کنید، سپس پخش را ببندید و ویدیو را به متن وصل کنید."
      : "نسخهٔ MP3 یا WAV را امتحان کنید.";
    fail(`خطا در خواندن فایل: ${err.message} — ${hint}`);
  }
}

// Inputs

sampleBtn.onclick = async () => {
  if (busy || recorder || offlineOnly || !canLeaveDraft()) return;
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
    await transcribeRaw(ab, "نمونه", sample.ref, new Blob([ab], { type: "audio/wav" }));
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
  if (!canLeaveDraft()) return;
  closeRecording();
  let stream;
  lock();
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    recordChunks = [];
    recorder = new MediaRecorder(stream);
    let bytes = 0;
    let stopTimer;
    recorder.ondataavailable = e => {
      recordChunks.push(e.data);
      bytes += e.data.size;
      if (economy.checked && bytes >= 20 * 1024 * 1024 && recorder.state === "recording") recorder.stop();
    };
    recorder.onstop = async () => {
      clearTimeout(stopTimer);
      stream.getTracks().forEach((t) => t.stop());
      micBtn.textContent = "ضبط با میکروفن";
      micBtn.classList.remove("recording");
      const blob = new Blob(recordChunks, { type: recorder.mimeType });
      recordChunks = [];
      recorder = null;
      unlock();
      if (blob.size > FILE_CAP_MB * 1024 * 1024) {
        setStatus(`ضبط شما ${faDigits(Math.round(blob.size / 1048576))} مگابایت است؛ سقف دمو ${faDigits(FILE_CAP_MB)} مگابایت است.`);
        return;
      }
      await transcribeBlob(blob, "ضبط میکروفن", true);
    };
    if (economy.checked) {
      recorder.start(1000);
      stopTimer = setTimeout(() => {
        if (recorder?.state === "recording") recorder.stop();
      }, 299000);
    } else {
      recorder.start();
    }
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

const MAX_BATCH = 10;
let batch = [];
let currentItem = null;

function renderBatch() {
  $("queue-panel").hidden = $("batch").hidden = !batch.length;
  const completed = batch.filter(item => item.result).length;
  $("batch-title").textContent = `${faDigits(completed)} خروجی از ${faDigits(batch.length)} فایل`;
  $("batch-download").disabled = busy || !completed;
  $("batch-clear").disabled = busy;
  const list = $("batch-list");
  list.replaceChildren();
  batch.forEach(item => {
    const row = document.createElement("li");
    const name = document.createElement("bdi");
    name.textContent = item.name;
    row.append(name, document.createTextNode(` · ${item.status}`));
    if (item.result) {
      const open = document.createElement("button");
      open.className = "mini";
      open.textContent = "باز کردن متن";
      open.disabled = busy;
      if (item.result === lastResult) open.setAttribute("aria-current", "true");
      open.onclick = () => {
        if (busy || !canLeaveDraft()) return;
        if (lastResult !== item.result) closeRecording();
        lastResult = item.result;
        currentName = item.name;
        $("memory-stats").textContent = "";
        lastAudioSeconds = lastResult.duration / 1000;
        refEl.style.display = "none";
        metaEl.textContent = item.name;
        presentResult();
        renderBatch();
        transcriptEl.focus();
      };
      row.append(open);
    }
    list.append(row);
  });
}

function canLeaveDraft() {
  return !dirty || window.confirm("ویرایش ثبت‌نشده کنار گذاشته شود؟");
}

function nextBatchFile() {
  currentItem = batch.find(item => item.file) || null;
  if (!currentItem) {
    renderBatch();
    setStatus("پردازش فهرست تمام شد. وضعیت هر فایل را در فهرست ببینید.");
    return;
  }
  const file = currentItem.file;
  currentItem.file = null;
  currentItem.status = "در حال پردازش";
  void transcribeBlob(file, file.name);
}

function settleItem(status, result = null) {
  if (!currentItem) return;
  currentItem.status = status;
  currentItem.result = result;
  if (result) saveLocal();
  nextBatchFile();
}

function stopBatch() {
  if (!currentItem) return;
  for (const item of batch) {
    if (item.file || item === currentItem) {
      item.file = null;
      item.status = "لغو شد";
    }
  }
  currentItem = null;
  renderBatch();
}

function batchFiles() {
  const entries = [];
  batch.forEach(({ name, result }, i) => {
    if (!result) return;
    const stem = name.replace(/\.[^.]*$/u, "").replace(/[\\/:*?"<>|\p{C}]/gu, "_").slice(0, 50);
    const base = `${String(i + 1).padStart(2, "0")}-${stem || "sokhan"}`;
    entries.push({name: `${base}.txt`, text: resultText(result)});
    if (result.cues.length) {
      for (const format of ["srt", "vtt"]) {
        entries.push({name: `${base}.${format}`, text: serializeCaptions(labelled(result.cues, result.names), format)});
      }
      entries.push({name: `${base}.ass`, text: serializeAss(labelled(result.cues, result.names), result.style)});
    }
  });
  return entries;
}

$("batch-download").onclick = () => {
  if (!canExport()) return;
  const entries = batchFiles();
  if (!busy && entries.length) download("sokhan.zip", batchArchive(entries));
};
$("batch-clear").onclick = () => {
  if (busy || !window.confirm("فهرست و متن‌های آن از این صفحه پاک شوند؟")) return;
  if (lastResult && batch.some(item => item.result === lastResult)) {
    closeRecording();
    clearReview();
    invalidatePreview();
    lastResult = null;
    dirty = false;
    cueIndex.replaceChildren();
    cueText.value = "";
    $("editor").hidden = true;
    for (const button of [copyBtn, dlTxtBtn, dlSrtBtn, dlVttBtn, dlAssBtn]) button.style.display = "none";
    transcriptEl.setAttribute("data-empty", "");
    transcriptEl.textContent = "متن پس از رونویسی اینجا نمایش داده می‌شود.";
    metaEl.textContent = "";
    setStage(0);
  }
  batch = [];
  $("save-project").disabled = !lastResult;
  $("relink-row").hidden = !lastResult || Boolean(recordingURL);
  renderBatch();
  setStatus("فهرست پاک شد.");
};

fileInput.onchange = async () => {
  const files = Array.from(fileInput.files || []);
  fileInput.value = "";
  if (!files.length || busy || recorder) return;
  if (files.length > MAX_BATCH) {
    setStatus("در هر نوبت حداکثر ۱۰ فایل انتخاب کنید.");
    return;
  }
  if (!canLeaveDraft()) return;
  if (files.length > 1) {
    if (batch.length && !window.confirm("فهرست قبلی با فایل‌های جدید جایگزین شود؟")) return;
    if (files.every(file => file.size > FILE_CAP_MB * 1024 * 1024)) {
      setStatus("همهٔ فایل‌ها بزرگ‌تر از سقف ۶۰ مگابایت هستند. فایل‌های کوچک‌تری انتخاب کنید.");
      return;
    }
    batch = files.map(file => {
      const large = file.size > FILE_CAP_MB * 1024 * 1024;
      return { name: file.name, file: large ? null : file, status: large ? "بیش از ۶۰ مگابایت" : "در صف" };
    });
    nextBatchFile();
    return;
  }
  const [file] = files;
  if (file.size > FILE_CAP_MB * 1024 * 1024) {
    setStatus(`حجم فایل بیشتر از ${faDigits(FILE_CAP_MB)} مگابایت است. فایل کوچک‌تری انتخاب کنید.`);
    return;
  }
  await transcribeBlob(file, "فایل");
};

// Cancel / copy / timestamp toggle

cancelBtn.onclick = () => {
  if (preparation) {
    preparation.abort();
    return;
  }
  closeRecording();
  runId += 1;
  sampleRequest?.abort();
  sampleRequest = null;
  worker?.terminate();
  worker = null; // delay creating another worker until audio is ready
  endRun();
  setStage(0);
  setStatus("پردازش لغو شد. می‌توانید دوباره اجرا کنید یا فایل دیگری انتخاب کنید.");
  transcriptEl.textContent = "(لغو شد.)";
  stopBatch();
};

copyBtn.onclick = async () => {
  if (!lastResult || !canExport()) return;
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

function canExport() {
  if (dirty) setStatus("پیش از دریافت یا کپی، ویرایش بخش را ثبت یا لغو کنید.");
  return !dirty;
}

dlTxtBtn.onclick = () => {
  if (!lastResult || !canExport()) return;
  download("sokhan-transcript.txt", transcriptEl.textContent);
};

function exportCaptions(format) {
  if (!lastResult || !canExport()) return;
  const text = serializeCaptions(labelled(lastResult.cues, lastResult.names), format);
  if (!text) return;
  download(`sokhan-transcript.${format}`, text, format === "vtt" ? "text/vtt" : "text/plain");
}

dlSrtBtn.onclick = () => exportCaptions("srt");
dlVttBtn.onclick = () => exportCaptions("vtt");
dlAssBtn.onclick = () => {
  if (lastResult?.cues.length && canExport()) {
    download("sokhan-transcript.ass", serializeAss(labelled(lastResult.cues, lastResult.names), lastResult.style));
  }
};

let rendering = null;
$("burn-cancel").onclick = () => rendering?.abort();
$("burn-start").onclick = async () => {
  if (rendering || busy || player !== videoPlayer || !recordingURL || !canExport()) return;
  const status = $("burn-status");
  if (comparison) {
    status.textContent = "ابتدا بازشنوی مدل دوم را تمام یا لغو کنید.";
    return;
  }
  if (economy.checked || lastAudioSeconds > 180) {
    status.textContent = "برای ضبط، حالت کم‌حافظه را خاموش و ویدیوی حداکثر ۳ دقیقه‌ای انتخاب کنید.";
    return;
  }
  const task = new AbortController();
  rendering = task;
  const url = recordingURL;
  const timeline = frames;
  const style = {...lastResult.style};
  player.pause();
  clearLoop();
  $("burn-start").disabled = true;
  $("burn-cancel").hidden = false;
  status.textContent = "در حال آماده‌سازی تصویر…";
  try {
    const output = await burnVideo(url, style, seconds => timeline[cueAt(timeline, seconds * 1000)],
      task.signal, (now, duration) => {
        const message = `ضبط روی دستگاه: ${faDigits(Math.floor(now * 100 / duration))}٪`;
        if (status.textContent !== message) status.textContent = message;
      });
    if (url === recordingURL && !task.signal.aborted) {
      download("sokhan-captioned.webm", output);
      status.textContent = "دریافت ویدیو درخواست شد. صدا و زمان زیرنویس را بازبینی کنید.";
    }
  } catch (error) {
    status.textContent = url === recordingURL ? error.message : "";
  } finally {
    rendering = null;
    $("burn-start").disabled = false;
    $("burn-cancel").hidden = true;
  }
};

function projectRows() {
  const completed = batch.filter(item => item.result);
  if (!lastResult || completed.some(item => item.result === lastResult)) return completed;
  return [{name: currentName, result: lastResult}];
}

const recoveryKey = "sokhan-recovery-v1";
const autosave = $("autosave");
const recoveryNote = $("recovery-note");
let previousSnapshot = null;
autosave.checked = false;

function saveLocal() {
  if (!autosave.checked || !lastResult || (currentItem && !currentItem.result)) return;
  try {
    if (localStorage.getItem(recoveryKey) !== previousSnapshot) {
      previousSnapshot = null;
      autosave.checked = false;
      recoveryNote.textContent = "نسخهٔ محلی در صفحه‌ای دیگر تغییر کرده است. ذخیرهٔ خودکار متوقف شد.";
      return;
    }
    const source = writeProject(projectRows(), lastResult);
    if (source !== previousSnapshot) localStorage.setItem(recoveryKey, source);
    previousSnapshot = source;
    recoveryNote.textContent = "آخرین تغییرهای ثبت‌شده در این مرورگر ذخیره شدند.";
  } catch {
    autosave.checked = false;
    recoveryNote.textContent = "ذخیرهٔ محلی ممکن نشد. پروژه را با دکمهٔ ذخیرهٔ پروژه دریافت کنید.";
  }
}

autosave.onchange = () => {
  if (!autosave.checked) {
    previousSnapshot = null;
    recoveryNote.textContent = "ذخیره متوقف شد. برای پاک‌کردن نسخهٔ موجود، حذف را بزنید.";
    return;
  }
  try {
    previousSnapshot = localStorage.getItem(recoveryKey);
    if (previousSnapshot && !window.confirm("آخرین پروژه جای نسخهٔ محلی قبلی را بگیرد؟")) {
      autosave.checked = false;
      previousSnapshot = null;
      return;
    }
    recoveryNote.textContent = "پس از ثبت نتیجه، یک نسخهٔ محلی نگه داشته می‌شود.";
    saveLocal();
  } catch {
    autosave.checked = false;
    recoveryNote.textContent = "مرورگر اجازهٔ ذخیرهٔ محلی نمی‌دهد.";
  }
};
$("restore-local").onclick = async () => {
  if (busy || recorder) return;
  try {
    const source = localStorage.getItem(recoveryKey);
    if (!source) {
      recoveryNote.textContent = "نسخه‌ای در این مرورگر پیدا نشد.";
      return;
    }
    await openDocument(new Blob([source]), false);
  } catch {
    recoveryNote.textContent = "نسخهٔ مرورگر خوانده نشد. فایل پروژه را باز کنید.";
  }
};
$("erase-local").onclick = () => {
  if (!window.confirm("نسخهٔ ذخیره‌شده در این مرورگر پاک شود؟")) return;
  autosave.checked = false;
  previousSnapshot = null;
  try {
    localStorage.removeItem(recoveryKey);
    recoveryNote.textContent = "نسخهٔ محلی پاک شد. ذخیرهٔ خودکار خاموش است.";
  } catch {
    recoveryNote.textContent = "مرورگر اجازهٔ حذف نداد. داده‌های این سایت را از تنظیمات مرورگر پاک کنید.";
  }
};

$("save-project").onclick = () => {
  if (busy || !canExport()) return;
  const rows = projectRows();
  if (!rows.length) return;
  try {
    const source = writeProject(rows, lastResult);
    download("sokhan-project.json", source, "application/json");
    projectStatus.textContent = `دریافت پروژه با ${faDigits(rows.length)} متن درخواست شد. فایل شامل متن اولیه و ویرایش‌هاست، نه صدا و ویدیو.`;
  } catch (error) {
    projectStatus.textContent = error.message;
  }
};

function subtitleProject(file, text) {
  if (!/\.(srt|vtt)$/iu.test(file.name)) throw new Error("فایل SRT یا WebVTT انتخاب کنید.");
  const cues = readSubtitles(text, /\.vtt$/iu.test(file.name));
  const result = {
    imported: true, text: cues.map(cue => cue.line).join(" "), original: cues, cues,
    duration: ABS_MAX_SECONDS * 1000, history: [], style: { ...defaultStyle },
  };
  const results = [{name: file.name, result}];
  writeProject(results, result);
  return {results, selected: 0};
}

for (const id of ["open-project", "open-subtitles"]) {
  $(id).onchange = event => {
    const file = event.target.files[0];
    event.target.value = "";
    return openDocument(file, id === "open-subtitles");
  };
}
async function openDocument(file, subtitles) {
  if (!file || busy || recorder) return;
  if (file.size > PROJECT_LIMIT) {
    projectStatus.textContent = "فایل پروژه نباید بیشتر از ۴ مگابایت باشد.";
    return;
  }
  const id = ++runId;
  busy = true;
  lock();
  try {
    const source = await file.text();
    const { results, selected } = subtitles ? subtitleProject(file, source) : readProject(source);
    if (id !== runId) return;
    if ((lastResult || batch.length) && !window.confirm("پروژهٔ فعلی و فهرست آن با فایل انتخابی جایگزین شوند؟")) return;
    closeRecording();
    releaseEngine();
    batch = results.length > 1 ? results : [];
    currentItem = null;
    currentName = results[selected].name;
    lastResult = results[selected].result;
    lastAudioSeconds = lastResult.duration / 1000;
    $("memory-stats").textContent = "";
    refEl.style.display = badgeEl.style.display = "none";
    metaEl.textContent = currentName;
    transcriptEl.removeAttribute("data-empty");
    dirty = false;
    presentResult();
    renderBatch();
    setStage(0);
    setStatus("برای پخش، فایل اصلی را دوباره به متن وصل کنید.");
    projectStatus.textContent = subtitles
      ? `${faDigits(lastResult.cues.length)} بخش وارد شد. فقط متن و زمان نگه داشته شده‌اند. برای تنظیم دقیق، رسانه را متصل کنید.`
      : `${faDigits(results.length)} متن بازیابی شد. مدل دوباره اجرا نشد.`;
  } catch (error) {
    projectStatus.textContent = error instanceof SyntaxError ? "فایل خوانده نشد. پروژهٔ ذخیره‌شدهٔ سخن را انتخاب کنید." : error.message;
  } finally {
    if (id === runId) endRun();
  }
}

$("relink").onchange = async event => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || !lastResult || busy || recorder) return;
  if (dirty) {
    projectStatus.textContent = "ابتدا ویرایش بخش را ثبت یا لغو کنید.";
    return;
  }
  const result = lastResult;
  const id = ++runId;
  busy = true;
  lock();
  projectStatus.textContent = "در حال بررسی زمان فایل…";
  try {
    const seconds = await mediaDuration(file);
    if (id !== runId || lastResult !== result) return;
    const duration = Math.round(seconds * 1000);
    if (result.imported) {
      const versions = [result.original, result.cues, ...result.history.map(entry => entry.cues)];
      if (duration > ABS_MAX_SECONDS * 1000 || versions.some(cues => cues.some(cue => cue.to > duration))) {
        projectStatus.textContent = "رسانه باید حداکثر ۳۰ دقیقه باشد و همهٔ بخش‌ها، از جمله نسخهٔ اولیه، در آن جا شوند.";
        return;
      }
    } else if (Math.abs(seconds - result.duration / 1000) > 1 || result.cues.some(cue => cue.from / 1000 >= seconds)) {
      projectStatus.textContent = "زمان فایل با متن سازگار نیست. فایل اصلی را انتخاب کنید.";
      return;
    }
    if (dirty) {
      projectStatus.textContent = "ابتدا ویرایش فعلی را ثبت یا لغو کنید و دوباره فایل را انتخاب کنید.";
      return;
    }
    if (result.imported) {
      result.duration = duration;
      lastAudioSeconds = seconds;
    }
    openRecording(file, null);
    presentResult(Number(cueIndex.value) || 0);
    projectStatus.textContent = "فایل برای پخش متصل شد. فقط زمان بررسی شده است؛ تطابق محتوا را خودتان بررسی کنید.";
    setStatus("پخش محلی فعال است. برای ویرایش روی موج، «ساخت موج صدا» را بزنید؛ مدل اجرا نمی‌شود.");
  } catch (error) {
    if (id === runId) projectStatus.textContent = error.message;
  } finally {
    if (id === runId) endRun();
  }
};

if (typeof window !== "undefined") {
  setTheme(window.matchMedia("(prefers-color-scheme: dark)").matches);
  $("theme").onclick = () => setTheme(document.documentElement.dataset.theme !== "dark");
  let installation;
  window.addEventListener("beforeinstallprompt", event => {
    if (window.self !== window.top) return;
    event.preventDefault();
    installation = event;
    $("install").hidden = false;
  });
  $("install").onclick = async () => {
    if (!installation) return;
    const prompt = installation;
    installation = null;
    $("install").hidden = true;
    try {
      await prompt.prompt();
    } catch {
      $("install-help").textContent = "برای نصب، صفحهٔ مستقل را باز کنید و از منوی مرورگر استفاده کنید.";
    }
  };
  window.addEventListener("appinstalled", () => {
    $("install").hidden = true;
    $("install-help").textContent = "سخن نصب شد. برای کار بدون اینترنت، آماده‌سازی آفلاین را هم انجام دهید.";
  });
}

if (!offlineOnly && typeof window !== "undefined") {
  const font = document.createElement("link");
  font.rel = "stylesheet";
  font.href = "https://fonts.googleapis.com/css2?family=Vazirmatn:wght@400;600;800&display=swap";
  document.head.append(font);
}
applyDefaultModel();
