"""Versioned translations of display names in the daily report catalog."""
from sqlalchemy import CheckConstraint, String, Integer, select
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .models import DrawingAlbum, Section, Site, Unit, WorkType, Zone

# Construction and rebar identifiers must never enter the translation pipeline.
SOURCES = {
    "site": Site, "zone": Zone, "section": Section, "album": DrawingAlbum,
    "work": WorkType, "unit": Unit,
}
LOCALES = {"sr": "Serbian (Cyrillic)", "kk": "Kazakh", "uz": "Uzbek (Latin)",
           "tg": "Tajik", "ky": "Kyrgyz"}


class CatalogTranslation(Base):
    __tablename__ = "catalog_translations"
    __table_args__ = (
        CheckConstraint("state IN ('draft', 'approved')", name="ck_catalog_translation_state"),
    )

    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    record_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    language: Mapped[str] = mapped_column(String(8), primary_key=True)
    source: Mapped[str] = mapped_column(String(255))
    text: Mapped[str] = mapped_column(String(255))
    state: Mapped[str] = mapped_column(String(12), default="draft")


def published(db, language, site_id, work_ids):
    result = {}
    for kind, model in SOURCES.items():
        scope = (model.id == site_id if kind == "site" else
                 model.site_id == site_id if kind in {"zone", "section", "album"} else
                 model.id.in_(work_ids) if kind == "work" else model.is_active.is_(True))
        for record_id, source, text in db.execute(
            select(CatalogTranslation.record_id, CatalogTranslation.source, CatalogTranslation.text)
            .join(model, model.id == CatalogTranslation.record_id)
            .where(CatalogTranslation.kind == kind, CatalogTranslation.language == language,
                   CatalogTranslation.state == "approved", scope, model.name == CatalogTranslation.source)
        ):
            result[f"{kind}:{record_id}"] = {"source": source, "text": text}
    return result
