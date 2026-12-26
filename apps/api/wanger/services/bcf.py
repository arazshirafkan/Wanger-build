"""BCF (BIM Collaboration Format): model issues exchanged as .bcf files. Reads versions 2.0, 2.1 and 3.0; writes 2.1.

A topic keeps its GUID in every program. Importing a file twice therefore never creates an issue twice, and it never
overwrites what people changed here: differences are reported instead. Images are returned to the caller, which stores
them like any other upload.
"""

import datetime as dt
import io
import re
import uuid
import zipfile
from typing import IO, Any
from xml.etree import ElementTree as ET  # building only; parsing goes through defusedxml

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring

from ..core.errors import Invalid
from ..core.storage import guard_zip
from .planfiles import _clean, _date

MAX_TOPICS, MAX_ELEMENTS, MAX_XML = 2000, 500, 5 * 1024 * 1024
STATUS_IN = {"open": "open", "active": "open", "reopened": "open", "new": "open", "inprogress": "in_progress",
             "resolved": "resolved", "done": "resolved", "closed": "closed"}
STATUS_OUT = {"open": "Open", "in_progress": "In Progress", "resolved": "Resolved", "closed": "Closed"}
PRIORITY_IN = {"low": "low", "minor": "low", "normal": "normal", "medium": "normal", "major": "high", "high": "high",
               "critical": "critical", "urgent": "critical", "onhold": "low"}


def _flat(text: str | None) -> str:
    return re.sub(r"[^a-z]", "", (text or "").lower())


def _xml(archive: zipfile.ZipFile, name: str) -> Any:
    if archive.getinfo(name).file_size > MAX_XML:
        raise Invalid(f"{name} in the archive is too large", code="file_too_large")
    try:
        root = fromstring(archive.read(name), forbid_dtd=True)
    except (ET.ParseError, DefusedXmlException):
        raise Invalid(f"{name} in the archive is not valid XML", code="file_type") from None
    for node in root.iter():
        node.tag = node.tag.rpartition("}")[2]
    return root


def read(file: IO[bytes]) -> list[dict[str, Any]]:
    archive = guard_zip(file)
    names = set(archive.namelist())
    if "bcf.version" not in names:
        raise Invalid("This is not a BCF file", code="file_type")
    version = _xml(archive, "bcf.version").get("VersionId", "")
    if version.split(".")[0] not in ("2", "3"):
        raise Invalid(f"BCF version {version or '?'} is not supported. Use 2.0, 2.1 or 3.0.", code="file_type")
    topics: list[dict[str, Any]] = []
    for name in sorted(names):
        folder, slash, leaf = name.partition("/")
        if not slash or leaf != "markup.bcf":
            continue
        if len(topics) >= MAX_TOPICS:
            raise Invalid(f"The file has more than {MAX_TOPICS} issues")
        topics.append(_topic(archive, names, folder, _xml(archive, name)))
    if not topics:
        raise Invalid("The file has no issues")
    return topics


def _text(node: Any, tag: str, limit: int = 300) -> str | None:
    return ((node.findtext(tag) or "").strip() or None) and node.findtext(tag).strip()[:limit]


def _topic(archive: zipfile.ZipFile, names: set[str], folder: str, markup: Any) -> dict[str, Any]:
    topic = markup.find("Topic")
    if topic is None:
        raise Invalid(f"{folder}/markup.bcf has no topic", code="file_type")
    try:
        guid = str(uuid.UUID(topic.get("Guid") or folder))
    except ValueError:
        raise Invalid(f"{folder}/markup.bcf has no valid identifier", code="file_type") from None
    kind = _flat(topic.get("TopicType"))
    labels = [x.text.strip()[:60] for x in topic.iter() if x.tag in ("Labels", "Label") and x.text and x.text.strip()]
    comments = [{"guid": c.get("Guid"), "author": _text(c, "Author", 200), "date": _text(c, "Date", 40),
                 "text": _text(c, "Comment", 4000)}
                for c in [*markup.findall("Comment"), *topic.findall("Comments/Comment")]]
    data: dict[str, Any] = {
        "author": _text(topic, "CreationAuthor", 200), "created": _text(topic, "CreationDate", 40),
        "assigned_to": _text(topic, "AssignedTo", 200), "type": (topic.get("TopicType") or "")[:60] or None,
        "status": (topic.get("TopicStatus") or "")[:60] or None, "labels": labels[:20],
        "comments": [c for c in comments if c["text"]][:500], "elements": [], "camera": None}
    snapshot = None
    views = [*markup.findall("Viewpoints"), *topic.findall("Viewpoints/ViewPoint")]
    files = [(v.findtext("Viewpoint"), v.findtext("Snapshot")) for v in views] or [("viewpoint.bcfv", "snapshot.png")]
    for view, picture in files:
        if view and f"{folder}/{view}" in names and not data["camera"]:
            info = _xml(archive, f"{folder}/{view}")
            data["camera"] = _camera(info)
            data["elements"] = sorted({c.get("IfcGuid") for c in info.iter("Component") if c.get("IfcGuid")})[:MAX_ELEMENTS]
        if picture and f"{folder}/{picture}" in names and snapshot is None:
            snapshot = (picture.rsplit("/", 1)[-1], archive.read(f"{folder}/{picture}"))
    return {
        "guid": guid, "title": (_text(topic, "Title", 200) or guid), "description": _text(topic, "Description", 10000),
        "kind": next((k for k in ("clash", "request", "remark") if k in kind), "issue"),
        "priority": PRIORITY_IN.get(_flat(_text(topic, "Priority")), "normal"),
        "status": STATUS_IN.get(_flat(topic.get("TopicStatus")), "open"), "due_date": _date(_text(topic, "DueDate")),
        "bcf": data, "snapshot": snapshot}


