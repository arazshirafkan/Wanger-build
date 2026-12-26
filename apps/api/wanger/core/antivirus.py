"""Optional malware scanning through ClamAV's network protocol (``clamd``, INSTREAM).

Scanning happens before a file is stored. When a scanner is configured but cannot answer, the upload is refused:
an unscanned file must never look like a scanned one. Without a scanner, uploads are limited by type, content
signature and size only, and ``GET /orgs/{id}/integrations`` says so.
"""

import logging
import socket
from typing import IO

from .config import get_settings
from .errors import AppError, Invalid

log = logging.getLogger("wanger.antivirus")
BLOCK = 256 * 1024


def scan(file: IO[bytes], sha256: str) -> None:
    s = get_settings()
    if not s.antivirus_host:
        return
    file.seek(0)
    try:
        with socket.create_connection((s.antivirus_host, s.antivirus_port), timeout=s.antivirus_timeout_seconds) as c:
            c.sendall(b"zINSTREAM\0")
            while block := file.read(BLOCK):
                c.sendall(len(block).to_bytes(4, "big") + block)
            c.sendall(b"\0\0\0\0")
            answer = b""
            while not answer.endswith(b"\0") and (more := c.recv(4096)):
                answer += more
    except OSError as exc:
        # clamd closes the connection when a file exceeds its own StreamMaxLength; that is not a clean result either.
        log.error("virus scanner unavailable", extra={"error": type(exc).__name__})
        raise _unavailable() from None
    result = answer.rstrip(b"\0").decode("utf-8", "replace")
    if result.endswith(" FOUND"):
        log.warning("malware refused", extra={"sha256": sha256, "signature": result[8:-6]})
        raise Invalid("The virus scanner found a threat in this file, so it was not stored", code="malware")
    if result != "stream: OK":
        log.error("virus scanner error", extra={"answer": result[:200]})
        raise _unavailable()
    file.seek(0)


def _unavailable() -> AppError:
    error = AppError("The file could not be checked for viruses, so it was not stored. Try again later.",
                     code="scanner_unavailable")
    error.status = 503
    return error
