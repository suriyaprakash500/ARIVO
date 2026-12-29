<div align="center">

# ARIVO

### Agentic Regulatory Intelligence & Variation Orchestrator

*A multi-agent AI prototype that demonstrates translating pharmaceutical quality events into regulatory actions.*

[![Python 3.10+](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![LangGraph](https://img.shields.io/badge/LangGraph-0.2+%20%7C%201.x-1C3C3C?logo=langchain&logoColor=white)](https://github.com/langchain-ai/langgraph)
[![Groq](https://img.shields.io/badge/Groq-openai%2Fgpt--oss--120b-F55036)](https://groq.com)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](https://docker.com)

</div>

---

## Scope & Prototype Notice

ARIVO is a **demonstration prototype**, not a validated GxP system:

- **21 CFR Part 11**: Electronic signature approval is **simulated** (no credential challenge, binding identity verification, or tamper-evident archive).
- **ALCOA+ Audit Trail**: Events are stored **in memory** only and are not enduring GxP storage.
- **ICH E2B(R3)**: XML output is a **simplified, illustrative E2B(R3)-inspired structure** and is not validated against official ICH E2B(R3) or FDA gateway XSDs.
- **ICH M4Q(R2)**: Dossier sections follow the **M4Q(R2) Step 2 draft** DMCS structure.
- **Modified-Release Products**: SUPAC-MR rules are not implemented in this prototype; MR/ER/SR oral products route to the general **21 CFR 314.70** ruleset.

---

## The Problem

Pharmaceutical companies face a **"missing middle"** in post-approval lifecycle management. When a quality event occurs (manufacturing site change, formulation update, adverse event), regulatory affairs teams must manually:

- Identify all affected global applications and specifications
- Classify the change under SUPAC / 21 CFR 314.70 (FDA) and EMA variation guidelines
- Draft ICH M4Q(R2) Step 2 draft eCTD dossier sections
- Generate E2B(R3) ICSR reports for pharmacovigilance
- Maintain ALCOA+ audit trails

This process is **slow, error-prone, and unscalable** — a single site change can take weeks of manual regulatory assessment across markets.

## The Solution

ARIVO uses specialized agents with deterministic classification (for reproducibility) and LLMs (for narrative synthesis), orchestrated through a supervisor-driven LangGraph pipeline.

![System Architecture](docs/images/system_architecture.png)

---

## Key Features

### Multi-Agent Pipeline (LangGraph)
Six specialized agents orchestrated by a **deterministic supervisor**.

| Agent | Type | Responsibility |
|-------|------|---------------|
| **Supervisor** | Deterministic | Routes tasks based on pipeline state; halts on error |
| **QMS Extraction** | Deterministic | Fetches change control data from mock Veeva Vault API |
| **Regulatory Assessment** | Hybrid | SUPAC-IR / SUPAC-SS / 21 CFR 314.70 / EMA classification (rules) + LLM structured narrative |
| **Dossier Structuring** | LLM-Powered | Drafts ICH M4Q(R2) Step 2 draft Module 2.3 + Module 3 structured content |
| **PV E2B(R3)** | Deterministic | Generates illustrative E2B(R3)-inspired HL7 v3 XML when adverse events exist |
| **Critic** | Deterministic | Validates all outputs; targeted retry routing (max 2 retries, then escalates to error) |

### Deterministic Regulatory Classification
SUPAC-IR, SUPAC-SS, 21 CFR 314.70, and EMA variation rules are **JSON-based, not LLM-generated** — ensuring reproducible, auditable classification decisions.

### ICH M4Q(R2) Step 2 Draft Dossier Drafting
LLM-powered structured drafting (`with_structured_output(..., method="json_schema")`) organized by the **DMCS ontology** (Description, Manufacture, Control, Storage) for both Drug Substance and Drug Product. Unread attachment files are cited as `[Pending document: <filename>]` rather than fabricated.

### E2B(R3)-Inspired Pharmacovigilance
Conditional ICSR generation in an **illustrative E2B(R3)-inspired HL7 v3 XML** format when adverse events are detected.

### Human-in-the-Loop Governance
Pipeline stops for human review before sign-off. Includes a **simulated** electronic signature flow (not 21 CFR Part 11 validated).

### In-Memory ALCOA+ Audit Trail
Every agent action is logged in memory with timestamp, agent attribution, citations, and source traceability for demo inspection.

---

## Screenshots

### Dashboard
![Dashboard](docs/images/dashboard.png)

### Pipeline Execution
![Pipeline View](docs/images/pipeline_view.png)

### Review & Dossier Preview
![Review & Dossier](docs/images/review_dossier.png)

### ALCOA+ Audit Trail
![Audit Trail](docs/images/audit_trail.png)

---

## Architecture

![Pipeline Flow](docs/images/pipeline_flow.png)

![Data Flow](docs/images/data_flow_sequence.png)

> See [architecture_diagram.md](architecture_diagram.md) for detailed diagrams.

---

## Tech Stack

| Layer | Technology | Why |
|-------|-----------|-----|
| **Orchestration** | LangGraph `0.2+` / `1.x` (`StateGraph`) | Conditional routing, checkpointing, human-in-the-loop |
| **LLM** | Groq `openai/gpt-oss-120b` | Fast inference with JSON schema structured output |
| **Classification** | Custom JSON rules engine | Deterministic, reproducible rules |
| **API** | FastAPI + Jinja2 | Async, auto-docs, server-side rendering |
| **Real-time** | WebSocket | Live pipeline event streaming |
| **Data Models** | Pydantic v2 | Runtime validation |
| **Deployment** | Docker + Compose | Reproducible demo |

---

## Quick Start

### Local Development

```bash
# 1. Clone
git clone https://github.com/suriyaprakash500/ARIVO.git
cd ARIVO

# 2. Virtual environment
python -m venv .venv
.venv\Scripts\activate       # Windows
# source .venv/bin/activate  # macOS/Linux

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure
copy .env.example .env
# Edit .env — add your GROQ_API_KEY and set GROQ_MODEL=openai/gpt-oss-120b

# 5. Run
python -m arivo.api.app
```

Open **http://127.0.0.1:8000** and click any **Trigger Pipeline** button.

### Docker

```bash
# Copy and edit .env first
docker-compose up --build
```

---

## Verification

Install `pytest` and `httpx` (test dependencies), then run:

```bash
python -m pytest -v
python tests/smoke_test.py
```

## API Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `GET` | `/health` | Health check used by Docker `HEALTHCHECK` |
| `GET` | `/api/change-controls` | List available mock QMS change controls |
| `POST` | `/api/trigger` | Validate ID (`404` if missing) and start run asynchronously (`202` with `run_id`) |
| `WS` | `/ws/{run_id}` | Live pipeline event stream |
| `GET` | `/api/pipeline/{run_id}` | Full run status, state, and serialized node events |
| `GET` | `/api/pipeline/{run_id}/dossier` | Generated M4Q(R2) Step 2 draft dossier content |
| `GET` | `/api/pipeline/{run_id}/e2b` | Generated illustrative E2B(R3)-inspired XML |
| `GET` | `/api/audit/{run_id}` | In-memory ALCOA+ demo audit trail |
| `POST` | `/api/review/{run_id}/approve` | Apply simulated sign-off (`signer_name`, `meaning` optional) |
| `GET` | `/api/runs` | List pipeline runs in memory |

---

## Project Structure

```
ARIVO/
├── arivo/
│   ├── agents/              # LangGraph agent nodes + shared LLM factory
│   ├── api/                 # FastAPI server + WebSocket manager
│   ├── data/                # Mock fixtures + rules (mounted read-only in Docker)
│   ├── models/              # Pydantic schemas
│   └── tools/               # Rules engine, templates, E2B builder/validator, mock QMS
├── frontend/                # Jinja2 templates + CSS/JS
├── tests/                   # smoke_test.py + test_arivo.py (40 pytest tests)
├── docs/images/             # Architecture diagrams
├── .dockerignore
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
└── requirements.txt
```

---

## Demo Scenarios

The system ships with **4 pre-built change control scenarios**:

| ID | Scenario | Agents Triggered | Key Features |
|----|----------|-----------------|--------------|
| CC-2025-001 | Drug substance manufacturing site transfer | All except PV | 21 CFR 314.70 Level 3, PAS, EMA Type II Variation |
| CC-2025-002 | Excipient grade change (Avicel PH-102 SCG) | All except PV | SUPAC-IR Level 1, Annual Report, US-only (EMA N/A) |
| CC-2025-003 | Parenteral process change with adverse event | **All 6 agents** | 21 CFR 314.70 Level 3, PAS, endotoxin OOS, FAR, multi-reaction E2B(R3)-inspired XML |
| CC-2025-004 | HPLC to UHPLC method migration | All except PV | 21 CFR 314.70 Level 2, CBE-30, ICH Q2(R2) method equivalence |

---

## Regulatory Standards Referenced

- **FDA SUPAC-IR, SUPAC-SS & 21 CFR 314.70** — Post-approval changes for IR solid orals, nonsterile semisolids, and general/API/parenteral/MR/analytical changes
- **EMA Variation Regulation** — Type IA, IB, II classification (applied when EU is in affected markets)
- **ICH M4Q(R2) Step 2 draft** — Common Technical Document, Quality module DMCS structure
- **ICH E2B(R3)** — Illustrative subset for ICSR XML demonstration
- **ALCOA+** — All 9 data integrity principles represented in an in-memory demo trail
- **21 CFR Part 11** — Simulated sign-off workflow (not validated)
- **ICH Q1A-Q14** — Quality guidelines referenced in dossier content
