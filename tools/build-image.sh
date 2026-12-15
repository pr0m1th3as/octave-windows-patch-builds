#!/usr/bin/env bash
#
# Build the mxe-octave image locally with Podman.
#
# Usage: tools/build-image.sh MXE_CLONE MXE_REVISION [TAG]
#
#   MXE_CLONE     a local Mercurial clone of mxe-octave
#   MXE_REVISION  the mxe-octave revision to build (short or full hash)
#   TAG           image tag (default: ghcr.io/pr0m1th3as/octave-windows-patch-builds/mxe:REV)
#
# Only the tracked files of MXE_CLONE at MXE_REVISION go into the image
# (hg archive), never its working copy, which holds files generated with
# local paths.  The clone's pkg/ folder of downloaded sources is mounted
# during the build and is not kept in the image.

set -euo pipefail

if [ $# -lt 2 ] || [ $# -gt 3 ]; then
  echo "usage: $0 MXE_CLONE MXE_REVISION [TAG]" >&2
  exit 2
fi

clone=$(cd "$1" && pwd)
rev=$(hg -R "$clone" log -r "$2" --template '{node|short}')
tag=${3:-ghcr.io/pr0m1th3as/octave-windows-patch-builds/mxe:$rev}
context=$(cd "$(dirname "$0")/../image" && pwd)

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

hg -R "$clone" archive -r "$rev" "$work/mxe"
rm -f "$work/mxe/.hg_archival.txt"
echo "$rev" > "$work/mxe/HG-ID"

podman build \
  --build-context mxe="$work/mxe" \
  --build-context pkg="$clone/pkg" \
  --build-arg MXE_REVISION="$rev" \
  --tag "$tag" \
  "$context"

echo "built $tag"
