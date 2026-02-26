"""
tools/connectors.py
-------------------
These are the "tools" the agents can call to interact with the outside world.
In the demo, every external service is MOCKED — no real API keys needed.
In production, you'd swap the mock implementations for real ones.

Each tool is a plain Python function. LangGraph agents call them directly.
"""

import random
from datetime import datetime, timedelta
from typing import Optional
from rich.console import Console

console = Console()


# ── Mock Vendor Database ──────────────────────────────────────────────────────
# In production this would be a real PostgreSQL query.

MOCK_VENDORS = {
    "Acme Supplies Ltd": {
        "vendor_id": "v-001",
        "vat_number": "GB123456789",
        "status": "ACTIVE",
        "bank": {"sort_code": "20-00-00", "account_number": "12345678"},
        "payment_terms": 30,
    },
    "TechParts Co": {
        "vendor_id": "v-002",
        "vat_number": "GB987654321",
        "status": "ACTIVE",
        "bank": {"sort_code": "40-47-84", "account_number": "87654321"},
        "payment_terms": 14,
    },
    "Unknown Vendor": {
        "vendor_id": None,
        "status": "NOT_FOUND",
    }
}

MOCK_PO_DATABASE = {
    "PO-2024-001": {
        "po_id": "po-001",
        "vendor_id": "v-001",
        "line_items": [{"description": "Office supplies", "quantity": 10, "unit_price": 25.0}],
        "total_value": 250.0,
        "status": "OPEN",
    },
    "PO-2024-002": {
        "po_id": "po-002",
        "vendor_id": "v-002",
        "line_items": [{"description": "Server components", "quantity": 5, "unit_price": 400.0}],
        "total_value": 2000.0,
        "status": "OPEN",
    },
}

# Invoices already processed (for duplicate detection)
PROCESSED_INVOICES: dict = {}


# ── Vendor Tools ──────────────────────────────────────────────────────────────

def lookup_vendor(vendor_name: str) -> dict:
    """
    Look up a vendor by name. Returns vendor info or NOT_FOUND.
    Production: SELECT * FROM vendors WHERE name ILIKE %vendor_name% AND tenant_id = ...
    """
    result = MOCK_VENDORS.get(vendor_name, {"status": "NOT_FOUND", "vendor_id": None})
    console.print(f"  [dim]🔍 Vendor lookup: '{vendor_name}' → {result['status']}[/dim]")
    return result


def validate_vat_number(vat_number: str) -> dict:
    """
    Validate a UK VAT number against HMRC API.
    Production: GET https://api.service.hmrc.gov.uk/organisations/vat/check-vat-number/lookup/{vatNumber}
    """
    # Mock: GB numbers starting with GB1 are valid
    is_valid = vat_number.startswith("GB") and len(vat_number) == 11
    console.print(f"  [dim]🏛️  HMRC VAT check: '{vat_number}' → {'VALID' if is_valid else 'INVALID'}[/dim]")
    return {"valid": is_valid, "vat_number": vat_number}


def check_duplicate(invoice_number: str, vendor_id: str, total_amount: float) -> dict:
    """
    Check if this invoice has been processed before.
    Uses a fingerprint of (vendor_id, invoice_number).
    Production: SELECT * FROM invoices WHERE vendor_id = ... AND invoice_number = ...
    """
    key = f"{vendor_id}:{invoice_number}"
    existing = PROCESSED_INVOICES.get(key)
    if existing:
        console.print(f"  [dim]⚠️  Duplicate found: key={key}[/dim]")
        return {"is_duplicate": True, "existing_invoice": existing}
    console.print(f"  [dim]✅ No duplicate found for key={key}[/dim]")
    return {"is_duplicate": False}


def register_invoice(invoice_number: str, vendor_id: str, invoice_id: str):
    """Mark an invoice as processed to prevent future duplicates."""
    key = f"{vendor_id}:{invoice_number}"
    PROCESSED_INVOICES[key] = {"invoice_id": invoice_id, "processed_at": datetime.utcnow().isoformat()}


# ── PO Matching Tools ─────────────────────────────────────────────────────────

def lookup_purchase_order(po_number: str) -> dict:
    """
    Find a PO by number.
    Production: SELECT * FROM purchase_orders WHERE po_number = ... AND tenant_id = ...
    """
    po = MOCK_PO_DATABASE.get(po_number)
    if po:
        console.print(f"  [dim]📋 PO found: {po_number}[/dim]")
        return {"found": True, **po}
    console.print(f"  [dim]❌ PO not found: {po_number}[/dim]")
    return {"found": False}


def calculate_match_variance(invoice_total: float, po_total: float) -> float:
    """Returns the percentage variance between invoice total and PO total."""
    if po_total == 0:
        return 100.0
    return abs(invoice_total - po_total) / po_total * 100


# ── Notification Tools ────────────────────────────────────────────────────────

def send_slack_message(channel: str, message: str) -> dict:
    """
    Send a Slack message.
    Production: POST https://slack.com/api/chat.postMessage
    """
    console.print(f"  [dim]💬 Slack → #{channel}: {message[:80]}...[/dim]" if len(message) > 80 else f"  [dim]💬 Slack → #{channel}: {message}[/dim]")
    return {"sent": True, "channel": channel}


def send_email(to: str, subject: str, body: str) -> dict:
    """
    Send an email.
    Production: SendGrid / SMTP
    """
    console.print(f"  [dim]📧 Email → {to}: {subject}[/dim]")
    return {"sent": True, "to": to, "subject": subject}


def request_approval(approver_email: str, invoice_id: str, invoice_summary: str, sla_hours: int = 48) -> dict:
    """
    Send an approval request and return a pending approval record.
    Production: INSERT INTO approval_requests ..., send email with approval link
    """
    deadline = (datetime.utcnow() + timedelta(hours=sla_hours)).isoformat()
    console.print(f"  [dim]👤 Approval requested from {approver_email}, SLA: {sla_hours}h[/dim]")
    return {
        "approval_id": f"apr-{random.randint(1000,9999)}",
        "approver": approver_email,
        "status": "PENDING",
        "sla_deadline": deadline,
    }


# ── Accounting Tools ──────────────────────────────────────────────────────────

def create_journal_entry(invoice_id: str, vendor_id: str, amount: float,
                          vat_amount: float, gl_code: str) -> dict:
    """
    Create a journal entry in the accounting system (Xero/QuickBooks).
    Production: POST https://api.xero.com/api.xro/2.0/ManualJournals
    """
    entry_id = f"je-{random.randint(10000,99999)}"
    console.print(f"  [dim]📒 Journal entry created: {entry_id} | GL: {gl_code} | Amount: £{amount:.2f}[/dim]")
    return {"success": True, "journal_entry_id": entry_id, "gl_code": gl_code}


def schedule_payment(vendor_id: str, amount: float, due_date: str,
                     sort_code: str, account_number: str) -> dict:
    """
    Schedule a BACS payment.
    Production: Create payment file / call banking API
    """
    payment_ref = f"PAY-{random.randint(100000,999999)}"
    console.print(f"  [dim]💳 Payment scheduled: {payment_ref} | £{amount:.2f} | Due: {due_date}[/dim]")
    return {"success": True, "payment_reference": payment_ref, "scheduled_date": due_date}
