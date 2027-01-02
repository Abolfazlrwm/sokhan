// Cue boundaries are integer milliseconds from the same clock as SRT and VTT.
export function milliseconds(input) {
  const value = input.trim().replace(/[۰-۹٠-٩]/gu, digit => String(digit.charCodeAt(0) & 15))
    .replace(/[٫,]/u, ".");
  if (!/^\d+(?:\.\d{1,3})?$/u.test(value)) throw new Error("زمان را برحسب ثانیه با حداکثر سه رقم اعشار بنویسید.");
  return Math.round(Number(value) * 1000);
}

function subtitleTime(value, vtt) {
  const match = /^(?:(\d{2,}):)?([0-5]\d):([0-5]\d)([.,])(\d{3})$/u.exec(value);
  if (!match || (vtt ? match[4] !== "." : !match[1])) return NaN;
  return ((Number(match[1] || 0) * 60 + Number(match[2])) * 60 + Number(match[3])) * 1000 + Number(match[5]);
}

export function readSubtitles(source, vtt) {
  const blocks = source.replace(/^\uFEFF/u, "").replace(/\r\n?/gu, "\n").trim().split(/\n(?:[ \t]*\n)+/u);
  if (vtt) {
    const header = blocks.shift();
    if (!/^WEBVTT(?:[ \t][^\n]*)?$/u.test(header.split("\n")[0]) || header.includes("-->")) {
      throw new Error("پس از سرآیند WebVTT یک سطر خالی بگذارید.");
    }
  }
  const cues = [];
  for (const block of blocks) {
    if (vtt && /^(?:NOTE(?:[ \t]|$)|STYLE$|REGION$)/u.test(block.split("\n")[0])) continue;
    const rows = block.split("\n");
    const index = !rows[0].includes("-->") && (vtt || /^\d+$/u.test(rows[0].trim())) ? 1 : 0;
    const timing = /^(\S+)\s+-->\s+(\S+)(.*)$/u.exec(rows[index]?.trim() || "");
    const from = timing && subtitleTime(timing[1], vtt);
    const to = timing && subtitleTime(timing[2], vtt);
    if (!timing || (!vtt && timing[3]) || !Number.isSafeInteger(from) || !Number.isSafeInteger(to)
        || from < (cues.at(-1)?.from ?? 0) || to <= from || to > 1800000) {
      throw new Error("زمان‌بندی نامعتبر است. ترتیب بخش‌ها و سقف ۳۰ دقیقه را بررسی کنید.");
    }
    const payload = rows.slice(index + 1);
    if (payload.some(row => row.includes("-->"))) {
      throw new Error("بین بخش‌های زیرنویس یک سطر خالی بگذارید.");
    }
    // Import plain text, never HTML. Decode entities after removing presentation tags.
    const line = payload.join(" ").replace(/<\/?(?:[biu]|ruby|rt|font|c|v|lang)(?:[.\s][^>]*)?>/giu, "")
      .replace(/<(?:\d{2,}:)?\d\d:\d\d\.\d{3}>/gu, "")
      .replace(/&(amp|lt|gt|nbsp|lrm|rlm);/gu, (_, key) => ({
        amp: "&", lt: "<", gt: ">", nbsp: " ", lrm: "\u200e", rlm: "\u200f",
      })[key]).replace(/\s+/gu, " ").trim();
    if (!line || /[\0\uFFFD]/u.test(line) || line.length > 4000) {
      throw new Error("متن هر بخش باید خوانا، با کدگذاری UTF-8 و حداکثر ۴۰۰۰ نویسه باشد.");
    }
    cues.push({from, to, line});
    if (cues.length > 10000) throw new Error("حداکثر ۱۰٬۰۰۰ بخش در یک پروژه مجاز است.");
  }
  if (!cues.length) throw new Error("بخش زمان‌دار پیدا نشد. فایل SRT یا WebVTT را بررسی کنید.");
  return cues;
}

