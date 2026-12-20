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

# The stage the build is in, kept in OUT_DIR so that a failure can name it.
stage () { printf '%s\n' "$1" > "$out/stage"; echo "=== $1"; }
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

## 1. Octave's sources at the requested base, always from the git mirror.
stage "fetching Octave's sources"
## A Mercurial revision is looked up in the map from Mercurial changesets to
## the mirror's commits that this repository publishes.
mirror=https://github.com/gnu-octave/octave.git
map_url=${HG_GIT_MAP_URL:-https://github.com/pr0m1th3as/octave-windows-patch-builds/releases/download/hg-git-map/hg-git-map.txt.gz}
src=$work/octave
if [ "$kind" = branch ]; then
  git clone --quiet --depth 1 --branch "$value" "$mirror" "$src"
  built_on="branch \`$value\` at mirror commit \`$(git -C "$src" rev-parse --short=12 HEAD)\`"
else
  wget --quiet --tries=3 -O "$work/map.gz" "$map_url"
  zcat "$work/map.gz" | awk -v r="$value" 'index($1, r) == 1' > "$work/found"
  if [ "$(wc -l < "$work/found")" -ne 1 ]; then
    echo "Mercurial revision $value is not in the map (or is ambiguous):" >&2
    echo "it may be newer than the map's last update, or on a branch the" >&2
    echo "git mirror does not carry." >&2
    exit 1
  fi
  read -r node sha < "$work/found"
  git init --quiet "$src"
  git -C "$src" fetch --quiet --depth 1 "$mirror" "$sha"
  git -C "$src" checkout --quiet FETCH_HEAD
  built_on="Mercurial revision \`${node:0:12}\` (mirror commit \`${sha:0:12}\`)"
fi
summary=$(git -C "$src" log -1 --format=%s)

## 2. The patches, in order, with the same tolerance as hg import: up to 2
## lines of fuzz.  Those that needed it are named in the result.
python3 -c 'import json,sys
for p in json.load(open(sys.argv[1]))["patches"]: print(p["file"], p["name"])' \
  "$req/request.json" > "$work/order"
: > "$work/fuzz"
n=0
while read -r patch name; do
  n=$((n + 1))
  stage "applying patch $n, \`$name\`"
  file=$req/patches/$patch
  if ! git -C "$src" apply --verbose "$file"; then
    echo "git apply refused $name; trying patch with fuzz"
    patch -d "$src" -p1 --fuzz=2 --forward --no-backup-if-mismatch \
      -i "$file" | tee "$work/applied"
    grep -q "with fuzz" "$work/applied" && echo "$name" >> "$work/fuzz"
  fi
done < "$work/order"

## 3. A native build, to make the source tarball mxe-octave builds from.
## On a Mercurial base, the version information names that revision.
if [ "$kind" = hg ]; then
  echo "${node:0:12}+" > "$src/HG-ID"
fi
## Autoconf comes from mxe-octave, not from Debian: the configure script that
## Debian's 2.72 generates drops -lmingwex from the Fortran libraries, and
## Octave's DLLs then take the complex functions of UCRT, which give wrong
## results, instead of those of mingw-w64.
mkdir "$work/autoconf"
for tool in autoconf autoheader autom4te autoreconf; do
  ln -s "$mxe/usr/bin/$tool" "$work/autoconf/$tool"
done
export PATH="$work/autoconf:$PATH"
stage "running bootstrap and configure for the native build"
## bootstrap clones gnulib from Savannah and checks out the GNULIB_REVISION
## that Octave's bootstrap.conf pins.  If Savannah fails, the clone leaves no
## gnulib-tool behind: the same revision is then cloned from a mirror.
gnulib_mirror=${GNULIB_MIRROR_URL:-https://github.com/coreutils/gnulib.git}
if ! (cd "$src" && ./bootstrap); then
  if [ -f "$src/gnulib/gnulib-tool" ]; then
    exit 1
  fi
  echo "cloning gnulib from Savannah failed; trying $gnulib_mirror"
  rm -rf "$src/gnulib"
  (cd "$src" && GNULIB_URL=$gnulib_mirror ./bootstrap)
fi
mkdir "$work/native"
(cd "$work/native" && "$src/configure" --quiet)
stage "the native build and its source tarball (make dist-lzip)"
(cd "$work/native" && make -j "$jobs" all && make dist-lzip DIST_IGNORE_HG_STATE=1)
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
stage "the cross build of Octave for Windows (mxe-octave)"
make JOBS="$jobs" "$target"
stage "assembling and packing the Windows distribution"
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
rm -f "$out/stage"
