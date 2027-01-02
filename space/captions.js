// Shared, DOM-free caption timing. The UI supplies the Persian text pass.
function timestamp(milliseconds, decimal) {
  const pad = (number, size = 2) => String(number).padStart(size, "0");
  const h = Math.floor(milliseconds / 3600000);
  const m = Math.floor(milliseconds / 60000) % 60;
  const s = Math.floor(milliseconds / 1000) % 60;
  return `${pad(h)}:${pad(m)}:${pad(s)}${decimal}${pad(milliseconds % 1000, 3)}`;
}

export function srtTime(seconds) {
  return timestamp(Math.round(Math.max(0, seconds) * 1000), ",");
}

// Polishing may attach punctuation, join words or change digit shapes. Only
// align an entire cue when every spoken token is accounted for, in order.
function wordKey(text) {
  return text.normalize("NFKC").replace(/[يكى]/gu, c => c === "ك" ? "ک" : "ی")
    .replace(/[۰-۹٠-٩]/gu, digit => String(digit.charCodeAt(0) & 15))
    .replace(/[\p{P}\p{M}\s\u200c\u200dـ]/gu, "");
}

function alignWords(cue, words) {
  if (!Array.isArray(words) || words.some(word => typeof word?.text !== "string"
      || !Number.isFinite(word.start) || !Number.isFinite(word.end))) return null;
  const tokens = words.map(word => ({
    key: wordKey(word.text), from: Math.round(word.start * 1000), to: Math.round(word.end * 1000),
  })).filter(token => token.key);
  const aligned = [];
  let index = 0;
  let previous = cue.from;
  for (const text of cue.line.split(" ")) {
    const target = wordKey(text);
    if (!target || !tokens[index]) return null;
    const from = tokens[index].from;
    let collected = "";
    while (collected !== target) {
      const token = tokens[index++];
      if (!token || !Number.isSafeInteger(token.from) || !Number.isSafeInteger(token.to)
          || token.from < previous || token.to <= token.from || token.to > cue.to) return null;
      collected += token.key;
      if (!target.startsWith(collected)) return null;
      previous = token.to;
    }
    aligned.push({ text, from, to: previous });
  }
  return index === tokens.length ? aligned : null;
}

export function captionCues(segments, polish) {
  const cues = [];
  for (const segment of segments) {
    const { start, end, text } = segment;
    if (!Number.isFinite(start) || !Number.isFinite(end) || end <= Math.max(0, start)) continue;
    if (typeof text !== "string" || !text.trim()) continue;
    const line = polish(text).replace(/\s+/gu, " ").trim();
    if (!line) continue;
    const from = Math.round(Math.max(0, start) * 1000);
    const to = Math.max(from + 1, Math.round(end * 1000));
    const cue = { from, to, line };
    const words = alignWords(cue, segment.words);
    if (words) cue.words = words;
    cues.push(cue);
  }
  return cues;
}

export function serializeCaptions(cues, format) {
  if (format !== "srt" && format !== "vtt") throw new RangeError("Unknown subtitle format");
  if (!cues.length) return "";
  const vtt = format === "vtt";
  const decimal = vtt ? "." : ",";
  const blocks = cues.map(({ from, to, line }, index) => {
    const timing = `${timestamp(from, decimal)} --> ${timestamp(to, decimal)}`;
    const payload = vtt
      ? line.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      : line;
    return `${index + 1}\n${timing}\n${payload}\n`;
  });
  return (vtt ? "WEBVTT\n\n" : "") + blocks.join("\n") + "\n";
}

// Each screenful is bounded by observed word times. Explicit gap events
// keep the same words visible without highlighting a word during silence.
export function canHighlight(cue, index, cues) {
  // Overlapping cues must stay sorted for the player's binary search.
  return cue.words?.length > 0 && !(cues[index + 1]?.from < cue.to)
    && cue.words.every(word => word.to - word.from >= 10);
}

