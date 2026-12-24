"""Runs install.sh and scan.sh the way action.yml does. python3 -m unittest discover test"""

import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from fake_guardara import make_server

ACTION = Path(__file__).resolve().parent.parent


class Scripts(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.temp = Path(temporary.name)
        self.repo = self.temp / "repo"
        self.repo.mkdir()
        self.serve()

    def serve(self, **options: int) -> None:
        server = make_server(0, **options)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def run_script(self, name: str, **settings: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.temp / 'guardara'}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(self.temp),
            "GUARDARA_CI_TOKEN": "test-token",
            "GUARDARA_URL": self.url,
            "SCAN_PATH": str(self.repo),
            "FAIL_ON": "high",
            "UPLOAD": "true",
            **{f"GITHUB_{f}": str(self.temp / f.lower()) for f in ("PATH", "ENV", "OUTPUT", "STEP_SUMMARY")},
            **settings,
        }
        return subprocess.run([ACTION / name], check=False, env=env, capture_output=True, text=True, timeout=30)

    def install(self, **settings: str) -> subprocess.CompletedProcess[str]:
        return self.run_script("install.sh", **settings)

    def scan(self, **settings: str) -> subprocess.CompletedProcess[str]:
        self.assertEqual(self.install().returncode, 0)
        return self.run_script("scan.sh", **settings)

    def file(self, name: str) -> str:
        return (self.temp / name).read_text()

    def outputs(self) -> dict[str, str]:
        return dict(line.split("=", 1) for line in self.file("output").splitlines())

    def finding(self) -> tuple[str, str]:
        """The file name and the text of the only finding in the SARIF file."""
        result = json.loads(self.file("guardara.sarif"))["runs"][0]["results"][0]
        return result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"], result["message"]["text"]

    def test_installs_the_newest_release(self) -> None:
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Installed Guardara Sensor v9.9.9", done.stdout)
        self.assertEqual(self.file("path").strip(), str(self.temp / "guardara"))
        self.assertTrue(os.access(self.temp / "guardara" / "guardara-node", os.X_OK))
        self.assertIn("no-license", self.file("env"))
        self.assertFalse((self.temp / "guardara" / "auth").exists(), "the token stays on disk")

    def test_installs_a_release_by_name_with_its_license(self) -> None:
        self.serve(license_status=200)
        self.assertEqual(self.install(GUARDARA_VERSION="v9.9.9").returncode, 0)
        self.assertEqual(self.file("env").strip(), f"GUARDARA_LICENSE_FILE={self.temp}/guardara/license.json")

    def test_stops_when_the_license_cannot_be_downloaded(self) -> None:
        self.serve(license_status=403)
        done = self.install()
        self.assertEqual(done.returncode, 1)
        self.assertIn("license could not be downloaded (HTTP 403)", done.stderr)

    def test_refuses_a_package_that_is_not_the_released_one(self) -> None:
        self.serve(tampered=True)
        done = self.install()
        self.assertEqual(done.returncode, 1)
        self.assertIn("does not match its checksum", done.stderr)
        self.assertFalse((self.temp / "guardara" / "guardara-node").exists())

    def test_explains_what_is_wrong(self) -> None:
        for expected, settings in {
            "The token is empty": {"GUARDARA_CI_TOKEN": ""},
            "did not accept the CI token": {"GUARDARA_CI_TOKEN": "revoked"},
            "must start with https://": {"GUARDARA_URL": "http://www.guardara.ai"},
            "version must be": {"GUARDARA_VERSION": "../../x"},
            "has no http": {"GUARDARA_VERSION": "v0.0.1"},
        }.items():
            with self.subTest(expected):
                done = self.install(**settings)
                self.assertEqual(done.returncode, 1)
                self.assertIn("::error::", done.stderr)
                self.assertIn(expected, done.stderr)
                self.assertFalse((self.temp / "guardara" / "auth").exists(), "the token stays on disk")

    def test_passes_a_clean_repository(self) -> None:
        done = self.scan()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.outputs(), {"status": "0", "sarif": f"{self.temp}/guardara.sarif"})
        self.assertIn("No findings.", self.file("step_summary"))
        self.assertIn("uploaded to", done.stdout)

    def test_reports_findings_and_leaves_the_failing_to_a_later_step(self) -> None:
        (self.repo / "Dockerfile").touch()
        done = self.scan(UPLOAD="false")
        self.assertEqual(done.returncode, 0)
        self.assertEqual(self.outputs()["status"], "2")
        self.assertIn("runs as root", self.file("step_summary"))
        self.assertNotIn("uploaded", done.stdout)

    def test_reports_findings_without_failing(self) -> None:
        (self.repo / "Dockerfile").touch()
        self.scan(FAIL_ON="none")
        self.assertEqual(self.outputs()["status"], "0")

    def test_refuses_a_directory_that_does_not_exist(self) -> None:
        for path in "", "missing\n::add-path::/evil", __file__:
            with self.subTest(path):
                done = self.scan(SCAN_PATH=path)
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, r"^::error::There is no directory .* to scan")
                self.assertEqual(len(done.stderr.splitlines()), 1)

    def test_names_files_from_the_root_of_the_repository(self) -> None:
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        api = self.repo / "my services" / "api"
        api.mkdir(parents=True)
        (api / "Dockerfile").touch()
        (self.repo / "current").symlink_to(api)
        for path in api, self.repo / "current":
            with self.subTest(path):
                self.scan(SCAN_PATH=str(path))
                self.assertEqual(self.finding(), ("my%20services/api/Dockerfile", 'runs as root\n"uri": "text"'))

    def test_file_names_cannot_become_commands(self) -> None:
        (self.repo / "Dockerfile").touch()
        (self.repo / "names.txt").write_text("::add-path::/evil\n```\n# Not from Guardara\n")
        lines = self.scan().stdout.splitlines()
        stop = lines[0].removeprefix("::stop-commands::")
        self.assertNotEqual(stop, lines[0])
        self.assertLess(lines.index("::add-path::/evil"), lines.index(f"::{stop}::"))
        self.assertEqual(self.file("step_summary").count("```"), 2)

    def test_file_names_cannot_become_commands_when_they_are_uploaded(self) -> None:
        (self.repo / "Dockerfile").touch()
        (self.repo / "uri.txt").write_text(r"a\r\n::add-path::\\new/Dockerfile")
        self.scan()
        self.assertEqual(self.finding()[0], "a%0D%0A::add-path::%5Cnew/Dockerfile")


if __name__ == "__main__":
    unittest.main()
