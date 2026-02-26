"""
agents/accounting.py
--------------------
Accounting Agent: creates the journal entry in the ERP (Xero/QuickBooks).
Payment Agent:    schedules the BACS payment after all gates pass.

These are the two most "consequential" agents — their actions move real money.
That's why they only run after approval is confirmed and all flags are clear.
"""

from schemas.state import InvoiceState, InvoiceStatus, AuditEntry
from tools.connectors import create_journal_entry, schedule_payment, send_email
from rich.console import Console

console = Console()

# Three approval gates that must ALL pass before payment is scheduled
def _all_gates_pass(state: InvoiceState) -> tuple[bool, str]:
    """
    Returns (True, "") if all gates pass, or (False, reason) if any fail.
    Gate 1: Business approval
    Gate 2: No active fraud flags
    Gate 3: No compliance flags
    """
    # Gate 1: business approval
    if state.approval_status != "APPROVED":
        return False, "Business approval gate: not yet approved."

    # Gate 2: fraud flags
    fraud_flags = {"BANK_CHANGE_DETECTED", "DUPLICATE_SUSPECTED"}
    active_fraud = fraud_flags.intersection(set(state.flags))
    if active_fraud:
        return False, f"Fraud gate: active flags {active_fraud}."

    # Gate 3: compliance flags
    compliance_flags = {"VAT_INVALID"}
    active_compliance = compliance_flags.intersection(set(state.flags))
    if active_compliance:
        return False, f"Compliance gate: active flags {active_compliance}."

    return True, ""


def accounting_agent(state: InvoiceState) -> dict:
    """
    LangGraph node: Accounting Agent.
    Creates the GL journal entry in Xero/QuickBooks.
    """
    console.print("\n[bold cyan]🔄 ACCOUNTING AGENT[/bold cyan]")

    # Determine GL code (in production, looked up from vendor profile / line items)
    gl_code = "5000"  # Default: cost of goods / expenses

    result = create_journal_entry(
        invoice_id=state.invoice_id,
        vendor_id=state.vendor_id or "unknown",
        amount=state.total_amount,
        vat_amount=state.vat_amount,
        gl_code=gl_code,
    )

    if result["success"]:
        console.print(f"  ✅ Journal entry created: {result['journal_entry_id']}")
        return {
            "status": InvoiceStatus.POSTED,
            "current_agent": "payment_agent",
            "audit_log": [AuditEntry(
                agent="accounting_agent", action="CREATE_JOURNAL_ENTRY",
                reasoning=(
                    f"Journal entry {result['journal_entry_id']} created for invoice "
                    f"{state.invoice_number}. GL code: {gl_code}. "
                    f"Amount: £{state.total_amount:.2f} (VAT: £{state.vat_amount:.2f})."
                ),
                success=True
            )],
        }
    else:
        return {
            "status": InvoiceStatus.QUARANTINED,
            "requires_human": True,
            "human_action_required": "Failed to create journal entry in ERP. Check ERP connection.",
            "audit_log": [AuditEntry(
                agent="accounting_agent", action="CREATE_JOURNAL_ENTRY",
                reasoning="Failed to create journal entry — ERP error.",
                success=False
            )],
        }


def payment_agent(state: InvoiceState) -> dict:
    """
    LangGraph node: Payment Agent.
    Schedules the BACS payment — only after all three approval gates pass.
    """
    console.print("\n[bold cyan]🔄 PAYMENT AGENT[/bold cyan]")

    # ── Safety: check all gates before touching payment ───────────────────
    gates_pass, reason = _all_gates_pass(state)
    if not gates_pass:
        console.print(f"  🔴 Payment blocked: {reason}")
        return {
            "status": InvoiceStatus.QUARANTINED,
            "requires_human": True,
            "human_action_required": f"Payment blocked. Reason: {reason}",
            "audit_log": [AuditEntry(
                agent="payment_agent", action="PAYMENT_GATE_CHECK",
                reasoning=f"Payment gates failed: {reason}",
                success=False
            )],
        }

    # ── Get vendor bank details ───────────────────────────────────────────
    # Use invoice bank details if present (already verified at this point)
    # Otherwise fall back to stored vendor details
    bank = state.vendor_bank_details
    if not bank or not bank.sort_code:
        # In production: fetch from vendors table
        from tools.connectors import lookup_vendor
        vendor_info = lookup_vendor(state.vendor_name)
        stored_bank = vendor_info.get("bank", {})
        sort_code = stored_bank.get("sort_code", "00-00-00")
        account_number = stored_bank.get("account_number", "00000000")
    else:
        sort_code = bank.sort_code
        account_number = bank.account_number

    result = schedule_payment(
        vendor_id=state.vendor_id or "unknown",
        amount=state.total_amount,
        due_date=state.due_date or "30 days",
        sort_code=sort_code,
        account_number=account_number,
    )

    if result["success"]:
        console.print(f"  ✅ Payment scheduled: {result['payment_reference']}")

        # Notify vendor
        send_email(
            to=f"accounts@{state.vendor_name.lower().replace(' ', '')}.com",
            subject=f"Payment scheduled for invoice {state.invoice_number}",
            body=(
                f"Dear {state.vendor_name},\n\n"
                f"We have scheduled payment of £{state.total_amount:.2f} "
                f"for invoice {state.invoice_number}.\n"
                f"Payment reference: {result['payment_reference']}\n"
                f"Expected payment date: {state.due_date}\n\n"
                f"Thank you."
            )
        )

        return {
            "status": InvoiceStatus.COMPLETE,
            "current_agent": "end",
            "audit_log": [AuditEntry(
                agent="payment_agent", action="SCHEDULE_PAYMENT",
                reasoning=(
                    f"All 3 approval gates passed. Payment {result['payment_reference']} "
                    f"scheduled for £{state.total_amount:.2f} due {state.due_date}. "
                    f"Vendor notified via email."
                ),
                success=True
            )],
        }
    else:
        return {
            "status": InvoiceStatus.QUARANTINED,
            "requires_human": True,
            "human_action_required": "Payment scheduling failed. Check banking integration.",
            "audit_log": [AuditEntry(
                agent="payment_agent", action="SCHEDULE_PAYMENT",
                reasoning="Failed to schedule payment — banking API error.",
                success=False
            )],
        }