export function shiftCues(cues, offset, duration) {
  if (!Number.isSafeInteger(offset) || !offset) throw new Error("زمان جابه‌جایی باید بیشتر از صفر باشد.");
  if (cues.some(cue => cue.from + offset < 0 || cue.to + offset > duration)) {
    throw new Error("بخشی از محدودهٔ زمان خارج می‌شود. مقدار جابه‌جایی را کمتر کنید.");
  }
  const move = part => ({ ...part, from: part.from + offset, to: part.to + offset });
  return cues.map(cue => {
    const shifted = move(cue);
    if (cue.words) shifted.words = cue.words.map(move);
    return shifted;
  });
}

export function reviewKey(text) {
  return termKey(text.normalize("NFKC")).replace(/[۰-۹٠-٩]/gu, d => String(d.charCodeAt(0) & 15))
    .replace(/[^\p{L}\p{N}]|ـ/gu, "");
}

export function disagreements(cues, other) {
  const readings = cues.map(() => []);
  for (const segment of other) {
    const words = segment.words?.length ? segment.words : [segment];
    for (const word of words) {
      const middle = (word.start + word.end) * 500;
      const index = cueAt(cues, middle);
      if (index >= 0) readings[index].push(word.text);
    }
  }
  const changes = [];
  cues.forEach((cue, index) => {
    const alternative = readings[index].join(" ");
    if (reviewKey(cue.line) !== reviewKey(alternative)) changes.push({index, alternative});
  });
  return changes;
}

export function pauseEdges(peaks, duration, from, to, lower, upper) {
  const step = duration / peaks.length;
  const first = Math.max(0, Math.floor((from - 600) / step));
  const last = Math.min(peaks.length, Math.ceil((to + 600) / step));
  let start = from, end = to, nearestStart = 351, nearestEnd = 351;
  let quiet = null;
  for (let i = first; i <= last; i++) {
    if (i < last && peaks[i] < 0.012) {
      if (quiet === null) quiet = i;
      continue;
    }
    if (quiet === null) continue;
    if ((i - quiet) * step >= 120) {
      const left = Math.round(quiet * step);
      const right = Math.round(i * step);
      if (i < last && right >= lower && Math.abs(right - from) < nearestStart) {
        start = right;
        nearestStart = Math.abs(right - from);
      }
      if (quiet > first && left <= upper && Math.abs(left - to) < nearestEnd) {
        end = left;
        nearestEnd = Math.abs(left - to);
      }
    }
    quiet = null;
  }
  if (start >= end || start < lower || end > upper || (start === from && end === to)) return null;
  return {from: start, to: end};
}

// One speaker per channel is a recording convention, not voice identification.
export function channelVotes(left, right, rate) {
  const size = rate / 50;
  const votes = new Int8Array(Math.ceil(left.length / size));
  for (let frame = 0; frame < votes.length; frame++) {
    let a = 0, b = 0;
    const stop = Math.min(Math.round((frame + 1) * size), left.length);
    for (let i = Math.round(frame * size); i < stop; i++) {
      a += left[i] ** 2;
      b += right[i] ** 2;
    }
    if (Math.max(a, b) < size * 0.0001) continue;
    votes[frame] = a > 4 * b ? 1 : b > 4 * a ? 2 : -1;
  }
  return votes;
}

export function channelLabels(cues, votes) {
  return cues.map(cue => {
    if (cue.speaker) return cue;
    let voiced = 0, left = 0, right = 0;
    const end = Math.min(votes.length, Math.ceil(cue.to / 20));
    for (let i = Math.floor(cue.from / 20); i < end; i++) {
      if (votes[i]) voiced++;
      if (votes[i] === 1) left++;
      if (votes[i] === 2) right++;
    }
    if (voiced < 10 || Math.max(left, right) < 0.8 * voiced) return cue;
    return {...cue, speaker: left > right ? 1 : 2};
  });
}

