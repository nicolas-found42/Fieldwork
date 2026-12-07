#!/bin/sh
set -eu

build=$1
contents="$2/Contents"
identity=$3

release=20261201
version=3.12.16
python_series=3.12
archive="cpython-$version+$release-aarch64-apple-darwin-install_only_stripped.tar.gz"
checksum=36a3944fac60849b70a557f7b3ae6bbe71ffd8776a903b836e9517067de83f65

if [ "$(uname -m)" != arm64 ]; then
    printf '%s\n' 'Build the portable app on an Apple silicon Mac.' >&2
    exit 1
fi

curl --fail --location --silent --show-error --retry 3 \
    "https://github.com/astral-sh/python-build-standalone/releases/download/$release/$archive" \
    --output "$build/$archive"
(cd "$build" && printf '%s  %s\n' "$checksum" "$archive" | shasum -a 256 -c -)
tar -xzf "$build/$archive" -C "$build"

runtime="$contents/Resources/python/lib"
stdlib="$runtime/python$python_series"
helpers="$contents/Frameworks"
mkdir -p "$runtime" "$helpers"
cp "$build/python/bin/python$python_series" "$contents/MacOS/FieldworkPython"
cp -R "$build/python/lib/python$python_series" "$stdlib"

# Fieldwork uses AppKit and WebKit. Omit Tk, package installers, and build tools.
rm -rf "$stdlib/tkinter" "$stdlib/idlelib" "$stdlib/ensurepip" \
    "$stdlib/site-packages" "$stdlib/config-$python_series-darwin"
rm -f "$stdlib/lib-dynload/"_tkinter.*.so

# Put compiled extensions in Frameworks and retain Python's import paths.
for extension in "$stdlib/lib-dynload/"*.so; do
    name=${extension##*/}
    mv "$extension" "$helpers/$name"
    ln -s "../../../../../Frameworks/$name" "$extension"
done

for executable in "$contents/MacOS/FieldworkPython" "$helpers/"*.so; do
    if [ "$identity" = - ]; then
        codesign --force --sign - "$executable"
    else
        codesign --force --options runtime --timestamp --sign "$identity" "$executable"
    fi
done
