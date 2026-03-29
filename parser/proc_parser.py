"""
parser/proc_parser.py
Extracts metadata from PROC (catalogued procedure) files.
PROCs are essentially JCL templates with symbolic parameters.
We reuse the JCL parser logic but tag the result as a PROC.
"""

from __future__ import annotations

import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional

from parser.jcl_parser import JclStep, _join_continuations, _parse_dd_entry, _EXEC_RE, _DD_RE, _COND_RE


@dataclass
class ProcMetadata:
    proc_name: str
    source_file: str
    parameters: List[str]         # symbolic parameter names declared on PROC stmt
    steps: List[JclStep] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "proc_name": self.proc_name,
            "source_file": self.source_file,
            "parameters": self.parameters,
            "steps": [
                {
                    "step_name": s.step_name,
                    "program": s.program,
                    "proc_name": s.proc_name,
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


_PROC_STMT_RE = re.compile(
    r"^//(\w+)\s+PROC\s*(.*)",
    re.MULTILINE,
)
_PARAM_RE = re.compile(r"(\w+)=", re.IGNORECASE)
_PARAM_ASSIGN_RE = re.compile(r"(\w+)\s*=\s*('(?:[^']*)'|[^,\s]+)", re.IGNORECASE)


def parse_proc(path: str | Path) -> ProcMetadata:
    path = Path(path)
    text = path.read_text(errors="replace")

    # Normalize with continuation handling first so PROC defaults are complete.
    logical_lines = _join_continuations(text)

    # ---- proc name + parameters ----
    proc_name = path.stem.upper()
    param_line = ""
    for line in logical_lines:
        m_proc = re.match(r"^//(\w+)\s+PROC\s*(.*)", line, re.IGNORECASE)
        if m_proc:
            proc_name = m_proc.group(1).upper()
            param_line = m_proc.group(2) or ""
            break

    parameters = [p.upper() for p in _PARAM_RE.findall(param_line)]
    param_defaults: dict[str, str] = {}
    for name, value in _PARAM_ASSIGN_RE.findall(param_line):
        param_defaults[name.upper()] = value.strip().strip(",").strip("'").upper()

    # ---- reuse JCL step/DD parsing ----
    steps: List[JclStep] = []
    current_step: Optional[JclStep] = None

    for line in logical_lines:
        m_exec = _EXEC_RE.match(line)
        if m_exec:
            step_name = m_exec.group(1).upper()
            pgm       = m_exec.group(2)
            proc_kw   = m_exec.group(3)
            proc_pos  = m_exec.group(4)
            m_cond    = _COND_RE.search(line)
            cond      = m_cond.group(1) if m_cond else None
            pgm_name  = pgm.strip().rstrip(",").upper() if pgm else None
            if pgm_name and pgm_name.startswith("&"):
                sym = pgm_name[1:]
                if sym in param_defaults and param_defaults[sym]:
                    pgm_name = param_defaults[sym]
            nested_proc = None
            if proc_kw:
                nested_proc = proc_kw.strip().rstrip(",").upper()
            elif proc_pos and not pgm_name:
                val = proc_pos.strip().rstrip(",").upper()
                if not val.startswith("PGM="):
                    nested_proc = val
            current_step = JclStep(
                step_name=step_name,
                program=pgm_name,
                proc_name=nested_proc,
                cond=cond,
            )
            steps.append(current_step)
            continue

        m_dd = _DD_RE.match(line)
        if m_dd and current_step is not None:
            dd_name = m_dd.group(1).upper()
            rest    = m_dd.group(2)
            # Substitute symbolic parameters with placeholder so DSN can be parsed
            rest_sub = re.sub(r"&\w+", "PLACEHOLDER", rest)
            entry = _parse_dd_entry(dd_name, rest_sub)
            if entry:
                current_step.dd_entries.append(entry)

    return ProcMetadata(
        proc_name=proc_name,
        source_file=str(path),
        parameters=parameters,
        steps=steps,
    )
