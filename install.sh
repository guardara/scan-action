#!/usr/bin/env bash
# Installs Guardara Sensor for this job: downloads the runner's package from Guardara AI with the
# CI token, checks it against the release's SHA256SUMS, and puts guardara-node on PATH. Fetches the
# organization's license too, when its plan has one.
#
# Environment: GUARDARA_CI_TOKEN (required), GUARDARA_URL, GUARDARA_VERSION (default latest).
set -euo pipefail

fail() { echo "::error::$1" >&2; exit 1; }

url=${GUARDARA_URL:-https://www.guardara.ai}
url=${url%/}
version=${GUARDARA_VERSION:-latest}
dest=${RUNNER_TEMP:-/tmp}/guardara

[ -n "${GUARDARA_CI_TOKEN:-}" ] ||
  fail "The token is empty. Create a CI token in Guardara AI (Integrations, API keys, CI tokens) and store it as a repository secret. A pull request from a fork gets no secrets."
[ "$(uname -s)" = Linux ] || fail "Guardara Sensor runs on Linux. Use a Linux runner, such as ubuntu-latest."
case "$(uname -m)" in
  x86_64 | amd64) arch=x64 ;;
  aarch64 | arm64) arch=arm64 ;;
  *) fail "There is no Guardara Sensor package for $(uname -m)." ;;
esac
# The token must not cross the network in the clear.
case "$url" in
  https://* | http://127.0.0.1:* | http://localhost:*) ;;
  *) fail "guardara-url must start with https://" ;;
esac
[[ "$version" =~ ^(latest|v[0-9][0-9A-Za-z.-]*)$ ]] || fail "version must be latest or a release such as v1.6.5"

mkdir -p "$dest"
auth="$dest/auth"
trap 'rm -f "$auth"' EXIT
(umask 077 && printf 'Authorization: Bearer %s\n' "$GUARDARA_CI_TOKEN" >"$auth")
echo "::add-mask::$GUARDARA_CI_TOKEN"

# get URL FILE. Guardara AI redirects to the package's own address, and curl does not send the
# token on to another host.
get() {
  local code
  code=$(curl -sSL --retry 3 --proto-redir =https -H @"$auth" -o "$2" -w '%{http_code}' "$1") || code=000
  case "$code" in
    200) ;;
    401) fail "Guardara AI did not accept the CI token. It may be revoked or mistyped." ;;
    404) fail "Guardara AI has no $1" ;;
    *) fail "The download failed (HTTP $code): $1" ;;
  esac
}

get "$url/api/downloads/node/$version/SHA256SUMS" "$dest/SHA256SUMS"
name=$(awk -v want="-linux-$arch.tar.gz" '
  { n = $2; sub(/^\*/, "", n) }
  n ~ /^guardara-node-v[0-9]/ && substr(n, length(n) - length(want) + 1) == want { print n; exit }
' "$dest/SHA256SUMS")
[ -n "$name" ] || fail "Release $version has no linux-$arch package."
release=${name#guardara-node-}
release=${release%%-linux-*}
[[ "$release" =~ ^v[0-9][0-9A-Za-z.-]*$ ]] || fail "Unexpected package name $name"

get "$url/api/downloads/node/$release/$name" "$dest/$name"
(cd "$dest" && awk -v n="$name" '$2 == n || $2 == "*" n' SHA256SUMS | sha256sum -c - >/dev/null 2>&1) ||
  fail "$name does not match its checksum in SHA256SUMS."
tar -xzf "$dest/$name" -C "$dest"
install -m 0755 "$dest/${name%.tar.gz}/guardara-node" "$dest/guardara-node"
echo "$dest" >>"$GITHUB_PATH"

# The free plan has no license, which is a 404.
code=$(curl -sS --retry 3 -H @"$auth" -o "$dest/license.json" -w '%{http_code}' "$url/api/downloads/license") || code=000
license="$dest/license.json"
case "$code" in
  200) ;;
  404) rm -f "$license" && license="$dest/no-license" ;;
  *) fail "The license could not be downloaded (HTTP $code), so secrets would go unnoticed. Run the job again." ;;
esac
echo "GUARDARA_LICENSE_FILE=$license" >>"$GITHUB_ENV"
echo "Installed Guardara Sensor $release (linux-$arch)."
