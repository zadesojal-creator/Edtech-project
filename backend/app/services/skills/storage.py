"""Private Object Storage Adapter (Supabase Storage REST API with DB fallback)."""
from __future__ import annotations

import uuid
import httpx

from app.core.config import get_settings


def is_supabase_storage_configured() -> bool:
    settings = get_settings()
    return bool(
        settings.SUPABASE_URL.strip()
        and settings.SUPABASE_SERVICE_KEY.strip()
        and settings.SUPABASE_RESUME_BUCKET.strip()
    )


def _object_url(object_key: str) -> str:
    settings = get_settings()
    base = settings.SUPABASE_URL.strip().rstrip("/")
    bucket = settings.SUPABASE_RESUME_BUCKET.strip().strip("/")
    clean_key = object_key.strip().lstrip("/")
    return f"{base}/storage/v1/object/{bucket}/{clean_key}"


def _auth_headers(content_type: str | None = None) -> dict[str, str]:
    settings = get_settings()
    key = settings.SUPABASE_SERVICE_KEY.strip()
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


async def store_object_bytes(
    *,
    prefix: str,
    owner_id: str,
    file_extension: str,
    mime_type: str,
    file_bytes: bytes,
) -> tuple[str, str | None, bytes | None]:
    """
    Store bytes in private Supabase Storage when configured.
    Returns (storage_backend, storage_object_key, db_file_bytes).
    Falls back cleanly to database storage when Supabase is unconfigured or unreachable.
    """
    if not is_supabase_storage_configured():
        return "database", None, file_bytes

    safe_ext = file_extension if file_extension.startswith(".") else f".{file_extension}"
    object_key = f"{prefix.strip('/')}/{owner_id}/{uuid.uuid4()}{safe_ext}"
    url = _object_url(object_key)
    headers = _auth_headers(content_type=mime_type)
    headers["x-upsert"] = "true"

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, content=file_bytes, headers=headers)
            if 200 <= resp.status_code < 300:
                return "supabase", object_key, None
    except Exception:
        pass

    return "database", None, file_bytes


async def fetch_object_bytes(
    *,
    storage_backend: str,
    storage_object_key: str | None,
    db_file_bytes: bytes | None,
) -> bytes | None:
    """Retrieve bytes from Supabase Storage or database fallback."""
    if storage_backend == "supabase" and storage_object_key and is_supabase_storage_configured():
        url = _object_url(storage_object_key)
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(url, headers=_auth_headers())
                if resp.status_code == 200:
                    return resp.content
        except Exception:
            return db_file_bytes
    return db_file_bytes


async def delete_object_bytes(
    *,
    storage_backend: str,
    storage_object_key: str | None,
) -> bool:
    """Delete object from Supabase Storage if stored there."""
    if storage_backend == "supabase" and storage_object_key and is_supabase_storage_configured():
        url = _object_url(storage_object_key)
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.delete(url, headers=_auth_headers())
                return 200 <= resp.status_code < 300 or resp.status_code == 404
        except Exception:
            return False
    return True


# Resume-specific aliases for backwards compatibility
async def store_resume_bytes(
    *,
    institution_id: str,
    student_id: str,
    file_extension: str,
    mime_type: str,
    file_bytes: bytes,
) -> tuple[str, str | None, bytes | None]:
    return await store_object_bytes(
        prefix=institution_id,
        owner_id=student_id,
        file_extension=file_extension,
        mime_type=mime_type,
        file_bytes=file_bytes,
    )


async def fetch_resume_bytes(
    *,
    storage_backend: str,
    storage_object_key: str | None,
    db_file_bytes: bytes | None,
) -> bytes | None:
    return await fetch_object_bytes(
        storage_backend=storage_backend,
        storage_object_key=storage_object_key,
        db_file_bytes=db_file_bytes,
    )


async def delete_resume_bytes(
    *,
    storage_backend: str,
    storage_object_key: str | None,
) -> bool:
    return await delete_object_bytes(
        storage_backend=storage_backend,
        storage_object_key=storage_object_key,
    )
