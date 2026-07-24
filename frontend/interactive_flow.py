"""
FlowGenix — customer-facing Streamlit UI (Streamlit Cloud ready).

Runs lineage + assistant in-process by default (no separate FastAPI needed).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List

# Ensure project root is importable when Streamlit runs this file directly.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st

try:
    from streamlit_agraph import Config, Edge, Node, agraph
except Exception:
    agraph = None
    Node = None
    Edge = None
    Config = None

from frontend import service as svc

st.set_page_config(
    page_title="FlowGenix — Lineage & Assistant",
    page_icon="🔷",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');

    html, body, [class*="css"] { font-family: Inter, system-ui, sans-serif; }
    .block-container { padding-top: 1.25rem; padding-bottom: 2rem; max-width: 1400px; }
    header[data-testid="stHeader"] { background: transparent; }

    .fgx-top {
        display: flex; align-items: center; justify-content: space-between;
        gap: 1rem; padding-bottom: 1rem; margin-bottom: 1rem;
        border-bottom: 1px solid #e2e8f0;
    }
    .fgx-brand { display: flex; align-items: center; gap: 0.75rem; }
    .fgx-mark {
        width: 44px; height: 44px; border-radius: 12px;
        background: linear-gradient(135deg, #0ea5e9, #2563eb 45%, #7c3aed);
        box-shadow: 0 6px 20px rgba(37, 99, 235, 0.35);
    }
    .fgx-name { font-weight: 700; font-size: 1.35rem; letter-spacing: -0.02em; color: #0f172a; }
    .fgx-tag { font-size: 0.8rem; color: #64748b; font-weight: 500; }

    .fgx-pill {
        font-size: 0.8rem; font-weight: 600; padding: 0.35rem 0.75rem;
        border-radius: 999px; border: 1px solid #e2e8f0; background: #eef1f8; color: #64748b;
    }
    .fgx-pill.ok { background: #ecfdf5; color: #047857; border-color: #a7f3d0; }
    .fgx-pill.bad { background: #fef2f2; color: #b91c1c; border-color: #fecaca; }

    .fgx-panel {
        background: #fff; border: 1px solid #e2e8f0; border-radius: 12px;
        padding: 1.1rem 1.2rem 1.25rem; box-shadow: 0 12px 40px rgba(15, 23, 42, 0.06);
        margin-bottom: 0.75rem;
    }
    .fgx-h2 { margin: 0 0 0.25rem; font-size: 1.2rem; font-weight: 700; color: #0f172a; }
    .fgx-lead { margin: 0; color: #64748b; font-size: 0.92rem; }

    .fgx-disclaimer {
        margin: 0.85rem 0 0.5rem; padding: 0.7rem 0.85rem; border-radius: 8px;
        background: #fffbeb; border: 1px solid #fde68a; color: #92400e; font-size: 0.85rem;
    }
    .fgx-legend { display: flex; flex-wrap: wrap; gap: 0.75rem; margin: 0.5rem 0 0.25rem; font-size: 0.85rem; color: #64748b; }
    .fgx-swatch { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 0.35rem; vertical-align: middle; }
    .fgx-footer { margin-top: 1.5rem; padding-top: 1rem; border-top: 1px solid #e2e8f0; color: #64748b; font-size: 0.8rem; }

    div.stButton > button {
        background: #2563eb; color: #fff; border: 0; border-radius: 8px;
        padding: 0.5rem 0.95rem; font-weight: 600;
    }
    div.stButton > button:hover { background: #1d4ed8; color: #fff; border: 0; }
    [data-testid="stSidebar"] { background: #f8fafc; }
    </style>
    """,
    unsafe_allow_html=True,
)

# ── Session state ──────────────────────────────────────────────────────────
if "graph_nodes" not in st.session_state:
    st.session_state.graph_nodes = {}
if "graph_edges" not in st.session_state:
    st.session_state.graph_edges = set()
if "current_depth" not in st.session_state:
    st.session_state.current_depth = 3
if "selected_node" not in st.session_state:
    st.session_state.selected_node = None
if "start_file" not in st.session_state:
    st.session_state.start_file = ""
if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = []
if "engine_ok" not in st.session_state:
    st.session_state.engine_ok = None
if "datasets" not in st.session_state:
    st.session_state.datasets = []


@st.cache_resource(show_spinner="Loading lineage engine…")
def _boot() -> Dict:
    health = svc.health()
    datasets = svc.list_datasets()
    cfg = svc.chat_config()
    summ = svc.summary()
    return {"health": health, "datasets": datasets, "chat_config": cfg, "summary": summ}


