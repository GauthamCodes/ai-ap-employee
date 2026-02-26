"""
agents/approval.py
------------------
The Approval Routing Agent determines who needs to approve this invoice
and at what amount threshold, based on the tenant's policy.

For the demo, we use a simple tiered approval policy:
  - Under £500:    Auto-approved (no human needed)
  - £500–£5,000:  Requires Finance Manager approval
  - Over £5,000:  Requires CFO approval

In production, this policy is loaded from the tenant config table.
"""

from schemas.state import InvoiceState, InvoiceStatus, AuditEntry
from tools.connectors import request_approval, send_slack_message
from rich.console import Console

console = Console()

# Mock approval policy — in production, loaded from tenant config
APPROVAL_POLICY = {
    "auto_approve_below": 500.0,
    "finance_manager": "finance.manager@company.com",
    "cfo": "cfo@company.com",
    "sla_hours": 48,
}


def approval_agent(state: InvoiceState) -> dict:
    """
    LangGraph node: Approval Routing Agent.
    
    Decides whether to auto-approve or route to a human approver.
    """
    console.print("\n[bold cyan]🔄 APPROVAL AGENT[/bold cyan]")

    amount = state.total_amount
    policy = APPROVAL_POLICY

    audit_entries = []

    # ── Auto-approval: low-value invoices ────────────────────────────────
    if amount < policy["auto_approve_below"]:
        console.print(f"  ✅ Auto-approved (£{amount:.2f} < £{policy['auto_approve_below']:.2f} threshold)")
        audit_entries.append(AuditEntry(
            agent="approval_agent", action="AUTO_APPROVE",
            reasoning=(
                f"Invoice total £{amount:.2f} is below the auto-approval threshold "
                f"of £{policy['auto_approve_below']:.2f}. No human approval required."
            ),
            success=True
        ))
        return {
            "status": InvoiceStatus.APPROVED,
            "approval_status": "APPROVED",
            "current_agent": "accounting_agent",
            "audit_log": audit_entries,
        }

    # ── Human approval required ───────────────────────────────────────────
    if amount <= 5000.0:
        approver = policy["finance_manager"]
        approver_role = "Finance Manager"
    else:
        approver = policy["cfo"]
        approver_role = "CFO"

    console.print(f"  📤 Routing to {approver_role} ({approver}) for approval")

    approval_result = request_approval(
        approver_email=approver,
        invoice_id=state.invoice_id,
        invoice_summary=(
            f"Invoice {state.invoice_number} from {state.vendor_name}, "
            f"£{amount:.2f}, due {state.due_date}"
        ),
        sla_hours=policy["sla_hours"]
    )

    # For the demo: simulate immediate approval (in real life, you'd wait for webhook/response)
    # The system would be in PENDING_APPROVAL state until the approver clicks a link
    simulated_approved = True  # <-- flip to False to test rejection path

    if simulated_approved:
        console.print(f"  ✅ {approver_role} approved (simulated for demo)")
        audit_entries.append(AuditEntry(
            agent="approval_agent", action="APPROVAL_REQUEST",
            reasoning=(
                f"Invoice £{amount:.2f} requires {approver_role} approval. "
                f"Approval request sent to {approver}. "
                f"SLA: {policy['sla_hours']} hours. "
                f"[DEMO: approval simulated as granted]"
            ),
            success=True
        ))
        return {
            "status": InvoiceStatus.APPROVED,
            "approval_status": "APPROVED",
            "approval_requested_from": approver,
            "current_agent": "accounting_agent",
            "audit_log": audit_entries,
        }
    else:
        console.print(f"  ❌ {approver_role} rejected the invoice")
        audit_entries.append(AuditEntry(
            agent="approval_agent", action="APPROVAL_REQUEST",
            reasoning=f"Invoice rejected by {approver_role}.",
            success=False
        ))
        return {
            "status": InvoiceStatus.REJECTED,
            "approval_status": "REJECTED",
            "current_agent": "end",
            "audit_log": audit_entries,
        }
