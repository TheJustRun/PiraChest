#!/usr/bin/env bash
set -euo pipefail

PREFIX="${PREFIX:-/opt/min}"
SRC="${SRC:-$PWD/_deps}"
OS="$(uname -s)"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
export GIT_TERMINAL_PROMPT=0
[ "$OS" = Darwin ] && export PKG_CONFIG_LIBDIR="$PREFIX/lib/pkgconfig"
JOBS="$(getconf _NPROCESSORS_ONLN)"
mkdir -p "$SRC"

retry() {
  local i
  for i in 1 2 3 4; do
    "$@" && return 0
    echo "attempt $i failed: $*" >&2
    sleep $((i * 15))
  done
  return 1
}

gclone() {
  retry bash -c 'rm -rf "${@: -1}"; exec git clone "$@"' _ "$@"
}

fetch() {
  local url="$1" name="$2"
  rm -rf "$SRC/$name"
  mkdir -p "$SRC/$name"
  retry curl -fsSL --retry 3 --retry-all-errors -o "$SRC/$name.tar" "$url"
  tar -xf "$SRC/$name.tar" -C "$SRC/$name" --strip-components=1
  rm -f "$SRC/$name.tar"
}

mbuild() {
  local dir="$1"; shift
  ( cd "$dir"
    meson setup build --prefix="$PREFIX" --libdir=lib --buildtype=release --strip \
      -Db_lto=${LTO:-true} -Db_ndebug=true -Ddefault_library=${DEFAULT_LIBRARY:-shared} "$@"
    meson install -C build )
}

abuild() {
  local dir="$1"; shift
  ( cd "$dir"
    ./configure --prefix="$PREFIX" --libdir="$PREFIX/lib" --disable-static --enable-shared "$@"
    make -j"$JOBS"
    make install-strip )
}

if [ "$OS" = Darwin ]; then
  fetch https://github.com/mm2/Little-CMS/releases/download/lcms2.16/lcms2-2.16.tar.gz lcms2
  abuild "$SRC/lcms2" --without-jpeg --without-tiff

  fetch https://github.com/freetype/freetype/archive/refs/tags/VER-2-13-3.tar.gz freetype
  mbuild "$SRC/freetype" -Dzlib=disabled -Dbzip2=disabled -Dpng=disabled -Dharfbuzz=disabled -Dbrotli=disabled

  fetch https://github.com/harfbuzz/harfbuzz/releases/download/10.2.0/harfbuzz-10.2.0.tar.xz harfbuzz
  mbuild "$SRC/harfbuzz" -Dglib=disabled -Dgobject=disabled -Dicu=disabled -Dgraphite=disabled \
    -Dfreetype=enabled -Dcoretext=disabled -Dcairo=disabled -Dchafa=disabled \
    -Dtests=disabled -Ddocs=disabled -Dbenchmark=disabled -Dutilities=disabled -Dintrospection=disabled

  fetch https://github.com/fribidi/fribidi/releases/download/v1.0.16/fribidi-1.0.16.tar.xz fribidi
  mbuild "$SRC/fribidi" -Ddocs=false -Dbin=false -Dtests=false

  fetch https://github.com/libass/libass/releases/download/0.17.4/libass-0.17.4.tar.xz libass
  abuild "$SRC/libass" --disable-fontconfig --disable-directwrite --enable-coretext \
    --disable-require-system-font-provider --disable-libunibreak
fi

gclone --depth 1 -b 1.5.1 https://code.videolan.org/videolan/dav1d "$SRC/dav1d"
mbuild "$SRC/dav1d" -Denable_tools=false -Denable_tests=false -Denable_examples=false

gclone --depth 1 -b v7.351.0 --recurse-submodules --shallow-submodules \
  https://github.com/haasn/libplacebo "$SRC/libplacebo"
mbuild "$SRC/libplacebo" \
  -Dvulkan=disabled -Dd3d11=disabled -Dshaderc=disabled -Dglslang=disabled \
  -Dopengl=enabled -Dlcms=enabled -Dlibdovi=disabled -Dunwind=disabled \
  -Ddemos=false -Dtests=false -Dbench=false -Dfuzz=false

if [ "$OS" = Darwin ]; then FFT=vdsp; else FFT=builtin; fi
gclone --depth 1 -b v4.0.0 https://github.com/breakfastquay/rubberband "$SRC/rubberband"
mbuild "$SRC/rubberband" -Dfft="$FFT" -Dresampler=builtin \
  -Dcmdline=disabled -Dladspa=disabled -Dlv2=disabled -Dvamp=disabled -Djni=disabled

if [ "$OS" = Linux ]; then
  fetch https://archive.ubuntu.com/ubuntu/pool/universe/libd/libdisplay-info/libdisplay-info_0.1.1.orig.tar.gz libdisplay-info
  mbuild "$SRC/libdisplay-info"
fi
