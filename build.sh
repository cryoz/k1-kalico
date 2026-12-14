#!/bin/sh
set -eu
cd "$(dirname "$0")"

if [ "$#" -eq 0 ]; then
    set -- bed noz mcu
fi
for profile in "$@"; do
    ./_build.sh "$profile"
done
