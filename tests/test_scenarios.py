"""
tests/test_scenarios.py
-----------------------
Tests for all 6 required scenarios from the brief.
Run with: pytest tests/ -v
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from agents.supervisor import run_invoice
from tools.connectors import register_invoice, PROCESSED_INVOICES
from schemas.state import InvoiceStatus


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def clear_duplicates():
    """Clear the processed invoices store before each test."""
    PROCESSED_INVOICES.clear()
    yield
    PROCESSED_INVOICES.clear()


# ── Tests ──────────────────────────────────────────────────────────────────────

class TestHappyPath:
    def test_valid_low_value_invoice_completes_fully(self):
        """A valid matched invoice under £500 should auto-approve and reach COMPLETE."""
        result = run_invoice("""
            From: Acme Supplies Ltd
            Invoice INV-TEST-001
            PO# PO-2024-001
            VAT No: GB123456789
            Sort Code: 20-00-00
            Account Number: 12345678
            Total: £300.00
            VAT: £50.00
        """)
        assert result.status == InvoiceStatus.COMPLETE
        assert result.requires_human is False
        assert len(result.audit_log) > 0
        # All audit entries should have success=True
        failures = [e for e in result.audit_log if not e.success]
        assert len(failures) == 0


class TestDuplicateDetection:
    def test_duplicate_invoice_is_flagged(self):
        """Submitting the same invoice twice should flag the second as DUPLICATE_SUSPECTED."""
        # Seed the first invoice as already processed
        register_invoice("INV-TEST-DUP", "v-001", "existing-id")

        result = run_invoice("""
            From: Acme Supplies Ltd
            Invoice INV-TEST-DUP
            PO# PO-2024-001
            VAT No: GB123456789
            Sort Code: 20-00-00
            Account Number: 12345678
            Total: £240.00
            VAT: £40.00
        """)
        assert result.status == InvoiceStatus.VALIDATION_FAILED
        assert "DUPLICATE_SUSPECTED" in result.flags
        assert result.requires_human is True


class TestMissingPO:
    def test_invoice_without_po_triggers_exception_workflow(self):
        """An invoice with no PO number should trigger the missing PO exception flow."""
        result = run_invoice("""
            From: Acme Supplies Ltd
            Invoice INV-TEST-NOPO
            VAT No: GB123456789
            Sort Code: 20-00-00
            Account Number: 12345678
            Total: £180.00
            VAT: £30.00
        """)
        assert result.status == InvoiceStatus.MATCHING_FAILED
        assert "MISSING_PO" in result.flags
        assert result.requires_human is True


class TestMatchMismatch:
    def test_3way_mismatch_flags_and_routes_to_procurement(self):
        """
        TechParts PO-2024-002 has only 3 units in the goods receipt,
        but invoice claims 5. Should fail 3-way match.
        """
        result = run_invoice("""
            From: TechParts Co
            Invoice INV-TEST-MISMATCH
            PO# PO-2024-002
            VAT No: GB987654321
            Sort Code: 40-47-84
            Account Number: 87654321
            Server components x5 @ £400.00
            VAT: £400.00
            Total: £2400.00
        """)
        assert result.status == InvoiceStatus.MATCHING_FAILED
        assert "MATCH_MISMATCH" in result.flags
        assert result.requires_human is True


class TestBankChangeDetection:
    def test_bank_change_causes_immediate_quarantine(self):
        """
        If invoice bank details differ from stored record,
        the invoice must be QUARANTINED immediately — no payment possible.
        """
        result = run_invoice("""
            From: Acme Supplies Ltd
            Invoice INV-TEST-BANKCHG
            PO# PO-2024-001
            VAT No: GB123456789
            Sort Code: 99-88-77
            Account Number: 99998888
            Total: £300.00
            VAT: £50.00
        """)
        assert result.status == InvoiceStatus.QUARANTINED
        assert "BANK_CHANGE_DETECTED" in result.flags
        assert result.requires_human is True
        # Human action should explain what to do
        assert result.human_action_required is not None


class TestVATValidation:
    def test_invalid_vat_number_is_flagged(self):
        """An invoice with an invalid VAT number should be flagged."""
        result = run_invoice("""
            From: Acme Supplies Ltd
            Invoice INV-TEST-VAT
            PO# PO-2024-001
            VAT No: INVALID-VAT
            Sort Code: 20-00-00
            Account Number: 12345678
            Total: £480.00
            VAT: £80.00
        """)
        # VAT failure is a flag but not a blocker — invoice may still proceed with human review
        assert "VAT_INVALID" in result.flags


class TestAuditLog:
    def test_every_invoice_has_audit_trail(self):
        """Every processed invoice must have at least one audit log entry."""
        result = run_invoice("""
            From: Acme Supplies Ltd
            Invoice INV-TEST-AUDIT
            PO# PO-2024-001
            VAT No: GB123456789
            Sort Code: 20-00-00
            Account Number: 12345678
            Total: £200.00
            VAT: £33.33
        """)
        assert len(result.audit_log) >= 1
        for entry in result.audit_log:
            assert entry.agent
            assert entry.action
            assert entry.reasoning
            assert entry.timestamp
