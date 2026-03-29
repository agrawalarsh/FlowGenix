# FlowGenix

**Metadata extraction pipeline + interactive DAG visualiser for COBOL / JCL / PROC batch jobs.**

---

## Architecture

```
FlowGenix/
├── sample_data/
│   ├── cobol/          ← COBOL source programs (.cbl)
│   ├── jcl/            ← JCL job definitions (.jcl)
│   └── proc/           ← Catalogued procedures (.proc)
├── parser/
│   ├── cobol_parser.py ← Extracts programs, file assignments, access modes
│   ├── jcl_parser.py   ← Extracts jobs, steps, DD entries, DSNs
│   ├── proc_parser.py  ← Extracts PROC definitions and symbolic parameters
│   └── pipeline.py     ← Orchestrator: walk dirs → unified lineage JSON
├── dag/
│   └── lineage_graph.py ← NetworkX DiGraph + upstream subgraph + JSON/PNG/Excel
├── backend/
│   └── main.py         ← FastAPI server (REST API consumed by frontend)
├── frontend/
│   └── interactive_flow.py ← Streamlit UI with interactive graph
└── requirements.txt
```

---

## Quickstart

```powershell
cd "C:\Users\arsha\Downloads\FlowGenix"
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 1 — Start the backend
```powershell
uvicorn backend.main:app --reload --port 8000
```

### 2 — Start the frontend (new terminal)
```powershell
streamlit run frontend/interactive_flow.py
```

Open http://localhost:8501, type a dataset name (e.g. `PFC8A.RBILLSRT`) and click **Load Graph**.

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | `/` | Health check |
| GET | `/summary` | DAG node/edge counts |
| GET | `/jobs` | List all JCL job names |
| GET | `/datasets` | List all dataset names |
| GET | `/programs` | List all COBOL program names |
| GET | `/file-flow-graph-json?file_name=X&max_depth=N` | Upstream subgraph (JSON) |
| GET | `/file-flow-graph?file_name=X` | Upstream subgraph (PNG) |
| GET | `/file-flow-graph-xlsx?file_name=X&max_depth=N` | Lineage export (Excel) |
| GET | `/job-flow/{job_name}` | Full DAG for a specific job |
| POST | `/parse` | Re-parse sample_data & reload DAG |

---

## Sample Datasets (from included files)

| Dataset | Producer | Consumer |
|---------|----------|---------- |
| `PFC8A.RBILLIN` | external | BILLPROC |
| `PFC8A.RBILLOUT` | BILLPROC | SORTBILL |
| `PFC8A.RBILLSRT` | SORTBILL | RPTGEN, ARCHBILL |
| `PFC8A.RPTBILL` | RPTGEN | — |
| `PFC8A.RBILLARC` | ARCHBILL | RPTJOB |
| `PFC8A.RPTBILLEX` | RPTJOB/RPTGEN | DISTPROC |
| `PFC8A.RPTDIST` | DISTPROC | — |

---

## Adding Your Own Files

Drop `.cbl` / `.jcl` / `.proc` files into the appropriate `sample_data/` subdirectory,
then call `POST /parse` (or restart the backend) to reload the DAG.