def _camera(info: Any) -> dict[str, Any] | None:
    for kind, scale in (("PerspectiveCamera", "FieldOfView"), ("OrthogonalCamera", "ViewToWorldScale")):
        node = info.find(kind)
        if node is None:
            continue
        try:
            out: dict[str, Any] = {"kind": kind, scale: float(node.findtext(scale) or 60)}
            for part in ("CameraViewPoint", "CameraDirection", "CameraUpVector"):
                out[part] = [float(node.findtext(f"{part}/{axis}") or 0) for axis in "XYZ"]
        except ValueError:
            return None
        return out
    return None


def write(issues: list[dict[str, Any]]) -> bytes:
    """``issues``: record fields plus ``comments`` and an optional ``snapshot`` (PNG or JPEG bytes)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        version = ET.Element("Version", VersionId="2.1")
        ET.SubElement(version, "DetailedVersion").text = "2.1"
        archive.writestr("bcf.version", _dump(version))
        for x in issues:
            guid, data = x["guid"], x["bcf"]
            markup = ET.Element("Markup")
            topic = ET.SubElement(markup, "Topic", Guid=guid, TopicType=data.get("type") or x["kind"].capitalize(),
                                  TopicStatus=STATUS_OUT[x["status"]])
            fields: list[tuple[str, Any]] = [
                ("Title", x["title"]), ("Priority", x["priority"].capitalize()), ("Index", x["index"]),
                *(("Labels", v) for v in data.get("labels", [])), ("CreationDate", data.get("created") or _stamp(x["created_at"])),
                ("CreationAuthor", data.get("author") or x["author"]), ("ModifiedDate", _stamp(x["updated_at"])),
                ("DueDate", f"{x['due_date']}T00:00:00Z" if x["due_date"] else None),
                ("AssignedTo", x["assignee"] or data.get("assigned_to")), ("Description", x["description"])]
            for tag, value in fields:
                if value is not None:
                    ET.SubElement(topic, tag).text = _clean(str(value))
            for c in x["comments"]:
                node = ET.SubElement(markup, "Comment", Guid=c["guid"] or str(uuid.uuid5(uuid.UUID(guid), c["text"])))
                for tag, key in (("Date", "date"), ("Author", "author"), ("Comment", "text")):
                    ET.SubElement(node, tag).text = _clean(str(c[key] or ""))
            view, picture = data.get("camera") or data.get("elements"), x.get("snapshot")
            if view or picture:
                name = f"snapshot.{'jpg' if picture and picture[:2] == b'\xff\xd8' else 'png'}"
                box = ET.SubElement(markup, "Viewpoints", Guid=str(uuid.uuid5(uuid.UUID(guid), "viewpoint")))
                ET.SubElement(box, "Viewpoint").text = "viewpoint.bcfv"
                archive.writestr(f"{guid}/viewpoint.bcfv", _dump(_viewpoint(guid, data)))
                if picture:
                    ET.SubElement(box, "Snapshot").text = name
                    archive.writestr(f"{guid}/{name}", picture)
            archive.writestr(f"{guid}/markup.bcf", _dump(markup))
    return out.getvalue()


def _viewpoint(guid: str, data: dict[str, Any]) -> ET.Element:
    root = ET.Element("VisualizationInfo", Guid=str(uuid.uuid5(uuid.UUID(guid), "viewpoint")))
    if data.get("elements"):
        box = ET.SubElement(root, "Components")
        chosen = ET.SubElement(box, "Selection")
        for element in data["elements"]:
            ET.SubElement(chosen, "Component", IfcGuid=element)
        ET.SubElement(box, "Visibility", DefaultVisibility="true")
    if camera := data.get("camera"):
        node = ET.SubElement(root, camera["kind"])
        for part in ("CameraViewPoint", "CameraDirection", "CameraUpVector"):
            point = ET.SubElement(node, part)
            for axis, value in zip("XYZ", camera[part], strict=True):
                ET.SubElement(point, axis).text = repr(value)
        for scale in ("FieldOfView", "ViewToWorldScale"):
            if scale in camera:
                ET.SubElement(node, scale).text = repr(camera[scale])
    return root


def _stamp(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dump(root: ET.Element) -> bytes:
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)

