#!/bin/sh
set -eu
export MINIO_ROOT_USER MINIO_ROOT_PASSWORD
MINIO_ROOT_USER="$(cat /run/secrets/minio-admin-user)"
MINIO_ROOT_PASSWORD="$(cat /run/secrets/minio-admin-password)"
exec minio server /data --address :9000
