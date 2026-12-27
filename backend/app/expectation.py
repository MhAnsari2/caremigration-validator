"""Canonical expectation snapshot and its content hash.

The snapshot is the list of valid transformed records, the profile version,
and the engine version. The hash is SHA-256 of the canonical JSON document.
Nothing in this module reads a database, calls HTTP, or applies transformation
rules. A later loader or verifier can store and read this document without
building it again.
"""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class ExpectationRecord:
    record_number: int
    source_line: int
    values: tuple[tuple[str, str | None], ...]


@dataclass(frozen=True)
class ExpectationSnapshot:
    profile_id: str
    profile_version: str
    engine_version: str
    records: tuple[ExpectationRecord, ...]
    content_hash: str


def build_snapshot(
    *,
    profile_id: str,
    profile_version: str,
    engine_version: str,
    records: Sequence[ExpectationRecord],
) -> ExpectationSnapshot:
    """Return a snapshot whose hash is determined only by the arguments."""
    if profile_id == "" or profile_version == "" or engine_version == "":
        raise ValueError("profile id, profile version, and engine version are required")
    ordered = tuple(sorted(records, key=lambda record: record.record_number))
    numbers = [record.record_number for record in ordered]
    if len(numbers) != len(set(numbers)):
        raise ValueError("expectation record numbers must be unique")
    for record in ordered:
        _require_values(record)
    canonical = canonical_snapshot_json(
        profile_id=profile_id,
        profile_version=profile_version,
        engine_version=engine_version,
        records=ordered,
    )
    return ExpectationSnapshot(
        profile_id=profile_id,
        profile_version=profile_version,
        engine_version=engine_version,
        records=ordered,
        content_hash=content_hash(canonical),
    )


def canonical_snapshot_json(
    *,
    profile_id: str,
    profile_version: str,
    engine_version: str,
    records: Sequence[ExpectationRecord],
) -> str:
    """JSON with sorted object keys and record-number order.

    Field order inside each record is the order stored on that record, which
    is the target-contract order. Null optional values are included.
    """
    document = {
        "engine_version": engine_version,
        "profile_id": profile_id,
        "profile_version": profile_version,
        "records": [
            {
                "record_number": record.record_number,
                "source_line": record.source_line,
                "values": [
                    {"name": name, "value": value} for name, value in record.values
                ],
            }
            for record in records
        ],
    }
    return json.dumps(
        document, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    )


def content_hash(canonical_json: str) -> str:
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


class ExpectationIntegrityError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def require_stored_content_hash(
    *,
    profile_id: str,
    profile_version: str,
    engine_version: str,
    records: Sequence[ExpectationRecord],
    stored_hash: str,
) -> None:
    """Fail when the canonical document differs from ``stored_hash``.

    The stored hash is only compared. This does not build a replacement
    snapshot and does not apply transformation rules.
    """
    canonical = canonical_snapshot_json(
        profile_id=profile_id,
        profile_version=profile_version,
        engine_version=engine_version,
        records=records,
    )
    if content_hash(canonical) != stored_hash:
        raise ExpectationIntegrityError(
            "stored expectation content does not match its content hash"
        )


def _require_values(record: ExpectationRecord) -> None:
    if record.record_number < 1 or record.source_line < 1:
        raise ValueError("expectation records need a source record number and line")
    names = [name for name, _value in record.values]
    if not names or len(names) != len(set(names)):
        raise ValueError("expectation values must name each field once")
    for name, value in record.values:
        if name == "" or (value is not None and not isinstance(value, str)):
            raise ValueError("expectation values must be strings or null")
