"""
agents/matching.py
------------------
The Matching Agent checks whether the invoice can be matched to a Purchase Order.

Two match types:
  - 2-way match: Invoice vs PO (amounts match?)
  - 3-way match: Invoice vs PO vs Goods Receipt (was it actually delivered?)

If there's no PO number on the invoice, it routes to an exception workflow
rather than failing outright — the PO might have been forgotten or waived.
"""

from schemas.state import InvoiceState, InvoiceStatus, AuditEntry
from tools.connectors import lookup_purchase_order, calculate_match_variance, send_slack_message
from rich.console import Console

console = Console()

# Variance tolerance: invoices within this % of PO value are auto-matched.
# Configurable per tenant in production.
MATCH_TOLERANCE_PCT = 2.0

# Mock goods receipts: PO-ID → quantity received
MOCK_GOODS_RECEIPTS = {
    "po-001": {"quantity_received": 10, "receipt_date": "2024-11-15", "value_received": 250.0},
    "po-002": {"quantity_received": 3,  "receipt_date": "2024-11-20", "value_received": 1200.0},  # Only 3 of 5 delivered = £1200
}


def matching_agent(state: InvoiceState) -> dict:
    """
    LangGraph node: Matching Agent.
    """
    console.print("\n[bold cyan]🔄 MATCHING AGENT[/bold cyan]")

    updates: dict = {}
    new_flags = list(state.flags)
    audit_entries: list = []

    # ── Case 1: No PO number on invoice ──────────────────────────────────
    if not state.po_number:
        console.print("  ⚠️  No PO number on invoice — routing to exception workflow")
        new_flags.append("MISSING_PO")

        # Request clarification from the person who likely raised this purchase
        send_slack_message(
            "#ap-exceptions",
            f"Invoice {state.invoice_number} from {state.vendor_name} (£{state.total_amount:.2f}) "
            f"has no PO number. Please confirm this purchase and provide or waive the PO. "
            f"SLA: 48 hours."
        )

        audit_entries.append(AuditEntry(
            agent="matching_agent", action="PO_LOOKUP",
            reasoning=(
                f"No PO number found on invoice {state.invoice_number}. "
                f"Notified #ap-exceptions channel. Awaiting PO confirmation or waiver. "
                f"Invoice will not be paid without PO resolution."
            ),
            success=False
        ))

        return {
            "flags": new_flags,
            "status": InvoiceStatus.MATCHING_FAILED,
            "requires_human": True,
            "human_action_required": (
                f"Invoice {state.invoice_number} has no PO number. "
                f"Team notified via Slack. Provide PO number or formally waive it."
            ),
            "current_agent": "end",
            "audit_log": audit_entries,
        }

    # ── Case 2: PO number present — look it up ────────────────────────────
    po = lookup_purchase_order(state.po_number)

    if not po["found"]:
        console.print(f"  ⚠️  PO {state.po_number} not found in system")
        new_flags.append("MISSING_PO")
        audit_entries.append(AuditEntry(
            agent="matching_agent", action="PO_LOOKUP",
            reasoning=f"PO number '{state.po_number}' referenced on invoice was not found in the database.",
            success=False
        ))
        return {
            "flags": new_flags,
            "status": InvoiceStatus.MATCHING_FAILED,
            "requires_human": True,
            "human_action_required": f"PO {state.po_number} not found. May be a typo or missing PO.",
            "current_agent": "end",
            "audit_log": audit_entries,
        }

    # ── 2-Way Match: Invoice subtotal (ex-VAT) vs PO total ───────────────
    # We compare ex-VAT amounts because POs are typically raised ex-VAT.
    po_total = po["total_value"]
    invoice_ex_vat = state.subtotal if state.subtotal > 0 else state.total_amount
    variance_pct = calculate_match_variance(invoice_ex_vat, po_total)

    console.print(f"  📊 Invoice (ex-VAT): £{invoice_ex_vat:.2f} | PO: £{po_total:.2f} | Variance: {variance_pct:.1f}%")

    updates["po_id"] = po["po_id"]
    updates["match_variance_pct"] = round(variance_pct, 2)

    if variance_pct > MATCH_TOLERANCE_PCT:
        # High variance — flag for human
        new_flags.append("MATCH_MISMATCH")
        console.print(f"  ⚠️  Variance {variance_pct:.1f}% exceeds tolerance {MATCH_TOLERANCE_PCT}%")

        audit_entries.append(AuditEntry(
            agent="matching_agent", action="TWO_WAY_MATCH",
            reasoning=(
                f"Invoice total £{state.total_amount:.2f} differs from PO total £{po_total:.2f} "
                f"by {variance_pct:.1f}%, exceeding tolerance of {MATCH_TOLERANCE_PCT}%. "
                f"This requires Procurement team review."
            ),
            success=False
        ))

        send_slack_message(
            "#procurement",
            f"⚠️ Match mismatch on invoice {state.invoice_number} from {state.vendor_name}. "
            f"Invoice: £{state.total_amount:.2f} | PO {state.po_number}: £{po_total:.2f} | "
            f"Variance: {variance_pct:.1f}%. Please review."
        )

        updates.update({
            "flags": new_flags,
            "match_type": "2-way",
            "status": InvoiceStatus.MATCHING_FAILED,
            "requires_human": True,
            "human_action_required": (
                f"Invoice/PO amount mismatch ({variance_pct:.1f}% variance). "
                f"Procurement team notified. May need to raise a credit note or dispute."
            ),
            "current_agent": "end",
            "audit_log": audit_entries,
        })
        return updates

    # ── 3-Way Match: Check Goods Receipt ─────────────────────────────────
    receipt = MOCK_GOODS_RECEIPTS.get(po["po_id"])

    if receipt:
        # Amount-based 3-way match: invoice ex-VAT should not exceed value received
        receipt_value = receipt.get("value_received")
        if receipt_value and invoice_ex_vat > receipt_value * (1 + MATCH_TOLERANCE_PCT / 100):
            shortfall = invoice_ex_vat - receipt_value
            console.print(f"  ⚠️  3-way mismatch: invoiced £{invoice_ex_vat:.2f} but only £{receipt_value:.2f} received")
            new_flags.append("MATCH_MISMATCH")

            audit_entries.append(AuditEntry(
                agent="matching_agent", action="THREE_WAY_MATCH",
                reasoning=(
                    f"3-way match failed. Invoice claims £{invoice_ex_vat:.2f} (ex-VAT) but "
                    f"goods receipt shows only £{receipt_value:.2f} of goods delivered. "
                    f"Shortfall: £{shortfall:.2f}. Invoice exceeds what was received."
                ),
                success=False
            ))

            updates.update({
                "flags": new_flags,
                "match_type": "3-way",
                "status": InvoiceStatus.MATCHING_FAILED,
                "requires_human": True,
                "human_action_required": (
                    f"3-way match failed: invoice is £{invoice_ex_vat:.2f} but goods receipt "
                    f"shows only £{receipt_value:.2f} delivered. Shortfall of £{shortfall:.2f}. "
                    f"Procurement team notified."
                ),
                "current_agent": "end",
                "audit_log": audit_entries,
            })
            return updates

        # 3-way match passed
        updates["match_type"] = "3-way"
        audit_entries.append(AuditEntry(
            agent="matching_agent", action="THREE_WAY_MATCH",
            reasoning=(
                f"3-way match passed. Invoice, PO {state.po_number}, and goods receipt all align. "
                f"Variance within {MATCH_TOLERANCE_PCT}% tolerance."
            ),
            success=True
        ))
        console.print(f"  ✅ 3-way match PASSED")
    else:
        # No goods receipt found — do 2-way match only
        updates["match_type"] = "2-way"
        audit_entries.append(AuditEntry(
            agent="matching_agent", action="TWO_WAY_MATCH",
            reasoning=(
                f"2-way match passed. Invoice total £{state.total_amount:.2f} matches "
                f"PO {state.po_number} total £{po_total:.2f} within {MATCH_TOLERANCE_PCT}% tolerance. "
                f"No goods receipt found for 3-way check."
            ),
            success=True
        ))
        console.print(f"  ✅ 2-way match PASSED (no goods receipt to check)")

    updates.update({
        "flags": new_flags,
        "status": InvoiceStatus.MATCHED,
        "current_agent": "approval_agent",
        "audit_log": audit_entries,
    })
    return updates
