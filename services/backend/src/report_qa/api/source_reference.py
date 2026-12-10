"""Read an owner-authorized immutable source, including non-active chart runs.
The DB reference is resolved before this function is called. No object key or
copied source text is accepted from the HTTP client or returned in the DTO.
"""

from __future__ import annotations
from hashlib import sha256
import json
from uuid import UUID, uuid5
from jsonschema.exceptions import ValidationError
from report_qa.application.source_contract import validate_source_region


class SourceContentUnavailable(RuntimeError):
    pass


def _legacy_pdf_region(artifact, binding, extraction_run_id):
    # Numeric/paragraph source IDs are derived from the immutable run and key.
    # Older PDF artifacts kept these records in paragraphs/evidence_batch.
    # The database run is authoritative: legacy parsers minted their own run
    # UUID inside the artifact. The representation hash binds the two records.
    if (
        binding.get("source_format") != "pdf"
        or binding.get("item_ref") != "#/legacy_regions/" + binding["id"]
    ):
        return None
    try:
        run_id = UUID(str(extraction_run_id))
    except (ValueError, KeyError, TypeError):
        return None
    candidates = []
    for item in artifact.get("paragraphs") or []:
        key = item.get("paragraph_key")
        if key and str(uuid5(run_id, "region:" + str(key))) == binding["id"]:
            candidates.append((item, "paragraph", item.get("text") or ""))
    for item in (artifact.get("evidence_batch") or {}).get("evidences", []):
        key = item.get("evidence_key")
        if key and str(uuid5(run_id, "region:" + str(key))) == binding["id"]:
            candidates.append(
                (
                    item,
                    "table_cell" if item.get("source_type") == "table" else "paragraph",
                    item.get("raw_text") or "",
                )
            )
    if len(candidates) != 1:
        return None
    item, kind, text = candidates[0]
    origin = {
        "type": "pdf_region",
        "page": item.get("page_number"),
        "bbox": item.get("bbox"),
    }
    if (
        binding.get("kind") != kind
        or binding.get("origins") != [origin]
        or binding.get("selector") != {"type": "whole_item"}
    ):
        return None
    return {**binding, "text": str(text)}


def read_source_reference(
    reference, storage, *, active_artifact_sha256=None, max_bytes=128 * 1024 * 1024
):
    expected = reference.get("artifact_sha256")
    key = reference.get("artifact_storage_key")
    if reference.get("status") != "ready" or not key or not expected:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
    body, size, hashed = [], 0, sha256()
    try:
        stream = storage.open_download(key)
    except Exception as exc:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE") from exc
    try:
        if stream.length > max_bytes:
            raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
        for chunk in stream.chunks():
            size += len(chunk)
            if size > max_bytes:
                raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
            body.append(chunk)
            hashed.update(chunk)
    except SourceContentUnavailable:
        raise
    except Exception as exc:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE") from exc
    finally:
        stream.close()
    if size != stream.length or hashed.hexdigest() != expected:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
    artifact = json.loads(b"".join(body))
    if not isinstance(artifact, dict) or not isinstance(
        artifact.get("source_regions", []), list
    ):
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
    binding = reference["region"]
    regions = artifact.get("source_regions", [])
    positions = [
        index
        for index, region in enumerate(regions)
        if isinstance(region, dict) and str(region.get("id")) == binding["id"]
    ]
    if len(positions) > 1:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
    region = (
        regions[positions[0]]
        if positions
        else _legacy_pdf_region(artifact, binding, reference.get("extraction_run_id"))
    )
    if region is None:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
    for field in (
        "id",
        "document_version_id",
        "representation_id",
        "item_ref",
        "origins",
        "selector",
    ):
        if region.get(field) != binding.get(field):
            raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE")
    try:
        validated = validate_source_region(region)
    except ValidationError as exc:
        raise SourceContentUnavailable("SOURCE_CONTENT_UNAVAILABLE") from exc
    # An ordinal is meaningful only in the exact active representation. An old
    # run or chart sidecar remains readable, but must not navigate the current
    # document using an unrelated array index.
    offset = positions[0] if positions and active_artifact_sha256 == expected else None
    return {**validated, "source_offset": offset}
