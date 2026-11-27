"""Хранилище файлов: filesystem (локально) или MinIO (прод-контур).

Используется архивом фотофиксации (photos_archive). Фото исключены из UI
решением заказчика, но контур хранения сохранён.
"""
from __future__ import annotations

import io
import uuid
from pathlib import Path

from .config import settings


class FilesystemStorage:
    backend = "filesystem"

    def __init__(self, root: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes, key: str | None = None, ext: str = "") -> str:
        key = key or f"{uuid.uuid4().hex}{ext}"
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return key

    def get(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def delete(self, key: str) -> None:
        p = self.root / key
        if p.exists():
            p.unlink()

    def exists(self, key: str) -> bool:
        return (self.root / key).exists()


class MinioStorage:  # pragma: no cover - требует MinIO
    backend = "minio"

    def __init__(self) -> None:
        from minio import Minio

        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_secure,
        )
        self.bucket = settings.minio_bucket
        if not self.client.bucket_exists(self.bucket):
            self.client.make_bucket(self.bucket)

    def put(self, data: bytes, key: str | None = None, ext: str = "") -> str:
        key = key or f"{uuid.uuid4().hex}{ext}"
        self.client.put_object(self.bucket, key, io.BytesIO(data), length=len(data))
        return key

    def get(self, key: str) -> bytes:
        resp = self.client.get_object(self.bucket, key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    def delete(self, key: str) -> None:
        self.client.remove_object(self.bucket, key)

    def exists(self, key: str) -> bool:
        from minio.error import S3Error

        try:
            self.client.stat_object(self.bucket, key)
            return True
        except S3Error:
            return False


_storage = None


def get_storage():
    global _storage
    if _storage is None:
        if settings.storage_backend == "minio":
            try:
                _storage = MinioStorage()
            except Exception:
                # MinIO недоступен — деградируем в файловое хранилище, система работает
                _storage = FilesystemStorage(settings.storage_dir)
        else:
            _storage = FilesystemStorage(settings.storage_dir)
    return _storage