try:
    boot = _boot()
    st.session_state.engine_ok = True
    st.session_state.datasets = boot["datasets"]
except Exception as e:
    st.session_state.engine_ok = False
    boot = {"health": {}, "datasets": [], "chat_config": {}, "summary": {}, "error": str(e)}


def merge_graph(nodes: List[Dict], edges: List[Dict]) -> None:
    for n in nodes:
        nid = n.get("id")
        st.session_state.graph_nodes[nid] = n.get("type", "cobol")
        st.session_state[f"node_label::{nid}"] = n.get("label", nid)
    for e in edges:
        st.session_state.graph_edges.add((e.get("source"), e.get("target"), e.get("label")))


def build_agraph_elements(show_sources: bool):
    nodes, edges = [], []
    if agraph is None:
        return nodes, edges

    start_node = None
    start_text = (st.session_state.start_file or "").strip().upper()
    if start_text:
        direct = f"DS:{start_text}"
        if direct in st.session_state.graph_nodes:
            start_node = direct
        else:
            for nid in st.session_state.graph_nodes:
                if start_text in str(nid).upper():
                    start_node = nid
                    break

    levels: Dict[str, int] = {}
    if start_node:
        levels[start_node] = 0
        front = {start_node}
        depth = 0
        while front and depth < 100:
            nxt = set()
            for cur in front:
                for src, tgt, _lbl in st.session_state.graph_edges:
                    if tgt == cur and src not in levels:
                        levels[src] = levels[cur] + 1
                        nxt.add(src)
            front = nxt
            depth += 1

    visible = [
        nid
        for nid, ntype in st.session_state.graph_nodes.items()
        if show_sources or ntype != "source"
    ]
    use_levels = bool(visible) and all(nid in levels for nid in visible)

    color_map = {
        "cobol": "#FFA500",
        "cobol_focus": "#FF6B00",
        "source": "#86efac",
        "dataset": "#7dd3fc",
        "dataset_focus": "#00C2FF",
    }
    for nid, ntype in st.session_state.graph_nodes.items():
        if not show_sources and ntype == "source":
            continue
        label = st.session_state.get(f"node_label::{nid}", nid)
        if isinstance(ntype, str) and ntype.startswith("cobol") and nid.startswith("SORT@"):
            try:
                label = f"SORT@{nid.split('@', 1)[1].replace('.txt', '')}"
            except Exception:
                label = "SORT"
        kwargs = {
            "id": nid,
            "label": label,
            "size": 28 if ntype in ("cobol_focus", "dataset_focus") else 25,
            "color": color_map.get(ntype, "#FFA500"),
        }
        if use_levels:
            kwargs["level"] = int(levels[nid])
        nodes.append(Node(**kwargs))

    for src, tgt, lbl in st.session_state.graph_edges:
        if not show_sources and (
            st.session_state.graph_nodes.get(src) == "source"
            or st.session_state.graph_nodes.get(tgt) == "source"
        ):
            continue
        is_start = False
        if isinstance(tgt, str) and ":" in tgt:
            core = tgt.split(":", 1)[1]
            if (lbl or "").upper() == core.upper():
                is_start = True
        ek = {"source": src, "target": tgt, "label": lbl or "", "size": 3 if is_start else 2}
        if is_start:
            ek["color"] = "#FF6B6B"
        edges.append(Edge(**ek))
    return nodes, edges


# ── Header ─────────────────────────────────────────────────────────────────
pill_class = "ok" if st.session_state.engine_ok else "bad"
pill_text = (
    "Engine ready"
    if st.session_state.engine_ok
    else "Engine failed to load"
)
mode = "Remote API" if svc.is_remote() else "In-process (Cloud-ready)"
st.markdown(
    f"""
    <div class="fgx-top">
      <div class="fgx-brand">
        <div class="fgx-mark"></div>
        <div>
          <div class="fgx-name">FlowGenix</div>
          <div class="fgx-tag">Lineage intelligence · {mode}</div>
        </div>
      </div>
      <span class="fgx-pill {pill_class}">{pill_text}</span>
    </div>
    """,
    unsafe_allow_html=True,
)

if not st.session_state.engine_ok:
    st.error(boot.get("error", "Could not start the lineage engine."))
    st.stop()

summ = boot.get("summary") or {}
cfg = boot.get("chat_config") or {}
demo_datasets = [
    d
    for d in ("PFC8A.RBILLSRT", "PFC8A.RBILLIN", "PFC8A.RBILLOUT", "PFC8A.RPTBILL")
    if (not st.session_state.datasets) or (d in st.session_state.datasets)
]
if not demo_datasets:
    demo_datasets = list(st.session_state.datasets[:4]) or ["PFC8A.RBILLSRT"]

