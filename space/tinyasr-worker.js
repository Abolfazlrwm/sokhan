// TinyASR in the browser: the Persian pack the server decodes with by
// default, through TinyASR's WebAssembly build on one thread. The other
// models of the page run in worker.js with transformers.js; this worker
// answers the same messages, so demo.js only chooses which one to start.
//
// The WebAssembly is built from the commit backend/scripts/build_tinyasr.sh
// pins (space/build_tinyasr_wasm.sh) and served next to this file. The pack
// and Silero VAD come from the Hub at the commit the server loads, must
// match the SHA-256 the server checks (backend/sokhan/core/tinyasr.py), and
// stay in the browser's cache for the next visit.

const SAMPLE_RATE = 16000;
const TINYASR_REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239";
const TINYASR_FILES = {
  model: {
    name: "models/fa.tzf.gz",
    sha256: "88dce8f9af55e337f325834222808017fe5764a35e5a8ac52375b4779808e71f",
    bytes: 35815690,
  },
  vad: {
    name: "models/silero_vad.onnx.gz",
    sha256: "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
    bytes: 1936861,
  },
};
const REVIEW_PACK = {
  name: "models/en-fa.tzf.gz",
  sha256: "026ec5da9f9eede7619f2c18e1fe2766a389dd6368f998572d2edc7cb9e36411",
  bytes: 30111631,
};
const HUB = `https://huggingface.co/TelegramMessenger/TinyASR/resolve/${TINYASR_REVISION}/`;
const CACHE_NAME = `sokhan-tinyasr-${TINYASR_REVISION.slice(0, 7)}`;
// The server's beam (sokhan.core.tinyasr.BEAM), so the page decodes as the product does.
const BEAM = 4;
// Audio goes in as 5-second blocks; the pieces TinyASR has finished are read after each.
const BLOCK = 5 * SAMPLE_RATE;

let tiny = null; // the module's exports
let models = 0; // tinyasr_models*, loaded once per worker

function post(type, payload) {
  self.postMessage({ type, payload });
}

const memoryBytes = () => new Uint8Array(tiny.memory.buffer);

function readString(pointer) {
  if (!pointer) return null;
  const memory = memoryBytes();
  let end = pointer;
  while (memory[end]) end++;
  return new TextDecoder().decode(memory.subarray(pointer, end));
}

function copyIn(data) {
  const pointer = tiny.tinyasr_alloc(data.length);
  memoryBytes().set(data, pointer);
  return pointer;
}

// A call that reports failure as a NUL-terminated reason in a buffer it is given.
function withError(call) {
  const error = tiny.tinyasr_alloc(512);
  memoryBytes()[error] = 0;
  try {
    const result = call(error, 512);
    return [result, readString(error)];
  } finally {
    tiny.tinyasr_dealloc(error, 512);
  }
}

