import json
import os
import requests
import streamlit as st
from typing import Dict, List, Tuple, Set

try:
    from streamlit_agraph import agraph, Node, Edge, Config
except Exception:
    st.warning("streamlit-agraph is not installed. Run: pip install streamlit-agraph")
    agraph = None
    Node = None
    Edge = None
    Config = None

st.set_page_config(page_title="FlowGenix", layout="wide")

# Custom styles for a more colorful UI
st.markdown(
    """
    <style>
    /* Header bar */
    .fgx-header { 
        background: linear-gradient(90deg, #0ea5e9 0%, #2563eb 50%, #7c3aed 100%);
        /* Nudge the text slightly downward inside the bar */
        padding: 20px 18px 10px 18px; 
        border-radius: 10px; 
        margin: 0 0 10px 0; 
        box-shadow: 0 4px 14px rgba(0,0,0,0.12);
        display: flex;
        align-items: center;
        justify-content: center;
    }
    .fgx-header h1 { 
        color: #ffffff; 
        font-size: 30px; 
        line-height: 1.2; 
        margin: 0; 
        letter-spacing: 0.2px;
        text-transform: uppercase;
        text-align: center;
        position: relative;
        top: 6px; /* nudge text a bit lower */
    }
    /* Pull the content up as much as possible */
    .block-container { padding-top: 4px; }
    header[data-testid="stHeader"] { height: 0px; }
    /* Sidebar polish */
    [data-testid="stSidebar"] { background-color: #0f172a; }
    [data-testid="stSidebar"] * { color: #e2e8f0 !important; }
    /* Buttons */
    div.stButton > button { 
        background: #2563eb; color: #fff; border: 0; border-radius: 8px; 
        padding: 0.5rem 0.9rem; font-weight: 600; 
    }
    /* Secondary button look for Clear */
    div[data-testid="stHorizontalBlock"] div.stButton:nth-child(2) > button { 
        background: #334155; 
    }
    /* Input focus */
    input[type="text"]:focus { outline: 2px solid #22d3ee; }

    /* Chat panel: intentionally different visual style from rest of app */
    .fgx-chat-shell {
        background: linear-gradient(155deg, #0b1220 0%, #111827 45%, #1f2937 100%);
        border: 1px solid #334155;
        border-radius: 14px;
        padding: 14px 14px 8px 14px;
        box-shadow: 0 10px 28px rgba(2, 6, 23, 0.45);
        margin-bottom: 10px;
    }
    .fgx-chat-title {
        margin: 0;
        color: #f8fafc !important;
        font-size: 24px;
        line-height: 1.2;
        font-weight: 800;
        letter-spacing: 0.2px;
    }
    .fgx-chat-desc {
        margin: 6px 0 0 0;
        color: #f8fafc !important;
        font-size: 13px;
        line-height: 1.35;
        font-weight: 600;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# Top heading (centered, minimal vertical offset)
st.markdown('<div class="fgx-header"><h1>FLOWGENIX</h1></div>', unsafe_allow_html=True)

# Backend URL (hidden from UI; overridable via environment)
BACKEND_URL = os.getenv("FLOWGENIX_BACKEND_URL", "http://127.0.0.1:8000")
# Global request timeout (seconds); no UI control per request
REQUEST_TIMEOUT = int(os.getenv("FLOWGENIX_REQUEST_TIMEOUT", "300"))

# Sidebar controls
st.sidebar.header("Flow Settings")
init_depth = st.sidebar.slider(
    "Initial depth",
    min_value=1,
    max_value=10,
    value=3,
)
show_sources = st.sidebar.checkbox("Show SOURCE nodes", value=True)

if "graph_nodes" not in st.session_state:
    st.session_state.graph_nodes = {}  # id -> type
if "graph_edges" not in st.session_state:
    st.session_state.graph_edges = set()  # (source, target, label)
if "current_depth" not in st.session_state:
    st.session_state.current_depth = init_depth
elif st.session_state.current_depth < 1:
    st.session_state.current_depth = init_depth
if "selected_node" not in st.session_state:
    st.session_state.selected_node = None
if "start_file" not in st.session_state:
    st.session_state.start_file = ""
if "chat_messages" not in st.session_state:
    st.session_state.chat_messages = []

# Helpers

def fetch_graph_json(base: str, file_name: str, depth: int, timeout_s: int) -> Dict:
    url = f"{base}/file-flow-graph-json"
    params = {"file_name": file_name, "max_depth": depth}
    try:
        r = requests.get(url, params=params, timeout=timeout_s)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.ReadTimeout:
        raise RuntimeError(f"Backend request timed out after {timeout_s}s: {url}")
    except requests.exceptions.ConnectionError as ce:
        raise RuntimeError(f"Cannot connect to backend at {base}: {ce}")
    except Exception as e:
        raise RuntimeError(f"Request failed: {e}")


def fetch_chat_answer(base: str, question: str, dataset: str, depth: int, timeout_s: int) -> Dict:
    url = f"{base}/chat"
    payload = {
        "question": question,
        "dataset": (dataset or "").strip() or None,
        "depth": int(depth),
    }
    try:
        r = requests.post(url, json=payload, timeout=timeout_s)
        r.raise_for_status()
        return r.json()
    except requests.exceptions.ReadTimeout:
        raise RuntimeError(f"Backend chat timed out after {timeout_s}s: {url}")
    except requests.exceptions.ConnectionError as ce:
        raise RuntimeError(f"Cannot connect to backend at {base}: {ce}")
    except Exception as e:
        raise RuntimeError(f"Chat request failed: {e}")


def merge_graph(nodes: List[Dict], edges: List[Dict]):
    for n in nodes:
        nid = n.get("id")
        ntype = n.get("type", "cobol")
        st.session_state.graph_nodes[nid] = ntype
        st.session_state[f"node_label::{nid}"] = n.get("label", nid)
    for e in edges:
        src = e.get("source")
        tgt = e.get("target")
        lbl = e.get("label")
        # Store the edge tuple; label may be None
        st.session_state.graph_edges.add((src, tgt, lbl))

def build_agraph_elements():
    nodes = []
    edges = []
    if agraph is None:
        return nodes, edges

    # Resolve a start node id from user-entered dataset text.
    start_node = None
    start_text = (st.session_state.start_file or "").strip().upper()
    if start_text:
        direct = f"DS:{start_text}"
        if direct in st.session_state.graph_nodes:
            start_node = direct
        else:
            # Fallback to partial match when dataset is normalized in backend.
            for nid in st.session_state.graph_nodes.keys():
                if start_text in str(nid).upper():
                    start_node = nid
                    break

    # Compute per-node levels by walking upstream (incoming edges) from start.
    levels = {}
    if start_node:
        levels[start_node] = 0
        front = {start_node}
        depth = 0
        while front and depth < 100:
            next_front = set()
            for cur in front:
                for (src, tgt, _lbl) in st.session_state.graph_edges:
                    if tgt == cur and src not in levels:
                        levels[src] = levels[cur] + 1
                        next_front.add(src)
            front = next_front
            depth += 1

    visible_node_ids = [
        nid for nid, ntype in st.session_state.graph_nodes.items()
        if show_sources or ntype != "source"
    ]
    use_levels = bool(visible_node_ids) and all(nid in levels for nid in visible_node_ids)

    for nid, ntype in st.session_state.graph_nodes.items():
        if not show_sources and ntype == "source":
            continue
        color_map = {
            "cobol": "#FFA500",          # orange
            "cobol_focus": "#FF6B00",    # bright orange-red
            "source": "#90EE90",         # lightgreen
            "dataset": "#87CEEB",        # skyblue
            "dataset_focus": "#00C2FF",  # cyan highlight
        }
        color = color_map.get(ntype, "#FFA500")
        # Friendly labels: collapse source node labels and tidy SORT labels
        label = st.session_state.get(f"node_label::{nid}", nid)
        if (ntype.startswith("cobol") if isinstance(ntype, str) else False) and nid.startswith("SORT@"):
            try:
                proc = nid.split("@", 1)[1]
                label = f"SORT@{proc.replace('.txt','')}"
            except Exception:
                label = "SORT"
        size = 28 if ntype in ("cobol_focus", "dataset_focus") else 25
        node_kwargs = {"id": nid, "label": label, "size": size, "color": color}
        if use_levels:
            node_kwargs["level"] = int(levels[nid])
        nodes.append(Node(**node_kwargs))
    for (src, tgt, lbl) in st.session_state.graph_edges:
        if not show_sources and (st.session_state.graph_nodes.get(src) == "source" or st.session_state.graph_nodes.get(tgt) == "source"):
            continue
        # Highlight the producer -> starting dataset edge if present
        is_start_ds_edge = False
        if isinstance(tgt, str) and tgt.startswith("DATASET:") and ":" in tgt:
            parts = tgt.split(":", 1)
            if len(parts) == 2:
                core = parts[1]
                if (lbl or "").upper() == core.upper():
                    is_start_ds_edge = True
        edge_kwargs = {"source": src, "target": tgt, "label": lbl or "", "size": 3 if is_start_ds_edge else 2}
        if is_start_ds_edge:
            edge_kwargs["color"] = "#FF6B6B"
        edges.append(Edge(**edge_kwargs))
    return nodes, edges


col_left, col_right = st.columns([1, 1])

# Sidebar: graph controls moved out of right pane
st.sidebar.markdown("---")
st.sidebar.subheader("Expand Controls")
st.sidebar.write(f"Depth: {st.session_state.current_depth}")

more_depth = st.sidebar.number_input("Increase depth by", min_value=1, max_value=5, value=1)
if st.sidebar.button("Expand All Upstream") and st.session_state.graph_nodes:
    st.session_state.current_depth += int(more_depth)
    with st.spinner("Expanding graph..."):
        try:
            data = fetch_graph_json(BACKEND_URL, st.session_state.start_file, st.session_state.current_depth, REQUEST_TIMEOUT)
            merge_graph(data.get("nodes", []), data.get("edges", []))
            st.success(f"Expanded to depth {st.session_state.current_depth}")
            st.rerun()
        except Exception as e:
            st.error(str(e))

st.sidebar.markdown("---")
st.sidebar.subheader("Selected Node Inputs")
sn = st.session_state.selected_node
if not sn:
    st.sidebar.caption("Click a node on the left to see its inputs.")
else:
    st.sidebar.write(f"Selected: {sn}")
    incoming = [(src, lbl) for (src, tgt, lbl) in st.session_state.graph_edges if tgt == sn and lbl]
    if not incoming:
        st.sidebar.caption("No labeled inputs in current view.")
    else:
        ds_labels = sorted({lbl for (_s, lbl) in incoming})
        to_expand = st.sidebar.multiselect("Choose dataset(s) to expand upstream", options=ds_labels)
        selected_depth = st.sidebar.number_input("Selected input expansion depth", min_value=1, max_value=10, value=3)
        if st.sidebar.button("Expand Selected Inputs") and to_expand:
            for ds in to_expand:
                try:
                    data = fetch_graph_json(BACKEND_URL, ds, int(selected_depth), REQUEST_TIMEOUT)
                    merge_graph(data.get("nodes", []), data.get("edges", []))
                except Exception as e:
                    st.warning(f"Failed to expand {ds}: {e}")
            st.success("Expanded selected inputs.")
            st.rerun()

st.sidebar.markdown("---")
st.sidebar.subheader("Downloads")
if not st.session_state.start_file:
    st.sidebar.caption("Load a graph to enable downloads.")
else:
    excel_params = {"file_name": st.session_state.start_file, "max_depth": st.session_state.current_depth}
    png_params = {"file_name": st.session_state.start_file}

    if st.sidebar.button("Fetch Excel (.xlsx)"):
        try:
            with st.spinner("Generating Excel..."):
                r = requests.get(f"{BACKEND_URL}/file-flow-graph-xlsx", params=excel_params, timeout=REQUEST_TIMEOUT)
                r.raise_for_status()
                st.session_state.xlsx_bytes = r.content
                st.session_state.xlsx_name = f"flow_{st.session_state.start_file.replace('.', '_')}_d{st.session_state.current_depth}.xlsx"
                st.success("Excel ready below.")
        except Exception as e:
            st.error(f"Excel download failed: {e}")
    if "xlsx_bytes" in st.session_state:
        st.sidebar.download_button(
            label="Download Excel",
            data=st.session_state.xlsx_bytes,
            file_name=st.session_state.get("xlsx_name", "flow.xlsx"),
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="dl_xlsx_sidebar"
        )

    if st.sidebar.button("Fetch PNG"):
        try:
            with st.spinner("Rendering PNG..."):
                r = requests.get(f"{BACKEND_URL}/file-flow-graph", params=png_params, timeout=REQUEST_TIMEOUT)
                r.raise_for_status()
                st.session_state.png_bytes = r.content
                st.session_state.png_name = f"flow_{st.session_state.start_file.replace('.', '_')}.png"
                st.success("PNG ready below.")
        except Exception as e:
            st.error(f"PNG download failed: {e}")
    if "png_bytes" in st.session_state:
        st.sidebar.download_button(
            label="Download PNG",
            data=st.session_state.png_bytes,
            file_name=st.session_state.get("png_name", "flow.png"),
            mime="image/png",
            key="dl_png_sidebar"
        )

with col_left:
    # Centered start dataset input + action buttons
    hdr_l, hdr_c, hdr_r = st.columns([1, 2, 1])
    with hdr_c:
        st.session_state.start_file = st.text_input(
            "Start dataset",
            value=st.session_state.start_file,
            placeholder="e.g., PFCxx.DATASET",
            help="Enter the two-part dataset core (prefix.suffix), e.g., PFC8A.RBILLIM1"
        )
        btn_load, btn_clear = st.columns([1, 1])
        with btn_load:
            if st.button("Load Graph"):
                st.session_state.graph_nodes = {}
                st.session_state.graph_edges = set()
                st.session_state.current_depth = init_depth
                st.session_state.selected_node = None
                with st.spinner("Loading initial graph..."):
                    try:
                        if not st.session_state.start_file:
                            st.warning("Please enter a start dataset (e.g., PFC8A.RBILLIM1)")
                        else:
                            data = fetch_graph_json(BACKEND_URL, st.session_state.start_file, init_depth, REQUEST_TIMEOUT)
                            merge_graph(data.get("nodes", []), data.get("edges", []))
                    except Exception as e:
                        st.error(str(e))
        with btn_clear:
            if st.button("Clear"):
                st.session_state.graph_nodes = {}
                st.session_state.graph_edges = set()
                st.session_state.selected_node = None

    if not st.session_state.graph_nodes:
        st.info("Click 'Load Graph' to fetch the initial graph.")
    else:
        nodes, edges = build_agraph_elements()
        large_graph = len(nodes) > 250 or len(edges) > 1000
        cfg = Config(
            width=700,
            height=650,
            directed=True,
            physics=large_graph,
            hierarchical=not large_graph,
            hierarchical_direction='LR',
            hierarchical_level_separation=180,
            hierarchical_tree_spacing=150,
            hierarchical_sort_method='directed',
            interaction={"hover": True, "navigationButtons": True, "dragView": True, "zoomView": True},
        )
        selected = agraph(nodes=nodes, edges=edges, config=cfg)
        if isinstance(selected, dict) and selected.get("id"):
            st.session_state.selected_node = selected.get("id")
        elif isinstance(selected, str):
            st.session_state.selected_node = selected

        # Under-graph quick links removed in favor of right-side buttons

with col_right:
    st.markdown(
        """
        <div class="fgx-chat-shell">
          <h2 class="fgx-chat-title">Ask FlowGenix</h2>
          <p class="fgx-chat-desc">Ask questions about COBOL programs, PROCs, and JCL jobs from the RDW Modernization landscape.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    chat_question = st.text_input(
        "Ask a question",
        value="",
        placeholder="e.g., Who produces PFC8A.RBILLIM1?",
        key="chat_question_input",
    )
    if st.button("Ask Assistant"):
        q = (chat_question or "").strip()
        if not q:
            st.warning("Please enter a question.")
        else:
            with st.spinner("Thinking..."):
                try:
                    resp = fetch_chat_answer(
                        BACKEND_URL,
                        q,
                        st.session_state.start_file,
                        st.session_state.current_depth,
                        REQUEST_TIMEOUT,
                    )
                    st.session_state.chat_messages.insert(0, {
                        "q": q,
                        "a": resp.get("answer", ""),
                        "intent": resp.get("intent", ""),
                        "dataset": resp.get("dataset", ""),
                        "evidence": resp.get("evidence", []),
                        "suggestions": resp.get("suggestions", []),
                    })
                except Exception as e:
                    st.error(str(e))

    if st.session_state.chat_messages:
        for msg in st.session_state.chat_messages[:6]:
            st.markdown(f"**Q:** {msg.get('q', '')}")
            st.markdown(f"**A:** {msg.get('a', '')}")
            meta = []
            if msg.get("intent"):
                meta.append(f"intent={msg.get('intent')}")
            if msg.get("dataset"):
                meta.append(f"dataset={msg.get('dataset')}")
            if meta:
                st.caption(" | ".join(meta))
            evidence = msg.get("evidence") or []
            if evidence:
                st.caption("Evidence: " + " ; ".join(evidence[:3]))
            suggestions = msg.get("suggestions") or []
            if suggestions:
                st.caption("Try: " + " | ".join(suggestions[:3]))
            st.markdown("---")

st.markdown("---")
st.caption("Tip: Install Graphviz + pygraphviz in the backend for DOT layout. This app works with the JSON endpoint and merges expansions without reloading.")