export function labelled(cues, names = []) {
  return cues.map(cue => {
    if (!cue.speaker && !cue.translation) return cue;
    let line = cue.line;
    if (cue.speaker) {
      const name = names[cue.speaker - 1] || `گویندهٔ ${cue.speaker === 1 ? "۱" : "۲"}`;
      line = `${name}: ${line}`;
    }
    if (cue.translation) line += "\n" + cue.translation;
    return {from: cue.from, to: cue.to, line};
  });
}

export function addTranslations(cues, other) {
  if (cues.length !== other.length) throw new Error("تعداد بخش‌ها یکسان نیست. فایل دوم را هماهنگ کنید.");
  return cues.map((cue, i) => {
    const second = other[i];
    const common = Math.min(cue.to, second.to) - Math.max(cue.from, second.from);
    if (2 * common < Math.max(cue.to - cue.from, second.to - second.from)) {
      throw new Error("بازه‌های متن دوم هم‌زمان نیستند. ابتدا زمان‌های فایل دوم را اصلاح کنید.");
    }
    return {...cue, translation: second.line};
  });
}

export function calibrate(cues, duration, a, b, targetA, targetB) {
  if (![a, b, targetA, targetB].every(t => Number.isSafeInteger(t) && t >= 0 && t <= duration)
      || b <= a || targetB <= targetA) throw new Error("دو نقطهٔ متمایز و به‌ترتیب زمان وارد کنید.");
  const map = time => targetA + Math.round((time - a) * (targetB - targetA) / (b - a));
  const retime = item => {
    const from = map(item.from), to = map(item.to);
    if (from < 0 || to > duration || from >= to) {
      throw new Error("زمان جدید از محدوده خارج می‌شود یا بخشی را حذف می‌کند. نقطه‌ها را بازبینی کنید.");
    }
    return {...item, from, to};
  };
  return cues.map(cue => {
    const moved = retime(cue);
    if (cue.words) moved.words = cue.words.map(retime);
    return moved;
  });
}

export function moveRange(cues, start, end, offset, duration) {
  if (!Number.isInteger(end) || start < 0 || end < start || end >= cues.length) {
    throw new Error("شمارهٔ آخرین بخش را از بخش انتخابی به بعد وارد کنید.");
  }
  const moved = shiftCues(cues.slice(start, end + 1), offset, duration);
  const lower = cues.slice(0, start).reduce((max, cue) => Math.max(max, cue.to), 0);
  const upper = cues[end + 1]?.from ?? duration;
  if (moved[0].from < lower || moved.some(cue => cue.to > upper)) {
    throw new Error("بازهٔ جدید با بخش کناری هم‌پوشانی دارد.");
  }
  return [...cues.slice(0, start), ...moved, ...cues.slice(end + 1)];
}

export const presets = {
  podcast: {layout: "standard", typeface: "fa", size: "medium", color: "mint", position: "bottom"},
  lesson: {layout: "standard", typeface: "fa", size: "large", color: "gold", position: "top"},
  reels: {layout: "portrait", typeface: "fa", size: "large", color: "white", position: "middle"},
  youtube: {layout: "standard", typeface: "fa", size: "medium", color: "white", position: "bottom"},
};

