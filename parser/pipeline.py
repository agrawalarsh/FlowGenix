"""
parser/pipeline.py
Orchestrates parsing of COBOL, JCL, and PROC files into a unified lineage dataset.

Supports two modes:
1) Legacy mode: scan one root recursively by extension.
2) Category mode: scan explicit directories for COBOL/JCL/PROC separately.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Sequence

from parser.cobol_parser import parse_cobol, CobolMetadata
from parser.jcl_parser  import parse_jcl,   JclMetadata
from parser.proc_parser  import parse_proc,  ProcMetadata


COBOL_EXTS = {".cbl", ".cob", ".cobol", ".txt"}
JCL_EXTS   = {".jcl", ".job", ".txt"}
PROC_EXTS  = {".proc", ".prc", ".txt"}


def _find_files(root: str | Path, extensions: set[str]) -> List[Path]:
    root = Path(root)
    found = []
    for ext in extensions:
        found.extend(root.rglob(f"*{ext}"))
    return sorted(found)


def _find_files_in_dirs(
    dirs: Sequence[str | Path],
    extensions: set[str],
) -> List[Path]:
    files: List[Path] = []
    for d in dirs:
        p = Path(d)
        if not p.exists() or not p.is_dir():
            continue
        files.extend(_find_files(p, extensions))
    return sorted(set(files))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def extract_metadata(data_dir: str | Path) -> Dict[str, List[Dict]]:
    """
    Walk data_dir and parse every COBOL / JCL / PROC file found.
    Returns:
        {
          "cobol": [...CobolMetadata dicts...],
          "jcl":   [...JclMetadata dicts...],
          "proc":  [...ProcMetadata dicts...],
        }
    """
    data_dir = Path(data_dir)
    result: Dict[str, List[Dict]] = {"cobol": [], "jcl": [], "proc": []}

    for p in _find_files(data_dir, COBOL_EXTS):
        try:
            meta = parse_cobol(p)
            result["cobol"].append(meta.as_dict())
        except Exception as exc:
            result["cobol"].append({"error": str(exc), "source_file": str(p)})

    for p in _find_files(data_dir, JCL_EXTS):
        try:
            meta = parse_jcl(p)
            result["jcl"].append(meta.as_dict())
        except Exception as exc:
            result["jcl"].append({"error": str(exc), "source_file": str(p)})

    for p in _find_files(data_dir, PROC_EXTS):
        try:
            meta = parse_proc(p)
            result["proc"].append(meta.as_dict())
        except Exception as exc:
            result["proc"].append({"error": str(exc), "source_file": str(p)})

    return result


def extract_metadata_from_sources(
    cobol_dirs: Sequence[str | Path],
    jcl_dirs: Sequence[str | Path],
    proc_dirs: Sequence[str | Path],
) -> Dict[str, List[Dict]]:
    """
    Parse metadata from category-specific folder lists.

    This is the recommended mode for large repositories where all file types
    are stored as .txt but separated by folder.
    """
    result: Dict[str, List[Dict]] = {"cobol": [], "jcl": [], "proc": []}

    cobol_files = _find_files_in_dirs(cobol_dirs, COBOL_EXTS)
    jcl_files   = _find_files_in_dirs(jcl_dirs, JCL_EXTS)
    proc_files  = _find_files_in_dirs(proc_dirs, PROC_EXTS)

    for p in cobol_files:
        try:
            meta = parse_cobol(p)
            result["cobol"].append(meta.as_dict())
        except Exception as exc:
            result["cobol"].append({"error": str(exc), "source_file": str(p)})

    for p in jcl_files:
        try:
            meta = parse_jcl(p)
            result["jcl"].append(meta.as_dict())
        except Exception as exc:
            result["jcl"].append({"error": str(exc), "source_file": str(p)})

    for p in proc_files:
        try:
            meta = parse_proc(p)
            result["proc"].append(meta.as_dict())
        except Exception as exc:
            result["proc"].append({"error": str(exc), "source_file": str(p)})

    return result


def save_metadata(data_dir: str | Path, out_path: str | Path) -> None:
    """Parse data_dir and write JSON to out_path."""
    meta = extract_metadata(data_dir)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    print(f"[pipeline] Wrote metadata to {out_path}")


if __name__ == "__main__":
    import sys
    _root = Path(__file__).parent.parent
    _data = _root / "sample_data"
    _out  = _root / "metadata" / "lineage.json"
    save_metadata(_data, _out)
    print(json.dumps(extract_metadata(_data), indent=2)[:2000])
