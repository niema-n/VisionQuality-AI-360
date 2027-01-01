#!/bin/sh
set -eu
user="$(cat /run/secrets/minio-app-user)"
password="$(cat /run/secrets/minio-app-password)"
export MC_HOST_local
MC_HOST_local="http://$(cat /run/secrets/minio-admin-user):$(cat /run/secrets/minio-admin-password)@object-storage:9000"
run_mc() {
    stage="$1"
    shift
    if ! mc --quiet "$@" >/dev/null 2>&1; then
        printf 'MinIO initialization failed at %s\n' "$stage" >&2
        exit 1
    fi
}
run_mc create-bucket mb --ignore-existing local/ms03-publications
run_mc set-private anonymous set none local/ms03-publications
run_mc create-policy admin policy create local ms03-objects /opt/ms03/policy.json
run_mc create-user admin user add local "$user" "$password"
run_mc attach-policy admin policy attach local ms03-objects --user "$user"
printf 'MinIO private bucket and publication policy ready.\n'
