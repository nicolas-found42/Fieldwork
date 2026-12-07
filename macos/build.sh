#!/bin/sh
set -eu

portable=false
if [ "${1:-}" = --portable ]; then
    portable=true
    shift
fi
if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Usage: macos/build.sh [--portable] /path/to/Fieldwork.app' >&2
    exit 2
fi
case "$1" in
    *.app) ;;
    *) printf '%s\n' 'The destination must end in .app.' >&2; exit 2 ;;
esac
bundle=$1
if [ -e "$bundle" ] || [ -L "$bundle" ]; then
    printf '%s\n' 'Choose a new bundle path.' >&2
    exit 2
fi

source_root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
staged="$build/Fieldwork.app"
resources="$staged/Contents/Resources"
mkdir -p "$resources/public" "$resources/fixtures" "$staged/Contents/MacOS"

cp "$source_root/macos/Info.plist" "$staged/Contents/Info.plist"
identity=${FIELDWORK_SIGNING_IDENTITY:--}
if "$portable"; then
    "$source_root/macos/bundle_python.sh" "$build" "$staged" "$identity"
    cp "$source_root/macos/bundled_service.py" "$resources/"
    python="$build/python/bin/python3"
    architecture=arm64
    plutil -insert FieldworkBundledPython -bool YES "$staged/Contents/Info.plist"
else
    python=$(command -v "${FIELDWORK_PYTHON:-python3}")
    "$python" -c 'import sys; sys.exit(not sys.version_info >= (3, 11))'
    architecture=$(uname -m)
    plutil -insert FieldworkPython -string "$python" "$staged/Contents/Info.plist"
    voice_cli=${FIELDWORK_VOICE_CLI:-"$source_root/.voice/bin/mlx_whisper"}
    if [ -x "$voice_cli" ]; then
        plutil -insert FieldworkVoiceCLI -string "$voice_cli" "$staged/Contents/Info.plist"
    fi
    if [ -n "${FIELDWORK_MANAGED_PROFILE:-}" ]; then
        plutil -insert FieldworkManagedProfile -string "$FIELDWORK_MANAGED_PROFILE" "$staged/Contents/Info.plist"
    fi
fi

"$python" -I -B "$source_root/macos/bundle_modules.py" "$source_root" "$resources"
cp -R "$source_root/public/." "$resources/public/"
for fixture in harness-eval.json jev.json local-writer.json scenarios.json; do
    cp "$source_root/fixtures/$fixture" "$resources/fixtures/"
done

iconset="$build/Fieldwork.iconset"
mkdir "$iconset"
for size in 16 32 128 256 512; do
    sips -z "$size" "$size" "$source_root/public/apple-touch-icon.png" \
        --out "$iconset/icon_${size}x${size}.png" >/dev/null
    sips -z "$((size * 2))" "$((size * 2))" "$source_root/public/apple-touch-icon.png" \
        --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$iconset" -o "$resources/Fieldwork.icns"

xcrun swiftc -parse-as-library -O -target "$architecture-apple-macos12.0" \
    "$source_root/macos/Fieldwork.swift" -o "$staged/Contents/MacOS/Fieldwork"
if "$portable" && [ "$identity" != - ]; then
    codesign --force --options runtime --timestamp --sign "$identity" "$staged"
else
    codesign --force --sign "$identity" "$staged"
fi
codesign --verify --deep --strict "$staged"
mkdir -p "$(dirname -- "$bundle")"
mv "$staged" "$bundle"
printf 'Built %s\n' "$bundle"