export function captionFrames(cues, portrait) {
  if (!portrait) return cues;
  const frames = [];
  for (const [index, cue] of cues.entries()) {
    if (!canHighlight(cue, index, cues)) {
      frames.push(cue);
      continue;
    }
    for (let i = 0; i < cue.words.length; i += 3) {
      const words = cue.words.slice(i, i + 3);
      const line = words.map(word => word.text).join(" ");
      let start = i === 0 ? cue.from : words[0].from;
      for (const [highlight, word] of words.entries()) {
        if (start < word.from) frames.push({from: start, to: word.from, line, highlight: -1});
        frames.push({from: word.from, to: word.to, line, highlight});
        start = word.to;
      }
      const end = cue.words[i + 3]?.from ?? cue.to;
      if (start < end) frames.push({from: start, to: end, line, highlight: -1});
    }
  }
  return frames;
}

export function reviewCues(cues, limits) {
  const issues = [];
  let latestEnd = 0;
  for (const [index, cue] of cues.entries()) {
    const duration = cue.to - cue.from;
    const length = Array.from(cue.line.normalize("NFC").replace(/[\p{M}\p{Cf}]/gu, "")).length;
    const gap = cue.from - latestEnd;
    const reasons = [];
    if (index && gap < 0) reasons.push("هم‌پوشانی");
    else if (index && gap > 0 && gap < limits.gap) reasons.push("فاصلهٔ کوتاه");
    if (length > limits.length) reasons.push("متن بلند");
    if (length * 1000 > limits.rate * duration) reasons.push("خواندن سریع");
    if (duration < 700) reasons.push("نمایش کوتاه");
    if (duration > 7000) reasons.push("نمایش طولانی");
    if (reasons.length) issues.push({index, reasons});
    latestEnd = Math.max(latestEnd, cue.to);
  }
  return issues;
}

function assTime(centiseconds) {
  const pad = number => String(number).padStart(2, "0");
  return `${Math.floor(centiseconds / 360000)}:${pad(Math.floor(centiseconds / 6000) % 60)}:${pad(Math.floor(centiseconds / 100) % 60)}.${pad(centiseconds % 100)}`;
}

function assLiteral(line) {
  // Braces and backslashes are active syntax even in a plain dialogue field.
  return line.replace(/[{}\\]/gu, c => ({"{":"｛", "}":"｝", "\\":"＼"})[c]).replace(/[\r\n\0]/gu, " ");
}

export function serializeAss(cues, style) {
  if (!cues.length) return "";
  const portrait = style.layout === "portrait";
  const width = portrait ? 1080 : 1920;
  const height = portrait ? 1920 : 1080;
  const font = { fa: "Vazirmatn", sans: "Arial", serif: "Times New Roman" }[style.typeface];
  const size = { small: 54, medium: 72, large: 90 }[style.size];
  const color = { white: "FFFFFF", gold: "7AE2FF", mint: "E4FFA4" }[style.color];
  const accent = style.color === "gold" ? "E4FFA4" : "7AE2FF";
  const alignment = { top: 8, middle: 5, bottom: 2 }[style.position];
  const margin = Math.round(height * (style.position === "top" ? 0.07 : 0.14));
  const lines = [
    "[Script Info]", "ScriptType: v4.00+", `PlayResX: ${width}`, `PlayResY: ${height}`,
    "ScaledBorderAndShadow: yes", "WrapStyle: 0", "", "[V4+ Styles]",
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    `Style: Sokhan,${font},${size},&H00${color},&H00${accent},&H30000000,&H80000000,-1,0,0,0,100,100,0,0,3,4,0,${alignment},64,64,${margin},1`,
    "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
  ];
  for (const frame of captionFrames(cues, portrait)) {
    const from = Math.round(frame.from / 10);
    const to = Math.round(frame.to / 10);
    if (to <= from && portrait && "highlight" in frame) continue;
    const text = frame.line.split("\n").map(assLiteral).join("\\N").split(" ").map((word, i) => i === frame.highlight
      ? `{\\1c&H${accent}&}${word}{\\r}` : word).join(" ");
    lines.push(`Dialogue: 0,${assTime(from)},${assTime(Math.max(from + 1, to))},Sokhan,,0,0,0,,${text}`);
  }
  return "\uFEFF" + lines.join("\r\n") + "\r\n";
}
