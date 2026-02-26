"""
schemas/state.py
----------------
Defines the Invoice state object that flows through the LangGraph pipeline.
Think of this as a "file" that each agent picks up, does their work on, and
passes to the next agent. Every field is optional so agents only fill in
what they know.
"""

from __future__ import annotations
from typing import Optional, List, Annotated
from enum import Enum
from datetime import date, datetime
from pydantic import BaseModel, Field
import operator


# ── Invoice Status ────────────────────────────────────────────────────────────

class InvoiceStatus(str, Enum):
    """
    Every invoice moves through these states in order.
    If something goes wrong, it lands in one of the *_FAILED or QUARANTINED states.
    """
    INGESTED           = "INGESTED"
    VALIDATION_FAILED  = "VALIDATION_FAILED"
    VALIDATED          = "VALIDATED"
    MATCHING_FAILED    = "MATCHING_FAILED"
    MATCHED            = "MATCHED"
    PENDING_APPROVAL   = "PENDING_APPROVAL"
    APPROVED           = "APPROVED"
    REJECTED           = "REJECTED"
    POSTED             = "POSTED"
    PAYMENT_SCHEDULED  = "PAYMENT_SCHEDULED"
    COMPLETE           = "COMPLETE"
    QUARANTINED        = "QUARANTINED"


# ── Sub-models ────────────────────────────────────────────────────────────────

class LineItem(BaseModel):
    description: str
    quantity: float
    unit_price: float
    line_total: float
    vat_rate: float = 20.0   # UK standard VAT
    vat_amount: float = 0.0
    gl_code: Optional[str] = None


class VendorBankDetails(BaseModel):
    sort_code: Optional[str] = None
    account_number: Optional[str] = None
    iban: Optional[str] = None


class AuditEntry(BaseModel):
    """One entry in the audit trail — what happened, why, and when."""
    agent: str
    action: str
    reasoning: str
    success: bool
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat())
    error: Optional[str] = None


# ── The Main State Object ─────────────────────────────────────────────────────

class InvoiceState(BaseModel):
    """
    This is the central object that travels through the entire agent pipeline.
    LangGraph passes this from node to node.

    The 'audit_log' field uses Annotated[list, operator.add] which tells
    LangGraph to APPEND entries rather than replace the whole list — so
    each agent can add its own audit entries without losing previous ones.
    """

    # ── Invoice data (filled by Ingestion Agent) ──────────────────────────
    invoice_id: str = ""
    tenant_id: str = "demo-tenant"
    invoice_number: str = ""
    vendor_name: str = ""
    vendor_id: Optional[str] = None
    invoice_date: Optional[str] = None
    due_date: Optional[str] = None
    currency: str = "GBP"
    subtotal: float = 0.0
    vat_amount: float = 0.0
    total_amount: float = 0.0
    line_items: List[LineItem] = Field(default_factory=list)
    raw_text: str = ""              # The raw text from the PDF/email

    # ── Vendor info (filled by Validation Agent) ──────────────────────────
    vendor_vat_number: Optional[str] = None
    vendor_bank_details: Optional[VendorBankDetails] = None
    bank_details_changed: bool = False  # True if bank details differ from stored record

    # ── PO Matching (filled by Matching Agent) ────────────────────────────
    po_number: Optional[str] = None
    po_id: Optional[str] = None
    match_type: Optional[str] = None       # "2-way" | "3-way" | "waived"
    match_variance_pct: Optional[float] = None

    # ── Flags (any agent can set these) ──────────────────────────────────
    flags: List[str] = Field(default_factory=list)
    # Possible flags:
    #   DUPLICATE_SUSPECTED, MISSING_PO, MATCH_MISMATCH,
    #   BANK_CHANGE_DETECTED, VAT_INVALID, SLA_BREACH_RISK

    # ── Workflow state ────────────────────────────────────────────────────
    status: InvoiceStatus = InvoiceStatus.INGESTED
    current_agent: str = "supervisor"
    retry_count: int = 0
    requires_human: bool = False
    human_action_required: Optional[str] = None  # plain-English description

    # ── Approval ──────────────────────────────────────────────────────────
    approval_requested_from: Optional[str] = None
    approval_status: Optional[str] = None   # PENDING | APPROVED | REJECTED

    # ── Audit log (append-only, every agent adds entries) ─────────────────
    # The Annotated type with operator.add tells LangGraph to merge lists
    audit_log: Annotated[List[AuditEntry], operator.add] = Field(default_factory=list)

    class Config:
        use_enum_values = True
