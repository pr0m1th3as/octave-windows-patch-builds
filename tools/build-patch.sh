#!/usr/bin/env bash
#
# Build GNU Octave for Windows with patches applied.  Runs inside the
# mxe-octave image, from the repository's checkout.
#
# Usage: tools/build-patch.sh REQUEST_DIR OUT_DIR
#
# REQUEST_DIR holds request.json and patches/, as written by
# tools/parse-request.py.  OUT_DIR receives the 7z, the source tarball of
# the patched Octave it was built from, and result.json, which names what
# was built.  JOBS sets the number of parallel jobs.

set -euo pipefail

req=$(cd "$1" && pwd)
mkdir -p "$2"
out=$(cd "$2" && pwd)
jobs=${JOBS:-$(( $(nproc) + 1 ))}
mxe=/opt/mxe-octave
work=$(mktemp -d)

field () {
  python3 -c 'import json,sys; d=json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."): d=d[k]
print(d)' "$req/request.json" "$1"
}

kind=$(field base.kind)
value=$(field base.value)

## 1. Octave's sources at the requested base.
src=$work/octave
if [ "$kind" = branch ]; then
  git clone --quiet --depth 1 --branch "$value" \
    https://github.com/gnu-octave/octave.git "$src"
  built_on="branch \`$value\` at mirror commit \`$(git -C "$src" rev-parse --short=12 HEAD)\`"
  summary=$(git -C "$src" log -1 --format=%s)
else
  # The files of that one revision, not a clone: a clone over HTTPS stops
  # at the old file names with a doubled slash in Octave's history, which
  # current Mercurial refuses.  A repository with that revision as its only
  # commit lets hg import apply the patches as usual.
  wget --quiet --tries=3 -O "$work/octave.tar.gz" \
    "https://hg.savannah.gnu.org/hgweb/octave/archive/$value.tar.gz"
  mkdir "$src"
  tar -xzf "$work/octave.tar.gz" -C "$src" --strip-components=1
  node=$(sed -n 's/^node: //p' "$src/.hg_archival.txt")
  rm -f "$src/.hg_archival.txt"
  hg init "$src"
  (cd "$src" && find . -path ./.hg -prune -o -type f -print0 \
     | xargs -0 hg add --quiet)
  hg -R "$src" commit --quiet -u octave-windows-patch-builds \
    -m "Octave at Mercurial revision $node"
  built_on="Mercurial revision \`${node:0:12}\`"
  summary=
fi

## 2. The patches, in order.  They are applied with the same tolerance as
## hg import, up to 2 lines of fuzz, and those that needed it are named.
## On a Mercurial base each is committed, as hg import does by default:
## hg refuses to import over uncommitted changes.
python3 -c 'import json,sys
for p in json.load(open(sys.argv[1]))["patches"]: print(p["file"], p["name"])' \
  "$req/request.json" > "$work/order"
: > "$work/fuzz"
while read -r patch name; do
  file=$req/patches/$patch
  if [ "$kind" = branch ]; then
    if ! git -C "$src" apply --verbose "$file"; then
      echo "git apply refused $name; trying patch with fuzz"
      patch -d "$src" -p1 --fuzz=2 --forward --no-backup-if-mismatch \
        -i "$file" | tee "$work/applied"
      grep -q "with fuzz" "$work/applied" && echo "$name" >> "$work/fuzz"
    fi
  else
    hg -R "$src" import --config ui.username=octave-windows-patch-builds \
      "$file" 2>&1 | tee "$work/applied"
    [ "${PIPESTATUS[0]}" -eq 0 ] || exit 1
    grep -q "with fuzz" "$work/applied" && echo "$name" >> "$work/fuzz"
  fi
done < "$work/order"

## 3. A native build, to make the source tarball mxe-octave builds from.
## On a Mercurial base, name Octave's revision rather than the local
## repository's in the version information.
if [ "$kind" = hg ]; then
  rm -rf "$src/.hg"
  echo "${node:0:12}+" > "$src/HG-ID"
fi
(cd "$src" && ./bootstrap)
mkdir "$work/native"
(cd "$work/native" && "$src/configure" --quiet && make -j "$jobs" all \
   && make dist-lzip DIST_IGNORE_HG_STATE=1)
tarball=$(cd "$work/native" && ls octave-*.tar.lz)
version=${tarball#octave-}
version=${version%.tar.lz}

## 4. The Windows build.  The image is configured for the default branch;
## a stable-branch tarball needs mxe-octave's stable package instead.
cd "$mxe"
target=
for pkg in default-octave stable-octave; do
  if grep -q "^\$(PKG)_VERSION  *:= *$version\$" "src/$pkg.mk"; then
    target=$pkg
  fi
done
if [ -z "$target" ]; then
  echo "mxe-octave has no package for Octave $version" >&2
  exit 1
fi
if [ "$target" = stable-octave ]; then
  ./configure --with-ccache --enable-octave=stable --enable-devel-tools
fi
cp "$work/native/$tarball" "$out/"
mv "$work/native/$tarball" pkg/
touch "src/$target.mk"
make JOBS="$jobs" "$target"
make binary-dist-files

## 5. Keep packages installed from this build inside this build.  The
## folder's name holds the minute mxe-octave made it in, so take it from
## dist/ rather than asking make for it again.
name=$(cd dist && ls -d octave-*/ | head -n 1)
name=${name%/}
cat >> "dist/$name/mingw64/share/octave/site/m/startup/octaverc" <<'EOF'

## octave-windows-patch-builds: packages installed with this test build
## stay inside its folder and never touch another Octave's packages.
[~, ~] = mkdir (fullfile (OCTAVE_HOME, 'patch-build-packages'));
pkg ('prefix', fullfile (OCTAVE_HOME, 'patch-build-packages'), ...
     fullfile (OCTAVE_HOME, 'patch-build-packages'));
pkg ('local_list', fullfile (OCTAVE_HOME, 'patch-build-packages', ...
                             'octave_packages'));
EOF

(cd dist && p7zip -k "$name")
mv "dist/$name.7z" "$out/"

python3 - "$out/result.json" "$name.7z" "$tarball" "$built_on" "$summary" "$version" "$work/fuzz" <<'EOF'
import json, sys
path, archive, source, built_on, summary, version, fuzz = sys.argv[1:]
fuzzy = [l.strip() for l in open(fuzz) if l.strip()]
json.dump({"archive": archive, "source": source, "built_on": built_on,
           "summary": summary, "version": version, "fuzz": fuzzy},
          open(path, "w"), indent=2)
EOF
