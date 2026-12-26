"""Text and metadata extraction from uploaded files. Content is treated as untrusted data throughout."""

import logging
import re
from collections import Counter
from typing import Any

from pypdf import PdfReader

from ..core.storage import Stored, guard_zip

log = logging.getLogger("wanger.files")
MAX_TEXT = 400_000
PAGE_MARK = "\f"  # page separator, so citations can name a page


def extract(stored: Stored) -> tuple[str | None, dict[str, Any]]:
    """Best effort: a file that cannot be read is still stored, with the reason in its metadata."""
    try:
        match stored.extension:
            case "pdf":
                reader = PdfReader(stored.temp)
                if reader.is_encrypted:
                    return None, {"extraction": "encrypted"}
                parts, total = [], 0
                for page in reader.pages:
                    text = page.extract_text() or ""
                    parts.append(text)
                    total += len(text)
                    if total > MAX_TEXT:
                        break
                return _clean(PAGE_MARK.join(parts)), {"pages": len(reader.pages)}
            case "txt" | "csv":
                return _clean(stored.temp.read(MAX_TEXT).decode("utf-8", "replace")), {}
            case "docx":
                xml = guard_zip(stored.temp).read("word/document.xml").decode("utf-8", "replace")
                return _clean(re.sub(r"<[^>]+>", "", xml.replace("</w:p>", "\n"))[:MAX_TEXT]), {}
            case "ifc":
                return None, {"ifc": ifc_summary(stored)}
    except Exception as exc:  # third-party parsers raise many types on malformed input
        log.warning("extraction failed", extra={"error": type(exc).__name__, "sha256": stored.sha256})
        return None, {"extraction": "failed"}
    return None, {}


def _clean(text: str) -> str:
    return text.replace("\x00", "")[:MAX_TEXT]


_ENTITY = re.compile(rb"^#\d+\s*=\s*(IFC[A-Z0-9]+)\s*\(")
_BUILDING = ("IFCWALL", "IFCSLAB", "IFCBEAM", "IFCCOLUMN", "IFCDOOR", "IFCWINDOW", "IFCSTAIR", "IFCROOF",
             "IFCFOOTING", "IFCPILE", "IFCRAILING", "IFCCOVERING", "IFCPIPESEGMENT", "IFCDUCTSEGMENT", "IFCMEMBER",
             "IFCPLATE", "IFCCURTAINWALL", "IFCFURNISHINGELEMENT", "IFCBUILDINGELEMENTPROXY", "IFCSPACE")


def ifc_summary(stored: Stored) -> dict[str, Any]:
    """Schema, authoring application, storeys and element counts from the STEP text. Not a geometry reader."""
    counts: Counter[str] = Counter()
    header: dict[str, Any] = {"schema": None, "application": None, "project": None, "storeys": []}
    for raw in stored.temp:
        line = raw.strip()
        if line.startswith(b"FILE_SCHEMA"):
            found = re.search(rb"'([^']+)'", line)
            header["schema"] = found and found.group(1).decode("ascii", "replace")
            continue
        found = _ENTITY.match(line)
        if not found:
            continue
        name = found.group(1).decode()
        counts[name] += 1
        if name == "IFCAPPLICATION":
            texts = _strings(line)
            header["application"] = " ".join(reversed(texts[:2])) or None
        elif name in ("IFCPROJECT", "IFCBUILDINGSTOREY"):
            texts = _strings(line)  # GlobalId, Name, ...
            label = texts[1] if len(texts) > 1 else None
            if name == "IFCPROJECT":
                header["project"] = label
            elif label and len(header["storeys"]) < 200:
                header["storeys"].append(label)
    elements = {}
    for base in _BUILDING:
        total = sum(n for k, n in counts.items() if k in (base, base + "STANDARDCASE"))
        if total:
            elements[base] = total
    return header | {"elements": elements, "entity_count": sum(counts.values())}


def _strings(line: bytes) -> list[str]:
    raw = [s.replace("''", "'") for s in re.findall(r"'((?:[^']|'')*)'", line.decode("latin-1"))]
    return [re.sub(r"\\X2\\([0-9A-F]+)\\X0\\", lambda m: bytes.fromhex(m.group(1)).decode("utf-16-be", "replace"), s)
            for s in raw]
