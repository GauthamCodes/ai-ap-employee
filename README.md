# AI AP Employee — Prototype

A multi-agent system for autonomous Accounts Payable processing.
Built for the Senitac hiring challenge.

## Architecture

```
Invoice (raw text)
       │
       ▼
┌─────────────────────────────────────────────────────┐
│                  LangGraph Supervisor               │
│                                                     │
│  [Ingestion] → [Validation] → [Matching]            │
│                                    │                │
│                              ┌─────┴──────┐         │
│                           Happy       Exception     │
│                              │                      │
│                         [Approval]                  │
│                              │                      │
│                         [Accounting]                │
│                              │                      │
│                          [Payment]                  │
└─────────────────────────────────────────────────────┘
       │
       ▼
  Final State (COMPLETE / QUARANTINED / FAILED)
  + Full Audit Log
```

## Quick Start

### 1. Install dependencies

```bash
cd ap_agent
pip install -r requirements.txt
```

### 2. Set up environment

```bash
cp .env.example .env
# No API key needed for the mock demo
# Add OPENAI_API_KEY if you want real LLM extraction
```

### 3. Run the demo (all 6 scenarios)

```bash
python demo/run_demo.py
```

### 4. Run tests

```bash
pytest tests/ -v
```

### 5. Start the REST API

```bash
uvicorn main:app --reload
```

Then open **http://localhost:8000/docs** for the interactive API explorer.

---

## Scenarios Covered

| # | Scenario | Expected Outcome |
|---|----------|-----------------|
| 1 | Happy path — matched invoice | `COMPLETE` — fully autonomous |
| 2 | Duplicate invoice | `VALIDATION_FAILED` — human review |
| 3 | Missing PO | `MATCHING_FAILED` — team notified |
| 4 | 3-way match mismatch | `MATCHING_FAILED` — procurement alerted |
| 5 | Vendor bank change | `QUARANTINED` — fraud alert |
| 6 | Invalid VAT number | Flagged `VAT_INVALID` |

---

## Project Structure

```
ap_agent/
├── main.py                  # FastAPI app
├── requirements.txt
├── .env.example
├── agents/
│   ├── supervisor.py        # LangGraph state machine
│   ├── ingestion.py         # Extract invoice data
│   ├── validation.py        # Duplicate/VAT/bank checks
│   ├── matching.py          # PO matching (2-way & 3-way)
│   ├── approval.py          # Approval routing
│   └── accounting.py        # Journal entry + payment
├── schemas/
│   └── state.py             # InvoiceState + all data models
├── tools/
│   └── connectors.py        # Mock external integrations
├── demo/
│   └── run_demo.py          # CLI demo runner
└── tests/
    └── test_scenarios.py    # Pytest test suite
```

---

## Switching to Real LLM

In `agents/ingestion.py`, set:
```python
USE_REAL_LLM = True
```

Then add your key to `.env`:
```
OPENAI_API_KEY=sk-...
```

## Production Swap-Outs

| Component | Demo (Mock) | Production |
|-----------|-------------|------------|
| LLM extraction | Regex parser | GPT-4o via LangChain |
| Vendor DB | In-memory dict | PostgreSQL query |
| Slack | `print()` | Slack Webhooks API |
| Email | `print()` | SendGrid |
| Xero | `print()` | Xero REST API |
| Payment | `print()` | BACS file / banking API |
| Storage | In-memory dict | PostgreSQL + pgvector |

---

## License

MIT. See [LICENSE](LICENSE).
