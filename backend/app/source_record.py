"""Neutral source records produced by ingestion.

Values stay as CSV text. Record number and source line are the provenance
later stages use to explain a result. This module does not parse files or
touch the database.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceValue:
    name: str
    value: str
    column_index: int


@dataclass(frozen=True)
class SourceRecord:
    record_number: int
    source_line: int
    values: tuple[SourceValue, ...]

    def field(self, name: str) -> str:
        for item in self.values:
            if item.name == name:
                return item.value
        raise KeyError(name)


@dataclass(frozen=True)
class IngestedSource:
    profile_id: str
    profile_version: str
    byte_size: int
    headers: tuple[str, ...]
    records: tuple[SourceRecord, ...]
