#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 2 ]]; then
    printf 'Usage: bash %s <env-file> <image@sha256:digest>\n' "${0##*/}" >&2
    exit 2
fi

env_file=$1
if [[ ! -f "$env_file" || ! -r "$env_file" ]]; then
    printf 'Cannot read the dev-server environment file.\n' >&2
    exit 2
fi

if [[ ! "$2" =~ ^[^[:space:]@]+@sha256:[0-9a-f]{64}$ ]]; then
    printf 'Supply an image pinned by its SHA-256 digest.\n' >&2
    exit 2
fi
export PAP_IMAGE="$2"

release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
compose=(docker compose --project-name pap-dev-server --project-directory "$release_dir"
    --env-file "$env_file" -f "$release_dir/compose.dev-server.yaml")

"${compose[@]}" config --quiet
if ! "${compose[@]}" config --environment | grep -E '^POSTGRES_PASSWORD=.' >/dev/null; then
    printf 'Set POSTGRES_PASSWORD in the dev-server environment file.\n' >&2
    exit 2
fi
"${compose[@]}" pull
"${compose[@]}" up --detach --wait --wait-timeout 180
