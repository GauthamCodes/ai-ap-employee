"""
agents/validation.py
--------------------
The Validation Agent runs four checks:
  1. Vendor lookup (is this vendor in our system?)
  2. Duplicate detection (have we seen this invoice before?)
  3. VAT number validation (is the VAT number real?)
  4. Bank change detection (are bank details different from what we have on file?)

If any check fails, the invoice is flagged — but only a bank change causes
immediate QUARANTINE, because it's the highest fraud risk.
"""

from schemas.state import InvoiceState, InvoiceStatus, AuditEntry, VendorBankDetails
from tools.connectors import (
    lookup_vendor, check_duplicate, validate_vat_number,
    send_slack_message
)
from rich.console import Console

console = Console()


def validation_agent(state: InvoiceState) -> dict:
    """
    LangGraph node: Validation Agent.
    
    Runs all validation checks and either advances to VALIDATED
    or flags exceptions.
    """
    console.print("\n[bold cyan]🔄 VALIDATION AGENT[/bold cyan]")

    updates: dict = {}
    new_flags: list = list(state.flags)
    audit_entries: list = []
    validation_passed = True

    # ── Check 1: Vendor Lookup ────────────────────────────────────────────
    vendor_info = lookup_vendor(state.vendor_name)

    if vendor_info.get("status") == "NOT_FOUND":
        new_flags.append("UNKNOWN_VENDOR")
        validation_passed = False
        audit_entries.append(AuditEntry(
            agent="validation_agent", action="VENDOR_LOOKUP",
            reasoning=f"Vendor '{state.vendor_name}' not found in approved vendor list.",
            success=False
        ))
        console.print(f"  ⚠️  Unknown vendor: {state.vendor_name}")
    else:
        updates["vendor_id"] = vendor_info["vendor_id"]
        audit_entries.append(AuditEntry(
            agent="validation_agent", action="VENDOR_LOOKUP",
            reasoning=f"Vendor '{state.vendor_name}' found. ID: {vendor_info['vendor_id']}.",
            success=True
        ))
        console.print(f"  ✅ Vendor found: {vendor_info['vendor_id']}")

        # ── Check 4: Bank Change Detection ───────────────────────────────
        # Only runs if we found the vendor (we need stored bank details to compare)
        stored_bank = vendor_info.get("bank", {})
        invoice_bank = state.vendor_bank_details

        if invoice_bank and stored_bank:
            stored_sort   = stored_bank.get("sort_code", "")
            stored_acc    = stored_bank.get("account_number", "")
            invoice_sort  = invoice_bank.sort_code or ""
            invoice_acc   = invoice_bank.account_number or ""

            # Normalise: remove dashes/spaces for comparison
            def norm(s): return s.replace("-", "").replace(" ", "")

            if norm(invoice_sort) != norm(stored_sort) or norm(invoice_acc) != norm(stored_acc):
                console.print(f"  🚨 BANK CHANGE DETECTED!")
                console.print(f"     Stored:  sort={stored_sort} acc={stored_acc}")
                console.print(f"     Invoice: sort={invoice_sort} acc={invoice_acc}")
                new_flags.append("BANK_CHANGE_DETECTED")
                updates["bank_details_changed"] = True
                validation_passed = False

                # Alert immediately — this is a fraud risk
                send_slack_message(
                    "#ap-alerts",
                    f"🚨 FRAUD ALERT: Bank details changed for vendor '{state.vendor_name}' "
                    f"on invoice {state.invoice_number}. Invoice QUARANTINED. "
                    f"Manual verification required before payment."
                )
                audit_entries.append(AuditEntry(
                    agent="validation_agent", action="BANK_CHANGE_DETECTION",
                    reasoning=(
                        f"Invoice contains bank details (sort={invoice_sort}, acc={invoice_acc}) "
                        f"that differ from stored record (sort={stored_sort}, acc={stored_acc}). "
                        f"This is a known fraud vector. Invoice quarantined. "
                        f"AP Manager and CFO alerted via Slack."
                    ),
                    success=False
                ))

    # ── Check 2: Duplicate Detection ─────────────────────────────────────
    vendor_id = updates.get("vendor_id") or state.vendor_id or "unknown"
    dup_result = check_duplicate(state.invoice_number, vendor_id, state.total_amount)

    if dup_result["is_duplicate"]:
        new_flags.append("DUPLICATE_SUSPECTED")
        validation_passed = False
        audit_entries.append(AuditEntry(
            agent="validation_agent", action="DUPLICATE_CHECK",
            reasoning=(
                f"Duplicate detected. Invoice {state.invoice_number} from vendor {vendor_id} "
                f"was already processed. Existing record: {dup_result.get('existing_invoice')}."
            ),
            success=False
        ))
        console.print(f"  ⚠️  Duplicate invoice detected!")
    else:
        audit_entries.append(AuditEntry(
            agent="validation_agent", action="DUPLICATE_CHECK",
            reasoning=f"No duplicate found for invoice {state.invoice_number}.",
            success=True
        ))

    # ── Check 3: VAT Validation ───────────────────────────────────────────
    if state.vendor_vat_number:
        vat_result = validate_vat_number(state.vendor_vat_number)
        if not vat_result["valid"]:
            new_flags.append("VAT_INVALID")
            # VAT failure is a warning, not a blocker (escalate, don't stop)
            audit_entries.append(AuditEntry(
                agent="validation_agent", action="VAT_VALIDATION",
                reasoning=f"VAT number '{state.vendor_vat_number}' failed HMRC validation.",
                success=False
            ))
            console.print(f"  ⚠️  VAT number invalid: {state.vendor_vat_number}")
        else:
            audit_entries.append(AuditEntry(
                agent="validation_agent", action="VAT_VALIDATION",
                reasoning=f"VAT number '{state.vendor_vat_number}' is valid.",
                success=True
            ))

    # ── Determine outcome ─────────────────────────────────────────────────
    updates["flags"] = new_flags
    updates["audit_log"] = audit_entries

    if "BANK_CHANGE_DETECTED" in new_flags:
        # Bank change = immediate quarantine, no further processing
        updates["status"] = InvoiceStatus.QUARANTINED
        updates["requires_human"] = True
        updates["human_action_required"] = (
            f"Vendor bank details on invoice differ from records. "
            f"Call vendor on known number to verify. Invoice cannot proceed until confirmed."
        )
        console.print("  🔴 Invoice QUARANTINED — bank change requires manual verification")

    elif not validation_passed:
        updates["status"] = InvoiceStatus.VALIDATION_FAILED
        updates["requires_human"] = True
        updates["human_action_required"] = (
            f"Validation failed. Flags: {', '.join(new_flags)}. Please review."
        )
        updates["current_agent"] = "end"
        console.print(f"  🔴 Validation FAILED — flags: {new_flags}")

    else:
        updates["status"] = InvoiceStatus.VALIDATED
        updates["current_agent"] = "matching_agent"
        console.print("  ✅ All validation checks PASSED")

    return updates