export function editCues(cues, index, draft, duration, action) {
  const { from, to, text, cut, cursor } = draft;
  const previous = cues[index - 1];
  const next = cues[index + 1];
  const end = action === "merge" && next ? Math.max(to, next.to) : to;
  const after = action === "merge" ? cues[index + 2] : next;
  if (!Number.isSafeInteger(from) || !Number.isSafeInteger(to) || from < 0 || to <= from || end > duration) {
    throw new Error("شروع باید پیش از پایان باشد و هر دو زمان داخل فایل باشند.");
  }
  if ((previous && previous.to > from) || (after && end > after.from)) {
    throw new Error("این بازه با بخش کناری هم‌پوشانی دارد. زمان را اصلاح کنید.");
  }
  const clean = line => line.replace(/\s+/gu, " ").trim();
  const line = clean(text);
  if (!line) throw new Error("متن بخش نباید خالی باشد.");
  const result = cues.slice();
  const speaker = cues[index].speaker ? {speaker: cues[index].speaker} : {};
  const translation = clean(draft.translation ?? cues[index].translation ?? "");
  if (action === "split") {
    if (translation) throw new Error("پیش از تقسیم، خط دوم را جداگانه نگه دارید و پاک کنید؛ سپس ترجمهٔ هر بخش را وارد کنید.");
    const left = clean(text.slice(0, cursor));
    const right = clean(text.slice(cursor));
    if (!left || !right || !/\s/u.test(text.slice(cursor - 1, cursor + 1))) {
      throw new Error("نشانگر را در فاصلهٔ بین دو واژه بگذارید.");
    }
    if (!Number.isSafeInteger(cut) || cut <= from || cut >= to) {
      throw new Error("زمان تقسیم باید بین شروع و پایان باشد.");
    }
    result.splice(index, 1, { from, to: cut, line: left, ...speaker }, { from: cut, to, line: right, ...speaker });
  } else if (action === "merge") {
    if (!next || from >= next.from) throw new Error("برای ادغام، شروع بخش بعدی را بررسی کنید.");
    if (next.speaker !== cues[index].speaker) throw new Error("پیش از ادغام، گویندهٔ هر دو بخش را یکسان کنید.");
    result.splice(index, 2, { from, to: end, line: `${line} ${next.line}`, ...speaker });
  } else {
    const current = cues[index];
    if (from !== current.from || to !== current.to || line !== current.line) {
      result[index] = { from, to, line, ...speaker };
    }
  }
  const second = action === "merge" ? [translation, next.translation].filter(Boolean).join(" ") : translation;
  if (second.length > 4000) throw new Error("خط دوم بیش از ۴۰۰۰ نویسه است.");
  if (action !== "split" && second !== (result[index].translation ?? "")) {
    result[index] = {...result[index]};
    if (second) result[index].translation = second;
    else delete result[index].translation;
  }
  if (result[index].line.length > 4000) throw new Error("متن این بخش بیش از ۴۰۰۰ نویسه است.");
  return result;
}

export function termKey(text) {
  return text.replace(/[يى]/gu, "ی").replace(/ك/gu, "ک").toLowerCase();
}

export function parseTerms(text) {
  const terms = new Map();
  for (const row of text.split(/\r?\n/u)) {
    if (!row.trim()) continue;
    const sides = row.split("=").map(part => part.trim());
    if (sides.length !== 2 || sides.some(part => !part || part.length > 120)) {
      throw new Error("هر خط باید دو عبارت کوتاه با یک علامت مساوی داشته باشد.");
    }
    const key = termKey(sides[0]);
    if (terms.has(key)) throw new Error(`عبارت تکراری: ${sides[0]}`);
    terms.set(key, sides[1]);
    if (terms.size > 100) throw new Error("در هر واژه‌نامه حداکثر ۱۰۰ عبارت وارد کنید.");
  }
  if (!terms.size) throw new Error("ابتدا یک جایگزینی بنویسید.");
  return terms;
}

