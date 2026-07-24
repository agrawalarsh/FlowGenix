"""
In-process FlowGenix services for Streamlit Cloud / local Streamlit.

Default: call lineage + chat in-process (no uvicorn required).
Optional: set FLOWGENIX_BACKEND_URL to use a remote FastAPI instead.
"""

from __future__ import annotations

import io
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# Prefer sample_data for public demos unless explicitly disabled.
_DEMO = os.getenv("FLOWGENIX_DEMO_MODE", "1").strip().lower() not in {"0", "false", "no"}
if _DEMO:
    _sample = _ROOT / "sample_data"
    os.environ.setdefault("FLOWGENIX_COBOL_DIRS", str(_sample / "cobol"))
    os.environ.setdefault("FLOWGENIX_JCL_DIRS", str(_sample / "jcl"))
    os.environ.setdefault("FLOWGENIX_PROC_DIRS", str(_sample / "proc"))
    os.environ.setdefault("FLOWGENIX_DATA_DIR", str(_sample))

try:
    from dotenv import load_dotenv

    load_dotenv(dotenv_path=_ROOT / ".env", override=False)
except Exception:
    pass

# Streamlit Cloud secrets → env (if available)
try:
    import streamlit as st

    if hasattr(st, "secrets"):
        for key in (
            "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_ENDPOINT",
            "AZURE_OPENAI_API_VERSION",
            "AZURE_OPENAI_DEPLOYMENT_NAME",
            "model_name",
            "FLOWGENIX_CHAT_REQUIRE_LLM",
            "FLOWGENIX_BACKEND_URL",
            "FLOWGENIX_DEMO_MODE",
        ):
            try:
                val = st.secrets.get(key)  # type: ignore[attr-defined]
            except Exception:
                val = None
            if val and not os.getenv(key):
                os.environ[key] = str(val)
except Exception:
    pass

_REMOTE = (os.getenv("FLOWGENIX_BACKEND_URL") or "").strip().rstrip("/")
_USE_REMOTE = bool(_REMOTE) and os.getenv("FLOWGENIX_USE_REMOTE", "").strip().lower() in {
    "1",
    "true",
    "yes",
}

_api = None
_ready = False


def _get_api():
    global _api, _ready
    if _api is None:
        from backend import main as api

        _api = api
    if not _ready:
        _api._reload_graph()
        _ready = True
    return _api


def is_remote() -> bool:
    return _USE_REMOTE


def health() -> Dict[str, Any]:
    if _USE_REMOTE:
        import requests

        r = requests.get(f"{_REMOTE}/", timeout=15)
        r.raise_for_status()
        return r.json()
    api = _get_api()
    return {"status": "ok", "message": "FlowGenix in-process engine ready", "demo_mode": _DEMO}


def list_datasets() -> List[str]:
    if _USE_REMOTE:
        import requests

        r = requests.get(f"{_REMOTE}/datasets", timeout=60)
        r.raise_for_status()
        return r.json()
    api = _get_api()
    return sorted(
        n.replace("DS:", "")
        for n, d in api._graph.G.nodes(data=True)
        if d.get("type") == "dataset"
    )


def summary() -> Dict[str, Any]:
    if _USE_REMOTE:
        import requests

        r = requests.get(f"{_REMOTE}/summary", timeout=30)
        r.raise_for_status()
        return r.json()
    return _get_api()._graph.summary()


def chat_config() -> Dict[str, Any]:
    if _USE_REMOTE:
        import requests

        r = requests.get(f"{_REMOTE}/chat-config", timeout=15)
        r.raise_for_status()
        return r.json()
    api = _get_api()
    cfg = api._azure_llm_config()
    return {
        "llm_enabled": api._llm_enabled(),
        "require_llm": api._llm_required(),
        "provider": "azure-openai" if api._llm_enabled() else "deterministic",
        "deployment": cfg["deployment"] or None,
        "api_version": cfg["api_version"],
    }


def file_flow_json(file_name: str, max_depth: int) -> Dict[str, Any]:
    if _USE_REMOTE:
        import requests

        r = requests.get(
            f"{_REMOTE}/file-flow-graph-json",
            params={"file_name": file_name, "max_depth": max_depth},
            timeout=120,
        )
        r.raise_for_status()
        return r.json()
    api = _get_api()
    result = api._get_file_flow_result(file_name, max_depth)
    data = result["data"]
    if not data.get("nodes"):
        raise ValueError(
            f"No graph data found for dataset '{file_name}'. "
            f"Try a sample like PFC8A.RBILLSRT."
        )
    return data


def chat(question: str, dataset: Optional[str], depth: int) -> Dict[str, Any]:
    if _USE_REMOTE:
        import requests

        r = requests.post(
            f"{_REMOTE}/chat",
            json={"question": question, "dataset": dataset, "depth": depth},
            timeout=180,
        )
        r.raise_for_status()
        return r.json()
    api = _get_api()
    req = api.ChatRequest(question=question, dataset=dataset, depth=int(depth))
    resp = api._graph_chat_answer(req)
    return resp.model_dump()


def export_xlsx(file_name: str, max_depth: int) -> bytes:
    if _USE_REMOTE:
        import requests

        r = requests.get(
            f"{_REMOTE}/file-flow-graph-xlsx",
            params={"file_name": file_name, "max_depth": max_depth},
            timeout=180,
        )
        r.raise_for_status()
        return r.content

    import openpyxl

    api = _get_api()
    result = api._get_file_flow_result(file_name, max_depth)
    data = result["data"]
    if not data.get("nodes"):
        raise ValueError(f"No graph data for '{file_name}'")

    wb = openpyxl.Workbook()
    ws_nodes = wb.active
    ws_nodes.title = "Nodes"
    ws_nodes.append(["ID", "Label", "Type"])
    for row in data["nodes"]:
        ws_nodes.append([row["id"], row["label"], row["type"]])

    ws_edges = wb.create_sheet("Edges")
    ws_edges.append(["Source", "Target", "Relationship"])
    for row in data["edges"]:
        ws_edges.append([row["source"], row["target"], row["label"]])

    ws_sum = wb.create_sheet("Summary")
    ws_sum.append(["Metric", "Value"])
    for k, v in api._graph.summary().items():
        ws_sum.append([k, v])
    ws_sum.append(["query_dataset", file_name])
    ws_sum.append(["query_depth", max_depth])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
