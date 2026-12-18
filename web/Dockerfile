# Pinned by digest (refreshed weekly by Dependabot); tag kept for readability.
FROM node:22-alpine@sha256:4e5e4d771c83a7427bf92fa7706b43a3bb0e0374ff2583319a4af2e46e05e694 AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
# Both are baked into the build. The browser calls the API through this
# app's own /api path, proxied to API_PROXY_TARGET (the compose service by
# default). NEXT_PUBLIC_API_BASE stays empty unless the API is served from
# its own host.
ARG NEXT_PUBLIC_API_BASE=
ARG API_PROXY_TARGET=http://api:8000
# The /api proxy must accept the uploads the API accepts (next.config.mjs).
ARG MAX_UPLOAD_MB=200
ENV NEXT_PUBLIC_API_BASE=$NEXT_PUBLIC_API_BASE
ENV API_PROXY_TARGET=$API_PROXY_TARGET
ENV MAX_UPLOAD_MB=$MAX_UPLOAD_MB

RUN npm run build

FROM node:22-alpine@sha256:4e5e4d771c83a7427bf92fa7706b43a3bb0e0374ff2583319a4af2e46e05e694
# Alpine security fixes published after the base digest was pinned, e.g.
# busybox 1.38.0-r10 for CVE-2026-38753. OS_PACKAGES_REFRESH is referenced so
# a new value (CI passes the date) rebuilds this layer instead of restoring a
# stale one from the build cache.
ARG OS_PACKAGES_REFRESH=local
RUN echo "OS package refresh: ${OS_PACKAGES_REFRESH}" && apk upgrade --no-cache
# The server only runs `node server.js`. npm, npx, corepack and yarn come
# with the base image and bundle their own dependency trees (tar,
# cross-spawn, brace-expansion, ...) that image scanners report as
# vulnerable; nothing uses them at runtime, so they are removed.
RUN rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack \
      /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack \
      /usr/local/bin/yarn /usr/local/bin/yarnpkg /opt/yarn-*
WORKDIR /app
# HOSTNAME: Docker sets it to the container id, and the standalone server
# binds to it - pin 0.0.0.0 so the port (and the health check) answer on
# every interface.
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    HOSTNAME=0.0.0.0 \
    PORT=3000

COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
COPY --from=build /app/public ./public

# Next.js standalone ships a stock `node` user (uid 1000); the server binds
# 3000 and writes nothing at runtime.
USER node

EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD node -e "fetch('http://127.0.0.1:3000/fa/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

CMD ["node", "server.js"]
