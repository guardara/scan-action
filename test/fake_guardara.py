"""Stands in for Guardara AI's downloads, so that the action can be tested without a token.

    python3 test/fake_guardara.py 8123 [path to a real guardara-node]

Without a real one it serves a script that finds one high problem in any directory that has a
Dockerfile, and nothing in any other or, like the real one, in a symbolic link to one. The CI token
it accepts is "test-token".
"""

import hashlib
import io
import sys
import tarfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RELEASE = "v9.9.9"
SCANNER = rb"""#!/usr/bin/env bash
# scan-repo DIR --sarif FILE --fail-on LEVEL [--upload]
dir=$2 sarif=$4 level=$6
echo '{"runs": []}' >"$sarif"
[ "${7:-}" = --upload ] && echo "uploaded to $GUARDARA_URL"
[ ! -L "$dir" ] && [ -f "$dir/Dockerfile" ] || { echo "No findings."; exit 0; }
echo "HIGH  Dockerfile:1  runs as root"
[ -f "$dir/names.txt" ] && cat "$dir/names.txt"
uri=$(cat "$dir/uri.txt" 2>/dev/null || echo Dockerfile)
cat >"$sarif" <<END
{
  "runs": [
    {
      "results": [
        {
          "message": {
            "text": "runs as root\\n\"uri\": \"text\""
          },
          "locations": [
            {
              "physicalLocation": {
                "artifactLocation": {
                  "uri": "$uri"
                }
              }
            }
          ]
        }
      ]
    }
  ]
}
END
[ "$level" = none ] && exit 0
exit 2
"""


def package(binary: bytes, arch: str) -> tuple[str, bytes]:
    name = f"guardara-node-{RELEASE}-linux-{arch}"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w:gz", compresslevel=1) as tar:
        info = tarfile.TarInfo(f"{name}/guardara-node")
        info.size, info.mode = len(binary), 0o755
        tar.addfile(info, io.BytesIO(binary))
    return f"{name}.tar.gz", raw.getvalue()


def make_server(port: int, binary: bytes = SCANNER, tampered: bool = False, license_status: int = 404) -> ThreadingHTTPServer:
    packages = dict(package(binary, arch) for arch in ("x64", "arm64"))
    sums = "".join(f"{hashlib.sha256(raw).hexdigest()}  {name}\n" for name, raw in packages.items())
    if tampered:
        packages = {name: raw + b"x" for name, raw in packages.items()}
    files = {f"/api/downloads/node/{v}/SHA256SUMS": sums.encode() for v in ("latest", RELEASE)}
    files |= {f"/api/downloads/node/{RELEASE}/{name}": raw for name, raw in packages.items()}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.headers["Authorization"] != "Bearer test-token":
                status, body = 401, b""
            elif self.path == "/api/downloads/license":
                status, body = license_status, b"{}"
            else:
                body = files.get(self.path, b"")
                status = 200 if self.path in files else 404
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    real = Path(sys.argv[2]).read_bytes() if len(sys.argv) > 2 else SCANNER
    make_server(int(sys.argv[1]), real).serve_forever()
