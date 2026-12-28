# SPDX-License-Identifier: MIT
"""Exercise the CMD launcher with an isolated interpreter and a fake registry."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import venv

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.name == "nt", "Windows CMD launcher")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="pime-launcher-test-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.install = self.root / "PIME 測試 & (custom)!"
        self.python = self.install / "python/python3/python.exe"
        venv.EnvBuilder().create(self.install / "python")
        (self.install / "python/Scripts").rename(self.python.parent)
        (self.install / "PIMELauncher.exe").touch()
        launcher = (ROOT / "apply-bpmf.cmd").read_text(encoding="utf-8")
        launcher = launcher.replace(r"%SystemRoot%\System32\reg.exe", "registry.cmd")
        (self.root / "apply-bpmf.cmd").write_text(launcher, encoding="utf-8")
        (self.root / "registry.cmd").write_text(
            '@if "%4"=="/reg:32" type reg32.txt\n@if "%4"=="/reg:64" type reg64.txt\n', encoding="ascii"
        )
        (self.root / "apply_bpmf.py").write_text(
            "import sys, json\nprint(json.dumps(sys.argv + [sys.executable]))\nsys.exit(17)\n",
            encoding="utf-8",
        )
        self.env = dict(os.environ, PIME_APPLY_NO_PAUSE="1", PATH=str(Path(os.environ["SystemRoot"]) / "System32"))
        for name in ("ProgramFiles", "ProgramFiles(x86)"):
            self.env[name] = str(self.root / "no-program-files")

    def run_launcher(self, *args):
        result = subprocess.run(
            [os.environ["ComSpec"], "/d", "/c", "apply-bpmf.cmd", *args],
            cwd=self.root, env=self.env, capture_output=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, 17, result.stdout + result.stderr)
        script, *received, executable = json.loads(result.stdout)
        self.assertEqual(Path(script).resolve(), self.root / "apply_bpmf.py")
        self.assertEqual(Path(executable).resolve(), self.python)
        self.assertEqual(received, list(args) if args else ["--menu"])

    def test_explicit_directory_after_other_options_preserves_arguments(self):
        self.run_launcher("--source", "測試 & 1!.json", "--dry-run", "--install-dir", str(self.install))
        self.run_launcher("--install-dir=" + str(self.install), "--dry-run")
        self.run_launcher("--menu", "--dry-run", "--install-dir", str(self.install))

    def test_stale_registry_entry_without_launcher_is_skipped(self):
        stale = self.root / "stale"
        python = stale / "python/python3/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        (self.root / "reg32.txt").write_text(f"(Default)    REG_SZ    {stale}\n", encoding="utf-8")
        (self.root / "reg64.txt").write_text(f"(Default)    REG_SZ    {self.install}\n", encoding="utf-8")
        self.run_launcher("--dry-run")

    def test_relative_registry_path_is_not_run_from_working_directory(self):
        (self.root / "reg32.txt").write_text("(Default)    REG_SZ    stale\n", encoding="utf-8")
        (self.root / "reg64.txt").write_text(f"(Default)    REG_SZ    {self.install}\n", encoding="utf-8")
        stale = self.root / "stale"
        python = stale / "python/python3/python.exe"
        python.parent.mkdir(parents=True)
        python.touch()
        (stale / "PIMELauncher.exe").touch()
        self.run_launcher("--dry-run")

    def test_double_click_uses_registered_directory_in_either_view(self):
        for view in (32, 64):
            with self.subTest(view=view):
                entry = self.root / f"reg{view}.txt"
                entry.write_text(f"HKEY_LOCAL_MACHINE\\SOFTWARE\\PIME\n    (par défaut)    REG_SZ    {self.install}\n",
                                 encoding="utf-8")
                self.run_launcher()
                entry.unlink()


if __name__ == "__main__":
    unittest.main()
