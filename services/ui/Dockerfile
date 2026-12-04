FROM node:22.22.0-alpine AS build
WORKDIR /repo/services/ui
COPY services/ui/package.json services/ui/package-lock.json ./
RUN npm ci
COPY services/ui/ ./
COPY jobs/ingestion/snapshot/kb_snapshot.jsonl.gz /repo/jobs/ingestion/snapshot/kb_snapshot.jsonl.gz
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.28.2-alpine
USER root
RUN apk upgrade --no-cache
COPY --from=build /repo/services/ui/dist/ /usr/share/nginx/html/
COPY services/ui/nginx.conf /etc/nginx/conf.d/default.conf
COPY services/ui/start.sh /opt/ui/start.sh
USER 101:101
EXPOSE 8080
ENTRYPOINT ["/bin/sh", "/opt/ui/start.sh"]
