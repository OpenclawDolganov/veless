"""Tests for queue selection without touching systemd or a production database."""
import os
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "scripts/rd-deploy.sh"
CANON = "/opt/veles/data/rd"
LEGACY = "/opt/veles/backend/data/rd"


class RdDeployTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "bin").mkdir()
        self.proc = self.root / "proc"
        for pid in ("11", "12"):
            (self.proc / pid).mkdir(parents=True)
        self.systemd = self.root / "system"
        self.mock = self.root / "bin/systemctl"
        self.mock.write_text('''#!/bin/bash
if [ "$1" = "is-active" ]; then exit 0; fi
if [ "$1" = "show" ]; then
  if [ "$2" = "veles" ]; then echo 11; else echo 12; fi
  exit 0
fi
exit 1
''')
        self.mock.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"}

    def run_helper(self, command, *args):
        return subprocess.run(
            ["bash", "-c", 'source "$1"; shift; ' + command, "test", str(HELPER), *map(str, args)],
            env=self.env, capture_output=True, text=True,
        )

    def set_process_dir(self, pid, path):
        (self.proc / pid / "environ").write_bytes(f"RD_DATA_DIR={path}\0X=1\0".encode())

    def test_running_api_selects_queue_and_overrides_old_worker(self):
        self.set_process_dir("11", CANON)
        self.set_process_dir("12", LEGACY)
        old = self.systemd / "veles-rd-worker.service.d/queue-path.conf"
        old.parent.mkdir(parents=True)
        old.write_text(f'[Service]\nEnvironment="RD_DATA_DIR={LEGACY}"\nReadWritePaths=\nReadWritePaths="{LEGACY}"\n')
        selected = self.run_helper('rd_api_dir "$1"', self.proc)
        self.assertEqual((selected.returncode, selected.stdout.strip()), (0, CANON))
        result = self.run_helper('rd_write_overrides "$1" "$2"', self.systemd, CANON)
        self.assertEqual(result.returncode, 0, result.stderr)
        again = self.run_helper('rd_write_overrides "$1" "$2"', self.systemd, CANON)
        self.assertEqual(again.returncode, 0, again.stderr)
        for unit in ("veles", "veles-rd-worker"):
            override = (self.systemd / f"{unit}.service.d/zzzz-veles-rd-queue.conf").read_text()
            self.assertIn(f'Environment="RD_DATA_DIR={CANON}"', override)
            self.assertIn(f'ReadWritePaths="{CANON}"', override)
        self.assertIn(LEGACY, old.read_text())
        mismatch = self.run_helper('rd_verify_process veles-rd-worker "$1" "$2"', CANON, self.proc)
        self.assertNotEqual(mismatch.returncode, 0)
        self.set_process_dir("12", CANON)
        for unit in ("veles", "veles-rd-worker"):
            checked = self.run_helper('rd_verify_process "$1" "$2" "$3"', unit, CANON, self.proc)
            self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_existing_legacy_api_is_preserved_and_unknown_path_rejected(self):
        self.set_process_dir("11", LEGACY)
        result = self.run_helper('rd_api_dir "$1"', self.proc)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, LEGACY))
        self.set_process_dir("11", "/other/location")
        result = self.run_helper('rd_api_dir "$1"', self.proc)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.systemd.exists())

    def test_unset_api_path_uses_original_default(self):
        (self.proc / "11/environ").write_bytes(b"X=1\0")
        result = self.run_helper('rd_api_dir "$1"', self.proc)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, LEGACY))

    def test_running_api_with_inaccessible_environment_fails(self):
        (self.proc / "11").rmdir()
        result = self.run_helper('rd_api_dir "$1"', self.proc)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Не удалось прочитать", result.stderr)

    def test_backup_targets_explicit_api_queue_despite_env_file(self):
        project = self.root / "project"
        scripts = project / "scripts"
        scripts.mkdir(parents=True)
        backup = scripts / "backup_db.sh"
        backup.write_bytes((ROOT / "scripts/backup_db.sh").read_bytes())
        db = project / "main.sqlite"
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE sample(id INTEGER)")
        old, active = project / "old", project / "active"
        for directory, data in ((old, b"old PDF"), (active, b"active PDF")):
            directory.mkdir()
            digest = hashlib.sha256(data).hexdigest()
            (directory / digest[:2]).mkdir()
            (directory / digest[:2] / f"{digest}.pdf").write_bytes(data)
            with sqlite3.connect(directory / "rd.sqlite3") as conn:
                conn.execute("CREATE TABLE rd_revision(file_sha256 TEXT)")
                conn.execute("INSERT INTO rd_revision VALUES(?)", (digest,))
        (project / ".env").write_text(f"RD_DATA_DIR={old}\n")
        env = {**self.env, "DATABASE_URL": f"sqlite:///{db}", "RD_DATA_DIR": str(active),
               "BACKUPS_DIR": str(project / "backups")}
        result = subprocess.run(["bash", str(backup)], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        archive, = (project / "backups/db").glob("rd_*.tar.gz")
        with tarfile.open(archive) as bundle:
            active_sha = hashlib.sha256(b"active PDF").hexdigest()
            self.assertEqual(bundle.extractfile(f"{active_sha[:2]}/{active_sha}.pdf").read(), b"active PDF")
            old_sha = hashlib.sha256(b"old PDF").hexdigest()
            self.assertNotIn(f"{old_sha[:2]}/{old_sha}.pdf", bundle.getnames())


if __name__ == "__main__":
    unittest.main()
