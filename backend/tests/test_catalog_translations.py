import unittest
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.catalog_translations import CatalogTranslation, published
from app.database import Base
from app.models import AlbumConstruction, DrawingAlbum, Unit, WorkType
from app.translation_drafts import approve, generate, store_draft


class CatalogTranslationsTest(unittest.TestCase):
    def test_review_version_visibility_and_protected_names(self):
        engine = create_engine("sqlite://")
        try:
            Base.metadata.create_all(engine)
            with Session(engine) as db:
                unit = Unit(name="кг")
                work = WorkType(name="Монтаж арматуры", unit=unit)
                album = DrawingAlbum(id=91, site_id=1, code="КЖ-01")
                db.add_all([work, album, AlbumConstruction(album_id=album.id, name="Неразрезная плита",
                                                            designation="Пл-1", designation_key="пл-1")])
                db.commit()
                with patch("app.assistant_llm._chat", return_value="Модель") as model:
                    count, success = generate(db, "kk", model=True)
                    self.assertTrue(success)
                    self.assertEqual(count, 2)
                    model.assert_not_called()
                db.commit()
                key = f"work:{work.id}"
                self.assertNotIn(key, published(db, "kk", 1, {work.id}))
                row = db.get(CatalogTranslation, ("work", work.id, "kk"))
                approve(db, "work", work.id, "kk", row.source, row.text)
                db.commit()
                self.assertEqual(published(db, "kk", 1, {work.id})[key]["text"], "Арматураны монтаждау")
                self.assertEqual(published(db, "kk", 1, set()), {})
                self.assertEqual(published(db, "sr", 1, {work.id}), {})
                self.assertEqual(store_draft(db, "work", work.id, "kk", row.source, "Другой черновик", None), 0)
                self.assertEqual(store_draft(db, "work", work.id, "kk", row.source, "Другой черновик", "Старый исходник"), 0)
                self.assertEqual(published(db, "kk", 1, {work.id})[key]["text"], "Арматураны монтаждау")
                with self.assertRaises(ValueError):
                    approve(db, "work", work.id, "kk", row.source, row.text)
                old_source, old_text = row.source, row.text
                work.name = "Новое название"
                db.commit()
                self.assertEqual(published(db, "kk", 1, {work.id}), {})
                with self.assertRaises(ValueError):
                    approve(db, "work", work.id, "kk", old_source, old_text)
                with patch("app.assistant_llm._chat", return_value="Жаңа атау") as model:
                    self.assertEqual(generate(db, "kk", model=True), (1, True))
                    self.assertEqual(model.call_args.args[0][-1]["content"], "Новое название")
                db.commit()
                self.assertEqual(row.state, "draft")
                self.assertEqual(published(db, "kk", 1, {work.id}), {})
        finally:
            engine.dispose()
