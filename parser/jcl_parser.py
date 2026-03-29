"""
parser/jcl_parser.py
Extracts metadata from JCL (Job Control Language) files:
  - Job name
  - Steps: program name, PROC invocation, DD overrides with DSN
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class DDEntry:
    dd_name: str          # e.g. RBILLIN
    dsn: Optional[str]    # fully qualified dataset name, may be None for DUMMY/SYSOUT
    disposition: str      # SHR | NEW | MOD | UNKNOWN
    access: str           # INPUT | OUTPUT | INOUT (inferred from DISP)


@dataclass
class JclStep:
    step_name: str
    program: Optional[str]    # PGM= value
    proc_name: Optional[str]  # EXEC PROC= or EXEC procname
    dd_entries: List[DDEntry] = field(default_factory=list)
    cond: Optional[str] = None


@dataclass
class JclMetadata:
    job_name: str
    source_file: str
    steps: List[JclStep] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "job_name": self.job_name,
            "source_file": self.source_file,
            "steps": [
                {
                    "step_name": s.step_name,
                    "program": s.program,
                    "proc_name": s.proc_name,
                    "cond": s.cond,
                    "dd_entries": [
                        {
                            "dd_name": d.dd_name,
                            "dsn": d.dsn,
                            "disposition": d.disposition,
                            "access": d.access,
                        }
                        for d in s.dd_entries
                    ],
                }
                for s in self.steps
            ],
        }


# ---------------------------------------------------------------------------
# Regexes
# ---------------------------------------------------------------------------

_JOB_RE    = re.compile(r"^//(\w+)\s+JOB\s", re.MULTILINE)
_EXEC_RE   = re.compile(
    r"^//(\w+)\s+EXEC\s+(?:PGM=([^,\s]+)|PROC=([^,\s]+)|([^,\s]+))",
    re.MULTILINE,
)
_DD_RE     = re.compile(r"^//([\w-]*)\s+DD\s+(.*)", re.MULTILINE)
_COND_RE   = re.compile(r"COND=\(([^)]+)\)", re.IGNORECASE)
_DSN_RE    = re.compile(r"DSN=([^,\s]+)", re.IGNORECASE)
_DISP_RE   = re.compile(r"DISP=(?:\(([^)]+)\)|(\S+))", re.IGNORECASE)


def _normalize_dsn(raw_dsn: str) -> str:
    """Normalize DSN text from JCL/PROC DD statements for lineage matching."""
    dsn = raw_dsn.strip().rstrip(",").strip("'\"").upper()
    # Remove member / GDG suffix in parentheses: DATA.SET(MEMBER) or (+1)
    dsn = re.sub(r"\([^)]*\)", "", dsn)
    # Remove symbolic vars and env placeholders inside qualifiers.
    dsn = re.sub(r"&[A-Z0-9_]+", "", dsn)
    # Collapse repeated dots introduced by removed symbols.
    while ".." in dsn:
        dsn = dsn.replace("..", ".")
    dsn = dsn.strip(".")

    parts = [p for p in dsn.split(".") if p and "PLACEHOLDER" not in p]

    # Drop site/env qualifier (e.g., DC08D, AB01) when present.
    if len(parts) >= 3 and re.fullmatch(r"[A-Z]{2}\d{2}[A-Z]?", parts[0]):
        parts = parts[1:]

    # Drop trailing generation/month qualifiers to keep a stable base dataset.
    if parts and re.fullmatch(r"G\d{4}V\d{2}", parts[-1]):
        parts = parts[:-1]
    if parts and parts[-1] in {
        "JAN", "FEB", "MAR", "APR", "MAY", "JUN",
        "JUL", "AUG", "SEP", "OCT", "NOV", "DEC",
    }:
        parts = parts[:-1]

    return ".".join(parts)


def _infer_access(disp: str) -> str:
    disp_upper = (disp or "").upper().strip()
    parts = [p.strip() for p in disp_upper.split(",") if p.strip()]

    # Primary disposition (first token when present) is strongest signal.
    primary = parts[0] if parts else ""
    if primary in {"OLD", "SHR", "DHR"}:
        return "INPUT"
    if primary in {"NEW", "MOD"}:
        return "OUTPUT"

    # JCL tuple forms like DISP=(,CATLG,DELETE) imply dataset creation/output.
    token_set = set(parts)
    if "CATLG" in token_set or "PASS" in token_set:
        return "OUTPUT"
    if "DELETE" in token_set and "KEEP" not in token_set:
        return "OUTPUT"

    # Fallback textual checks.
    if "SHR" in disp_upper or "OLD" in disp_upper or "DHR" in disp_upper:
        return "INPUT"
    if "NEW" in disp_upper or "MOD" in disp_upper:
        return "OUTPUT"
    return "INOUT"


def _parse_dd_entry(dd_name: str, rest: str) -> Optional[DDEntry]:
    rest_upper = rest.upper()
    if "DUMMY" in rest_upper or "SYSOUT" in rest_upper:
        return None  # skip system/dummy entries

    m_dsn  = _DSN_RE.search(rest)
    m_disp = _DISP_RE.search(rest)
    dsn    = m_dsn.group(1).strip().rstrip(",") if m_dsn else None
    disp   = m_disp.group(1) or m_disp.group(2) if m_disp else "SHR"
    if not dsn:
        return None
    dsn = _normalize_dsn(dsn)
    if not dsn:
        return None
    return DDEntry(
        dd_name=dd_name.upper(),
        dsn=dsn,
        disposition=disp.upper(),
        access=_infer_access(disp),
    )


def parse_jcl(path: str | Path) -> JclMetadata:
    path = Path(path)
    text = path.read_text(errors="replace")

    # ---- job name ----
    m = _JOB_RE.search(text)
    job_name = m.group(1).upper() if m else path.stem.upper()

    # ---- split into logical records (handle continuation lines) ----
    # JCL continuation: next line starts with "//           " (col 1-2 = //, col 3-15 spaces)
    logical_lines = _join_continuations(text)

    steps: List[JclStep] = []
    current_step: Optional[JclStep] = None

    for line in logical_lines:
        # EXEC
        m_exec = _EXEC_RE.match(line)
        if m_exec:
            step_name = m_exec.group(1).upper()
            pgm       = m_exec.group(2)
            proc_kw   = m_exec.group(3)
            proc_pos  = m_exec.group(4)

            m_cond = _COND_RE.search(line)
            cond   = m_cond.group(1) if m_cond else None

            # Distinguish PGM from PROC invocations
            pgm_name  = pgm.strip().rstrip(",").upper() if pgm else None
            proc_name = None
            if proc_kw:
                proc_name = proc_kw.strip().rstrip(",").upper()
            elif proc_pos and not pgm_name:
                # positional proc name – skip JOB / EXEC PGM patterns already handled
                val = proc_pos.strip().rstrip(",").upper()
                if not val.startswith("PGM="):
                    proc_name = val

            current_step = JclStep(
                step_name=step_name,
                program=pgm_name,
                proc_name=proc_name,
                cond=cond,
            )
            steps.append(current_step)
            continue

        # DD
        m_dd = _DD_RE.match(line)
        if m_dd and current_step is not None:
            dd_name = m_dd.group(1).upper()
            rest    = m_dd.group(2)
            entry   = _parse_dd_entry(dd_name, rest)
            if entry:
                current_step.dd_entries.append(entry)

    return JclMetadata(job_name=job_name, source_file=str(path), steps=steps)


def _join_continuations(text: str) -> List[str]:
    """Merge JCL continuation lines (col 72 comma + next line //col3-15 blanks)."""
    raw_lines = text.splitlines()
    merged: List[str] = []
    buf = ""
    for line in raw_lines:
        if line.startswith("//*"):
            continue  # comment
        if not line.startswith("//"):
            continue  # non-JCL

        # Special case: blank-name DD statements ("//         DD ...") are
        # real new DD cards, not continuations of previous line.
        if re.match(r"^//\s+DD\b", line, re.IGNORECASE):
            if buf:
                merged.append(buf)
            buf = line
            continue

        # Continuation: line starts // followed by spaces up to column 16
        if len(line) >= 3 and line[2] == " " and buf:
            buf = buf.rstrip() + " " + line[3:].strip()
        else:
            if buf:
                merged.append(buf)
            buf = line
    if buf:
        merged.append(buf)
    return merged