# ── Sidebar ────────────────────────────────────────────────────────────────
with st.sidebar:
    st.markdown("### Flow settings")
    init_depth = st.slider("Traversal depth", 1, 10, int(st.session_state.current_depth))
    show_sources = st.checkbox("Show SOURCE nodes", value=True)

    st.markdown("---")
    st.markdown("### Demo datasets")
    st.caption("Click to fill the start dataset field.")
    for d in demo_datasets[:4]:
        if st.button(d, key=f"demo_{d}", use_container_width=True):
            st.session_state.start_file = d
            st.rerun()

    st.markdown("---")
    st.markdown("### Graph summary")
    st.caption(
        f"{summ.get('total_nodes', '—')} nodes · {summ.get('total_edges', '—')} edges · "
        f"{summ.get('datasets', '—')} datasets"
    )

    st.markdown("---")
    st.markdown("### Expand upstream")
    st.write(f"Current depth: **{st.session_state.current_depth}**")
    more_depth = st.number_input("Increase depth by", 1, 5, 1)
    if st.button("Expand all upstream", use_container_width=True) and st.session_state.graph_nodes:
        st.session_state.current_depth += int(more_depth)
        with st.spinner("Expanding…"):
            try:
                data = svc.file_flow_json(st.session_state.start_file, st.session_state.current_depth)
                merge_graph(data.get("nodes", []), data.get("edges", []))
                st.success(f"Expanded to depth {st.session_state.current_depth}")
                st.rerun()
            except Exception as e:
                st.error(str(e))

    st.markdown("---")
    st.markdown("### Selected node")
    sn = st.session_state.selected_node
    if not sn:
        st.caption("Click a node on the graph to inspect inputs.")
    else:
        st.code(sn, language=None)
        incoming = sorted(
            {
                lbl
                for (_s, tgt, lbl) in st.session_state.graph_edges
                if tgt == sn and lbl
            }
        )
        if not incoming:
            st.caption("No labeled inputs in current view.")
        else:
            to_expand = st.multiselect("Datasets to expand upstream", options=incoming)
            sel_depth = st.number_input("Expansion depth", 1, 10, 3, key="sel_depth")
            if st.button("Merge selected into graph", use_container_width=True) and to_expand:
                for ds in to_expand:
                    try:
                        data = svc.file_flow_json(ds, int(sel_depth))
                        merge_graph(data.get("nodes", []), data.get("edges", []))
                    except Exception as e:
                        st.warning(f"{ds}: {e}")
                st.success("Merged.")
                st.rerun()

    st.markdown("---")
    st.markdown("### Exports")
    if not st.session_state.start_file or not st.session_state.graph_nodes:
        st.caption("Load a graph to enable downloads.")
    else:
        if st.button("Prepare Excel (.xlsx)", use_container_width=True):
            try:
                with st.spinner("Building workbook…"):
                    st.session_state.xlsx_bytes = svc.export_xlsx(
                        st.session_state.start_file, st.session_state.current_depth
                    )
                    st.session_state.xlsx_name = (
                        f"flow_{st.session_state.start_file.replace('.', '_')}"
                        f"_d{st.session_state.current_depth}.xlsx"
                    )
            except Exception as e:
                st.error(str(e))
        if "xlsx_bytes" in st.session_state:
            st.download_button(
                "Download Excel",
                data=st.session_state.xlsx_bytes,
                file_name=st.session_state.get("xlsx_name", "flow.xlsx"),
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
            )

# ── Main layout ────────────────────────────────────────────────────────────
col_left, col_right = st.columns([1.15, 0.85], gap="large")