export function previewTerms(cues, terms, whole = true, selected = null) {
  const alternatives = [...terms.keys()].sort((a, b) => b.length - a.length)
    .map(key => key.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&").replace(/ی/gu, "[یيى]").replace(/ک/gu, "[کك]"));
  const boundary = "[^\\p{L}\\p{M}\\p{N}\\u200c_]";
  const pattern = whole
    ? new RegExp(`(^|${boundary})(${alternatives.join("|")})(?=$|${boundary})`, "giu")
    : new RegExp(`()(${alternatives.join("|")})`, "giu");
  const changes = [];
  const updated = cues.map((cue, index) => {
    if (selected !== null && index !== selected) return cue;
    // One pass over the original: a replacement cannot trigger another rule.
    const line = cue.line.replace(pattern, (_, before, match) => before + (terms.get(termKey(match)) ?? match))
      .replace(/\s+/gu, " ").trim();
    if (!line) throw new Error("جایگزینی متن یک بخش را خالی می‌کند. عبارت دیگری انتخاب کنید.");
    if (line === cue.line) return cue;
    if (line.length > 4000) throw new Error("پس از جایگزینی، متن یک بخش بیش از ۴۰۰۰ نویسه می‌شود.");
    changes.push({ index, before: cue.line, after: line });
    const updatedCue = { from: cue.from, to: cue.to, line };
    if (cue.speaker) updatedCue.speaker = cue.speaker;
    if (cue.translation) updatedCue.translation = cue.translation;
    return updatedCue;
  });
  return { updated, changes };
}

// STORE-only ZIP: the batch contains small UTF-8 text files, never recordings.
function crc32(bytes) {
  let value = 0xffffffff;
  for (const byte of bytes) {
    value ^= byte;
    for (let bit = 0; bit < 8; bit++) value = (value >>> 1) ^ ((value & 1) ? 0xedb88320 : 0);
  }
  return (value ^ 0xffffffff) >>> 0;
}

export function batchArchive(entries) {
  const encoder = new TextEncoder();
  const files = [];
  const directory = [];
  let offset = 0;
  let directorySize = 0;
  const now = new Date();
  const date = ((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate();
  const time = (now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1);
  for (const entry of entries) {
    const name = encoder.encode(entry.name);
    const data = encoder.encode(entry.text);
    const common = new DataView(new ArrayBuffer(26));
    common.setUint16(0, 20, true);
    common.setUint16(2, 0x0800, true);
    common.setUint16(6, time, true);
    common.setUint16(8, date, true);
    common.setUint32(10, crc32(data), true);
    common.setUint32(14, data.length, true);
    common.setUint32(18, data.length, true);
    common.setUint16(22, name.length, true);
    const local = new Uint8Array(30);
    local.set([0x50, 0x4b, 3, 4]);
    local.set(new Uint8Array(common.buffer), 4);
    const central = new Uint8Array(46);
    central.set([0x50, 0x4b, 1, 2, 20, 0]);
    central.set(new Uint8Array(common.buffer), 6);
    new DataView(central.buffer).setUint32(42, offset, true);
    files.push(local, name, data);
    directory.push(central, name);
    offset += local.length + name.length + data.length;
    directorySize += central.length + name.length;
  }
  const tail = new DataView(new ArrayBuffer(22));
  tail.setUint32(0, 0x06054b50, true);
  tail.setUint16(8, entries.length, true);
  tail.setUint16(10, entries.length, true);
  tail.setUint32(12, directorySize, true);
  tail.setUint32(16, offset, true);
  return new Blob([...files, ...directory, tail], { type: "application/zip" });
}

export const PROJECT_LIMIT = 4 * 1024 * 1024;
export const defaultStyle = { layout: "standard", typeface: "fa", size: "medium", color: "white", position: "bottom" };
const choices = {
  layout: ["standard", "portrait"],
  typeface: ["fa", "sans", "serif"], size: ["small", "medium", "large"],
  color: ["white", "gold", "mint"], position: ["bottom", "middle", "top"],
};

function requireField(valid) {
  if (!valid) throw new Error("ساختار یا زمان‌بندی پروژه معتبر نیست. نسخهٔ سالم فایل را انتخاب کنید.");
}

function readCues(cues, duration) {
  requireField(Array.isArray(cues) && cues.length <= 10000);
  let start = 0;
  return cues.map(cue => {
    requireField(cue && Number.isSafeInteger(cue.from) && Number.isSafeInteger(cue.to));
    const { from, to, line } = cue;
    requireField(from >= start && from < to && to <= duration + 1000);
    requireField(typeof line === "string" && line.trim() && line.length <= 32000 && !/[\n\r\0]/u.test(line));
    // Keep model overlaps intact. Manual boundary edits still check both neighbours.
    start = from;
    const restored = { from, to, line };
    if (cue.translation !== undefined) {
      requireField(typeof cue.translation === "string" && cue.translation.trim()
        && cue.translation.length <= 4000 && !/[\n\r\0]/u.test(cue.translation));
      restored.translation = cue.translation;
    }
    if (cue.speaker !== undefined) {
      requireField(cue.speaker === 1 || cue.speaker === 2);
      restored.speaker = cue.speaker;
    }
    if (cue.words !== undefined) {
      requireField(Array.isArray(cue.words) && cue.words.length > 0);
      let previous = from;
      restored.words = cue.words.map(word => {
        requireField(word && typeof word.text === "string" && !/\s/u.test(word.text) && word.text);
        requireField(Number.isSafeInteger(word.from) && Number.isSafeInteger(word.to));
        requireField(previous <= word.from && word.from < word.to && word.to <= to);
        previous = word.to;
        return { text: word.text, from: word.from, to: word.to };
      });
      requireField(restored.words.map(word => word.text).join(" ") === line);
    }
    return restored;
  });
}

export function readProject(source) {
  const project = JSON.parse(source);
  requireField(project?.format === "sokhan" && project.version === 1);
  const { items, selected } = project;
  requireField(Array.isArray(items) && items.length >= 1 && items.length <= 10);
  requireField(Number.isInteger(selected) && selected >= 0 && selected < items.length);
  const results = items.map(item => {
    requireField(item && typeof item.name === "string" && item.name.length <= 512);
    const { name, text, duration, style } = item;
    requireField(typeof text === "string" && text.trim() && text.length <= 500000);
    requireField(Number.isSafeInteger(duration) && duration > 0 && duration <= 1800000);
    const names = item.names ?? ["", ""];
    requireField(Array.isArray(names) && names.length === 2 && names.every(value =>
      typeof value === "string" && value.length <= 50 && !/[\n\r\0<>]/u.test(value)));
    const imported = item.imported === true;
    const original = readCues(item.original, duration);
    const cues = item.edited === null ? original : readCues(item.edited, duration);
    requireField(Boolean(original.length) === Boolean(cues.length));
    const appearance = {};
    for (const [key, options] of Object.entries(choices)) {
      const value = key === "layout" && style?.layout === undefined ? "standard" : style?.[key];
      requireField(options.includes(value));
      appearance[key] = value;
    }
    return { name, status: "بازیابی شد", result: { text, original, cues, duration, imported, names, tiny: item.tiny === true, style: appearance, history: [] } };
  });
  return { results, selected };
}

export function writeProject(rows, current) {
  const completed = rows.filter(row => row.result);
  const selected = completed.findIndex(row => row.result === current);
  const items = completed.map(({ name, result }) => ({
    name, names: result.names, duration: result.duration, text: result.text, original: result.original,
    edited: result.original === result.cues ? null : result.cues,
    style: result.style, imported: result.imported || undefined, tiny: result.tiny || undefined,
  }));
  const json = JSON.stringify({ format: "sokhan", version: 1, selected: Math.max(0, selected), items });
  if (new Blob([json]).size > PROJECT_LIMIT) throw new Error("حجم پروژه بیشتر از ۴ مگابایت است. خروجی متن یا زیرنویس را بگیرید.");
  readProject(json);
  return json;
}

export function cueAt(cues, milliseconds) {
  let lo = 0;
  let hi = cues.length;
  while (lo < hi) {
    const mid = Math.floor((lo + hi) / 2);
    if (cues[mid].from <= milliseconds) lo = mid + 1;
    else hi = mid;
  }
  return lo && milliseconds < cues[lo - 1].to ? lo - 1 : -1;
}
