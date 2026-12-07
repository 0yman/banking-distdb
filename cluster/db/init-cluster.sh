#!/bin/sh
# One-time bootstrap; a later compose up must not reinitialize saved data.
set -eu
attempt=1
while [ "$attempt" -le 30 ]; do
    if output=$(/cockroach/cockroach init --insecure --host=roach1:26257 2>&1); then
        printf '%s\n' "$output"
        exit 0
    fi
    case "$output" in
        *"already been initialized"*|*"already initialized"*)
            echo 'Cluster already initialized; retaining existing data.'
            exit 0 ;;
    esac
    printf 'Init attempt %s: %s\n' "$attempt" "$output"
    attempt=$((attempt + 1))
    sleep 2
done
echo 'Cluster initialization failed.' >&2
exit 1
