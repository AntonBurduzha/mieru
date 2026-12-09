# syntax=docker/dockerfile:1
# The dashboard's built files and the script that installs them on the server
# (frontend.md section 3). No server runs from it: ops/deploy.sh runs it once per deploy.
# Build context: the repo root, as for apps/backend/Dockerfile.

FROM node:24-slim AS build
RUN npm install --global pnpm@12.11.2
WORKDIR /repo/apps/web
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
RUN --mount=type=cache,target=/pnpm-store \
    pnpm install --frozen-lockfile --store-dir /pnpm-store
# Only what vite build reads. CI's web job checks the types, so tsc doesn't run here
COPY apps/web/index.html apps/web/vite.config.ts apps/web/tsconfig.json \
     apps/web/tsconfig.app.json apps/web/tsconfig.node.json ./
COPY apps/web/public ./public
COPY apps/web/scripts ./scripts
COPY apps/web/src ./src
RUN pnpm build:dist && rm -rf dist/.vite

# busybox: a shell, cp, mv -T and find for install.sh, in about 4 MB
FROM busybox:1.37.0
COPY --from=build /repo/apps/web/dist /web
COPY apps/web/deploy/install.sh /usr/local/bin/install-web
# The deploy user's uid replaces this at run time (--user); never root either way
USER 65534:65534
ENTRYPOINT ["install-web"]
