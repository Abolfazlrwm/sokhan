// Only the demo shell belongs here. Model bytes are pinned and verified by
// the TinyASR worker. Recordings, API calls and third-party URLs never enter this cache.
const scope = self.registration.scope;
const prefix = `sokhan-shell:${scope}:`;
const version = "19";
const name = prefix + version;
const page = new URL("index.html", scope).href;
const assets = [
  page,
  ...["app.webmanifest", "sokhan-192.png", "sokhan-512.png", "studio.js?v=6", "burn.js?v=2", "portable.js?v=1",
      "demo.js?v=19", "captions.js?v=3", "tinyasr-worker.js?v=6",
      "tinyasr/tinyasr.wasm", "tinyasr/tinyasr-relaxed.wasm"].map(path => new URL(path, scope).href),
];

async function fillCache() {
  const cache = await caches.open(name);
  const requests = assets.map(url => new Request(url, { cache: "reload" }));
  await cache.addAll(requests);
  for (const url of assets) {
    const response = await cache.match(url);
    if (url === page && !(await response.text()).includes(`demo.js?v=${version}`)) {
      throw new Error("Cached page and script versions differ");
    }
    if (url.includes(".js?") && !/javascript|ecmascript/i.test(response.headers.get("content-type"))) {
      throw new Error("Expected a JavaScript module");
    }
    if (url.endsWith(".wasm")) {
      const bytes = new Uint8Array(await response.arrayBuffer());
      if (bytes.length < 8 || ![0, 97, 115, 109].every((value, i) => bytes[i] === value)) {
        throw new Error("Missing WebAssembly module");
      }
    }
  }
}

self.addEventListener("install", event => event.waitUntil(fillCache().then(() => self.skipWaiting())));
self.addEventListener("activate", event => event.waitUntil((async () => {
  for (const key of await caches.keys()) {
    if (key.startsWith(prefix) && key !== name) await caches.delete(key);
  }
  await self.clients.claim();
})()));

self.addEventListener("message", event => {
  if (event.data !== "verify-shell") return;
  event.waitUntil((async () => {
    const cache = await caches.open(name);
    const entries = await Promise.all(assets.map(url => cache.match(url)));
    if (!entries.every(Boolean)) await fillCache();
    event.ports[0].postMessage(version);
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  const path = url.origin + url.pathname;
  const navigation = request.mode === "navigate" && (path === page || path === scope);
  if (!navigation && !assets.includes(url.href)) return;
  event.respondWith((async () => {
    if (navigation && url.searchParams.get("offline") !== "1") {
      try {
        return await fetch(request);
      } catch {
        // A bookmark of the normal page must also work without a network.
      }
    }
    const cache = await caches.open(name);
    return (await cache.match(navigation ? page : url.href)) || fetch(request);
  })());
});
