"""Register every evidence document and split containers into units Textract can read.

A Word file with pasted receipts becomes one child document per image, a scanned PDF
one child per page. Every document gets a SHA-256 fingerprint and a link to its parent,
which is where lineage starts.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from io import BytesIO
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET

from .storage import Store

MANIFEST_KEY = "bronze/manifest.json"
PAGE_DPI = 300
MAX_TEXTRACT_BYTES = 5 * 1024 * 1024

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}

MEDIA_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
}


@dataclass
class Document:
    doc_id: str
    parent_id: str | None
    kind: str             # container, receipt_image, log_page, spreadsheet
    key: str              # where the bytes live in the store
    sha256: str
    size_bytes: int
    media_type: str
    position: int | None  # image order in the Word file, or page number
    source_ref: str       # location inside the parent, e.g. word/media/image5.png
    alt_text: str | None
    duplicate_of: str | None
    run_id: str
    ingested_at: str


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slug(filename: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", PurePosixPath(filename).stem.lower()).strip("_")


def _record(run_id, doc_id, parent_id, kind, key, data, position=None, source_ref="", alt_text=None):
    suffix = PurePosixPath(key).suffix.lower()
    return Document(
        doc_id=doc_id,
        parent_id=parent_id,
        kind=kind,
        key=key,
        sha256=sha256(data),
        size_bytes=len(data),
        media_type=MEDIA_TYPES.get(suffix, "application/octet-stream"),
        position=position,
        source_ref=source_ref,
        alt_text=alt_text,
        duplicate_of=None,
        run_id=run_id,
        ingested_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def docx_images(data: bytes) -> list[tuple[str, bytes, str | None]]:
    """Images in reading order, with the alt text Word stores for each."""
    with zipfile.ZipFile(BytesIO(data)) as z:
        rels = ET.fromstring(z.read("word/_rels/document.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in rels.findall("rel:Relationship", NS)}
        body = ET.fromstring(z.read("word/document.xml"))

        images = []
        for drawing in body.iter(f"{{{NS['w']}}}drawing"):
            blip = drawing.find(".//a:blip", NS)
            if blip is None:
                continue
            target = targets[blip.get(f"{{{NS['r']}}}embed")]
            doc_pr = drawing.find(".//wp:docPr", NS)
            alt = doc_pr.get("descr") if doc_pr is not None else None
            path = "word/" + target if not target.startswith("/") else target.lstrip("/")
            images.append((path, z.read(path), alt or None))
        return images


def pdf_pages(data: bytes) -> list[tuple[int, bytes, str]]:
    import pymupdf  # only the ingestion step needs it

    pages = []
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        for page in pdf:
            pix = page.get_pixmap(dpi=PAGE_DPI)
            img, ext = pix.tobytes("png"), ".png"
            if len(img) > MAX_TEXTRACT_BYTES:
                img, ext = pix.tobytes("jpg", jpg_quality=90), ".jpeg"
            pages.append((page.number + 1, img, ext))
    return pages


def ingest(store: Store, run_id: str) -> list[Document]:
    docs: list[Document] = []

    for key in store.list_keys("raw/"):
        data = store.read_bytes(key)
        name = PurePosixPath(key).name
        parent_id = slug(name)
        suffix = PurePosixPath(name).suffix.lower()

        if suffix == ".xlsx":
            docs.append(_record(run_id, parent_id, None, "spreadsheet", key, data))
            continue

        docs.append(_record(run_id, parent_id, None, "container", key, data))

        if suffix == ".docx":
            for i, (path, img, alt) in enumerate(docx_images(data), start=1):
                child_id = f"{parent_id}#img{i:02d}"
                child_key = f"bronze/documents/{parent_id}/img{i:02d}{PurePosixPath(path).suffix.lower()}"
                store.write_bytes(child_key, img)
                docs.append(_record(run_id, child_id, parent_id, "receipt_image", child_key, img, i, path, alt))

        elif suffix == ".pdf":
            for number, img, ext in pdf_pages(data):
                child_id = f"{parent_id}#p{number}"
                child_key = f"bronze/documents/{parent_id}/p{number}{ext}"
                store.write_bytes(child_key, img)
                docs.append(_record(run_id, child_id, parent_id, "log_page", child_key, img, number, f"page {number}"))

    # exact duplicates only; near-duplicates (a page scanned twice) are caught later on content
    first_seen: dict[str, str] = {}
    for doc in docs:
        if doc.sha256 in first_seen:
            doc.duplicate_of = first_seen[doc.sha256]
        else:
            first_seen[doc.sha256] = doc.doc_id

    # a document whose bytes haven't changed keeps its original registration, so reruns don't churn the manifest
    if store.exists(MANIFEST_KEY):
        before = {d["doc_id"]: d for d in json.loads(store.read_bytes(MANIFEST_KEY))}
        for doc in docs:
            old = before.get(doc.doc_id)
            if old and old["sha256"] == doc.sha256:
                doc.run_id, doc.ingested_at = old["run_id"], old["ingested_at"]
    payload = json.dumps([asdict(d) for d in docs], indent=2).encode()
    if not store.exists(MANIFEST_KEY) or store.read_bytes(MANIFEST_KEY) != payload:
        store.write_bytes(MANIFEST_KEY, payload)
    return docs


def load_manifest(store: Store) -> list[Document]:
    return [Document(**d) for d in json.loads(store.read_bytes(MANIFEST_KEY))]
