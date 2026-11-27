"""Провайдеры электронной подписи (Задача 6 этапа 3).

`SIGNATURE_PROVIDER` в .env: simple (по умолчанию, текущее поведение) |
gosuslugi | cryptopro (каркасы-заглушки для будущей интеграции).

Простая подпись сохранена байт-в-байт по поведению: ФИО + роль + метка времени
(+ note), запись аудита — как прежде. Дополнительно каждая подпись фиксируется
в `signature_history` с sha256-хэшем каноничного среза подписываемых данных.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..models import SignatureHistory, User
from ..security import ROLE_TITLES


class SignatureProvider:
    """Интерфейс провайдера: sign / verify."""

    name = "base"

    def sign(self, user: User, note: str | None = None, full_name: str | None = None) -> dict:
        raise NotImplementedError

    def verify(self, signature: dict, user: User | None = None) -> bool:
        raise NotImplementedError


class SimpleSignatureProvider(SignatureProvider):
    """Текущая простая ЭП: ФИО + роль + метка времени + аудит (без криптографии)."""

    name = "simple"

    def sign(self, user: User, note: str | None = None, full_name: str | None = None) -> dict:
        sig = {
            "name": full_name or (user.full_name or user.username),
            "role": ROLE_TITLES.get(user.role, user.role),
            "signed_at": datetime.now(timezone.utc).isoformat(),
        }
        if note:
            sig["note"] = note
        return sig

    def verify(self, signature: dict, user: User | None = None) -> bool:
        return bool(signature) and bool(signature.get("name")) \
            and bool(signature.get("signed_at"))


class GosuslugiSignatureProvider(SignatureProvider):
    """Каркас УЭП через Госуслуги (ЕСИА): интеграция не реализована.

    Будущие шаги: OAuth-токен пользователя, вызов сервиса доверенной подписи,
    хранение сертификата в `signature_certificates` (kind='uep').
    """

    name = "gosuslugi"

    def sign(self, user: User, note: str | None = None, full_name: str | None = None) -> dict:
        raise NotImplementedError(
            "Интеграция УЭП (Госуслуги) не реализована: оставлен каркас. "
            "Переключите SIGNATURE_PROVIDER=simple.")

    def verify(self, signature: dict, user: User | None = None) -> bool:
        raise NotImplementedError("Интеграция УЭП (Госуслуги) не реализована")


class CryptoProSignatureProvider(SignatureProvider):
    """Каркас КЭП через КриптоПро (CSP): интеграция не реализована.

    Будущие шаги: вызов CSP/API подписи контейнера, проверка цепочки,
    сертификат в `signature_certificates` (kind='kep').
    """

    name = "cryptopro"

    def sign(self, user: User, note: str | None = None, full_name: str | None = None) -> dict:
        raise NotImplementedError(
            "Интеграция КЭП (КриптоПро) не реализована: оставлен каркас. "
            "Переключите SIGNATURE_PROVIDER=simple.")

    def verify(self, signature: dict, user: User | None = None) -> bool:
        raise NotImplementedError("Интеграция КЭП (КриптоПро) не реализована")


_PROVIDERS = {p.name: p for p in (SimpleSignatureProvider(),
                                 GosuslugiSignatureProvider(),
                                 CryptoProSignatureProvider())}


def get_provider(name: str | None = None) -> SignatureProvider:
    key = (name or settings.signature_provider or "simple").lower()
    return _PROVIDERS.get(key, _PROVIDERS["simple"])


def data_hash(payload: dict) -> str:
    """sha256 каноничного JSON (ключи отсортированы) подписываемых данных."""
    dump = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(dump.encode()).hexdigest()


def chain_link(data_hash_value: str, prev_hash: str | None) -> str:
    """Звено хеш-цепочки: sha256(data_hash + prev_hash).

    Цепочка в рамках одной сущности (entity+entity_id) делает ретро-подделку
    заметной: изменение любой исторической подписи ломает все последующие звенья.
    """
    return hashlib.sha256((data_hash_value + (prev_hash or "")).encode()).hexdigest()


def record_signature(db: Session, *, entity: str, entity_id: int, user: User,
                     kind: str, signature: dict, payload: dict,
                     certificate_id: int | None = None) -> SignatureHistory:
    dh = data_hash(payload)
    prev = db.scalar(select(SignatureHistory).where(
        SignatureHistory.entity == entity,
        SignatureHistory.entity_id == entity_id).order_by(SignatureHistory.id.desc()))
    prev_hash = (prev.chain_hash if prev else None) or None
    row = SignatureHistory(
        entity=entity, entity_id=entity_id, user_id=user.id, kind=kind,
        provider=get_provider().name, data_hash=dh,
        prev_hash=prev_hash, chain_hash=chain_link(dh, prev_hash),
        signature=signature, certificate_id=certificate_id,
    )
    db.add(row)
    db.commit()
    return row


def verify_signature_chain(db: Session, entity: str, entity_id: int) -> dict:
    """Проверка целостности хеш-цепочки подписей сущности."""
    rows = db.scalars(select(SignatureHistory).where(
        SignatureHistory.entity == entity, SignatureHistory.entity_id == entity_id)
        .order_by(SignatureHistory.id)).all()
    prev = None
    for r in rows:
        expect = chain_link(r.data_hash or "", prev)
        if (r.chain_hash or "") != expect or (r.prev_hash or None) != (prev or None):
            return {"ok": False, "checked": len(rows), "broken_at": r.id}
        prev = r.chain_hash
    return {"ok": True, "checked": len(rows), "broken_at": None}
