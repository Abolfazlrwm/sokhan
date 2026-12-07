import createNextIntlPlugin from "next-intl/plugin";

// The dashboard talks to the API through its own origin (/api/*), so the
// httpOnly session cookie is always first-party: it works on localhost,
// 127.0.0.1, a LAN address or a real domain alike, without CORS. The
// target is baked into the build (standalone output); compose passes the
// in-network address, `next dev` defaults to a local API.
const apiProxyTarget = (process.env.API_PROXY_TARGET || "http://localhost:8000").replace(/\/$/, "");

// Next.js forwards every proxied request body (uploads to /api/jobs
// included) through a copy capped at experimental.proxyClientMaxBodySize
// (middlewareClientMaxBodySize before Next.js 16), 10 MB by default. Past the cap the API received a truncated multipart body
// and the upload hung until the proxy timed out. Accept what the API accepts:
// MAX_UPLOAD_MB (200 by default) plus the 1 MB multipart allowance it grants.
const maxUploadMb = Number.parseInt(process.env.MAX_UPLOAD_MB ?? "", 10) || 200;

// An API on its own origin (NEXT_PUBLIC_API_BASE) must be reachable from
// fetch(); the default same-origin /api proxy needs nothing extra.
function apiOrigin() {
  try {
    return new URL(process.env.NEXT_PUBLIC_API_BASE || "").origin;
  } catch {
    return "";
  }
}

// Security headers for every page (audit SEC-05). Next.js hydration and the
// pre-paint theme script are inline, so scripts allow 'unsafe-inline' (no
// nonce plumbing, which would force dynamic rendering of every page); the
// policy still pins every fetch, frame, form and plugin to this origin.
// `next dev` additionally needs eval for fast refresh.
const isDev = process.env.NODE_ENV !== "production";
const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self'",
  "media-src 'self' blob:",
  `connect-src 'self' ${apiOrigin()}${isDev ? " ws:" : ""}`.trim(),
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // The recorder on the upload page needs the microphone; nothing else does.
  {
    key: "Permissions-Policy",
    value: "camera=(), geolocation=(), payment=(), usb=(), microphone=(self)",
  },
];

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiProxyTarget}/:path*` }];
  },
  experimental: {
    // Uploads and transcript downloads can outlast the 30 s proxy default.
    proxyTimeout: 10 * 60 * 1000,
    proxyClientMaxBodySize: `${maxUploadMb + 1}mb`,
  },
};

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

export default withNextIntl(nextConfig);
