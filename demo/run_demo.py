"""
demo/run_demo.py
----------------
Runs all 6 required scenarios from the brief and prints a summary.
This is what you'd use to record your 3-5 minute video demo.

Run with: python demo/run_demo.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.rule import Rule
from rich import box

from agents.supervisor import run_invoice
from tools.connectors import register_invoice  # pre-seed a duplicate

console = Console()

# ── Define the 6 demo scenarios ───────────────────────────────────────────────

SCENARIOS = [
    {
        "name": "✅  Happy Path — Matched Invoice",
        "description": "Standard invoice with PO, valid vendor, low amount → fully auto-processed",
        "raw_text": """
From: Acme Supplies Ltd
Invoice INV-2024-100
PO# PO-2024-001
Date: 2024-11-01
VAT No: GB123456789
Sort Code: 20-00-00
Account Number: 12345678

Office supplies x10 @ £25.00 = £250.00
Subtotal: £250.00
VAT: £50.00
Total: £300.00
""",
    },
    {
        "name": "🔁  Duplicate Invoice",
        "description": "Same invoice submitted twice → second one quarantined",
        "raw_text": """
From: Acme Supplies Ltd
Invoice INV-2024-200
PO# PO-2024-001
Date: 2024-11-02
VAT No: GB123456789
Sort Code: 20-00-00
Account Number: 12345678

Stationery order
VAT: £40.00
Total: £240.00
""",
        "pre_seed_duplicate": True,   # register this invoice first so it looks like a duplicate
    },
    {
        "name": "❓  Missing PO",
        "description": "Invoice arrives with no PO reference → exception workflow triggered",
        "raw_text": """
From: Acme Supplies Ltd
Invoice INV-2024-300
Date: 2024-11-03
VAT No: GB123456789

Cleaning services - November
VAT: £30.00
Total: £180.00
""",
    },
    {
        "name": "📊  3-Way Match Mismatch",
        "description": "Invoice quantity exceeds goods receipt — only 3 of 5 units delivered",
        "raw_text": """
From: TechParts Co
Invoice INV-2024-400
PO# PO-2024-002
Date: 2024-11-04
VAT No: GB987654321
Sort Code: 40-47-84
Account Number: 87654321

Server components x5 @ £400.00 = £2,000.00
VAT: £400.00
Total: £2,400.00
""",
    },
    {
        "name": "🚨  Vendor Bank Change (Fraud Risk)",
        "description": "Invoice has different bank details from stored record → immediate quarantine",
        "raw_text": """
From: Acme Supplies Ltd
Invoice INV-2024-500
PO# PO-2024-001
Date: 2024-11-05
VAT No: GB123456789
Sort Code: 99-88-77
Account Number: 99998888

Monthly services
VAT: £60.00
Total: £360.00
""",
    },
    {
        "name": "🏛️  VAT Validation Failure",
        "description": "Vendor VAT number fails HMRC check → flagged and held",
        "raw_text": """
From: Acme Supplies Ltd
Invoice INV-2024-600
PO# PO-2024-001
Date: 2024-11-06
VAT No: INVALID-VAT
Sort Code: 20-00-00
Account Number: 12345678

Consulting services
VAT: £80.00
Total: £480.00
""",
    },
]

# Status → colour mapping for the summary table
STATUS_COLORS = {
    "COMPLETE":           "green",
    "PAYMENT_SCHEDULED":  "green",
    "QUARANTINED":        "red",
    "VALIDATION_FAILED":  "red",
    "MATCHING_FAILED":    "yellow",
    "PENDING_APPROVAL":   "yellow",
    "APPROVED":           "cyan",
}


def run_scenario(scenario: dict, index: int) -> dict:
    """Run a single scenario and return a result summary."""
    console.print(Rule(f"[bold]Scenario {index + 1}: {scenario['name']}[/bold]", style="blue"))
    console.print(f"[dim]{scenario['description']}[/dim]\n")

    # Pre-seed duplicate if needed
    if scenario.get("pre_seed_duplicate"):
        register_invoice("INV-2024-200", "v-001", "dummy-id")
        console.print("[dim](Pre-seeded: INV-2024-200 already in system)[/dim]\n")

    final_state = run_invoice(scenario["raw_text"])

    return {
        "scenario": scenario["name"],
        "invoice_number": final_state.invoice_number,
        "vendor": final_state.vendor_name,
        "amount": f"£{final_state.total_amount:.2f}",
        "status": final_state.status,
        "flags": ", ".join(final_state.flags) if final_state.flags else "—",
        "requires_human": "⚠️ YES" if final_state.requires_human else "✅ No",
        "human_action": final_state.human_action_required or "—",
        "audit_entries": len(final_state.audit_log),
    }


def print_summary(results: list):
    """Print a formatted summary table of all scenario results."""
    console.print("\n")
    console.print(Rule("[bold white]DEMO SUMMARY[/bold white]", style="white"))

    table = Table(box=box.ROUNDED, show_lines=True, title="AP Agent — Scenario Results")
    table.add_column("#",              style="dim",    width=3)
    table.add_column("Scenario",       style="white",  width=32)
    table.add_column("Invoice",        style="cyan",   width=15)
    table.add_column("Amount",         style="yellow", width=10)
    table.add_column("Final Status",   width=22)
    table.add_column("Flags",          style="dim",    width=20)
    table.add_column("Human?",         width=10)

    for i, r in enumerate(results):
        color = STATUS_COLORS.get(r["status"], "white")
        table.add_row(
            str(i + 1),
            r["scenario"],
            r["invoice_number"],
            r["amount"],
            f"[{color}]{r['status']}[/{color}]",
            r["flags"],
            r["requires_human"],
        )

    console.print(table)

    # Print human action items
    console.print("\n[bold yellow]Human Action Required:[/bold yellow]")
    for r in results:
        if r["requires_human"] == "⚠️ YES":
            console.print(Panel(
                f"[bold]{r['scenario']}[/bold]\n{r['human_action']}",
                border_style="yellow", padding=(0, 1)
            ))


if __name__ == "__main__":
    console.print(Panel.fit(
        "[bold white]AI AP EMPLOYEE — DEMO[/bold white]\n"
        "[dim]Autonomous Accounts Payable Multi-Agent System[/dim]",
        border_style="blue", padding=(1, 4)
    ))

    results = []
    for i, scenario in enumerate(SCENARIOS):
        result = run_scenario(scenario, i)
        results.append(result)
        console.print()

    print_summary(results)
    console.print("\n[dim]Demo complete. Run `uvicorn main:app --reload` to use the REST API.[/dim]\n")
