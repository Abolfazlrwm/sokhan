// Record an independent player so normal seeking cannot move the export clock.
export function canvasSize(width, height, portrait) {
  if (portrait) return [720, 1280];
  const scale = Math.min(1, 1280 / Math.max(width, height), 720 / Math.min(width, height));
  return [width, height].map(n => Math.max(2, Math.round(n * scale / 2) * 2));
}

export function wrapLines(context, text, width) {
  const lines = [];
  let line = "";
  for (const word of text.split(" ")) {
    const next = line ? line + " " + word : word;
    if (line && context.measureText(next).width > width) {
      lines.push(line);
      line = word;
    } else line = next;
  }
  if (line) lines.push(line);
  return lines;
}

function paint(context, video, style, frame) {
  const {width, height} = context.canvas;
  const scale = Math.max(width / video.videoWidth, height / video.videoHeight);
  const w = video.videoWidth * scale, h = video.videoHeight * scale;
  context.drawImage(video, (width - w) / 2, (height - h) / 2, w, h);
  if (!frame) return;
  const family = {fa: "Vazirmatn, Tahoma, sans-serif", sans: "sans-serif", serif: "serif"}[style.typeface];
  const size = Math.max(10, Math.round(Math.min(width, height) * {small: 0.05, medium: 0.067, large: 0.083}[style.size]));
  context.font = `bold ${size}px ${family}`;
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.direction = "rtl";
  const maxWidth = width * 0.86;
  const lines = frame.line.split("\n").flatMap(line => wrapLines(context, line, maxWidth));
  const pitch = size * 1.6;
  const block = pitch * lines.length;
  if (block > height * 0.9) throw new Error("متن در تصویر جا نمی‌شود. بخش بلند را تقسیم کنید.");
  const top = Math.min(height - block, Math.max(0, {
    top: height * 0.07, middle: (height - block) / 2, bottom: height * 0.86 - block,
  }[style.position]));
  let index = 0;
  for (const [row, line] of lines.entries()) {
    context.direction = /^[^A-Za-zآ-ی]*[A-Za-z]/u.test(line) ? "ltr" : "rtl";
    const textWidth = Math.min(context.measureText(line).width, maxWidth);
    const y = top + pitch * (row + 0.5);
    context.fillStyle = "rgba(0,0,0,0.78)";
    context.fillRect((width - textWidth) / 2 - 6, y - pitch / 2, textWidth + 12, pitch);
    context.fillStyle = {white: "#fff", gold: "#ffe27a", mint: "#a4ffe4"}[style.color];
    context.fillText(line, width / 2, y, maxWidth);
    // Repaint the complete shaped line through a clip, never reverse Persian glyphs.
    const words = line.split(" ");
    const active = frame.highlight - index;
    if (active >= 0 && active < words.length && !/[A-Za-z0-9]/u.test(line)) {
      const ratio = textWidth / context.measureText(line).width;
      const prefix = active ? words.slice(0, active).join(" ") + " " : "";
      const right = (width + textWidth) / 2 - context.measureText(prefix).width * ratio;
      const length = context.measureText(words[active]).width * ratio;
      context.save();
      context.beginPath();
      context.rect(right - length, y - pitch / 2, length, pitch);
      context.clip();
      context.fillStyle = style.color === "gold" ? "#a4ffe4" : "#ffe27a";
      context.fillText(line, width / 2, y, maxWidth);
      context.restore();
    }
    index += words.length;
  }
}

