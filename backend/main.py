"""
backend/main.py
FastAPI backend for FlowGenix.

Endpoints:
  GET  /                         → health check
  GET  /summary                  → DAG statistics
  GET  /jobs                     → list all JCL job names
  GET  /datasets                 → list all dataset names
  GET  /programs                 → list all COBOL program names
  GET  /file-flow-graph-json     → upstream subgraph JSON (for frontend graph)
  GET  /file-flow-graph          → PNG render of upstream subgraph
  GET  /file-flow-graph-xlsx     → Excel lineage report
  POST /parse                    → re-parse sample_data and reload DAG
"""

from __future__ import annotations

import io
import os
import sys
import json
import threading
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    from dotenv import load_dotenv
except Exception:
    load_dotenv = None

# ---------------------------------------------------------------------------
# Path setup so sibling packages (parser, dag) are importable
# ---------------------------------------------------------------------------
_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Load local .env once (if present) so users don't need to export vars every run.
if load_dotenv is not None:
    load_dotenv(dotenv_path=_ROOT / ".env", override=False)

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

try:
    from openai import AzureOpenAI
except Exception:
    AzureOpenAI = None

from parser.pipeline   import extract_metadata, extract_metadata_from_sources
from dag.lineage_graph import LineageGraph

# ---------------------------------------------------------------------------
# App + CORS
# ---------------------------------------------------------------------------

