"""Backups capture WAL changes and the immutable PDFs needed to reopen RD reviews."""
import hashlib
from pathlib import Path
import sqlite3
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[4]


def test_backup_restores_rd_and_rejects_missing_pdf(tmp_path, monkeypatch):
    main = tmp_path / "main.sqlite"
    with sqlite3.connect(main) as db:
        db.execute("CREATE TABLE marker(id INTEGER)")
    rd_root = tmp_path / "rd"
    rd_root.mkdir()
    pdf = b"%PDF-1.7\nsynthetic fixture"
    digest = hashlib.sha256(pdf).hexdigest()
    target = rd_root / digest[:2] / f"{digest}.pdf"
    target.parent.mkdir()
    target.write_bytes(pdf)
    rd_db = sqlite3.connect(rd_root / "rd.sqlite3")
    rd_db.execute("PRAGMA journal_mode=WAL")
    rd_db.execute("CREATE TABLE rd_revision (file_sha256 TEXT, status TEXT)")
    rd_db.execute("INSERT INTO rd_revision VALUES (?, 'review')", (digest,))
    rd_db.commit()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{main}")
    monkeypatch.setenv("RD_DATA_DIR", str(rd_root))
    monkeypatch.setenv("BACKUPS_DIR", str(tmp_path / "backups"))
    result = subprocess.run(["bash", str(ROOT / "scripts/backup_db.sh")], cwd=ROOT,
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    archives = list((tmp_path / "backups/db").glob("rd_*.tar.gz"))
    assert len(archives) == 1
    with tarfile.open(archives[0]) as tar:
        assert set(tar.getnames()) == {"rd.sqlite3", f"{digest[:2]}/{digest}.pdf"}
        assert tar.extractfile(f"{digest[:2]}/{digest}.pdf").read() == pdf
        restored = tmp_path / "restored.sqlite"
        restored.write_bytes(tar.extractfile("rd.sqlite3").read())
    with sqlite3.connect(restored) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT * FROM rd_revision").fetchall() == [(digest, "review")]
    target.write_bytes(b"corrupted")
    corrupted = subprocess.run(["bash", str(ROOT / "scripts/backup_db.sh")], cwd=ROOT,
                               capture_output=True, text=True, check=False)
    assert corrupted.returncode != 0 and "Контрольная сумма" in corrupted.stderr
    target.unlink()
    # A failed backup must never replace the previous complete archive.
    again = subprocess.run(["bash", str(ROOT / "scripts/backup_db.sh")], cwd=ROOT,
                           capture_output=True, text=True, check=False)
    assert again.returncode != 0
    with tarfile.open(archives[0]) as tar:
        assert tar.extractfile(f"{digest[:2]}/{digest}.pdf").read() == pdf
    rd_db.close()
