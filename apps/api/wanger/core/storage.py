"""Private file storage behind one interface: local disk or any S3-compatible service (R2, MinIO, AWS)."""

import hashlib
import re
import tempfile
import uuid
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import IO, Any, Protocol

import boto3
from botocore.config import Config

from .antivirus import scan
from .config import get_settings
from .errors import Invalid, NotFound

CHUNK = 1024 * 1024
# Extension -> (content type, accepted leading bytes). HTML and SVG are deliberately absent.
TYPES: dict[str, tuple[str, tuple[bytes, ...]]] = {
    "pdf": ("application/pdf", (b"%PDF-",)),
    "png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    "jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    "jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    "webp": ("image/webp", (b"RIFF",)),
    "heic": ("image/heic", (b"\x00\x00\x00",)),
    "tif": ("image/tiff", (b"II*\x00", b"MM\x00*")),
    "tiff": ("image/tiff", (b"II*\x00", b"MM\x00*")),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", (b"PK\x03\x04",)),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", (b"PK\x03\x04",)),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", (b"PK\x03\x04",)),
    "zip": ("application/zip", (b"PK\x03\x04",)),
    "bcfzip": ("application/zip", (b"PK\x03\x04",)),
    "ifczip": ("application/zip", (b"PK\x03\x04",)),
    "dwg": ("application/acad", (b"AC10",)),
    "dxf": ("application/dxf", ()),
    "ifc": ("application/x-step", (b"ISO-10303-21",)),
    "csv": ("text/csv", ()),
    "txt": ("text/plain", ()),
    "json": ("application/json", ()),
    "xml": ("application/xml", ()),
}
INLINE = {"application/pdf", "image/png", "image/jpeg", "image/webp"}


class Storage(Protocol):
    def put(self, key: str, file: IO[bytes], content_type: str) -> None: ...
    def open(self, key: str) -> Iterator[bytes]: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise NotFound("File")
        return path

    def put(self, key: str, file: IO[bytes], content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as out:
            while chunk := file.read(CHUNK):
                out.write(chunk)

    def open(self, key: str) -> Iterator[bytes]:
        path = self._path(key)
        if not path.is_file():
            raise NotFound("File")
        handle = path.open("rb")

        def stream() -> Iterator[bytes]:
            with handle:
                while chunk := handle.read(CHUNK):
                    yield chunk
        return stream()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Storage:
    """Objects stay private: no ACLs or public URLs, every download goes through an authorized API call."""

    def __init__(self) -> None:
        s = get_settings()
        self.bucket = s.s3_bucket
        self.client: Any = boto3.client(
            "s3", endpoint_url=s.s3_endpoint_url, region_name=s.s3_region, aws_access_key_id=s.s3_access_key_id,
            aws_secret_access_key=s.s3_secret_access_key,
            config=Config(signature_version="s3v4", retries={"max_attempts": 3}))

    def put(self, key: str, file: IO[bytes], content_type: str) -> None:
        self.client.upload_fileobj(file, self.bucket, key, ExtraArgs={"ContentType": content_type})

    def open(self, key: str) -> Iterator[bytes]:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        except self.client.exceptions.NoSuchKey:
            raise NotFound("File") from None
        return body.iter_chunks(CHUNK)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=key)


@lru_cache
def get_storage() -> Storage:
    s = get_settings()
    return S3Storage() if s.storage_backend == "s3" else LocalStorage(s.storage_path)


@dataclass
class Stored:
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    storage_key: str
    temp: IO[bytes]
    extension: str


def safe_name(name: str) -> str:
    name = re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", name.replace("\\", "/").rsplit("/", 1)[-1]).strip()
    return name[-200:] or "file"


def receive(source: IO[bytes], file_name: str, prefix: str) -> Stored:
    """Check an upload while spooling it to disk, then store it. Memory use does not grow with file size."""
    limit = get_settings().max_upload_mb * 1024 * 1024
    name = safe_name(file_name)
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in TYPES:
        raise Invalid(f"Files of type .{extension or '?'} are not accepted", code="file_type",
                      details={"accepted": sorted(TYPES)})
    content_type, magic = TYPES[extension]
    temp = tempfile.SpooledTemporaryFile(max_size=8 * CHUNK)  # noqa: SIM115 - closed by the caller
    size, sha, head = 0, hashlib.sha256(), b""
    while chunk := source.read(CHUNK):
        head = head or chunk[:512]
        size += len(chunk)
        if size > limit:
            temp.close()
            raise Invalid(f"The file is larger than {get_settings().max_upload_mb} MB", code="file_too_large")
        sha.update(chunk)
        temp.write(chunk)
    if not size:
        raise Invalid("The file is empty", code="file_type")
    if magic and not head.startswith(magic):
        raise Invalid(f"The file does not look like a .{extension} file", code="file_type")
    if not magic and b"\x00" in head:
        raise Invalid(f"The file does not look like a .{extension} text file", code="file_type")
    scan(temp, sha.hexdigest())
    key = f"{prefix}/{uuid.uuid4().hex}.{extension}"
    temp.seek(0)
    # boto3 closes what it uploads, so hand it a wrapper that ignores close().
    get_storage().put(key, _KeepOpen(temp), content_type)  # type: ignore[arg-type]
    temp.seek(0)
    return Stored(name, content_type, size, sha.hexdigest(), key, temp, extension)


class _KeepOpen:
    def __init__(self, inner: IO[bytes]) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def close(self) -> None:
        pass


def guard_zip(file: IO[bytes], max_bytes: int = 300 * CHUNK) -> zipfile.ZipFile:
    """Open an archive after checking its declared size, against decompression bombs."""
    try:
        archive = zipfile.ZipFile(file)
    except zipfile.BadZipFile:
        raise Invalid("The archive is damaged", code="file_type") from None
    if len(archive.infolist()) > 5000 or sum(i.file_size for i in archive.infolist()) > max_bytes:
        raise Invalid("The archive expands to too much data", code="file_too_large")
    return archive
