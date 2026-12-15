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
    cues.push({ from, to, line });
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
