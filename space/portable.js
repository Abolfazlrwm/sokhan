// Package only the cached release, never the live DOM or a user's project.
function base64(bytes) {
  const chunks = [];
  // Full chunks end on a multiple of three so only the final one needs padding.
  for (let i = 0; i < bytes.length; i += 24576) {
    chunks.push(btoa(String.fromCharCode(...bytes.subarray(i, i + 24576))));
  }
  return chunks.join("");
}

export async function assembleDesktop(shell, packed, info) {
  async function bytes(cache, url) {
    const response = await cache.match(url);
    if (!response?.ok) throw new Error("فایل محلی ناقص است. آماده‌سازی آفلاین را دوباره اجرا کنید.");
    return new Uint8Array(await response.arrayBuffer());
  }
  const files = {};
  for (const file of info.files) {
    const contents = await bytes(packed, info.hub + file.name);
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", contents));
    const hex = Array.from(digest, n => n.toString(16).padStart(2, "0")).join("");
    if (hex !== file.sha256) throw new Error("نسخهٔ مدل معتبر نیست. آماده‌سازی را تکرار کنید.");
    files[file.name] = base64(contents);
  }
  for (const name of ["tinyasr.wasm", "tinyasr-relaxed.wasm"]) {
    files[name] = base64(await bytes(shell, "tinyasr/" + name));
  }
  const decoder = new TextDecoder();
  let html = decoder.decode(await bytes(shell, "index.html"));
  const moduleTag = /<script type="module" src="(demo\.js\?v=\d+)"><\/script>/u;
  const match = moduleTag.exec(html);
  if (!match) throw new Error("نسخهٔ صفحه برای بسته‌بندی مناسب نیست.");
  let source = decoder.decode(await bytes(shell, match[1]));
  const worker = source.match(/"(tinyasr-worker\.js\?v=\d+)"/u);
  if (!worker) throw new Error("پردازشگر پیدا نشد. صفحه را به‌روز کنید.");
  files.worker = base64(await bytes(shell, worker[1]));
  const modules = [...source.matchAll(/from "\.\/([a-z-]+\.js\?v=\d+)"/gu)];
  for (const [, name] of modules) {
    const encoded = base64(await bytes(shell, name));
    source = source.replace(`"./${name}"`, `"data:text/javascript;base64,${encoded}"`);
  }
  const entry = base64(new TextEncoder().encode(source));
  const logo = base64(await bytes(shell, "sokhan-192.png"));
  const policy = "default-src 'none'; script-src data: blob: 'wasm-unsafe-eval'; worker-src blob:; " +
    "style-src 'unsafe-inline'; img-src data:; media-src blob:; connect-src 'none'; base-uri 'none'; form-action 'none'";
  html = html.replace('<meta charset="utf-8">', `<meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="${policy}">`)
    .replace(/<link rel="manifest"[^>]*>/u, "")
    .replaceAll("./sokhan-192.png", "data:image/png;base64," + logo)
    .replace(moduleTag, () => `<script id="desktop-files" type="application/json">${JSON.stringify(files)}</script>` +
      `<script type="module" src="data:text/javascript;base64,${entry}"></script>`);
  return new Blob([html], {type: "text/html;charset=utf-8"});
}

export function offlineWorker(element) {
  const {worker, ...assets} = JSON.parse(element.textContent);
  const code = Uint8Array.from(atob(worker), c => c.charCodeAt(0));
  const bundle = new Blob(["self.localPack = ", JSON.stringify(assets), ";\n", code], {type: "text/javascript"});
  return URL.createObjectURL(bundle);
}
