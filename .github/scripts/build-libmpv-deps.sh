#!/usr/bin/env bash
# Builds the libraries libmpv needs, from source, with only the backends we use.
# Distro packages are either too old (Ubuntu 22.04) or drag in heavy extras
# (MSYS2 libplacebo pulls shaderc + vulkan-loader, ~10 MB of DLLs we never call).
# Expects meson, ninja, python3 + jinja2, git, nasm, pkg-config and lcms2 headers.
set -euo pipefail

PREFIX="${PREFIX:-/opt/min}"
SRC="${SRC:-$PWD/_deps}"
export PKG_CONFIG_PATH="$PREFIX/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
mkdir -p "$SRC"

mbuild() { # <dir> <meson args...>
  local dir="$1"; shift
  ( cd "$dir"
    meson setup build --prefix="$PREFIX" --libdir=lib --buildtype=release --strip \
      -Db_lto=${LTO:-true} -Db_ndebug=true -Ddefault_library=${DEFAULT_LIBRARY:-shared} "$@"
    meson install -C build )
}

# AV1 decoder (FFmpeg 8 needs dav1d >= 1.0)
git clone --depth 1 -b 1.5.1 https://code.videolan.org/videolan/dav1d "$SRC/dav1d"
mbuild "$SRC/dav1d" -Denable_tools=false -Denable_tests=false -Denable_examples=false

# GPU renderer: OpenGL backend only (mpv is built without Vulkan/D3D11 here)
git clone --depth 1 -b v7.351.0 --recurse-submodules --shallow-submodules \
  https://github.com/haasn/libplacebo "$SRC/libplacebo"
mbuild "$SRC/libplacebo" \
  -Dvulkan=disabled -Dd3d11=disabled -Dshaderc=disabled -Dglslang=disabled \
  -Dopengl=enabled -Dlcms=enabled -Dlibdovi=disabled -Dunwind=disabled \
  -Ddemos=false -Dtests=false -Dbench=false -Dfuzz=false

# Pitch-preserving speed changes: built-in FFT/resampler, no extra deps
if [ "$(uname -s)" = Darwin ]; then FFT=vdsp; else FFT=builtin; fi
git clone --depth 1 -b v4.0.0 https://github.com/breakfastquay/rubberband "$SRC/rubberband"
mbuild "$SRC/rubberband" -Dfft="$FFT" -Dresampler=builtin \
  -Dcmdline=disabled -Dladspa=disabled -Dlv2=disabled -Dvamp=disabled -Djni=disabled

# mpv's DRM/VAAPI path needs libdisplay-info, which Ubuntu 22.04 does not ship.
# Build it from the Ubuntu source tarball so the 22.04 glibc floor is preserved.
if [ "$(uname -s)" = Linux ]; then
  curl -fsSL -o "$SRC/libdisplay-info.tar.gz" \
    https://archive.ubuntu.com/ubuntu/pool/universe/libd/libdisplay-info/libdisplay-info_0.1.1.orig.tar.gz
  mkdir -p "$SRC/libdisplay-info"
  tar -xzf "$SRC/libdisplay-info.tar.gz" -C "$SRC/libdisplay-info" --strip-components=1
  mbuild "$SRC/libdisplay-info"
fi
