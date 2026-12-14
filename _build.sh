#!/bin/sh
# Build .config.<suffix> without modifying the interactive .config.
set -eu
cd "$(dirname "$0")"

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 <config suffix>" >&2
    exit 2
fi
profile=$1
case "$profile" in
    ''|.|..|*[!a-zA-Z0-9._-]*) echo "Invalid config suffix: $profile" >&2; exit 2 ;;
esac
config=".config.$profile"
out="out/$profile"
if [ ! -f "$config" ]; then
    echo "Configuration $config not found" >&2
    exit 1
fi
if [ -L "$out" ]; then
    echo "Refusing to build through symlink: $out" >&2
    exit 1
fi

mkdir -p "$out" outfw
export KCONFIG_CONFIG="$PWD/$out/.config"
if [ ! -f "$KCONFIG_CONFIG" ] || ! cmp -s "$config" "$out/profile.config"; then
    cp "$config" "$KCONFIG_CONFIG"
fi
make "OUT=$out/" olddefconfig
cp "$config" "$out/profile.config"

# Refresh version metadata even when only Git HEAD changed.
rm -f "$out/compile_time_request.o" "$out/klipper.bin" "$out/klipper.uf2" "$out/klipper.elf.hex"
make -j"${JOBS:-2}" "OUT=$out/"
for image in klipper.bin klipper.uf2 klipper.elf.hex klipper.elf; do
    if [ -f "$out/$image" ]; then
        cp "$out/$image" "outfw/${profile}_$image"
        exit 0
    fi
done
echo "No firmware produced for $profile" >&2
exit 1