function hex(buffer) {
  return [...new Uint8Array(buffer)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function openCache() {
  try {
    return await caches.open(CACHE_NAME);
  } catch {
    // Storage can be off for an embedded page; every visit downloads then.
    return null;
  }
}

async function fetchPacked(file, onProgress) {
  const response = await fetch(HUB + file.name);
  if (!response.ok) throw new Error(`دانلود TinyASR ناموفق بود (${file.name}: HTTP ${response.status}).`);
  const reader = response.body.getReader();
  const chunks = [];
  let loaded = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    loaded += value.length;
    onProgress(loaded, Math.max(loaded, file.bytes));
  }
  return new Blob(chunks).arrayBuffer();
}

/** A file of the pinned Hub commit, checked against its SHA-256 and unzipped. */
async function download(file, onProgress, offlineOnly) {
  const url = HUB + file.name;
  const cache = self.localPack ? null : await openCache();
  const embedded = self.localPack?.[file.name];
  const cached = cache ? await cache.match(url) : undefined;
  if ((offlineOnly || self.localPack) && !cached && !embedded) {
    throw new Error("مدل از حافظهٔ مرورگر پاک شده است. با اینترنت دوباره آماده‌سازی کنید.");
  }
  const packed = embedded ? unpackLocal(embedded).buffer
    : cached ? await cached.arrayBuffer() : await fetchPacked(file, onProgress);
  if (hex(await crypto.subtle.digest("SHA-256", packed)) !== file.sha256) {
    if (cache) await cache.delete(url);
    throw new Error(
      `فایل ${file.name} با نسخه‌ای که سخن سنجیده یکی نیست (SHA-256)؛ صفحه را دوباره باز کنید.`
    );
  }
  onProgress(packed.byteLength, packed.byteLength);
  if (cache && !cached) {
    try {
      await cache.put(url, new Response(packed));
    } catch {
      // Over the storage quota: the next visit downloads it again.
    }
  }
  const stream = new Blob([packed]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

function unpackLocal(encoded) {
  if (Uint8Array.fromBase64) return Uint8Array.fromBase64(encoded);
  const raw = atob(encoded);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

async function instantiate() {
  // The relaxed-SIMD build where the browser has it (the same results, faster), else SIMD128.
  for (const name of ["tinyasr-relaxed.wasm", "tinyasr.wasm"]) {
    let binary;
    if (self.localPack) {
      binary = unpackLocal(self.localPack[name]);
    } else {
      const response = await fetch(new URL(`tinyasr/${name}`, self.location.href));
      if (!response.ok) throw new Error(`فایل ${name} روی این صفحه نیست (HTTP ${response.status}).`);
      binary = await response.arrayBuffer();
    }
    if (!WebAssembly.validate(binary)) continue;
    const imports = { env: { now: () => performance.now() / 1000 } };
    return (await WebAssembly.instantiate(binary, imports)).instance.exports;
  }
  throw new Error(
    "این مرورگر WebAssembly با SIMD ندارد و TinyASR در آن اجرا نمی‌شود؛ " +
      "نسخهٔ تازهٔ Chrome، Edge، Firefox یا Safari را امتحان کنید یا مدل دیگری انتخاب کنید."
  );
}

async function verifyStoredModel() {
  const cache = await openCache();
  for (const file of Object.values(TINYASR_FILES)) {
    const response = cache && await cache.match(HUB + file.name);
    if (!response || hex(await crypto.subtle.digest("SHA-256", await response.arrayBuffer())) !== file.sha256) {
      throw new Error("ذخیرهٔ مدل تأیید نشد. فضای مرورگر را بررسی کنید و دوباره امتحان کنید.");
    }
  }
}

async function load(offlineOnly, pack = TINYASR_FILES.model) {
  if (models) return;
  if (typeof DecompressionStream === "undefined") {
    throw new Error("این مرورگر فایل فشردهٔ مدل را باز نمی‌کند؛ نسخهٔ تازه‌تری از مرورگر را امتحان کنید.");
  }
  post("status", pack === REVIEW_PACK ? "در حال بارگذاری مدل دوم…" : "در حال بارگذاری بستهٔ فارسی TinyASR …");
  tiny = tiny || (await instantiate());
  const report = (file) => (loaded, total) => post("progress", { file, loaded, total });
  const [model, vad] = await Promise.all([
    download(pack, report(pack.name.slice(7)), offlineOnly),
    download(TINYASR_FILES.vad, report("silero_vad.onnx.gz"), offlineOnly),
  ]);
  const modelPointer = copyIn(model);
  const vadPointer = copyIn(vad);
  // The library copies both files, so the buffers go right after.
  const [loaded, reason] = withError((error, size) =>
    tiny.tinyasr_load(modelPointer, model.length, vadPointer, vad.length, error, size)
  );
  tiny.tinyasr_dealloc(modelPointer, model.length);
  tiny.tinyasr_dealloc(vadPointer, vad.length);
  if (!loaded) throw new Error(`TinyASR بستهٔ فارسی را بار نکرد: ${reason}`);
  models = loaded;
  post("device", "wasm");
  post("status", "ready");
}

/** Words as text: separated by spaces, except those marked `join` (sokhan.core.tinyasr.join_words). */
function joinWords(words) {
  let text = "";
  for (const word of words) text += word.join ? word.text : " " + word.text;
  return text.trim();
}

/** One segment per decoded piece, a sentence cut at a pause (sokhan.core.tinyasr.pieces_to_segments). */
function piecesToSegments(pieces) {
  const segments = [];
  for (const words of pieces) {
    const text = joinWords(words);
    if (text) {
      segments.push({
        start: Number(words[0].start), end: Number(words[words.length - 1].end), text,
        words: words.map(({ start, end, text }) => ({ start, end, text })),
      });
    }
  }
  return segments;
}

function transcribe(audio) {
  const language = copyIn(new TextEncoder().encode("fa\0"));
  const [file, reason] = withError((error, size) =>
    tiny.tinyasr_file_new(models, language, BEAM, error, size)
  );
  tiny.tinyasr_dealloc(language, 3);
  if (!file) throw new Error(`TinyASR: ${reason}`);
  const started = performance.now();
  const pieces = [];
  const drain = () => {
    for (let json; (json = readString(tiny.tinyasr_file_next(file))); ) pieces.push(JSON.parse(json));
  };
  const total = Math.max(1, Math.ceil(audio.length / BLOCK));
  const buffer = tiny.tinyasr_alloc(BLOCK * 4);
  try {
    for (let done = 0; done < total; done++) {
      const block = audio.subarray(done * BLOCK, Math.min((done + 1) * BLOCK, audio.length));
      new Float32Array(tiny.memory.buffer, buffer, block.length).set(block);
      tiny.tinyasr_file_push(file, buffer, block.length);
      drain();
      post("chunk-progress", { done: done + 1, total, elapsed: (performance.now() - started) / 1000 });
    }
    tiny.tinyasr_file_finish(file);
    drain();
  } finally {
    tiny.tinyasr_file_free(file);
    tiny.tinyasr_dealloc(buffer, BLOCK * 4);
  }
  const segments = piecesToSegments(pieces);
  post("result", {
    text: segments.map((segment) => segment.text).join(" "),
    segments,
    elapsed: (performance.now() - started) / 1000,
    device: "wasm",
    windows: total,
    wasmBytes: tiny.memory.buffer.byteLength,
  });
}

self.onmessage = async (event) => {
  // Same origin check as worker.js: reject only an origin that is present and foreign.
  if (event.origin && event.origin !== self.location.origin) return;
  const { kind, audio } = event.data;
  try {
    if (kind === "review" && models) throw new Error("بازبینی باید در پردازشگر مجزا اجرا شود.");
    await load(event.data.offlineOnly, kind === "review" ? REVIEW_PACK : TINYASR_FILES.model);
    if (kind === "prepare") {
      await verifyStoredModel();
      post("stored", {cache: CACHE_NAME, hub: HUB, files: Object.values(TINYASR_FILES)});
    } else if (kind === "transcribe" || kind === "review") transcribe(audio);
  } catch (error) {
    console.error(error);
    post("error", String(error && error.message ? error.message : error));
  }
};
