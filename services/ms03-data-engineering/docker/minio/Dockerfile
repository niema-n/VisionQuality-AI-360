FROM golang:1.24.8-bookworm AS build
ENV CGO_ENABLED=0
RUN git clone --quiet --depth 1 --branch RELEASE.2025-10-15T17-29-55Z https://github.com/minio/minio.git /src/minio \
 && test "$(git -C /src/minio rev-parse HEAD)" = 9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a \
 && git clone --quiet --depth 1 --branch RELEASE.2025-08-13T08-35-41Z https://github.com/minio/mc.git /src/mc \
 && test "$(git -C /src/mc rev-parse HEAD)" = 7394ce0dd2a80935aded936b09fa12cbb3cb8096
WORKDIR /src/minio
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    go build -p 2 -mod=readonly -trimpath -ldflags "$(go run buildscripts/gen-ldflags.go)" -o /out/minio .
WORKDIR /src/mc
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    go build -p 2 -mod=readonly -trimpath -ldflags "$(go run buildscripts/gen-ldflags.go)" -o /out/mc .

FROM python:3.13-slim-bookworm
COPY --from=build /out/minio /out/mc /usr/local/bin/
COPY --from=build /src/minio/LICENSE /usr/share/licenses/minio/LICENSE
COPY --from=build /src/mc/LICENSE /usr/share/licenses/mc/LICENSE
COPY server.sh init.sh policy.json /opt/ms03/
RUN install -d -o 10001 -g 10001 /data
ENV HOME=/tmp MINIO_BROWSER=off MINIO_UPDATE=off
USER 10001:10001
ENTRYPOINT ["sh", "/opt/ms03/server.sh"]
