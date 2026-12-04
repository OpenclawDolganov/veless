"""Run as a separate process: python -m app.rd.worker."""
import argparse
import fcntl
import logging
import os
import time

from PIL import Image
import pymupdf

from .pipeline import parse_document
from .repository import connection, initialize, pdf_path, persist, preview_path, root

log = logging.getLogger(__name__)
DPI = 150
MAX_RENDER_PIXELS = 20_000_000


def cache_preview(page, index, digest):
    target = preview_path(digest, index)
    if target.is_file():
        return
    scale = min(DPI / 72, (MAX_RENDER_PIXELS / page.rect.get_area()) ** 0.5)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB, alpha=False)
    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    temp = target.with_suffix(".tmp")
    try:
        image.save(temp, format="WEBP", quality=86)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def run_next():
    with connection(write=True) as db:
        row = db.execute("SELECT * FROM rd_revision WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
        if not row:
            return False
        revision_id, digest = row["id"], row["file_sha256"]
        db.execute("UPDATE rd_revision SET status='parsing',pages_done=0 WHERE id=?", (revision_id,))

    def progress(done, total):
        with connection(write=True) as db:
            db.execute("UPDATE rd_revision SET pages_done=?,pages=? WHERE id=?", (done, total, revision_id))

    try:
        doc = parse_document(pdf_path(digest), filename=row["filename"], file_sha256=digest,
                             progress=progress, render=lambda page, index: cache_preview(page, index, digest))
        with connection(write=True) as db:
            persist(db, revision_id, doc)
        log.info("Revision %s is ready for review", revision_id)
    except Exception as exc:
        log.exception("Could not process revision %s", revision_id)
        failure = str(exc) if isinstance(exc, ValueError) else "Ошибка разбора PDF."
        with connection(write=True) as db:
            db.execute("UPDATE rd_revision SET status='failed',failure=? WHERE id=?", (failure, revision_id))
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Process at most one queued revision")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    initialize(root())
    with (root() / "worker.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # The lock also covers crash recovery and prevents competing PDF renders.
        with connection(write=True) as db:
            db.execute("""UPDATE rd_revision
                           SET status=CASE WHEN failure IS NULL THEN 'queued' ELSE 'failed' END,
                               failure='Воркер прервался при разборе PDF.'
                           WHERE status='parsing'""")
        while True:
            processed = run_next()
            if args.once:
                return
            if not processed:
                time.sleep(2)


if __name__ == "__main__":
    main()
