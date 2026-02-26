"""
main.py
-------
FastAPI application for the AI AP Employee.

Endpoints:
  POST /invoices/process   - Submit raw invoice text for processing
  GET  /invoices/{id}      - Get invoice status and audit log
  GET  /invoices           - List all processed invoices
  GET  /health             - Health check

Run with: uvicorn main:app --reload
Then visit: http://localhost:8000/docs  (interactive API docs)
"""

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional, List
import uuid

from agents.supervisor import run_invoice
from schemas.state import InvoiceState, InvoiceStatus

app = FastAPI(
    title="AI AP Employee",
    description=(
        "Multi-agent system for autonomous Accounts Payable processing. "
        "Submit invoices as raw text and the system handles the rest."
    ),
    version="0.1.0",
)

# ── In-memory store (replace with PostgreSQL in production) ───────────────────
# Maps invoice_id → final InvoiceState
invoice_store: dict[str, InvoiceState] = {}


# ── Request / Response models ─────────────────────────────────────────────────

class ProcessInvoiceRequest(BaseModel):
    raw_text: str
    tenant_id: str = "demo-tenant"

    class Config:
        json_schema_extra = {
            "example": {
                "raw_text": (
                    "From: Acme Supplies Ltd\n"
                    "Invoice #INV-2024-001\n"
                    "PO# PO-2024-001\n"
                    "Date: 2024-11-01\n"
                    "VAT No: GB123456789\n"
                    "Sort Code: 20-00-00\n"
                    "Account Number: 12345678\n\n"
                    "Office supplies x10 @ £25.00 = £250.00\n"
                    "VAT (20%): £50.00\n"
                    "Total: £300.00"
                ),
                "tenant_id": "demo-tenant"
            }
        }


class InvoiceSummary(BaseModel):
    invoice_id: str
    invoice_number: str
    vendor_name: str
    total_amount: float
    status: str
    flags: List[str]
    requires_human: bool
    human_action_required: Optional[str]
    audit_entry_count: int


class InvoiceDetail(InvoiceSummary):
    tenant_id: str
    due_date: Optional[str]
    po_number: Optional[str]
    match_type: Optional[str]
    approval_status: Optional[str]
    audit_log: list


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


@app.post("/invoices/process", response_model=InvoiceSummary, status_code=201)
def process_invoice(request: ProcessInvoiceRequest):
    """
    Submit an invoice for processing.
    
    The system will run it through all agents (ingestion → validation →
    matching → approval → accounting → payment) and return the final status.
    
    The full audit log is available via GET /invoices/{id}.
    """
    if not request.raw_text.strip():
        raise HTTPException(status_code=400, detail="raw_text cannot be empty")

    # Run the full agent pipeline
    final_state = run_invoice(
        raw_text=request.raw_text,
        tenant_id=request.tenant_id
    )

    # Store result
    invoice_store[final_state.invoice_id] = final_state

    return InvoiceSummary(
        invoice_id=final_state.invoice_id,
        invoice_number=final_state.invoice_number,
        vendor_name=final_state.vendor_name,
        total_amount=final_state.total_amount,
        status=final_state.status,
        flags=final_state.flags,
        requires_human=final_state.requires_human,
        human_action_required=final_state.human_action_required,
        audit_entry_count=len(final_state.audit_log),
    )


@app.get("/invoices", response_model=List[InvoiceSummary])
def list_invoices():
    """List all invoices processed in this session."""
    return [
        InvoiceSummary(
            invoice_id=s.invoice_id,
            invoice_number=s.invoice_number,
            vendor_name=s.vendor_name,
            total_amount=s.total_amount,
            status=s.status,
            flags=s.flags,
            requires_human=s.requires_human,
            human_action_required=s.human_action_required,
            audit_entry_count=len(s.audit_log),
        )
        for s in invoice_store.values()
    ]


@app.get("/invoices/{invoice_id}", response_model=InvoiceDetail)
def get_invoice(invoice_id: str):
    """Get full details and audit trail for a specific invoice."""
    state = invoice_store.get(invoice_id)
    if not state:
        raise HTTPException(status_code=404, detail=f"Invoice {invoice_id} not found")

    return InvoiceDetail(
        invoice_id=state.invoice_id,
        invoice_number=state.invoice_number,
        vendor_name=state.vendor_name,
        total_amount=state.total_amount,
        status=state.status,
        flags=state.flags,
        requires_human=state.requires_human,
        human_action_required=state.human_action_required,
        audit_entry_count=len(state.audit_log),
        tenant_id=state.tenant_id,
        due_date=state.due_date,
        po_number=state.po_number,
        match_type=state.match_type,
        approval_status=state.approval_status,
        audit_log=[entry.model_dump() for entry in state.audit_log],
    )
