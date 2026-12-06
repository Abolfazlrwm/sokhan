// Message-catalogue parity (audit WEB-02): every key in messages/fa.json
// must exist in messages/en.json and vice versa, with the same ICU
// placeholders, so no screen ever renders a raw key in either locale.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const load = (locale) => JSON.parse(readFileSync(join(root, "messages", `${locale}.json`), "utf8"));

function flatten(tree, prefix = "", out = new Map()) {
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (value && typeof value === "object") flatten(value, path, out);
    else out.set(path, String(value));
  }
  return out;
}

const placeholders = (message) =>
  [...message.matchAll(/\{\s*([A-Za-z0-9_]+)/g)].map((match) => match[1]).sort().join(",");

const locales = ["fa", "en"];
const catalogs = Object.fromEntries(locales.map((locale) => [locale, flatten(load(locale))]));
const problems = [];

for (const locale of locales) {
  for (const other of locales) {
    if (locale === other) continue;
    for (const key of catalogs[locale].keys()) {
      if (!catalogs[other].has(key)) problems.push(`${key}: present in ${locale}, missing in ${other}`);
    }
  }
}
for (const [key, message] of catalogs.fa) {
  const english = catalogs.en.get(key);
  if (english !== undefined && placeholders(message) !== placeholders(english)) {
    problems.push(`${key}: placeholders differ (fa: {${placeholders(message)}}, en: {${placeholders(english)}})`);
  }
}

if (problems.length) {
  console.error(`message catalogues are out of sync:\n  ${problems.join("\n  ")}`);
  process.exit(1);
}
console.log(`message catalogues in sync: ${catalogs.fa.size} keys, placeholders match`);