app = FastAPI(
    title="FlowGenix API",
    description="Metadata extraction & DAG lineage API for COBOL/JCL/PROC files",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Global DAG (built once on startup)
# ---------------------------------------------------------------------------

DATA_DIR = Path(os.getenv("FLOWGENIX_DATA_DIR", str(_ROOT / "sample_data")))
RDW_ROOT = Path(os.getenv("FLOWGENIX_RDW_ROOT", str(_ROOT / "RDW Modernization")))


def _split_env_paths(value: str | None) -> List[Path]:
    if not value:
        return []
    return [Path(p.strip()) for p in value.split(";") if p.strip()]


def _default_rdw_sources(root: Path) -> Dict[str, List[Path]]:
    return {
        "cobol": [root / "RDW_Cobol"],
        "jcl": [root / "RDW Jobs - DC08"],
        "proc": [root / "RDW Procs - DC08"],
    }
_graph   = LineageGraph()
_cache_lock = threading.Lock()
_file_flow_cache: Dict[Tuple[int, str, int], Dict[str, Any]] = {}
_path_cache: Dict[Tuple[int, str, int], List[List[Tuple[str, str]]]] = {}
_MAX_CACHE_ITEMS = 256
_doc_lock = threading.Lock()
_doc_index_ready = False
_doc_files: List[Dict[str, str]] = []
_doc_inverted: Dict[str, Set[int]] = {}
_DOC_MAX_FILES = 12000
_DOC_STOPWORDS = {
    "THE", "AND", "FOR", "WITH", "FROM", "THIS", "THAT", "ARE", "WAS", "WERE",
    "JOB", "STEP", "FILE", "DATA", "DD", "DSN", "PROC", "PGM", "INPUT", "OUTPUT",
    "SHOW", "WHAT", "WHICH", "WHEN", "WHERE", "HOW", "WHO", "WHY",
}
_llm_client = None
_llm_client_lock = threading.Lock()
_last_llm_error = ""


def _program_depth_to_hops(program_depth: int) -> int:
    """
    Convert user-facing recursion depth (program generations) to graph hops.

    In this graph, one upstream program step typically traverses:
    dataset -> program -> dataset, so we map depth to odd hop counts.
    """
    return max(1, (program_depth * 2) - 1)


def _reload_graph() -> None:
    global _graph, _doc_index_ready, _doc_files, _doc_inverted

    # Prefer explicit category-based scanning for RDW Modernization folders.
    # Override by setting semicolon-separated env vars:
    # FLOWGENIX_COBOL_DIRS, FLOWGENIX_JCL_DIRS, FLOWGENIX_PROC_DIRS
    cobol_dirs = _split_env_paths(os.getenv("FLOWGENIX_COBOL_DIRS"))
    jcl_dirs   = _split_env_paths(os.getenv("FLOWGENIX_JCL_DIRS"))
    proc_dirs  = _split_env_paths(os.getenv("FLOWGENIX_PROC_DIRS"))

    if not (cobol_dirs or jcl_dirs or proc_dirs):
        defaults = _default_rdw_sources(RDW_ROOT)
        if all(d.exists() for d in defaults["cobol"] + defaults["jcl"] + defaults["proc"]):
            cobol_dirs = defaults["cobol"]
            jcl_dirs = defaults["jcl"]
            proc_dirs = defaults["proc"]

    if cobol_dirs or jcl_dirs or proc_dirs:
        meta = extract_metadata_from_sources(
            cobol_dirs=cobol_dirs,
            jcl_dirs=jcl_dirs,
            proc_dirs=proc_dirs,
        )
    else:
        # Fallback mode for sample_data or any custom root folder.
        meta = extract_metadata(DATA_DIR)

    g    = LineageGraph()
    g.ingest_all(meta)
    _graph = g
    with _cache_lock:
        _file_flow_cache.clear()
        _path_cache.clear()
    with _doc_lock:
        _doc_index_ready = False
        _doc_files = []
        _doc_inverted = {}


def _cache_key(file_name: str, max_depth: int) -> Tuple[int, str, int]:
    return (id(_graph), file_name.upper().strip(), int(max_depth))


def _get_file_flow_result(file_name: str, max_depth: int) -> Dict[str, Any]:
    key = _cache_key(file_name, max_depth)
    with _cache_lock:
        cached = _file_flow_cache.get(key)
    if cached is not None:
        return cached

    hop_depth = _program_depth_to_hops(max_depth)
    sub_raw = _graph.upstream_subgraph(file_name, max_depth=hop_depth)
    sub = _graph.program_file_flow_subgraph(sub_raw, focus_dataset=file_name)
    data = _graph.to_json_graph(sub)
    result = {"sub": sub, "data": data}

    with _cache_lock:
        _file_flow_cache[key] = result
        if len(_file_flow_cache) > _MAX_CACHE_ITEMS:
            _file_flow_cache.pop(next(iter(_file_flow_cache)))
    return result


def _get_cached_dataset_paths(file_name: str, max_depth: int, subgraph) -> List[List[Tuple[str, str]]]:
    key = _cache_key(file_name, max_depth)
    with _cache_lock:
        cached = _path_cache.get(key)
    if cached is not None:
        return cached

    paths = _build_dataset_paths(subgraph, file_name)
    with _cache_lock:
        _path_cache[key] = paths
        if len(_path_cache) > _MAX_CACHE_ITEMS:
            _path_cache.pop(next(iter(_path_cache)))
    return paths


def _default_doc_roots(root: Path) -> Dict[str, List[Path]]:
    return {
        "cobol": [root / "RDW_Cobol"],
        "jcl": [root / "RDW Jobs - DC08"],
        "proc": [root / "RDW Procs - DC08"],
        "copybook": [root / "RDW_Copybooks"],
        "parm": [root / "RDW Parms - DC08"],
    }


def _doc_type_for_path(path: Path) -> str:
    p = str(path).upper()
    if "COPYBOOK" in p:
        return "copybook"
    if "PARM" in p:
        return "parm"
    if "PROC" in p:
        return "proc"
    if "JOBS" in p:
        return "jcl"
    if "COBOL" in p:
        return "cobol"
    return "document"


def _discover_doc_files() -> List[Path]:
    explicit_roots = {
        "cobol": _split_env_paths(os.getenv("FLOWGENIX_COBOL_DIRS")),
        "jcl": _split_env_paths(os.getenv("FLOWGENIX_JCL_DIRS")),
        "proc": _split_env_paths(os.getenv("FLOWGENIX_PROC_DIRS")),
        "copybook": _split_env_paths(os.getenv("FLOWGENIX_COPYBOOK_DIRS")),
        "parm": _split_env_paths(os.getenv("FLOWGENIX_PARM_DIRS")),
    }
    defaults = _default_doc_roots(RDW_ROOT)
    roots: List[Path] = []
    for key in ["cobol", "jcl", "proc", "copybook", "parm"]:
        items = explicit_roots.get(key) or []
        if not items:
            items = defaults.get(key, [])
        roots.extend(items)

    exts = {".txt", ".cpy", ".cbl", ".cob", ".jcl", ".proc", ".parm", ".prm"}
    out: List[Path] = []
    seen: Set[str] = set()

    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            if p.suffix.lower() not in exts:
                continue
            sp = str(p)
            if sp in seen:
                continue
            seen.add(sp)
            out.append(p)
            if len(out) >= _DOC_MAX_FILES:
                return out
    return out


def _query_tokens(text: str) -> List[str]:
    raw = re.findall(r"[A-Z0-9_.-]{3,}", (text or "").upper())
    tokens: List[str] = []
    for t in raw:
        if t in _DOC_STOPWORDS:
            continue
        tokens.append(t)
    return tokens


def _ensure_doc_index() -> None:
    global _doc_index_ready, _doc_files, _doc_inverted
    with _doc_lock:
        if _doc_index_ready:
            return

        files = _discover_doc_files()
        inv: Dict[str, Set[int]] = {}
        records: List[Dict[str, str]] = []

        for i, p in enumerate(files):
            rel = str(p.relative_to(_ROOT)) if str(p).startswith(str(_ROOT)) else str(p)
            records.append({"path": str(p), "rel": rel, "type": _doc_type_for_path(p)})
            stem_tokens = set(_query_tokens(p.stem))
            for tok in stem_tokens:
                inv.setdefault(tok, set()).add(i)

        _doc_files = records
        _doc_inverted = inv
        _doc_index_ready = True


def _search_documents(
    question: str,
    top_k: int = 5,
    preferred_types: Optional[Set[str]] = None,
) -> List[Dict[str, str]]:
    _ensure_doc_index()
    tokens = _query_tokens(question)
    if not tokens:
        return []

    with _doc_lock:
        files = list(_doc_files)
        inverted = {k: set(v) for k, v in _doc_inverted.items()}

    candidate_ids: Set[int] = set()
    for tok in tokens:
        candidate_ids.update(inverted.get(tok, set()))

    if not candidate_ids:
        candidate_ids = set(range(min(len(files), 400)))

    scored: List[Tuple[float, int, str, int, str]] = []
    for idx in candidate_ids:
        rec = files[idx]
        path = Path(rec["path"])
        try:
            text = path.read_text(errors="replace")
        except Exception:
            continue

        lines = text.splitlines()
        best_score = 0.0
        best_line = 0
        best_snippet = ""

        for ln, line in enumerate(lines, start=1):
            up = line.upper()
            match_count = 0
            for tok in tokens:
                if tok in up:
                    match_count += 1
            if match_count == 0:
                continue
            score = float(match_count)
            if any(tok in rec["rel"].upper() for tok in tokens):
                score += 0.5
            if preferred_types and rec.get("type") in preferred_types:
                score += 1.2
            if score > best_score:
                best_score = score
                best_line = ln
                best_snippet = line.strip()

        if best_score > 0:
            scored.append((best_score, idx, rec["rel"], best_line, best_snippet))

    scored.sort(key=lambda x: (-x[0], x[2], x[3]))
    out: List[Dict[str, str]] = []
    for score, _idx, rel, line_no, snippet in scored[:top_k]:
        out.append(
            {
                "path": rel,
                "line": str(line_no),
                "snippet": snippet[:240],
                "score": f"{score:.2f}",
            }
        )
    return out


def _extract_program_token(text: str) -> Optional[str]:
    m = re.search(r"\b(DC\d+[A-Z0-9]+)\b", (text or "").upper())
    return m.group(1) if m else None


def _infer_doc_focus(question: str) -> Optional[str]:
    q = (question or "").lower()
    if "copybook" in q:
        return "copybook"
    if "proc" in q or "procedure" in q:
        return "proc"
    if "jcl" in q or "job" in q:
        return "jcl"
    if "parm" in q or "parameter" in q:
        return "parm"
    if "cobol" in q or "program" in q:
        return "cobol"
    return None


def _extract_document_evidence(token: str, doc_type: str, max_items: int = 30) -> List[str]:
    _ensure_doc_index()
    tkn = (token or "").upper().strip()
    if not tkn:
        return []

    with _doc_lock:
        files = list(_doc_files)

    candidates = [f for f in files if f.get("type") == doc_type]
    if not candidates:
        return []

    best = None
    best_score = -1
    best_lines: List[str] = []

    for rec in candidates[:1500]:
        path = Path(rec["path"])
        try:
            lines = path.read_text(errors="replace").splitlines()
        except Exception:
            continue

        rel_up = rec.get("rel", "").upper()
        joined = "\n".join(lines[:2000]).upper()
        score = 0
        if tkn in rel_up:
            score += 8
        if doc_type == "proc" and f"//{tkn}  PROC" in joined.replace("\t", " "):
            score += 10
        if doc_type == "cobol" and (f"PROGRAM-ID. {tkn}" in joined or f"PROGRAM-ID {tkn}" in joined):
            score += 10
        if tkn in joined:
            score += 2

        if score > best_score:
            best_score = score
            best = rec
            best_lines = lines

    if not best or best_score <= 0:
        return []

    rel = best["rel"]
    evidence: List[str] = []

    def add_line(ln: int, txt: str) -> None:
        cleaned = txt.strip()
        if not cleaned:
            return
        item = f"{rel}:{ln}: {cleaned}"
        if item not in evidence:
            evidence.append(item)

    if doc_type == "proc":
        proc_decl_re = re.compile(rf"^\s*//\s*{re.escape(tkn)}\s+PROC\b", re.IGNORECASE)
        step_exec_re = re.compile(r"^\s*//\s*([A-Z0-9$#@]+)\s+EXEC\b", re.IGNORECASE)
        step_comment_re = re.compile(r"S\d{3}\s*:\s*", re.IGNORECASE)

        for i, line in enumerate(best_lines, start=1):
            if proc_decl_re.search(line):
                add_line(i, line)
                break

        for i, line in enumerate(best_lines, start=1):
            if step_exec_re.search(line) or step_comment_re.search(line):
                add_line(i, line)
                if len(evidence) >= max_items:
                    break
    else:
        for i, line in enumerate(best_lines, start=1):
            up = line.upper()
            if tkn in up:
                add_line(i, line)
                if len(evidence) >= max_items:
                    break

    return evidence[:max_items]


def _extract_proc_steps_from_evidence(evidence: List[str]) -> List[str]:
    steps: List[str] = []
    seen: Set[str] = set()
    exec_re = re.compile(r"^\s*//\s*([A-Z0-9$#@]+)\s+EXEC\b", re.IGNORECASE)

    for ev in evidence:
        line = ev.split(":", 2)[-1].strip()
        m = exec_re.search(line)
        if m:
            step_name = m.group(1).upper()
            if step_name not in seen:
                seen.add(step_name)
                steps.append(step_name)

    return steps


def _deterministic_proc_summary(proc_id: str, evidence: List[str]) -> str:
    steps = _extract_proc_steps_from_evidence(evidence)
    if not steps:
        return f"Found PROC {proc_id}, but could not extract EXEC step names from evidence."
    preview = ", ".join(steps[:25])
    suffix = "" if len(steps) <= 25 else f" ... (+{len(steps) - 25} more)"
    return f"PROC {proc_id} contains {len(steps)} EXEC step(s): {preview}{suffix}"


def _extract_cobol_explain_evidence(program_id: str, max_items: int = 24) -> List[str]:
    """Collect richer evidence lines for COBOL explanation prompts."""
    _ensure_doc_index()
    token = (program_id or "").upper().strip()
    if not token:
        return []

    with _doc_lock:
        files = list(_doc_files)

    candidates = [
        f for f in files
        if f.get("type") == "cobol" and token in f.get("rel", "").upper()
    ]
    if not candidates:
        candidates = [f for f in files if f.get("type") == "cobol"]

    best = None
    best_score = -1
    best_lines: List[str] = []

    for rec in candidates[:800]:
        path = Path(rec["path"])
        try:
            lines = path.read_text(errors="replace").splitlines()
        except Exception:
            continue

        score = 0
        joined = "\n".join(lines[:1200]).upper()
        if f"PROGRAM-ID. {token}" in joined or f"PROGRAM-ID {token}" in joined:
            score += 10
        if token in rec.get("rel", "").upper():
            score += 3
        if "PURPOSE" in joined:
            score += 2

        if score > best_score:
            best_score = score
            best = rec
            best_lines = lines

    if not best or best_score <= 0:
        return []

    rel = best["rel"]
    evidence: List[str] = []
    seen: Set[Tuple[int, str]] = set()

    def add_line(ln: int, txt: str) -> None:
        key = (ln, txt.strip())
        if key in seen:
            return
        seen.add(key)
        evidence.append(f"{rel}:{ln}: {txt.strip()}")

    # 1) Program-ID declaration and nearby comments.
    pid_line = None
    for i, line in enumerate(best_lines, start=1):
        up = line.upper()
        if f"PROGRAM-ID. {token}" in up or f"PROGRAM-ID {token}" in up:
            pid_line = i
            add_line(i, line)
            break

    if pid_line is not None:
        for j in range(max(1, pid_line - 8), min(len(best_lines), pid_line + 8) + 1):
            txt = best_lines[j - 1]
            up = txt.upper()
            if any(k in up for k in ["PURPOSE", "PROGRAM-ID", "AUTHOR", "DATE", "ENVIRONMENT DIVISION", "DATA DIVISION", "PROCEDURE DIVISION"]):
                add_line(j, txt)

    # 2) Purpose/business description lines.
    for i, line in enumerate(best_lines, start=1):
        up = line.upper()
        if "PURPOSE" in up or "BILLING" in up or "PROCESS" in up:
            add_line(i, line)
            for j in range(i + 1, min(i + 4, len(best_lines)) + 1):
                nxt = best_lines[j - 1].strip()
                if nxt:
                    add_line(j, nxt)

    # 3) Operational lines to describe behavior.
    op_re = re.compile(r"\b(SELECT|OPEN|READ|WRITE|SORT|MERGE|CALL|PERFORM)\b", re.IGNORECASE)
    for i, line in enumerate(best_lines, start=1):
        if op_re.search(line):
            add_line(i, line)
            if len(evidence) >= max_items:
                break

    return evidence[:max_items]


def _deterministic_cobol_summary(program_id: str, evidence: List[str]) -> str:
    text = "\n".join(evidence).upper()
    ops = [op for op in ["SELECT", "OPEN", "READ", "WRITE", "SORT", "MERGE", "CALL", "PERFORM"] if op in text]

    dd_names: List[str] = []
    for ev in evidence:
        part = ev.split(":", 2)[-1]
        m = re.search(r"ASSIGN\s+TO\s+([A-Z0-9-]+)", part.upper())
        if m:
            dd_names.append(m.group(1))
    dd_names = sorted(set(dd_names))[:8]

    op_text = ", ".join(ops) if ops else "COBOL data-processing operations"
    dd_text = f" Key file/DD references include: {', '.join(dd_names)}." if dd_names else ""
    return f"{program_id} appears to be a billing/data pipeline COBOL program using {op_text}.{dd_text}"


def _azure_llm_config() -> Dict[str, str]:
    return {
        "api_key": os.getenv("AZURE_OPENAI_API_KEY", "").strip(),
        "endpoint": os.getenv("AZURE_OPENAI_ENDPOINT", "").strip(),
        "api_version": os.getenv("AZURE_OPENAI_API_VERSION", "2025-01-01-preview").strip(),
        "deployment": (
            os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME")
            or os.getenv("model_name")
            or ""
        ).strip(),
    }


def _llm_enabled() -> bool:
    cfg = _azure_llm_config()
    return bool(AzureOpenAI and cfg["api_key"] and cfg["endpoint"] and cfg["deployment"])


def _llm_required() -> bool:
    # Default to required so chat answers are always LLM-generated unless explicitly disabled.
    return os.getenv("FLOWGENIX_CHAT_REQUIRE_LLM", "1").strip().lower() not in {"0", "false", "no"}


def _get_llm_client():
    global _llm_client
    if _llm_client is not None:
        return _llm_client
    cfg = _azure_llm_config()
    if not _llm_enabled():
        return None
    with _llm_client_lock:
        if _llm_client is None:
            _llm_client = AzureOpenAI(
                api_key=cfg["api_key"],
                azure_endpoint=cfg["endpoint"],
                api_version=cfg["api_version"],
            )
    return _llm_client


def _llm_grounded_answer(
    question: str,
    intent: str,
    dataset: Optional[str],
    depth: int,
    deterministic_answer: str,
    evidence: List[str],
) -> Optional[str]:
    global _last_llm_error
    client = _get_llm_client()
    if client is None:
        return None

    cfg = _azure_llm_config()
    system_prompt = (
        "You are a lineage assistant. Answer only using provided evidence/context. "
        "If evidence is insufficient, explicitly say so. "
        "When the user asks for a list of steps, provide all identifiable step names from evidence in a numbered list."
    )
    evidence_limit = 24 if intent == "document" else 8
    user_prompt = (
        f"Question: {question}\n"
        f"Intent: {intent}\n"
        f"Dataset context: {dataset or 'N/A'}\n"
        f"Depth: {depth}\n"
        f"Deterministic answer: {deterministic_answer}\n"
        "Evidence:\n- " + ("\n- ".join(evidence[:evidence_limit]) if evidence else "(none)")
    )

    try:
        _last_llm_error = ""
        resp = client.chat.completions.create(
            model=cfg["deployment"],
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.1,
            max_tokens=420,
        )
        content = (resp.choices[0].message.content or "").strip()
        return content or None
    except Exception as e:
        _last_llm_error = str(e)
        return None


def _choose_chat_answer(
    question: str,
    intent: str,
    dataset: Optional[str],
    depth: int,
    deterministic_answer: str,
    evidence: List[str],
) -> str:
    global _last_llm_error
    llm_answer = _llm_grounded_answer(
        question=question,
        intent=intent,
        dataset=dataset,
        depth=depth,
        deterministic_answer=deterministic_answer,
        evidence=evidence,
    )
    if llm_answer:
        return llm_answer
    if _llm_required():
        cfg = _azure_llm_config()
        missing = []
        if not AzureOpenAI:
            missing.append("openai package")
        if not cfg["api_key"]:
            missing.append("AZURE_OPENAI_API_KEY")
        if not cfg["endpoint"]:
            missing.append("AZURE_OPENAI_ENDPOINT")
        if not cfg["deployment"]:
            missing.append("AZURE_OPENAI_DEPLOYMENT_NAME/model_name")
        details = ", ".join(missing) if missing else (_last_llm_error or "Azure request failed")
        return (
            "LLM is required for chat but unavailable. "
            f"Please verify configuration: {details}."
        )
    return deterministic_answer


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    dataset: Optional[str] = None
    depth: int = Field(3, ge=1, le=50)


class ChatResponse(BaseModel):
    intent: str
    dataset: Optional[str] = None
    depth: int
    answer: str
    evidence: List[str] = Field(default_factory=list)
    suggestions: List[str] = Field(default_factory=list)


def _extract_dataset_from_text(text: str) -> Optional[str]:
    m = re.search(r"\b([A-Z0-9]+\.[A-Z0-9._-]+)\b", (text or "").upper())
    return m.group(1) if m else None


def _resolve_dataset_node(graph, dataset_name: str) -> Optional[str]:
    needle = (dataset_name or "").upper().strip()
    if not needle:
        return None
    direct = f"DS:{needle}"
    if direct in graph:
        return direct
    for n, attrs in graph.nodes(data=True):
        if attrs.get("type") != "dataset":
            continue
        label = str(attrs.get("label", "")).upper().strip()
        if label == needle:
            return n
    for n, attrs in graph.nodes(data=True):
        if attrs.get("type") != "dataset":
            continue
        label = str(attrs.get("label", "")).upper().strip()
        if needle in label:
            return n
    return None


def _label(graph, node_id: str) -> str:
    return str(graph.nodes[node_id].get("label", node_id))


def _detect_intent(question: str) -> str:
    q = (question or "").lower()
    if any(k in q for k in ["copybook", "cobol", "jcl", "proc", "parm", "parameter", "field", "layout", "definition", "where defined", "show code", "snippet"]):
        return "document"
    if any(k in q for k in ["producer", "produces", "produced by", "created by", "creates", "writes", "write"]):
        return "producer"
    if any(k in q for k in ["consumer", "consumes", "uses", "read by", "reads", "input to"]):
        return "consumer"
    if any(k in q for k in ["path", "lineage", "upstream", "flow", "how does"]):
        return "path"
    if any(k in q for k in ["summary", "stats", "count", "nodes", "edges"]):
        return "summary"
    return "help"


def _graph_chat_answer(req: ChatRequest) -> ChatResponse:
    intent = _detect_intent(req.question)
    question_dataset = (_extract_dataset_from_text(req.question) or "").upper().strip() or None
    dataset = question_dataset or (None if intent == "document" else (req.dataset or "").upper().strip() or None)
    depth = req.depth

    if intent == "document":
        prog = _extract_program_token(req.question)
        doc_focus = _infer_doc_focus(req.question)
        rich_evidence: List[str] = []
        deterministic_answer = ""

        if prog and doc_focus == "cobol":
            rich_evidence = _extract_cobol_explain_evidence(prog)
            if rich_evidence:
                deterministic_answer = _deterministic_cobol_summary(prog, rich_evidence)
        elif prog and doc_focus:
            rich_evidence = _extract_document_evidence(prog, doc_focus)
            if rich_evidence and doc_focus == "proc":
                deterministic_answer = _deterministic_proc_summary(prog, rich_evidence)
            elif rich_evidence:
                deterministic_answer = f"Found {doc_focus.upper()} evidence for {prog}."
        elif prog:
            # Backward-compatible fallback for token-only questions.
            rich_evidence = _extract_cobol_explain_evidence(prog)
            if rich_evidence:
                deterministic_answer = _deterministic_cobol_summary(prog, rich_evidence)

        if rich_evidence:
            evidence = rich_evidence
            if not deterministic_answer:
                deterministic_answer = f"Found targeted document evidence for {prog or 'requested artifact'}."
            answer = _choose_chat_answer(
                question=req.question,
                intent=intent,
                dataset=dataset,
                depth=depth,
                deterministic_answer=deterministic_answer,
                evidence=evidence,
            )
            return ChatResponse(
                intent=intent,
                dataset=dataset,
                depth=depth,
                answer=answer,
                evidence=evidence,
                suggestions=[
                    "Summarize the main inputs/outputs",
                    "Which files are written by this program/proc?",
                    "Show producer graph for related dataset",
                ],
            )

        preferred_types = {doc_focus} if doc_focus else None
        hits = _search_documents(req.question, top_k=8, preferred_types=preferred_types)
        if not hits:
            return ChatResponse(
                intent=intent,
                dataset=dataset,
                depth=depth,
                answer="No matching document snippets found. Try adding dataset/program/job name in your question.",
                suggestions=[
                    "Show COBOL snippet for DC08C822",
                    "Find copybook for RBILLIE",
                    "Where is PFC82.RBILLIE defined in JCL?",
                ],
            )

        evidence = [f"{h['path']}:{h['line']}: {h['snippet']}" for h in hits]
        types = sorted({Path(h["path"]).parts[1] if len(Path(h["path"]).parts) > 1 else "document" for h in hits})
        deterministic_answer = (
            f"Found {len(hits)} relevant document snippet(s) "
            f"across {', '.join(types[:4])}."
        )
        answer = _choose_chat_answer(
            question=req.question,
            intent=intent,
            dataset=dataset,
            depth=depth,
            deterministic_answer=deterministic_answer,
            evidence=evidence,
        )
        return ChatResponse(
            intent=intent,
            dataset=dataset,
            depth=depth,
            answer=answer,
            evidence=evidence,
            suggestions=[
                "Explain this snippet",
                "Show producer graph for this dataset",
                "Search deeper with full program name",
            ],
        )

    if intent == "summary":
        s = _graph.summary()
        deterministic_answer = (
            f"Graph summary: {s['total_nodes']} nodes, {s['total_edges']} edges, "
            f"{s['programs']} programs, {s['datasets']} datasets."
        )
        answer = _choose_chat_answer(
            question=req.question,
            intent=intent,
            dataset=dataset,
            depth=depth,
            deterministic_answer=deterministic_answer,
            evidence=["summary()"],
        )
        return ChatResponse(
            intent=intent,
            dataset=dataset,
            depth=depth,
            answer=answer,
            evidence=["summary()"],
            suggestions=["Who produces <DATASET>?", "Show upstream path for <DATASET> at depth 3"],
        )

    if not dataset:
        return ChatResponse(
            intent="help",
            dataset=None,
            depth=depth,
            answer="Please mention a dataset (example: PFC8A.RBILLIM1) or pass it in dataset context.",
            suggestions=[
                "Who produces PFC8A.RBILLIM1?",
                "Who consumes PFC82.RBILLIE?",
                "Show upstream path for PFC8A.RBILLIM1",
            ],
        )

    hop_depth = _program_depth_to_hops(depth)
    sub = _graph.upstream_subgraph(dataset, max_depth=hop_depth)
    ds_node = _resolve_dataset_node(sub, dataset)

    if not ds_node:
        return ChatResponse(
            intent=intent,
            dataset=dataset,
            depth=depth,
            answer=f"No lineage nodes found for dataset '{dataset}' in current depth {depth}.",
            suggestions=["Increase depth by 1", "Check dataset spelling"],
        )

    write_labels = {"WRITES", "OUTPUT", "SORT_OUTPUT", "FEEDS"}
    read_labels = {"READS", "INPUT", "SORT_INPUT"}

    if intent == "producer":
        producers: List[str] = []
        evidence: List[str] = []
        for src, _tgt, edge in sub.in_edges(ds_node, data=True):
            lbl = str(edge.get("label", "")).upper()
            src_type = sub.nodes[src].get("type")
            if lbl in write_labels and src_type in {"program", "source", "step"}:
                producers.append(_label(sub, src))
                evidence.append(f"{_label(sub, src)} -[{lbl}]-> {_label(sub, ds_node)}")
        if not producers:
            deterministic_answer = f"No producer found within current depth for {dataset}; treat as SOURCE at this depth window."
        else:
            deterministic_answer = f"Producers for {dataset}: " + ", ".join(sorted(set(producers)))
        answer = _choose_chat_answer(
            question=req.question,
            intent=intent,
            dataset=dataset,
            depth=depth,
            deterministic_answer=deterministic_answer,
            evidence=sorted(set(evidence))[:20],
        )
        return ChatResponse(
            intent=intent,
            dataset=dataset,
            depth=depth,
            answer=answer,
            evidence=sorted(set(evidence))[:20],
            suggestions=["Show upstream path", "Increase depth by 1"],
        )

    if intent == "consumer":
        consumers: List[str] = []
        evidence: List[str] = []
        for _src, tgt, edge in sub.out_edges(ds_node, data=True):
            lbl = str(edge.get("label", "")).upper()
            tgt_type = sub.nodes[tgt].get("type")
            if lbl in read_labels and tgt_type in {"program", "step"}:
                consumers.append(_label(sub, tgt))
                evidence.append(f"{_label(sub, ds_node)} -[{lbl}]-> {_label(sub, tgt)}")
        if not consumers:
            deterministic_answer = f"No consumers found for {dataset} in current depth {depth}."
        else:
            deterministic_answer = f"Consumers for {dataset}: " + ", ".join(sorted(set(consumers)))
        answer = _choose_chat_answer(
            question=req.question,
            intent=intent,
            dataset=dataset,
            depth=depth,
            deterministic_answer=deterministic_answer,
            evidence=sorted(set(evidence))[:20],
        )
        return ChatResponse(
            intent=intent,
            dataset=dataset,
            depth=depth,
            answer=answer,
            evidence=sorted(set(evidence))[:20],
            suggestions=["Show producer", "Show upstream path"],
        )

    # Path intent (default for lineage-style questions).
    result = _get_file_flow_result(dataset, depth)
    paths = _get_cached_dataset_paths(dataset, depth, result["sub"])
    if not paths:
        deterministic_answer = f"No upstream path found for {dataset} at depth {depth}."
        evidence = []
    else:
        example = " -> ".join(item[0] for item in paths[0])
        leafs = sorted({p[0][0] for p in paths if p})
        deterministic_answer = (
            f"Found {len(paths)} path row(s) for {dataset}. "
            f"Unique lowest-level children: {len(leafs)}. Example path: {example}"
        )
        evidence = ["Path sheet logic from file-flow subgraph"]

    answer = _choose_chat_answer(
        question=req.question,
        intent="path",
        dataset=dataset,
        depth=depth,
        deterministic_answer=deterministic_answer,
        evidence=evidence,
    )

    return ChatResponse(
        intent="path",
        dataset=dataset,
        depth=depth,
        answer=answer,
        evidence=evidence,
        suggestions=["Who produces this dataset?", "Who consumes this dataset?", "Increase depth by 1"],
    )


@app.on_event("startup")
def _startup() -> None:
    _reload_graph()


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/")
def health() -> Dict:
    return {"status": "ok", "message": "FlowGenix API is running"}


@app.get("/summary")
def summary() -> Dict:
    return _graph.summary()


@app.get("/chat-config")
def chat_config() -> Dict:
    cfg = _azure_llm_config()
    return {
        "llm_enabled": _llm_enabled(),
        "require_llm": _llm_required(),
        "provider": "azure-openai" if _llm_enabled() else "deterministic",
        "deployment": cfg["deployment"] if cfg["deployment"] else None,
        "api_version": cfg["api_version"],
    }


@app.get("/jobs")
def list_jobs() -> List[str]:
    return sorted(
        n.replace("JOB:", "")
        for n, d in _graph.G.nodes(data=True)
        if d.get("type") == "job"
    )


@app.get("/datasets")
def list_datasets() -> List[str]:
    return sorted(
        n.replace("DS:", "")
        for n, d in _graph.G.nodes(data=True)
        if d.get("type") == "dataset"
    )


@app.get("/programs")
def list_programs() -> List[str]:
    return sorted(
        n.replace("PGM:", "")
        for n, d in _graph.G.nodes(data=True)
        if d.get("type") == "program"
    )


@app.get("/file-flow-graph-json")
def file_flow_graph_json(
    file_name: str = Query(..., description="Dataset name, e.g. PFC8A.RBILLSRT"),
    max_depth: int = Query(
        3,
        ge=1,
        le=50,
        description="Upstream traversal depth (number of hops).",
    ),
) -> Dict:
    result = _get_file_flow_result(file_name, max_depth)
    data = result["data"]
    if not data["nodes"]:
        raise HTTPException(
            status_code=404,
            detail=f"No graph data found for dataset '{file_name}'. "
                   f"Available datasets: {list_datasets()[:10]}",
        )
    return data


@app.get("/file-flow-graph")
def file_flow_graph_png(
    file_name: str = Query(..., description="Dataset name"),
) -> Response:
    """Render the full upstream graph for the dataset as a PNG image."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import networkx as nx
    except ImportError:
        raise HTTPException(status_code=501, detail="matplotlib not installed")

    sub = _graph.upstream_subgraph(file_name, max_depth=6)
    if not sub.nodes:
        raise HTTPException(status_code=404, detail=f"No graph data for '{file_name}'")

    color_map = {
        "job":     "#4A90D9",
        "step":    "#FFA500",
        "program": "#FF6B00",
        "proc":    "#9B59B6",
        "dataset": "#87CEEB",
        "source":  "#90EE90",
    }
    node_colors = [
        color_map.get(sub.nodes[n].get("type", "dataset"), "#cccccc")
        for n in sub.nodes
    ]
    labels = {n: sub.nodes[n].get("label", n) for n in sub.nodes}

    fig, ax = plt.subplots(figsize=(16, 10))
    try:
        pos = nx.nx_agraph.graphviz_layout(sub, prog="dot")
    except Exception:
        pos = nx.spring_layout(sub, seed=42)

    nx.draw_networkx(sub, pos=pos, labels=labels,
                     node_color=node_colors, node_size=800,
                     font_size=7, arrows=True, ax=ax)
    edge_labels = nx.get_edge_attributes(sub, "label")
    nx.draw_networkx_edge_labels(sub, pos=pos, edge_labels=edge_labels,
                                 font_size=6, ax=ax)
    plt.tight_layout()

    buf = io.BytesIO()
    plt.savefig(buf, format="png", dpi=120)
    plt.close(fig)
    buf.seek(0)
    return Response(content=buf.read(), media_type="image/png")


@app.get("/file-flow-graph-xlsx")
def file_flow_graph_xlsx(
    file_name: str = Query(..., description="Dataset name"),
    max_depth: int = Query(3, ge=1, le=50),
) -> StreamingResponse:
    """Export lineage data as an Excel workbook."""
    try:
        import openpyxl
        from openpyxl.styles import PatternFill, Font, Alignment
    except ImportError:
        raise HTTPException(status_code=501, detail="openpyxl not installed")

    result = _get_file_flow_result(file_name, max_depth)
    sub = result["sub"]
    data = result["data"]

    if not data["nodes"]:
        raise HTTPException(status_code=404, detail=f"No graph data for '{file_name}'")

    wb = openpyxl.Workbook()

    # --- Sheet 1: Nodes ---
    ws_nodes = wb.active
    ws_nodes.title = "Nodes"
    _header(ws_nodes, ["ID", "Label", "Type"])
    for row in data["nodes"]:
        ws_nodes.append([row["id"], row["label"], row["type"]])

    # --- Sheet 2: Edges ---
    ws_edges = wb.create_sheet("Edges")
    _header(ws_edges, ["Source", "Target", "Relationship"])
    for row in data["edges"]:
        ws_edges.append([row["source"], row["target"], row["label"]])

    # --- Sheet 3: Summary ---
    ws_sum = wb.create_sheet("Summary")
    _header(ws_sum, ["Metric", "Value"])
    s = _graph.summary()
    for k, v in s.items():
        ws_sum.append([k, v])
    ws_sum.append(["query_dataset", file_name])
    ws_sum.append(["query_depth", max_depth])

    # --- Sheet 4: Path ---
    ws_path = wb.create_sheet("Path")
    paths = _get_cached_dataset_paths(file_name, max_depth, sub)

    if not paths:
        _header(ws_path, ["Level 1"])
        ws_path.append([f"{file_name.upper()} [SOURCE]"])
    else:
        max_cols = max(len(path) for path in paths)
        headers = [
            "Level 1 (Lowest child)" if i == 0 else f"Level {i + 1}"
            for i in range(max_cols)
        ]
        _header(ws_path, headers)

        rendered_rows: List[List[str]] = []

        for path in paths:
            # Keep leaf in col 1 and final output in last col for every row.
            # For shorter paths, carry the immediate parent (or leaf if none)
            # through intermediate columns so merge bands reflect hierarchy.
            if max_cols == 1:
                normalized = [path[0]]
            else:
                normalized: List[Tuple[str, str]] = [path[0]]
                for col_idx in range(2, max_cols):
                    if col_idx <= len(path) - 1:
                        normalized.append(path[col_idx - 1])
                    else:
                        fallback = path[-2] if len(path) >= 2 else path[-1]
                        normalized.append(fallback)
                normalized.append(path[-1])

            row = [f"{dataset} [{producer}]" for dataset, producer in normalized]
            rendered_rows.append(row)

        # Parent-first ordering keeps all children of same parent contiguous,
        # so merged cells in higher levels become single continuous blocks.
        rendered_rows.sort(key=lambda r: tuple(r[1:] + [r[0]]))
        for row in rendered_rows:
            ws_path.append(row)

        _merge_repeated_cells_by_column(ws_path, start_row=2)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    fname = f"lineage_{file_name.replace('.', '_')}_d{max_depth}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/chat", response_model=ChatResponse)
def graph_chat(req: ChatRequest) -> ChatResponse:
    """Graph-only deterministic chatbot endpoint (MVP)."""
    return _graph_chat_answer(req)


def _header(ws, cols: List[str]) -> None:
    """Write a bold header row."""
    try:
        from openpyxl.styles import Font
        ws.append(cols)
        for cell in ws[1]:
            cell.font = Font(bold=True)
    except Exception:
        ws.append(cols)


def _dataset_label(graph, node_id: str) -> str:
    return str(graph.nodes[node_id].get("label", str(node_id).replace("DS:", ""))).upper()


def _program_label(graph, node_id: str) -> str:
    return str(graph.nodes[node_id].get("label", str(node_id).replace("PGM:", ""))).upper()


def _find_dataset_node(graph, dataset_name: str) -> Optional[str]:
    needle = dataset_name.upper()
    direct = f"DS:{needle}"
    if direct in graph:
        return direct
    for n, attrs in graph.nodes(data=True):
        if attrs.get("type") != "dataset":
            continue
        label = str(attrs.get("label", n)).upper()
        if label == needle:
            return n
    return None


def _producer_programs_for_dataset(graph, dataset_node: str) -> List[Tuple[str, str]]:
    all_producers: List[Tuple[str, str]] = []
    business_producers: List[Tuple[str, str]] = []

    for src, _tgt, edge in graph.in_edges(dataset_node, data=True):
        if graph.nodes[src].get("type") != "program":
            continue
        edge_label = str(edge.get("label", "")).upper()
        if edge_label in {"RUNS", "THEN", "CALLS", "EXECUTES", "READS", "INPUT", "SORT_INPUT"}:
            continue
        name = _program_label(graph, src)
        pair = (src, name)
        all_producers.append(pair)
        if name.startswith("DC08"):
            business_producers.append(pair)

    out = business_producers if business_producers else all_producers
    out.sort(key=lambda item: item[1])
    return out


def _producer_programs_for_dataset_name(graph, dataset_name: str) -> List[Tuple[str, str]]:
    canonical = dataset_name.replace(" (prev)", "").strip().upper()
    ds_node = _find_dataset_node(graph, canonical)
    if ds_node:
        return _producer_programs_for_dataset(graph, ds_node)

    all_producers: List[Tuple[str, str]] = []
    business_producers: List[Tuple[str, str]] = []
    seen: Set[str] = set()

    for src, _tgt, edge in graph.edges(data=True):
        if graph.nodes[src].get("type") != "program":
            continue
        edge_label = str(edge.get("label", "")).replace(" (prev)", "").strip().upper()
        if edge_label != canonical:
            continue
        if src in seen:
            continue
        seen.add(src)
        name = _program_label(graph, src)
        pair = (src, name)
        all_producers.append(pair)
        if name.startswith("DC08"):
            business_producers.append(pair)

    out = business_producers if business_producers else all_producers
    out.sort(key=lambda item: item[1])
    return out


def _build_dataset_paths(graph, target_dataset: str, max_paths: int = 2000) -> List[List[Tuple[str, str]]]:
    """
    Build upstream dataset paths ending at target_dataset.

    Each tuple in a path is (dataset_label, producer_program_name).
    Paths are ordered from lowest-level upstream child to the target dataset.
    """
    start_ds = _find_dataset_node(graph, target_dataset)
    if not start_ds:
        return []

    collected: List[List[Tuple[str, str]]] = []
    seen_paths: Set[Tuple[Tuple[str, str], ...]] = set()

    def _clean_dataset_label(value: str) -> str:
        return value.replace(" (prev)", "").strip().upper()

    def _paths_for_dataset(dataset_name: str, active: Set[str]) -> List[List[Tuple[str, str]]]:
        canonical_ds = _clean_dataset_label(dataset_name)
        if canonical_ds in active:
            return [[(canonical_ds, "CYCLE")]]

        producers = _producer_programs_for_dataset_name(graph, canonical_ds)
        if not producers:
            return [[(canonical_ds, "SOURCE")]]

        next_active = set(active)
        next_active.add(canonical_ds)
        built: List[List[Tuple[str, str]]] = []

        for program_node, program_name in producers:
            upstream_edges: List[Tuple[str, str, bool, str]] = []
            for src, _tgt, edge in graph.in_edges(program_node, data=True):
                raw_label = str(edge.get("label", ""))
                label = _clean_dataset_label(raw_label)
                if not label:
                    continue
                # Skip self-recursive edge labels (typically "(prev)" loops)
                # so a dataset does not become its own upstream parent path.
                if label == canonical_ds:
                    continue
                src_type = graph.nodes[src].get("type")
                if src_type not in {"program", "source"}:
                    continue
                if label in {"RUNS", "THEN", "CALLS", "EXECUTES", "READS", "INPUT", "SORT_INPUT", "WRITES", "OUTPUT", "SORT_OUTPUT", "FEEDS"}:
                    continue
                is_prev = "(PREV)" in raw_label.upper()
                src_program = _program_label(graph, src) if src_type == "program" else "SOURCE"
                upstream_edges.append((src_type, label, is_prev, src_program))

            if not upstream_edges:
                built.append([(canonical_ds, program_name)])
                continue

            for src_type, parent_dataset_name, is_prev, src_program in upstream_edges:
                if src_type == "source":
                    upstream_paths = [[(parent_dataset_name, "SOURCE")]]
                elif is_prev:
                    # Carry-forward style inputs (e.g., "(prev)") should appear
                    # as their own branch, not expanded through other input files.
                    upstream_paths = [[(parent_dataset_name, src_program)]]
                else:
                    upstream_paths = _paths_for_dataset(parent_dataset_name, next_active)

                for upstream_path in upstream_paths:
                    built.append(upstream_path + [(canonical_ds, program_name)])
                    if len(built) >= max_paths:
                        return built

        return built

    start_label = _dataset_label(graph, start_ds)
    for path in _paths_for_dataset(start_label, set()):
        key = tuple(path)
        if key in seen_paths:
            continue
        seen_paths.add(key)
        collected.append(path)
        if len(collected) >= max_paths:
            break

    # Normalise and keep a single representative chain per leaf dataset
    # to avoid duplicate rows from alternate equivalent branches.
    compacted: List[List[Tuple[str, str]]] = []
    seen_compact: Set[Tuple[Tuple[str, str], ...]] = set()
    target_upper = target_dataset.upper()

    for path in collected:
        row: List[Tuple[str, str]] = []
        for ds, pgm in path:
            ds_u = _clean_dataset_label(ds)
            if row and row[-1][0] == ds_u:
                continue
            if pgm == "CYCLE":
                continue
            row.append((ds_u, pgm))
        if not row:
            continue
        if row[-1][0] != target_upper:
            row.append((target_upper, row[-1][1]))
        key = tuple(row)
        if key in seen_compact:
            continue
        seen_compact.add(key)
        compacted.append(row)

    by_leaf: Dict[str, List[Tuple[str, str]]] = {}
    for path in compacted:
        leaf = path[0][0]
        current = by_leaf.get(leaf)
        if current is None:
            by_leaf[leaf] = path
            continue
        # Prefer deeper path; tie-break by fewer SOURCE placeholders.
        current_score = (len(current), -sum(1 for _ds, pgm in current if pgm == "SOURCE"))
        new_score = (len(path), -sum(1 for _ds, pgm in path if pgm == "SOURCE"))
        if new_score > current_score:
            by_leaf[leaf] = path

    return [by_leaf[k] for k in sorted(by_leaf.keys())]


def _merge_repeated_cells_by_column(ws, start_row: int = 2) -> None:
    """Merge vertically contiguous cells with same non-empty value per column."""
    max_r = ws.max_row
    max_c = ws.max_column
    if max_r < start_row or max_c < 1:
        return

    for col in range(1, max_c + 1):
        run_value = None
        run_start = start_row

        for row in range(start_row, max_r + 2):
            value = ws.cell(row=row, column=col).value if row <= max_r else None
            value_norm = str(value).strip() if value is not None else ""

            if row == start_row:
                run_value = value_norm
                run_start = row
                continue

            if value_norm == run_value:
                continue

            if run_value and row - run_start > 1:
                ws.merge_cells(start_row=run_start, start_column=col, end_row=row - 1, end_column=col)

            run_value = value_norm
            run_start = row


@app.post("/parse")
def reparse() -> Dict:
    """Re-parse sample_data and reload the DAG."""
    _reload_graph()
    return {"status": "reloaded", **_graph.summary()}


@app.get("/job-flow/{job_name}")
def job_flow(job_name: str) -> Dict:
    """Return the full DAG subgraph for a given job."""
    sub  = _graph.full_job_subgraph(job_name.upper())
    data = _graph.to_json_graph(sub)
    if not data["nodes"]:
        raise HTTPException(status_code=404, detail=f"Job '{job_name}' not found")
    return data
