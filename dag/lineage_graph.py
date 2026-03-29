"""
dag/lineage_graph.py
Builds a DAG (NetworkX DiGraph) from parsed metadata.

Node types:
  - "job"      : a JCL job
  - "step"     : a step inside a job
  - "program"  : a COBOL program (PGM=...)
  - "proc"     : a catalogued procedure
  - "dataset"  : a mainframe dataset (DSN)
  - "source"   : synthetic SOURCE node (upstream feed with no known producer)

Edge labels:
  RUNS / EXECUTES / CALLS / THEN / READS / WRITES / INPUT / OUTPUT /
  SORT_INPUT / SORT_OUTPUT / FEEDS
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

try:
    import networkx as nx
except ImportError as e:
    raise ImportError("networkx is required: pip install networkx") from e


# ---------------------------------------------------------------------------
# Node ID helpers
# ---------------------------------------------------------------------------

def _job_id(job_name: str) -> str:       return f"JOB:{job_name}"
def _step_id(ctx: str, step: str) -> str: return f"STEP:{ctx}.{step}"
def _pgm_id(pgm: str) -> str:            return f"PGM:{pgm}"
def _proc_id(proc: str) -> str:          return f"PROC:{proc}"
def _ds_id(dsn: str) -> str:             return f"DS:{dsn}"


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

class LineageGraph:
    def __init__(self) -> None:
        self.G: nx.DiGraph = nx.DiGraph()
        self._full_parent_variant_counts: Optional[Dict[str, int]] = None

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _add_node(self, node_id: str, **attrs) -> None:
        if node_id not in self.G:
            self.G.add_node(node_id, **attrs)

    def _add_edge(self, src: str, tgt: str, label: str, **attrs) -> None:
        self.G.add_edge(src, tgt, label=label, **attrs)

    @staticmethod
    def _source_node_id_for_dataset(ds_label: str) -> str:
        """Return a deterministic source-node id per dataset label."""
        norm = (ds_label or "UNKNOWN").upper().strip()
        return f"SOURCE:{norm}"

    def _add_or_append_flow_edge(self, src: str, tgt: str, dataset_label: str) -> None:
        """Create a direct producer->consumer edge labeled by one dataset name."""
        if self.G.has_edge(src, tgt):
            # Keep first discovered label for readability on a single edge.
            if self.G[src][tgt].get("kind") == "file_flow":
                return
        self._add_edge(src, tgt, label=dataset_label, kind="file_flow")

    def _representative_program_node(self, node_id: str) -> Optional[str]:
        """Resolve a node to its program node if possible."""
        if node_id not in self.G:
            return None
        ntype = self.G.nodes[node_id].get("type")
        if ntype == "program":
            return node_id
        if ntype == "step":
            # Map STEP -> PGM when STEP EXECUTES PGM.
            for _src, succ, edge in self.G.out_edges(node_id, data=True):
                if edge.get("label") == "EXECUTES" and self.G.nodes[succ].get("type") == "program":
                    return succ
        return None

    @staticmethod
    def _program_name(node_id: str, graph: nx.DiGraph) -> str:
        if node_id not in graph:
            return ""
        return str(graph.nodes[node_id].get("label", str(node_id).replace("PGM:", ""))).upper()

    def _is_sort_program(self, node_id: str, graph: nx.DiGraph) -> bool:
        name = self._program_name(node_id, graph)
        return name == "SORT" or name.startswith("DFSORT")

    def _is_business_cobol(self, node_id: str, graph: nx.DiGraph) -> bool:
        # Keep only business COBOL programs like DC08xxxx as requested.
        return self._program_name(node_id, graph).startswith("DC08")

    @staticmethod
    def _is_ignored_dataset_label(ds_label: str) -> bool:
        """Filter infrastructure files that should not drive lineage recursion."""
        up = (ds_label or "").upper().strip()
        return up == "D000.LOADLIB" or up.endswith(".LOADLIB") or up == "LOADLIB"

    @staticmethod
    def _site_parent_candidate(ds_label: str) -> Optional[str]:
        """
        Generic site-variant candidate:
        <QUALIFIER><SITE_CHAR>.<REST>  ->  <QUALIFIER>.<REST>

        Example:
        ABC123X.FILE1 -> ABC123.FILE1
        """
        up = (ds_label or "").upper().strip()
        if "." not in up:
            return None
        qualifier, rest = up.split(".", 1)
        if len(qualifier) < 2:
            return None
        # Only treat trailing letter as site marker when qualifier has digits.
        if not qualifier[-1].isalpha() or not any(ch.isdigit() for ch in qualifier[:-1]):
            return None
        return f"{qualifier[:-1]}.{rest}"

    @staticmethod
    def _dataset_family_token(ds_label: str) -> Optional[str]:
        """
        Extract a generic 2-digit family token from dataset qualifier.

        Examples:
        PFC88.FILE -> 88
        ABC12X.DATA -> 12
        """
        up = (ds_label or "").upper().strip()
        qualifier = up.split(".", 1)[0] if up else ""
        m = re.search(r"(\d{2})(?:[A-Z])?$", qualifier)
        if not m:
            return None
        return m.group(1)

    def _canonical_parent_label(
        self,
        ds_label: str,
        graph: Optional[nx.DiGraph] = None,
        min_variants: int = 12,
    ) -> str:
        """
        Collapse to parent label only when there are enough sibling site variants
        in the graph (default: 12), avoiding file-name hardcoding.
        """
        up = (ds_label or "").upper().strip()
        parent = self._site_parent_candidate(up)
        if not parent or graph is None:
            return up

        # Fast path for the full graph: build counts once and reuse.
        if graph is self.G:
            if self._full_parent_variant_counts is None:
                counts: Dict[str, int] = {}
                for _n, attrs in self.G.nodes(data=True):
                    if attrs.get("type") != "dataset":
                        continue
                    lbl = str(attrs.get("label", "")).upper().strip()
                    p = self._site_parent_candidate(lbl)
                    if p:
                        counts[p] = counts.get(p, 0) + 1
                self._full_parent_variant_counts = counts
            variant_count = self._full_parent_variant_counts.get(parent, 0)
        else:
            variant_count = 0
            for _n, attrs in graph.nodes(data=True):
                if attrs.get("type") != "dataset":
                    continue
                lbl = str(attrs.get("label", "")).upper().strip()
                if self._site_parent_candidate(lbl) == parent:
                    variant_count += 1

        return parent if variant_count >= min_variants else up

    def _find_dataset_node_by_label(self, graph: nx.DiGraph, ds_label: str) -> Optional[str]:
        ds_id = _ds_id(ds_label)
        if ds_id in graph:
            return ds_id
        for n, attrs in graph.nodes(data=True):
            if attrs.get("type") == "dataset" and str(attrs.get("label", "")).upper() == ds_label.upper():
                return n
        return None

    def _score_producer_candidate(
        self,
        producer: str,
        consumer: str,
        dataset_label: str,
        origin_label: str,
        graph: nx.DiGraph,
    ) -> int:
        """Heuristic ranking for choosing most relevant producer."""
        p = self._program_name(producer, graph)
        c = self._program_name(consumer, graph)
        score = 0

        target_tail = (dataset_label or "").upper().split(".")[-1]
        origin_tail = (origin_label or "").upper().split(".")[-1]

        # Prefer producers whose origin dataset tail matches the target
        # dataset tail (e.g., *.RBILLIS feeding *.RBILLIS).
        if target_tail and origin_tail and target_tail == origin_tail:
            score += 20

        # Strong preference for same family as consumer (e.g., DC08C8* -> DC08C8*).
        if len(c) >= 6 and p.startswith(c[:6]):
            score += 10

        # Generic family token signal: if qualifier ends with 2 digits,
        # prefer matching program family (e.g., C88).
        label_for_token = (origin_label or dataset_label).upper()
        token = self._dataset_family_token(label_for_token)
        if token and f"C{token}" in p:
            score += 8

        # Slight preference to concrete numbered program variants.
        if p.endswith("1"):
            score += 1
        return score

    def _choose_best_producers(
        self,
        producers: List[tuple[str, str]],
        consumer: str,
        dataset_label: str,
        graph: nx.DiGraph,
    ) -> List[tuple[str, str]]:
        if len(producers) <= 1:
            return producers
        ranked = sorted(
            producers,
            key=lambda item: self._score_producer_candidate(
                item[0], consumer, dataset_label, item[1], graph
            ),
            reverse=True,
        )
        # Keep top one to avoid noisy fan-in from globally reused datasets.
        return [ranked[0]]

    def _resolve_non_sort_producers(
        self,
        graph: nx.DiGraph,
        dataset_node: str,
        seen_datasets: Optional[set[str]] = None,
        max_results: int = 32,
    ) -> List[tuple[str, str]]:
        """
        Resolve producer programs for a dataset while bypassing SORT programs.
        Returns tuples: (producer_program_node, origin_dataset_label).
        """
        if seen_datasets is None:
            seen_datasets = set()
        if dataset_node in seen_datasets:
            return []
        seen_datasets.add(dataset_node)

        producer_labels = {"WRITES", "OUTPUT", "SORT_OUTPUT"}
        consumer_labels = {"READS", "INPUT", "SORT_INPUT"}
        ds_label = str(graph.nodes[dataset_node].get("label", str(dataset_node).replace("DS:", "")))
        canonical_label = self._canonical_parent_label(ds_label, graph)

        out: List[tuple[str, str]] = []

        # First try recursion from canonical parent family (site-variant collapse).
        if canonical_label != ds_label.upper():
            parent_node = self._find_dataset_node_by_label(graph, canonical_label)
            if parent_node and parent_node != dataset_node:
                out.extend(self._resolve_non_sort_producers(graph, parent_node, seen_datasets, max_results=max_results))
                if len(out) >= max_results:
                    return out[:max_results]

        for src, _t, e in graph.in_edges(dataset_node, data=True):
            if e.get("label") not in producer_labels:
                continue
            if graph.nodes[src].get("type") != "program":
                continue

            # Direct non-sort producer.
            if not self._is_sort_program(src, graph):
                if self._is_business_cobol(src, graph):
                    out.append((src, canonical_label))
                    if len(out) >= max_results:
                        return out[:max_results]
                continue

            # SORT producer: recurse to SORT input datasets and their producers.
            sort_inputs: List[str] = []
            for in_ds, _sort, e2 in graph.in_edges(src, data=True):
                if graph.nodes[in_ds].get("type") != "dataset":
                    continue
                if e2.get("label") not in consumer_labels:
                    continue
                sort_inputs.append(in_ds)

            # Because all SORT steps share one program node, limit bypass to
            # sort inputs matching the target tuple suffix (e.g., *.RBILLIS).
            target_suffix = canonical_label.split(".")[-1] if "." in canonical_label else ""
            if target_suffix:
                suffix_matched = []
                for in_ds in sort_inputs:
                    in_label = str(graph.nodes[in_ds].get("label", str(in_ds).replace("DS:", ""))).upper()
                    if in_label.split(".")[-1] == target_suffix:
                        suffix_matched.append(in_ds)
                if suffix_matched:
                    sort_inputs = suffix_matched

            for in_ds in sort_inputs:
                out.extend(self._resolve_non_sort_producers(graph, in_ds, seen_datasets, max_results=max_results))
                if len(out) >= max_results:
                    return out[:max_results]

        return out[:max_results]

    # ------------------------------------------------------------------ #
    # DD-name -> DSN map (built from JCL before COBOL ingestion)
    # ------------------------------------------------------------------ #

    @staticmethod
    def _build_dd_dsn_map(jcl_list: List[Dict]) -> Dict[str, str]:
        """Return {DD_NAME_UPPER: FULL_DSN_UPPER} from all JCL DD entries."""
        mapping: Dict[str, str] = {}
        for meta in jcl_list:
            if "error" in meta:
                continue
            for step in meta.get("steps", []):
                for dd in step.get("dd_entries", []):
                    if dd.get("dsn"):
                        dd_name = dd["dd_name"].upper()
                        dsn = dd["dsn"].upper()
                        mapping[dd_name] = dsn
                        if dd_name.startswith("DD-") and len(dd_name) > 3:
                            mapping[dd_name[3:]] = dsn
        return mapping

    # ------------------------------------------------------------------ #
    # Ingest from parsed metadata
    # ------------------------------------------------------------------ #

    def ingest_cobol_with_map(
        self, cobol_list: List[Dict], dd_dsn_map: Dict[str, str]
    ) -> None:
        """
        Ingest COBOL metadata, resolving DD names to full DSNs via dd_dsn_map.
        Falls back to using the raw DD name when no JCL mapping is available.
        """
        for meta in cobol_list:
            if "error" in meta:
                continue
            pgm_node = _pgm_id(meta["program_id"])
            self._add_node(pgm_node, type="program", label=meta["program_id"])

            for ref in meta.get("file_refs", []):
                dd_raw = ref["dd_name"].upper()
                acc    = ref["access"].upper()
                dsn    = dd_dsn_map.get(dd_raw, dd_raw)
                ds_node = _ds_id(dsn)
                self._add_node(ds_node, type="dataset", label=dsn)

                if acc in ("INPUT", "UNKNOWN"):
                    self._add_edge(ds_node, pgm_node, label="READS")
                elif acc in ("OUTPUT", "EXTEND"):
                    self._add_edge(pgm_node, ds_node, label="WRITES")
                elif acc == "SORT":
                    self._add_edge(ds_node, pgm_node, label="SORT_INPUT")
                    self._add_edge(pgm_node, ds_node, label="SORT_OUTPUT")
                else:
                    self._add_edge(ds_node, pgm_node, label="READS")
                    self._add_edge(pgm_node, ds_node, label="WRITES")

    def ingest_jcl(self, jcl_list: List[Dict]) -> None:
        for meta in jcl_list:
            if "error" in meta:
                continue
            job_name = meta["job_name"]
            job_node = _job_id(job_name)
            self._add_node(job_node, type="job", label=job_name)

            prev_step_node: Optional[str] = None

            for step in meta.get("steps", []):
                step_name = step["step_name"]
                step_node = _step_id(job_name, step_name)
                self._add_node(step_node, type="step",
                               label=f"{job_name}.{step_name}")
                self._add_edge(job_node, step_node, label="RUNS")

                if prev_step_node:
                    self._add_edge(prev_step_node, step_node, label="THEN")
                prev_step_node = step_node

                if step.get("program"):
                    pgm_node = _pgm_id(step["program"])
                    self._add_node(pgm_node, type="program",
                                   label=step["program"])
                    self._add_edge(step_node, pgm_node, label="EXECUTES")
                elif step.get("proc_name"):
                    proc_node = _proc_id(step["proc_name"])
                    self._add_node(proc_node, type="proc",
                                   label=step["proc_name"])
                    self._add_edge(step_node, proc_node, label="CALLS")

                for dd in step.get("dd_entries", []):
                    if not dd.get("dsn"):
                        continue
                    ds_node = _ds_id(dd["dsn"])
                    self._add_node(ds_node, type="dataset", label=dd["dsn"])
                    if dd["access"] == "INPUT":
                        self._add_edge(ds_node, step_node, label="INPUT")
                        if step.get("program"):
                            self._add_edge(
                                ds_node, _pgm_id(step["program"]), label="READS"
                            )
                    elif dd["access"] == "OUTPUT":
                        self._add_edge(step_node, ds_node, label="OUTPUT")
                        if step.get("program"):
                            self._add_edge(
                                _pgm_id(step["program"]), ds_node, label="WRITES"
                            )
                    else:
                        self._add_edge(ds_node, step_node, label="INPUT")
                        self._add_edge(step_node, ds_node, label="OUTPUT")

    def ingest_proc(self, proc_list: List[Dict]) -> None:
        for meta in proc_list:
            if "error" in meta:
                continue
            proc_name = meta["proc_name"]
            proc_node = _proc_id(proc_name)
            self._add_node(proc_node, type="proc", label=proc_name)

            for step in meta.get("steps", []):
                step_name = step["step_name"]
                step_node = _step_id(proc_name, step_name)
                self._add_node(step_node, type="step",
                               label=f"{proc_name}.{step_name}", in_proc=True)
                self._add_edge(proc_node, step_node, label="RUNS")

                if step.get("program"):
                    pgm_node = _pgm_id(step["program"])
                    self._add_node(pgm_node, type="program",
                                   label=step["program"])
                    self._add_edge(step_node, pgm_node, label="EXECUTES")

                for dd in step.get("dd_entries", []):
                    if not dd.get("dsn"):
                        continue
                    dsn = dd["dsn"]
                    if "PLACEHOLDER" in dsn:
                        continue
                    ds_node = _ds_id(dsn)
                    self._add_node(ds_node, type="dataset", label=dsn)
                    if dd["access"] == "INPUT":
                        self._add_edge(ds_node, step_node, label="INPUT")
                        if step.get("program"):
                            self._add_edge(
                                ds_node, _pgm_id(step["program"]), label="READS"
                            )
                    elif dd["access"] == "OUTPUT":
                        self._add_edge(step_node, ds_node, label="OUTPUT")
                        if step.get("program"):
                            self._add_edge(
                                _pgm_id(step["program"]), ds_node, label="WRITES"
                            )
                    else:
                        self._add_edge(ds_node, step_node, label="INPUT")
                        self._add_edge(step_node, ds_node, label="OUTPUT")
                        if step.get("program"):
                            self._add_edge(
                                ds_node, _pgm_id(step["program"]), label="READS"
                            )
                            self._add_edge(
                                _pgm_id(step["program"]), ds_node, label="WRITES"
                            )

    def ingest_all(self, metadata: Dict[str, List[Dict]]) -> None:
        self._full_parent_variant_counts = None
        jcl_list   = metadata.get("jcl", [])
        dd_dsn_map = self._build_dd_dsn_map(jcl_list)
        self.ingest_cobol_with_map(metadata.get("cobol", []), dd_dsn_map)
        self.ingest_jcl(jcl_list)
        self.ingest_proc(metadata.get("proc", []))
        self._link_producer_consumer_flows()
        self._add_source_nodes()

    def _link_producer_consumer_flows(self) -> None:
        """
        Build direct file-flow edges between producer and consumer execution nodes.
        Edge label is the dataset name, so the connecting line shows the file.
        """
        producer_labels = {"WRITES", "OUTPUT", "SORT_OUTPUT"}
        consumer_labels = {"READS", "INPUT", "SORT_INPUT"}
        execution_types = {"program", "step"}

        for ds_node, ds_attrs in list(self.G.nodes(data=True)):
            if ds_attrs.get("type") != "dataset":
                continue

            dataset_label = ds_attrs.get("label", ds_node.replace("DS:", ""))
            producers: List[str] = []
            consumers: List[str] = []

            for src, _tgt, edge in self.G.in_edges(ds_node, data=True):
                if edge.get("label") in producer_labels:
                    if self.G.nodes[src].get("type") in execution_types:
                        rep = self._representative_program_node(src)
                        if rep:
                            producers.append(rep)

            for _src, tgt, edge in self.G.out_edges(ds_node, data=True):
                if edge.get("label") in consumer_labels:
                    if self.G.nodes[tgt].get("type") in execution_types:
                        rep = self._representative_program_node(tgt)
                        if rep:
                            consumers.append(rep)

            for p in producers:
                for c in consumers:
                    if p == c:
                        continue
                    self._add_or_append_flow_edge(p, c, dataset_label)

    def program_file_flow_subgraph(
        self,
        subgraph: Optional[nx.DiGraph] = None,
        focus_dataset: Optional[str] = None,
    ) -> nx.DiGraph:
        """Return strict upstream producer chain (dataset <- producer <- producer-of-inputs)."""
        g = subgraph if subgraph is not None else self.G
        h = nx.DiGraph()
        resolve_cache: Dict[str, List[tuple[str, str]]] = {}
        consumer_labels = {"READS", "INPUT", "SORT_INPUT"}

        def _resolve_cached(ds_node: str) -> List[tuple[str, str]]:
            if ds_node not in resolve_cache:
                resolve_cache[ds_node] = self._resolve_non_sort_producers(g, ds_node)
            return resolve_cache[ds_node]

        def _add_or_merge_edge(src: str, tgt: str, label: str) -> None:
            if h.has_edge(src, tgt):
                existing = str(h[src][tgt].get("label", ""))
                parts = {p.strip() for p in existing.split("|") if p.strip()}
                if label not in parts:
                    parts.add(label)
                    h[src][tgt]["label"] = " | ".join(sorted(parts))
                return
            h.add_edge(src, tgt, label=label, kind="file_flow")

        def _ensure_node(node_id: str) -> None:
            if node_id in h:
                return
            if node_id in g:
                h.add_node(node_id, **g.nodes[node_id])
            elif node_id in self.G:
                h.add_node(node_id, **self.G.nodes[node_id])

        if not focus_dataset:
            return h

        ds_id = _ds_id(focus_dataset.upper())
        if ds_id not in g:
            needle = focus_dataset.upper()
            matches = [
                n for n, attrs in g.nodes(data=True)
                if attrs.get("type") == "dataset" and needle in str(n).upper()
            ]
            if matches:
                ds_id = matches[0]
        if ds_id not in g:
            return h

        _ensure_node(ds_id)
        focus_label = str(g.nodes[ds_id].get("label", ds_id.replace("DS:", "")))

        # Seed chain with producers of focused dataset.
        seed_producers = [p for p, _lbl in _resolve_cached(ds_id)]
        if not seed_producers:
            source_node = self._source_node_id_for_dataset(focus_label)
            if source_node not in h:
                h.add_node(source_node, type="source", label=f"SOURCE {focus_label}")
            _add_or_merge_edge(source_node, ds_id, focus_label)
            return h

        queue: List[str] = []
        queued: set[str] = set()
        visited: set[str] = set()

        for p in seed_producers:
            if p not in g or not self._is_business_cobol(p, g):
                continue
            _ensure_node(p)
            _add_or_merge_edge(p, ds_id, focus_label)
            if p not in queued:
                queue.append(p)
                queued.add(p)

        while queue:
            consumer = queue.pop(0)
            if consumer in visited:
                continue
            visited.add(consumer)

            # Recurse through each input file of this consumer program.
            for in_ds, _pgm, e in g.in_edges(consumer, data=True):
                if g.nodes[in_ds].get("type") != "dataset":
                    continue
                if e.get("label") not in consumer_labels:
                    continue

                ds_label = str(g.nodes[in_ds].get("label", str(in_ds).replace("DS:", "")))
                ds_label = self._canonical_parent_label(ds_label, g)
                if "." not in ds_label:
                    continue
                if self._is_ignored_dataset_label(ds_label):
                    continue

                producers = _resolve_cached(in_ds)
                producers_from_full_scope = False
                if not producers:
                    # Depth-scoped canonical fallback: resolve only within the
                    # current upstream subgraph. If still not found, we mark
                    # as SOURCE instead of jumping to full graph.
                    canonical_node_local = self._find_dataset_node_by_label(g, ds_label)
                    if canonical_node_local and canonical_node_local != in_ds:
                        producers = _resolve_cached(canonical_node_local)
                if not producers:
                    # Bounded fallback: if producer exists only outside current
                    # depth window, include just the immediate producer node
                    # (for correctness) but do not recurse further from it.
                    canonical_node_full = self._find_dataset_node_by_label(self.G, ds_label)
                    if canonical_node_full:
                        producers = self._resolve_non_sort_producers(self.G, canonical_node_full)
                        producers_from_full_scope = bool(producers)
                if producers:
                    non_self = [item for item in producers if item[0] != consumer]
                    pool = non_self if non_self else producers
                    chosen = self._choose_best_producers(pool, consumer, ds_label, self.G)
                    for p, _origin in chosen:
                        if not self._is_business_cobol(p, self.G):
                            continue
                        _ensure_node(p)
                        _ensure_node(consumer)
                        edge_label = ds_label
                        if p == consumer and ds_label.upper() != focus_label.upper():
                            edge_label += " (prev)"
                        _add_or_merge_edge(p, consumer, edge_label)
                        should_expand = (not producers_from_full_scope) or (p in g)
                        if should_expand and p not in visited and p not in queued:
                            queue.append(p)
                            queued.add(p)
                else:
                    source_node = self._source_node_id_for_dataset(ds_label)
                    if source_node not in h:
                        h.add_node(source_node, type="source", label=f"SOURCE {ds_label}")
                    _add_or_merge_edge(source_node, consumer, ds_label)

        return h

    # ------------------------------------------------------------------ #
    # Source node annotation
    # ------------------------------------------------------------------ #

    def _add_source_nodes(self) -> None:
        """Attach a synthetic SOURCE node to every dataset with no producers."""
        source_node  = "SOURCE"
        added_source = False
        for node, attrs in list(self.G.nodes(data=True)):
            if attrs.get("type") == "dataset":
                if self.G.in_degree(node) == 0:
                    if not added_source:
                        self._add_node(source_node, type="source",
                                       label="SOURCE")
                        added_source = True
                    self._add_edge(source_node, node, label="FEEDS")

    # ------------------------------------------------------------------ #
    # Subgraph extraction for visualisation
    # ------------------------------------------------------------------ #

    def upstream_subgraph(
        self,
        dataset_name: str,
        max_depth: int = 3,
    ) -> nx.DiGraph:
        """
        Return a subgraph of all nodes reachable *backwards* from the
        given dataset up to max_depth hops.
        """
        ds_node = _ds_id(dataset_name)
        if ds_node not in self.G:
            # Partial match fallback
            needle = dataset_name.upper()
            candidates = [n for n in self.G.nodes if needle in n.upper()]
            if not candidates:
                return nx.DiGraph()
            ds_node = candidates[0]

        # Follow only data-lineage relationships. Exclude control-flow edges
        # like RUNS/THEN/CALLS/EXECUTES and synthetic file_flow links to avoid
        # expanding sideways into unrelated orchestration nodes.
        allowed_labels = {
            "WRITES", "OUTPUT", "SORT_OUTPUT",   # producer -> dataset
            "READS", "INPUT", "SORT_INPUT",      # dataset -> consumer
            "FEEDS",                               # SOURCE -> dataset
        }

        seen  = {ds_node}
        traversed_edges: set[tuple[str, str]] = set()
        front = {ds_node}

        for _ in range(max_depth):
            next_front: set[str] = set()
            for node in front:
                for pred, _cur, edge in self.G.in_edges(node, data=True):
                    if edge.get("label") not in allowed_labels:
                        continue
                    traversed_edges.add((pred, node))
                    if pred not in seen:
                        seen.add(pred)
                        next_front.add(pred)
            front = next_front

        h = nx.DiGraph()
        for n in seen:
            if n in self.G:
                h.add_node(n, **self.G.nodes[n])
        for u, v in traversed_edges:
            if u in seen and v in seen and self.G.has_edge(u, v):
                h.add_edge(u, v, **self.G[u][v])
        return h

    def full_job_subgraph(self, job_name: str) -> nx.DiGraph:
        """Return entire subgraph reachable from a job node."""
        job_node = _job_id(job_name)
        if job_node not in self.G:
            return nx.DiGraph()
        descendants = nx.descendants(self.G, job_node) | {job_node}
        return self.G.subgraph(descendants)

    # ------------------------------------------------------------------ #
    # Serialisation helpers
    # ------------------------------------------------------------------ #

    def to_json_graph(self, subgraph: Optional[nx.DiGraph] = None) -> Dict:
        """
        Serialise (sub)graph to {"nodes": [...], "edges": [...]}
        for the Streamlit front-end.
        """
        g = subgraph if subgraph is not None else self.G
        node_type_map = {
            "job":     "cobol",
            "step":    "cobol",
            "program": "cobol_focus",
            "proc":    "cobol",
            "dataset": "dataset",
            "source":  "source",
        }
        nodes = []
        for n, d in g.nodes(data=True):
            ntype = d.get("type", "dataset")
            nodes.append({
                "id":    n,
                "label": d.get("label", n),
                "type":  node_type_map.get(ntype, "dataset"),
            })
        edges = []
        for u, v, d in g.edges(data=True):
            edges.append({
                "source": u,
                "target": v,
                "label":  d.get("label", ""),
            })
        return {"nodes": nodes, "edges": edges}

    def summary(self) -> Dict:
        return {
            "total_nodes": self.G.number_of_nodes(),
            "total_edges": self.G.number_of_edges(),
            "jobs":     sum(1 for _, d in self.G.nodes(data=True)
                            if d.get("type") == "job"),
            "steps":    sum(1 for _, d in self.G.nodes(data=True)
                            if d.get("type") == "step"),
            "programs": sum(1 for _, d in self.G.nodes(data=True)
                            if d.get("type") == "program"),
            "procs":    sum(1 for _, d in self.G.nodes(data=True)
                            if d.get("type") == "proc"),
            "datasets": sum(1 for _, d in self.G.nodes(data=True)
                            if d.get("type") == "dataset"),
        }
