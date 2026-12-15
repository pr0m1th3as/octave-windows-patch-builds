#!/usr/bin/env bash
#
# Search a locally built image for traces of the machine that built it,
# before it is pushed anywhere.
#
# Usage: tools/check-image.sh TAG PATTERN [PATTERN ...]
#
# Every regular file of the image, hidden and binary files included, is
# searched for each PATTERN (fixed strings), and so are the image's history
# and settings, except the local storage paths that Podman reports in
# GraphDriver, which are not part of the image.  Exit status 0 means no
# pattern was found anywhere; 1 means at least one was, and the matches are
# listed.  Run it as the user who built the image.

set -euo pipefail

if [ $# -lt 2 ]; then
  echo "usage: $0 TAG PATTERN [PATTERN ...]" >&2
  exit 2
fi

tag=$1
shift

found=0

if ! podman image inspect "$tag" | python3 -c '
import json, sys
info = json.load(sys.stdin)[0]
info.pop("GraphDriver", None)
text = json.dumps(info)
bad = [p for p in sys.argv[1:] if p in text]
for p in bad:
    print("FOUND in settings:", p)
sys.exit(1 if bad else 0)' "$@"; then
  found=1
fi

if podman history --no-trunc --format '{{.CreatedBy}}' "$tag" \
   | grep -F -e "$(printf '%s\n' "$@")" > /dev/null; then
  echo "FOUND in history"
  found=1
fi

# Rootless Podman can mount an image only inside its user namespace.
if ! podman unshare python3 - "$tag" "$@" <<'EOF'
import os, subprocess, sys
tag, patterns = sys.argv[1], [p.encode() for p in sys.argv[2:]]
root = subprocess.run(["podman", "image", "mount", tag], capture_output=True,
                      text=True, check=True).stdout.strip()
hits = []
try:
    for folder, _, names in os.walk(root):
        for name in names:
            path = os.path.join(folder, name)
            if os.path.islink(path) or not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                data = f.read()
            for p in patterns:
                if p in data:
                    hits.append((p.decode(), path[len(root):]))
finally:
    subprocess.run(["podman", "image", "unmount", tag], capture_output=True)
for p, path in hits:
    print(f"FOUND in files: {p}: {path}")
sys.exit(1 if hits else 0)
EOF
then
  found=1
fi

if [ "$found" -eq 0 ]; then
  echo "clean: no pattern found in $tag"
fi
exit "$found"