export async function burnVideo(url, style, frameAt, signal, progress) {
  const canvas = document.createElement("canvas");
  const mimeType = "video/webm;codecs=vp8,opus";
  if (!canvas.captureStream || !globalThis.MediaRecorder?.isTypeSupported(mimeType) || !globalThis.AudioContext) {
    throw new Error("مرورگر امکان ساخت WebM ندارد. از Chrome یا Edge به‌روز استفاده کنید یا ASS بگیرید.");
  }
  const video = document.createElement("video");
  video.playsInline = true;
  const audio = new AudioContext();
  let stream, recorder, tick, timeout;
  const events = new AbortController();
  const options = {signal: events.signal};
  try {
    const ready = audio.resume().catch(() => false);
    const destination = audio.createMediaStreamDestination();
    const meter = audio.createAnalyser();
    audio.createMediaElementSource(video).connect(meter).connect(destination);
    const samples = new Float32Array(meter.fftSize);
    const ctx = canvas.getContext("2d");
    const chunks = [];
    let bytes = 0, heard = false;
    await new Promise((resolve, reject) => {
      const fail = message => reject(new Error(message));
      signal.addEventListener("abort", () => fail("ساخت ویدیو لغو شد."), options);
      document.addEventListener("visibilitychange", () => {
        if (document.hidden) fail("صفحه پنهان شد. برای خروجی کامل، صفحه را باز نگه دارید و دوباره تلاش کنید.");
      }, options);
      video.onerror = () => fail("ویدیو خوانده نشد. یک نسخهٔ قابل پخش انتخاب کنید.");
      timeout = setTimeout(() => fail("خواندن ویدیو طول کشید. فایل دیگری را امتحان کنید."), 15000);
      function draw() {
        try {
          paint(ctx, video, style, frameAt(video.currentTime));
          if (!heard) {
            meter.getFloatTimeDomainData(samples);
            heard = samples.some(sample => Math.abs(sample) > 0.00001);
          }
          progress(video.currentTime, video.duration);
          tick = requestAnimationFrame(draw);
        } catch (error) {
          reject(error);
        }
      }
      video.onloadeddata = async () => {
        try {
          const resumed = await ready;
          if (events.signal.aborted) return;
          if (resumed === false) return fail("صدا فعال نشد. اجازهٔ پخش رسانه را در مرورگر بررسی کنید.");
          if (!video.videoWidth || !Number.isFinite(video.duration) || video.duration > 180) {
            return fail("یک ویدیوی حداکثر ۳ دقیقه‌ای انتخاب کنید.");
          }
          clearTimeout(timeout);
          timeout = setTimeout(() => fail("ضبط متوقف شد. دوباره تلاش کنید."), video.duration * 1500 + 15000);
          [canvas.width, canvas.height] = canvasSize(video.videoWidth, video.videoHeight, style.layout === "portrait");
          stream = canvas.captureStream(25);
          stream.addTrack(destination.stream.getAudioTracks()[0]);
          recorder = new MediaRecorder(stream, {mimeType, videoBitsPerSecond: 2500000});
          recorder.ondataavailable = event => {
            bytes += event.data.size;
            if (bytes > 80 * 1024 * 1024) return fail("حجم خروجی بیش از ۸۰ مگابایت شد. ویدیوی کوتاه‌تری انتخاب کنید.");
            if (event.data.size) chunks.push(event.data);
          };
          recorder.onerror = () => fail("مرورگر ضبط ویدیو را متوقف کرد. خروجی ASS را امتحان کنید.");
          recorder.onstop = () => {
            if (!video.ended || !chunks.length || !heard) return fail("خروجی کامل و دارای صدا تأیید نشد. فایل ویدیویی را بررسی کنید.");
            resolve();
          };
          video.onended = () => {
            if (recorder.state === "recording") recorder.stop();
          };
          draw();
          recorder.start(1000);
          await video.play();
        } catch (error) {
          reject(error);
        }
      };
      video.src = url;
    });
    return new Blob(chunks, {type: "video/webm"});
  } finally {
    events.abort();
    clearTimeout(timeout);
    cancelAnimationFrame(tick);
    video.onended = video.onerror = video.onloadeddata = null;
    if (recorder?.state === "recording") recorder.stop();
    for (const track of stream?.getTracks() ?? []) track.stop();
    video.pause();
    video.removeAttribute("src");
    video.load();
    await audio.close();
  }
}
