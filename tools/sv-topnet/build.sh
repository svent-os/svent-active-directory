#!/bin/sh
set -e

here="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$here/bin"
rm -rf "$here/.src"
git init -q "$here/.src"
git -C "$here/.src" remote add origin https://github.com/z1rov/topnet.git
git -C "$here/.src" fetch --depth 1 origin f5d4502925d3e9c67524d05d11ed46acde5bc909
git -C "$here/.src" checkout -q --detach FETCH_HEAD
test "$(git -C "$here/.src" rev-parse HEAD)" = "f5d4502925d3e9c67524d05d11ed46acde5bc909"
rm -rf "$here/.src/.git"

cd "$here/.src"
GOFLAGS=-mod=vendor GOTOOLCHAIN=auto go build -trimpath -ldflags "-s -w" -o "$here/bin/topnet" ./cmd/topnet
