"""Object-storage adapters for immutable PDF and extraction artifacts.

Cloudflare R2 exposes an S3-compatible API. The local adapter remains only
for offline tests and as a disk cache; selecting ``STORAGE_BACKEND=r2`` never
falls back silently when credentials or the bucket are unavailable.
"""

from __future__ import annotations

from report_qa.infrastructure.observability import timed, measure

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from report_qa.config import Settings


class ObjectStorageError(RuntimeError):
    """Stable storage failure that is safe to expose operationally."""


class ObjectNotFoundError(ObjectStorageError):
    pass


class ObjectRangeError(ObjectStorageError):
    pass


@dataclass(slots=True)
class ObjectDownload:
    """A bounded S3 body; the HTTP consumer must close it, including on disconnect."""
    body: Any
    length: int
    content_range: str | None = None

    def chunks(self):
        try:
            while True:
                with measure("storage_read"):
                    chunk = self.body.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            self.close()

    def close(self) -> None:
        self.body.close()


def validate_object_key(key: str) -> str:
    """Accept only relative, server-owned POSIX object keys."""
    candidate = PurePosixPath(key)
    if not key or candidate.is_absolute() or ".." in candidate.parts or "\\" in key:
        raise ObjectStorageError("invalid object storage key")
    return candidate.as_posix()


class ObjectStorage(Protocol):
    backend: str

    def upload_file(self, key: str, source: Path, *, content_type: str) -> None: ...
    def upload_immutable_file(
        self, key: str, source: Path, *, content_type: str, expected_sha256: str
    ) -> bool: ...

    def download_file(self, key: str, destination: Path) -> None: ...
    def open_download(self, key: str, *, byte_range: str | None = None) -> ObjectDownload: ...
    def delete_file(self, key: str) -> None: ...
    def list_keys(self, prefix: str) -> list[str]: ...
    def presign_put(self, key: str, *, content_type: str, expires_seconds: int = 300) -> str: ...
    def head_object(self, key: str) -> dict[str, object]: ...
    def copy_object(self, source_key: str, target_key: str, *, source_etag: str) -> None: ...
    def health(self) -> dict[str, object]: ...


@dataclass(slots=True)
class LocalObjectStorage:
    """Deliberate offline adapter; application owns the local paths/cache."""

    backend: str = "local"

    def upload_file(self, key: str, source: Path, *, content_type: str) -> None:
        del key, source, content_type

    def upload_immutable_file(
        self, key: str, source: Path, *, content_type: str, expected_sha256: str
    ) -> bool:
        raise ObjectStorageError("immutable remote publication requires R2")

    def download_file(self, key: str, destination: Path) -> None:
        del key, destination

    def open_download(self, key: str, *, byte_range: str | None = None) -> ObjectDownload:
        raise ObjectStorageError("local files use FileResponse")

    def delete_file(self, key: str) -> None:
        del key  # local files belong to the application's runtime folder (guest_cleanup.LocalCopies deletes them)

    def list_keys(self, prefix: str) -> list[str]:
        del prefix
        return []

    def presign_put(self, key: str, *, content_type: str, expires_seconds: int = 300) -> str:
        del key, content_type, expires_seconds
        raise ObjectStorageError("direct upload is unavailable for local storage")

    def head_object(self, key: str) -> dict[str, object]:
        del key
        raise ObjectStorageError("object metadata is unavailable for local storage")

    def copy_object(self, source_key: str, target_key: str, *, source_etag: str) -> None:
        del source_key, target_key, source_etag
        raise ObjectStorageError("object copy is unavailable for local storage")

    def health(self) -> dict[str, object]:
        return {"backend": self.backend, "configured": True, "status": "ok", "durability": "local_disk"}


