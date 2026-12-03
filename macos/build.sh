#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Usage: macos/build.sh /path/to/Fieldwork.app' >&2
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
python=$(command -v "${FIELDWORK_PYTHON:-python3}")
"$python" -c 'import sys; sys.exit(not sys.version_info >= (3, 11))'
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
staged="$build/Fieldwork.app"
resources="$staged/Contents/Resources"
mkdir -p "$resources/public" "$resources/fixtures" "$staged/Contents/MacOS"

cp "$source_root/macos/Info.plist" "$staged/Contents/Info.plist"
plutil -insert FieldworkPython -string "$python" "$staged/Contents/Info.plist"
voice_cli=${FIELDWORK_VOICE_CLI:-"$source_root/.voice/bin/mlx_whisper"}
if [ -x "$voice_cli" ]; then
    plutil -insert FieldworkVoiceCLI -string "$voice_cli" "$staged/Contents/Info.plist"
fi
if [ -n "${FIELDWORK_MANAGED_PROFILE:-}" ]; then
    plutil -insert FieldworkManagedProfile -string "$FIELDWORK_MANAGED_PROFILE" "$staged/Contents/Info.plist"
fi

"$python" "$source_root/macos/bundle_modules.py" "$source_root" "$resources"
cp -R "$source_root/public/." "$resources/public/"
for fixture in harness-eval.json jev.json local-writer.json scenarios.json; do
    cp "$source_root/fixtures/$fixture" "$resources/fixtures/"
done

xcrun swiftc -parse-as-library -O -target "$(uname -m)-apple-macos12.0" \
    "$source_root/macos/Fieldwork.swift" -o "$staged/Contents/MacOS/Fieldwork"
codesign --force --sign "${FIELDWORK_SIGNING_IDENTITY:--}" "$staged"
mkdir -p "$(dirname -- "$bundle")"
mv "$staged" "$bundle"
printf 'Built %s\n' "$bundle"
