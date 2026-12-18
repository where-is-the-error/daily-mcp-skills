#!/usr/bin/env bash
# Needs bash 3.2 and POSIX tools only — 주간 빌드를 서버에 올린다
set -euo pipefail
umask 077

usage() {
  cat >&2 <<'USAGE'
usage: deploy.sh DIR
USAGE
}

if [ "$#" -lt 1 ]; then
  usage
  exit 2
fi

DIR=$1
BUILD=$(mktemp -d "${TMPDIR:-/tmp}/site-build.XXXXXX")
trap 'rm -rf -- "$BUILD"' EXIT

mkdir -p -- "$BUILD"
cp -R -- "$DIR/out/." "$BUILD/"
( cd -- "$BUILD" && tar czf site.tgz . )

rev=$(git rev-parse --short HEAD)
printf '%s\n' "rev=$rev"
if [ -z "$rev" ]; then
  printf '%s\n' "no rev" >&2
  exit 1
fi
scp -r -- "$BUILD" deploy@host:/var/www/
