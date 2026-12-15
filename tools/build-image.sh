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
# local paths.  The clone's pkg/ folder of downloaded sources goes into the
# image too, except Octave's own tarballs, which each build makes itself.

set -euo pipefail

if [ $# -lt 2 ] || [ $# -gt 3 ]; then
  echo "usage: $0 MXE_CLONE MXE_REVISION [TAG]" >&2
  exit 2
fi

clone=$(cd "$1" && pwd)
rev=$(hg -R "$clone" log -r "$2" --template '{node|short}')
tag=${3:-ghcr.io/pr0m1th3as/octave-windows-patch-builds/mxe:$rev}
context=$(cd "$(dirname "$0")/../image" && pwd)

# Hard links need the work folder on the same file system as the clone.
work=$(mktemp -d "$(dirname "$clone")/.build-image.XXXXXX")
trap 'rm -rf "$work"' EXIT

hg -R "$clone" archive -r "$rev" "$work/mxe"
rm -f "$work/mxe/.hg_archival.txt"
echo "$rev" > "$work/mxe/HG-ID"

mkdir "$work/pkg"
for f in "$clone"/pkg/*; do
  case $(basename "$f") in
    octave-[0-9]*.tar.*) ;;
    *) ln "$f" "$work/pkg/" ;;
  esac
done

podman build \
  --build-context mxe="$work/mxe" \
  --build-context pkg="$work/pkg" \
  --build-arg MXE_REVISION="$rev" \
  --tag "$tag" \
  "$context"

echo "built $tag"
