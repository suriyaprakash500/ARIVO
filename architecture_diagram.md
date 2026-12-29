# ARIVO — System Architecture

> Agentic Regulatory Intelligence & Variation Orchestrator (Demonstration Prototype)

---

## 1. System Architecture

The multi-layered architecture separates concerns across User, API, Orchestration, Agent, and Data layers.

![System Architecture](docs/images/system_architecture.png)

**Key design decision**: The Supervisor uses **deterministic routing** (not LLM-based) so that pipeline transitions are predictable, reproducible, and halt cleanly on errors.

---

## 2. Pipeline Flow

Each pipeline run follows a supervisor-driven loop. Agents execute sequentially and return control to the Supervisor, which determines the next step.

![Pipeline Flow](docs/images/pipeline_flow.png)

### Agent Execution Order

| Step | Agent | Type | Purpose |
|------|-------|------|---------|
| 1 | **Supervisor** | Deterministic | Route to next agent based on state; halt to `error` on upstream failure |
| 2 | **QMS Extraction** | Deterministic | Fetch change control from mock Veeva Vault API |
| 3 | **Regulatory Assessment** | Hybrid | SUPAC-IR / SUPAC-SS / 21 CFR 314.70 / EMA rules + LLM structured narrative |
| 4 | **Dossier Structuring** | LLM-Powered | Draft M4Q(R2) Step 2 draft Module 2.3 + Module 3 structured content |
| 5 | **PV E2B(R3)** | Deterministic | Build illustrative E2B(R3)-inspired HL7 v3 XML *(only if adverse event detected)* |
| 6 | **Critic** | Deterministic | Validate all outputs; targeted retries (max 2x, then escalates to `error`) |

---

## 3. Data Flow

Shows how a QMS change control is transformed through classification, AI analysis, and document generation into structured outputs.

![Data Flow](docs/images/data_flow_sequence.png)

### Input → Output Mapping

| Input | Processing | Output |
|-------|-----------|--------|
| Change Control (QMS) | Deterministic SUPAC / 21 CFR 314.70 / EMA rules | Classification: Guidance, Level, Filing Type, Variation |
| Change context + classification | LLM (Groq `openai/gpt-oss-120b`, JSON schema) | Gap analysis + regulatory strategy |
| Assessment + change data | LLM (Groq `openai/gpt-oss-120b`, JSON schema) | eCTD Module 2.3 + Module 3 DMCS sections |
| Adverse event data (if present) | Deterministic XML builder | Illustrative E2B(R3)-inspired HL7 v3 XML |
| All agent actions | Automatic in-memory logging | ALCOA+ demo audit trail with citations |

---

## 4. Technology Stack

| Layer | Technology | Rationale |
|-------|-----------|-----------|
| **Orchestration** | LangGraph `0.2+` / `1.x` (`StateGraph`) | Conditional routing, checkpointing, human-in-the-loop |
| **LLM** | Groq `openai/gpt-oss-120b` | Fast inference with JSON schema structured output |
| **Classification** | Custom rules engine (JSON) | Deterministic, reproducible rules |
| **XML Generation** | Python `xml.etree.ElementTree` | Standard library, zero extra dependencies |
| **API** | FastAPI + Jinja2 | Async HTTP `202` trigger, auto-docs, server-side templates |
| **Real-time** | WebSocket | Live pipeline event streaming |
| **Data Models** | Pydantic v2 | Runtime validation and serialization |
| **Deployment** | Docker + Compose | Non-root container, healthcheck, read-only data mount |

---

## 5. Prototype Compliance Scope

| Principle | Current Prototype Implementation |
|-----------|----------------------------------|
| **ALCOA+ Audit Trail** | All 9 attributes represented in an **in-memory** demo trail (not enduring GxP storage) |
| **Deterministic Classification** | SUPAC-IR, SUPAC-SS, 21 CFR 314.70, and EMA rules are JSON-based; MR products route to 21 CFR 314.70 |
| **Human-in-the-Loop** | Pipeline stops at `review` status; requires explicit review action |
| **21 CFR Part 11** | **Simulated** sign-off only — not validated, no authenticated e-signature binding |
| **E2B(R3) XML** | **Illustrative E2B(R3)-inspired** XML subset — not gateway XSD-validated |
| **ICH M4Q(R2)** | Follows the **M4Q(R2) Step 2 draft** DMCS structure |
| **Reflection Loop** | Critic validates all outputs; targeted retry routing capped at 2 retries before escalating to `error` |

---

## 6. Directory Structure

```
ARIVO/
├── arivo/
│   ├── agents/           # LangGraph agent nodes + shared LLM factory
│   ├── api/              # FastAPI server + WebSocket manager
│   ├── data/             # Mock fixtures & rules
│   ├── models/           # Pydantic schemas
│   └── tools/            # Business logic
├── frontend/
│   ├── templates/        # Jinja2 HTML pages
│   └── static/           # CSS + JS
├── tests/                # smoke_test.py + test_arivo.py
├── docs/images/          # Architecture diagrams
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
└── requirements.txt
```