class CloudflareR2ObjectStorage:
    backend = "r2"

    def __init__(self, *, endpoint: str, bucket: str, access_key_id: str, secret_access_key: str, region: str = "auto") -> None:
        values = {
            "R2_ENDPOINT": endpoint,
            "R2_BUCKET": bucket,
            "R2_ACCESS_KEY_ID": access_key_id,
            "R2_SECRET_ACCESS_KEY": secret_access_key,
        }
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise ObjectStorageError(f"missing Cloudflare R2 configuration: {', '.join(missing)}")
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ObjectStorageError("Cloudflare R2 requires the object-storage dependency; install .[object-storage]") from exc
        self.bucket = bucket
        self._client = boto3.client(
            service_name="s3",
            endpoint_url=endpoint,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name=region,
            config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"}),
        )

    @timed("storage")
    def upload_file(self, key: str, source: Path, *, content_type: str) -> None:
        key = validate_object_key(key)
        if not source.is_file():
            raise ObjectStorageError("source file is missing before R2 upload")
        try:
            self._client.upload_file(str(source), self.bucket, key, ExtraArgs={"ContentType": content_type})
        except Exception as exc:
            raise ObjectStorageError("Cloudflare R2 upload failed") from exc

    @timed("storage")
    def upload_immutable_file(
        self, key: str, source: Path, *, content_type: str, expected_sha256: str
    ) -> bool:
        """Create only; False means the key already exists and MUST be hash-verified.

        IfNoneMatch is evaluated atomically by R2. A 412 is not permission to
        overwrite, even when the caller believes the existing object is stale.
        """
        from hashlib import sha256

        key = validate_object_key(key)
        digest = sha256()
        with source.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            if digest.hexdigest() != expected_sha256:
                raise ObjectStorageError("immutable upload source hash mismatch")
            handle.seek(0)
            try:
                self._client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=handle,
                    ContentType=content_type,
                    Metadata={"sha256": expected_sha256},
                    IfNoneMatch="*",
                )
                return True
            except Exception as exc:
                code = str(
                    getattr(exc, "response", {}).get("Error", {}).get("Code", "")
                )
                if code in {"PreconditionFailed", "412"}:
                    return False
                raise ObjectStorageError(
                    "Cloudflare R2 immutable upload failed"
                ) from exc

    def download_file(self, key: str, destination: Path) -> None:
        key = validate_object_key(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(destination.suffix + ".downloading")
        try:
            self._client.download_file(self.bucket, key, str(temporary))
            temporary.replace(destination)
        except Exception as exc:
            temporary.unlink(missing_ok=True)
            raise ObjectStorageError("Cloudflare R2 download failed") from exc

    @timed("storage")
    def open_download(self, key: str, *, byte_range: str | None = None) -> ObjectDownload:
        key = validate_object_key(key)
        try:
            result = self._client.get_object(Bucket=self.bucket, Key=key, **({"Range": byte_range} if byte_range else {}))
            return ObjectDownload(result["Body"],int(result["ContentLength"]),result.get("ContentRange"))
        except Exception as exc:
            code = str(getattr(exc,"response",{}).get("Error",{}).get("Code", ""))
            if code in {"NoSuchKey", "NotFound", "404"}:
                raise ObjectNotFoundError("Cloudflare R2 original is missing") from exc
            if code in {"InvalidRange", "416"}:
                raise ObjectRangeError("Cloudflare R2 range is unavailable") from exc
            raise ObjectStorageError("Cloudflare R2 stream could not be opened") from exc

    @timed("storage")
    def delete_file(self, key: str) -> None:
        key = validate_object_key(key)
        try:
            self._client.delete_object(Bucket=self.bucket, Key=key)  # no error when the key is already gone
        except Exception as exc:
            raise ObjectStorageError("Cloudflare R2 delete failed") from exc

    def list_keys(self, prefix: str) -> list[str]:
        validate_object_key(prefix)
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix)
            return [item["Key"] for page in pages for item in page.get("Contents", [])]
        except Exception as exc:
            raise ObjectStorageError("Cloudflare R2 list failed") from exc

    def presign_put(self, key: str, *, content_type: str, expires_seconds: int = 300) -> str:
        key = validate_object_key(key)
        try:
            return self._client.generate_presigned_url(
                "put_object",
                Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
                ExpiresIn=max(60, min(int(expires_seconds), 900)),
                HttpMethod="PUT",
            )
        except Exception as exc:
            raise ObjectStorageError("Cloudflare R2 could not sign the upload") from exc

    @timed("storage")
    def head_object(self, key: str) -> dict[str, object]:
        key = validate_object_key(key)
        try:
            result = self._client.head_object(Bucket=self.bucket, Key=key)
            return {
                "size": int(result["ContentLength"]),
                "content_type": str(result.get("ContentType") or ""),
                "etag": str(result.get("ETag") or "").strip('"'),
            }
        except Exception as exc:
            raise ObjectStorageError("Cloudflare R2 object metadata lookup failed") from exc

    @timed("storage")
    def copy_object(self, source_key: str, target_key: str, *, source_etag: str) -> None:
        source_key, target_key = validate_object_key(source_key), validate_object_key(target_key)
        try:
            self._client.copy_object(
                Bucket=self.bucket,
                Key=target_key,
                CopySource={"Bucket": self.bucket, "Key": source_key},
                CopySourceIfMatch=f'"{source_etag.strip(chr(34))}"',
                MetadataDirective="COPY",
            )
        except Exception as exc:
            raise ObjectStorageError("Cloudflare R2 object finalization failed") from exc

    def health(self) -> dict[str, object]:
        try:
            self._client.head_bucket(Bucket=self.bucket)
        except Exception:
            return {"backend": self.backend, "configured": True, "status": "unavailable", "bucket": self.bucket}
        return {"backend": self.backend, "configured": True, "status": "ok", "bucket": self.bucket, "durability": "cloudflare_r2"}


def build_object_storage(settings: Settings) -> ObjectStorage:
    if settings.storage_backend == "local":
        return LocalObjectStorage()
    return CloudflareR2ObjectStorage(
        endpoint=settings.r2_endpoint,
        bucket=settings.r2_bucket,
        access_key_id=settings.r2_access_key_id,
        secret_access_key=settings.r2_secret_access_key,
        region=settings.r2_region,
    )


__all__ = ["CloudflareR2ObjectStorage", "LocalObjectStorage", "ObjectStorage", "ObjectStorageError", "ObjectDownload", "ObjectNotFoundError", "ObjectRangeError", "build_object_storage", "validate_object_key"]
