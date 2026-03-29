"""
parser/cobol_parser.py
Extracts metadata from COBOL source files:
  - Program name
  - Input/Output file assignments (SELECT ... ASSIGN TO DD-xxx)
  - DD names mapped to symbolic dataset names
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class CobolFileRef:
    """A single SELECT … ASSIGN entry."""
    logical_name: str          # e.g. BILLING-INPUT
    dd_name: str               # e.g. DD-RBILLIN  (raw text after ASSIGN TO)
    access: str = "UNKNOWN"    # INPUT | OUTPUT | I-O | SORT | UNKNOWN


@dataclass
class CobolMetadata:
    program_id: str
    source_file: str
    file_refs: List[CobolFileRef] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "program_id": self.program_id,
            "source_file": self.source_file,
            "file_refs": [
                {
                    "logical_name": r.logical_name,
                    "dd_name": r.dd_name,
                    "access": r.access,
                }
                for r in self.file_refs
            ],
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SELECT_RE = re.compile(
    r"SELECT\s+(\S+)\s+ASSIGN\s+TO\s+(\S+)",
    re.IGNORECASE,
)

_PROGRAM_ID_RE = re.compile(r"PROGRAM-ID\s*\.\s*(\w+)", re.IGNORECASE)

_OPEN_RE = re.compile(
    r"OPEN\s+(INPUT|OUTPUT|I-O|EXTEND)\s+(.*?)(?=OPEN|CLOSE|\.|$)",
    re.IGNORECASE | re.DOTALL,
)

_SORT_RE = re.compile(r"SORT\s+(\S+)", re.IGNORECASE)


def _normalise_dd(raw: str) -> str:
    """Strip leading 'DD-' and trailing punctuation."""
    raw = raw.rstrip(".,;")
    if raw.upper().startswith("DD-"):
        return raw[3:].upper()
    return raw.upper()


def parse_cobol(path: str | Path) -> CobolMetadata:
    path = Path(path)
    text = path.read_text(errors="replace")

    # ---- program id ----
    m = _PROGRAM_ID_RE.search(text)
    program_id = m.group(1).upper() if m else path.stem.upper()

    # ---- collect SELECT / ASSIGN pairs ----
    selects: dict[str, str] = {}   # logical -> dd_name
    for m in _SELECT_RE.finditer(text):
        logical = m.group(1).strip().upper()
        dd_raw  = m.group(2).strip()
        selects[logical] = dd_raw

    # ---- determine access mode from OPEN statements ----
    access_map: dict[str, str] = {}
    for m in _OPEN_RE.finditer(text):
        mode  = m.group(1).upper()
        names = re.findall(r"[A-Z][A-Z0-9\-]+", m.group(2), re.IGNORECASE)
        for n in names:
            access_map[n.upper()] = mode

    # ---- SORT <work-file> → mark as SORT ----
    for m in _SORT_RE.finditer(text):
        fname = m.group(1).upper().rstrip(".")
        if fname in selects:
            access_map[fname] = "SORT"

    file_refs: List[CobolFileRef] = []
    for logical, dd_raw in selects.items():
        access = access_map.get(logical, "UNKNOWN")
        file_refs.append(
            CobolFileRef(
                logical_name=logical,
                dd_name=_normalise_dd(dd_raw),
                access=access,
            )
        )

    return CobolMetadata(
        program_id=program_id,
        source_file=str(path),
        file_refs=file_refs,
    )
