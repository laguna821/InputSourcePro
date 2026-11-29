#!/bin/sh
set -eu
build=${1:?Specify an output directory for the temporary test tool}
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
mkdir -p "$build"
wayland-scanner client-header "$here/virtual-keyboard-unstable-v1.xml" "$build/virtual-keyboard-client.h"
wayland-scanner private-code "$here/virtual-keyboard-unstable-v1.xml" "$build/virtual-keyboard-protocol.c"
cc -O2 -Wall -Wno-unused-parameter -I"$build" "$here/fixed_keys.c" "$build/virtual-keyboard-protocol.c" \
    -o "$build/fixed-keys" $(pkg-config --cflags --libs wayland-client xkbcommon x11 xtst)
