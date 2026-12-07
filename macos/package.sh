#!/bin/sh
set -eu

preview=false
if [ "${1:-}" = --preview ]; then
    preview=true
    shift
fi
if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Usage: macos/package.sh [--preview] /path/to/Fieldwork-macOS-arm64.dmg' >&2
    exit 2
fi

case "$1" in
    /*.dmg) destination=$1 ;;
    *.dmg) destination="$PWD/$1" ;;
    *) printf '%s\n' 'The destination must end in .dmg.' >&2; exit 2 ;;
esac
if [ -e "$destination" ] || [ -L "$destination" ]; then
    printf '%s\n' 'Choose a new disk image path.' >&2
    exit 2
fi

if "$preview"; then
    export FIELDWORK_SIGNING_IDENTITY=-
else
    : "${FIELDWORK_SIGNING_IDENTITY:?Set this to a Developer ID Application signing identity.}"
    : "${FIELDWORK_NOTARY_PROFILE:?Set this to a notarytool Keychain profile.}"
    case "$FIELDWORK_SIGNING_IDENTITY" in
        'Developer ID Application: '*) ;;
        *) printf '%s\n' 'Use a Developer ID Application signing identity.' >&2; exit 2 ;;
    esac
fi

macos=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
staging=$(mktemp -d)
trap 'rm -rf "$staging"' EXIT
volume="$staging/volume"
disk="$staging/Fieldwork.dmg"
mkdir "$volume"
"$macos/build.sh" --portable "$volume/Fieldwork.app"
ln -s /Applications "$volume/Applications"
hdiutil create -quiet -fs HFS+ -format UDZO -volname Fieldwork -srcfolder "$volume" "$disk"

if ! "$preview"; then
    codesign --force --timestamp --sign "$FIELDWORK_SIGNING_IDENTITY" "$disk"
    codesign --verify --strict "$disk"
    result="$staging/notary.json"
    xcrun notarytool submit "$disk" --keychain-profile "$FIELDWORK_NOTARY_PROFILE" \
        --wait --output-format json >"$result"
    if [ "$(plutil -extract status raw "$result")" != Accepted ]; then
        xcrun notarytool log "$(plutil -extract id raw "$result")" \
            --keychain-profile "$FIELDWORK_NOTARY_PROFILE"
        exit 1
    fi
    xcrun stapler staple "$disk"
    xcrun stapler validate "$disk"
fi

hdiutil verify -quiet "$disk"
mkdir -p "$(dirname -- "$destination")"
mv "$disk" "$destination"
printf 'Built %s\n' "$destination"