with col_left:
    st.markdown(
        """
        <div class="fgx-panel">
          <h2 class="fgx-h2">Lineage explorer</h2>
          <p class="fgx-lead">Trace upstream producers and programs for any dataset in the indexed landscape.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.session_state.start_file = st.text_input(
        "Start dataset",
        value=st.session_state.start_file,
        placeholder="e.g. PFC8A.RBILLSRT",
        help="Two-part dataset name (prefix.suffix)",
    )
    # Optional datalist via selectbox helper
    if st.session_state.datasets:
        pick = st.selectbox(
            "Or pick from indexed datasets",
            options=[""] + st.session_state.datasets[:200],
            index=0,
        )
        if pick:
            st.session_state.start_file = pick

    b1, b2 = st.columns(2)
    with b1:
        load = st.button("Load graph", type="primary", use_container_width=True)
    with b2:
        clear = st.button("Clear", use_container_width=True)

    if clear:
        st.session_state.graph_nodes = {}
        st.session_state.graph_edges = set()
        st.session_state.selected_node = None
        st.rerun()

    if load:
        name = (st.session_state.start_file or "").strip()
        if not name:
            st.warning("Enter a start dataset (e.g. PFC8A.RBILLSRT).")
        else:
            st.session_state.graph_nodes = {}
            st.session_state.graph_edges = set()
            st.session_state.current_depth = int(init_depth)
            st.session_state.selected_node = None
            with st.spinner("Loading graph…"):
                try:
                    data = svc.file_flow_json(name, int(init_depth))
                    merge_graph(data.get("nodes", []), data.get("edges", []))
                except Exception as e:
                    st.error(str(e))

    st.markdown(
        """
        <div class="fgx-legend">
          <span><span class="fgx-swatch" style="background:#FF6B00"></span>Programs &amp; steps</span>
          <span><span class="fgx-swatch" style="background:#7dd3fc"></span>Datasets</span>
          <span><span class="fgx-swatch" style="background:#86efac"></span>External sources</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not st.session_state.graph_nodes:
        st.info("Load a dataset to render the interactive graph. Try **PFC8A.RBILLSRT**.")
    elif agraph is None:
        st.error("streamlit-agraph is not installed.")
    else:
        nodes, edges = build_agraph_elements(show_sources)
        large = len(nodes) > 250 or len(edges) > 1000
        cfg_g = Config(
            width="100%",
            height=560,
            directed=True,
            physics=large,
            hierarchical=not large,
            hierarchical_direction="LR",
            hierarchical_level_separation=180,
            hierarchical_tree_spacing=150,
            hierarchical_sort_method="directed",
            interaction={
                "hover": True,
                "navigationButtons": True,
                "dragView": True,
                "zoomView": True,
            },
        )
        selected = agraph(nodes=nodes, edges=edges, config=cfg_g)
        if isinstance(selected, dict) and selected.get("id"):
            st.session_state.selected_node = selected.get("id")
        elif isinstance(selected, str):
            st.session_state.selected_node = selected

with col_right:
    st.markdown(
        """
        <div class="fgx-panel">
          <h2 class="fgx-h2">FlowGenix assistant</h2>
          <p class="fgx-lead">Ask about producers, consumers, lineage paths, and document snippets. Answers are grounded in indexed metadata.</p>
          <div class="fgx-disclaimer"><strong>Accuracy.</strong> Generated text may be incomplete or incorrect. Confirm critical paths in the graph before operational decisions.</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    llm_on = bool(cfg.get("llm_enabled"))
    st.caption(
        ("AI answers enabled" if llm_on else "Deterministic / grounded mode")
        + (f" · {cfg.get('deployment')}" if cfg.get("deployment") else "")
    )
    st.caption(
        f"Context: dataset `{st.session_state.start_file or '—'}` · depth `{st.session_state.current_depth}`"
    )

    # Chat history (assistant style)
    for msg in reversed(st.session_state.chat_messages[:8]):
        with st.chat_message("user"):
            st.write(msg.get("q", ""))
        with st.chat_message("assistant"):
            st.write(msg.get("a", ""))
            meta = []
            if msg.get("intent"):
                meta.append(f"intent={msg['intent']}")
            if msg.get("dataset"):
                meta.append(f"dataset={msg['dataset']}")
            if meta:
                st.caption(" · ".join(meta))
            evidence = msg.get("evidence") or []
            if evidence:
                with st.expander(f"Supporting evidence ({len(evidence)})"):
                    for line in evidence[:12]:
                        st.code(line, language=None)
            suggestions = msg.get("suggestions") or []
            if suggestions:
                st.caption("Try: " + " | ".join(suggestions[:3]))

    prompt = st.chat_input("Ask about lineage, programs, JCL, or COBOL…")
    if prompt:
        q = prompt.strip()
        with st.spinner("Working on your question…"):
            try:
                resp = svc.chat(
                    q,
                    (st.session_state.start_file or "").strip() or None,
                    int(st.session_state.current_depth),
                )
                st.session_state.chat_messages.append(
                    {
                        "q": q,
                        "a": resp.get("answer", ""),
                        "intent": resp.get("intent", ""),
                        "dataset": resp.get("dataset", ""),
                        "evidence": resp.get("evidence", []),
                        "suggestions": resp.get("suggestions", []),
                    }
                )
                st.rerun()
            except Exception as e:
                st.error(str(e))

st.markdown(
    """
    <div class="fgx-footer">
      FlowGenix visualises metadata from COBOL, JCL, and PROC sources.
      Public demo uses synthetic sample assets — not production client data.
    </div>
    """,
    unsafe_allow_html=True,
)
