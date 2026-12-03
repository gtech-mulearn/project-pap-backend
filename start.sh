#!/usr/bin/env bash
# Build and start the dev-server stack from the commit checked out next to this script.
# Usage: bash start.sh <env-file>
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: bash %s <env-file>\n' "${0##*/}" >&2
    exit 2
fi

env_file=$1
if [[ ! -f "$env_file" || ! -r "$env_file" ]]; then
    printf 'Cannot read the dev-server environment file.\n' >&2
    exit 2
fi

release_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
compose=(docker compose --project-name pap-dev-server --project-directory "$release_dir"
    --env-file "$env_file" -f "$release_dir/compose.dev-server.yaml")

"${compose[@]}" config --quiet
if ! "${compose[@]}" config --environment | grep -E '^POSTGRES_PASSWORD=.' >/dev/null; then
    printf 'Set POSTGRES_PASSWORD in the dev-server environment file.\n' >&2
    exit 2
fi
"${compose[@]}" build --pull
"${compose[@]}" up --detach --remove-orphans --wait --wait-timeout 180
