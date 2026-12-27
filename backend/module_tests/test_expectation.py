"""Expectation snapshot hashing. No database and no HTTP server.

The canonical document and its SHA-256 are handwritten. The test hashes that
text with the standard library and does not ask the snapshot module for the
expected digest.
"""

import ast
import hashlib
from pathlib import Path

import pytest

from app.expectation import (
    ExpectationIntegrityError,
    ExpectationRecord,
    build_snapshot,
    canonical_snapshot_json,
    content_hash,
    require_stored_content_hash,
)

CANONICAL = (
    '{"engine_version":"0.1.0","profile_id":"profile-patient-v1",'
    '"profile_version":"v1","records":[{"record_number":2,"source_line":4,'
    '"values":[{"name":"patient_ref","value":"PAT-7"},'
    '{"name":"family_name","value":"Ng"},'
    '{"name":"given_name","value":"Ada  Lin"},'
    '{"name":"middle_name","value":null},'
    '{"name":"date_of_birth","value":"1984-03-02"},'
    '{"name":"administrative_sex","value":"F"},'
    '{"name":"postal_code","value":null},'
    '{"name":"city","value":"Example City"},'
    '{"name":"phone_number","value":"000-000-0000"}]}]}'
)
EMPTY = (
    '{"engine_version":"0.1.0","profile_id":"profile-patient-v1",'
    '"profile_version":"v1","records":[]}'
)

RECORD = ExpectationRecord(
    record_number=2,
    source_line=4,
    values=(
        ("patient_ref", "PAT-7"),
        ("family_name", "Ng"),
        ("given_name", "Ada  Lin"),
        ("middle_name", None),
        ("date_of_birth", "1984-03-02"),
        ("administrative_sex", "F"),
        ("postal_code", None),
        ("city", "Example City"),
        ("phone_number", "000-000-0000"),
    ),
)


def test_expectation_module_does_not_transform_or_use_the_database() -> None:
    source = Path(__file__).resolve().parents[1].joinpath("app", "expectation.py")
    tree = ast.parse(source.read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    assert modules.isdisjoint(
        {
            "app.transform",
            "app.transformation",
            "app.target_format",
            "app.repository",
            "app.db",
            "fastapi",
            "psycopg",
        }
    )


def test_handwritten_document_hashes_to_the_snapshot() -> None:
    digest = hashlib.sha256(CANONICAL.encode("utf-8")).hexdigest()
    assert digest == "1ad34f1f5e0f7c571e1eb5f33dd9e61c80636c80914c3212b122e8317e917587"
    snapshot = build_snapshot(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
        records=(RECORD,),
    )
    assert canonical_snapshot_json(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
        records=(RECORD,),
    ) == CANONICAL
    assert snapshot.content_hash == digest
    assert content_hash(CANONICAL) == digest
    assert snapshot.records == (RECORD,)


def test_empty_snapshot_has_the_handwritten_hash() -> None:
    digest = hashlib.sha256(EMPTY.encode("utf-8")).hexdigest()
    assert digest == "075c13633120b60add76ea74eb3e8435b25e48fbc23da2cc68f69372725ae3ec"
    snapshot = build_snapshot(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
        records=(),
    )
    assert snapshot.content_hash == digest
    assert snapshot.records == ()


def test_record_order_and_version_changes_are_deterministic() -> None:
    other = ExpectationRecord(
        record_number=1,
        source_line=2,
        values=RECORD.values,
    )
    forward = build_snapshot(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
        records=(other, RECORD),
    )
    backward = build_snapshot(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
        records=(RECORD, other),
    )
    assert forward.content_hash == backward.content_hash
    assert [item.record_number for item in forward.records] == [1, 2]
    changed = build_snapshot(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.1",
        records=(RECORD,),
    )
    assert changed.content_hash != forward.content_hash
    again = build_snapshot(
        profile_id="profile-patient-v1",
        profile_version="v1",
        engine_version="0.1.0",
        records=(RECORD,),
    )
    assert again.content_hash == hashlib.sha256(CANONICAL.encode("utf-8")).hexdigest()


def test_stored_hash_mismatch_fails_without_a_replacement_hash() -> None:
    stored_hash = "0" * 64
    digest = hashlib.sha256(CANONICAL.encode("utf-8")).hexdigest()
    with pytest.raises(ExpectationIntegrityError, match="content hash"):
        require_stored_content_hash(
            profile_id="profile-patient-v1",
            profile_version="v1",
            engine_version="0.1.0",
            records=(RECORD,),
            stored_hash=stored_hash,
        )
    assert stored_hash == "0" * 64
    assert (
        require_stored_content_hash(
            profile_id="profile-patient-v1",
            profile_version="v1",
            engine_version="0.1.0",
            records=(RECORD,),
            stored_hash=digest,
        )
        is None
    )


def test_duplicate_record_numbers_are_refused() -> None:
    with pytest.raises(ValueError, match="unique"):
        build_snapshot(
            profile_id="profile-patient-v1",
            profile_version="v1",
            engine_version="0.1.0",
            records=(RECORD, RECORD),
        )
