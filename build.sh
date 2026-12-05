#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
output=${1:-"$repo/dist"}
profile=${2:-desktop}
case "$profile" in
    base) image_name=nanite-os-trixie-amd64 ;;
    desktop) image_name=nanite-desktop-trixie-amd64 ;;
    *) echo "Usage: $0 [output-directory] [base|desktop]" >&2; exit 2 ;;
esac
mkdir -p -- "$output"
output=$(cd -- "$output" && pwd -P)
exec {output_lock}>"$output/.nanite-build.lock"
flock "$output_lock"
image=nanite-live-build:trixie

if [[ $(uname -m) != x86_64 ]]; then
    echo 'The Nanite builder requires an x86-64 Docker host.' >&2
    exit 1
fi

echo 'Preparing the Debian Trixie build container.'
docker build --tag "$image" --file "$repo/dockerfile" "$repo/phase1" \
    > "$output/container-build.log" 2>&1 || {
    tail -40 "$output/container-build.log" >&2
    exit 1
}

echo "Building Nanite OS. Log: $output/build.log"
docker run --rm --init --cpus 3 --memory 4g \
    --cap-add SYS_ADMIN --security-opt apparmor=unconfined \
    --mount "type=volume,src=nanite-live-build-cache-trixie-amd64,dst=/build/cache" \
    --mount "type=bind,src=$repo,dst=/source,readonly" \
    --mount "type=bind,src=$output,dst=/artifacts" \
    -e "NANITE_PROFILE=$profile" \
    -e "ARTIFACT_UID=$(id -u)" -e "ARTIFACT_GID=$(id -g)" \
    "$image" sh -ec 'cp /source/phase1/build-in-container.sh /build/build.sh
    exec sh /build/build.sh' \
    > "$output/build.log" 2>&1 || {
    tail -50 "$output/build.log" >&2
    exit 1
}

printf 'ISO: %s/%s.iso\n' "$output" "$image_name"
