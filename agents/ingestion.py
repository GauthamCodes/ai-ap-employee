"""
agents/ingestion.py
-------------------
The Ingestion Agent reads raw invoice text (from an email body or PDF) and
uses an LLM to extract structured fields.

In the demo, we use a simple mock extractor so you don't need an OpenAI key.
To use a real LLM, set OPENAI_API_KEY in your .env and flip USE_REAL_LLM = True.
"""

import uuid
import json
import re
from datetime import datetime, timedelta
from schemas.state import InvoiceState, InvoiceStatus, AuditEntry, LineItem
from rich.console import Console

console = Console()

# ── Toggle real LLM vs mock ───────────────────────────────────────────────────
# Set to True once you have an OPENAI_API_KEY in .env
USE_REAL_LLM = False


def _mock_extract(raw_text: str) -> dict:
    """
    A simple regex-based mock extractor.
    Looks for key: value patterns in the raw invoice text.
    This is good enough for the demo scenarios.
    """
    def find(pattern, text, group=1, default=""):
        m = re.search(pattern, text, re.IGNORECASE)
        return m.group(group).strip() if m else default

    vendor   = find(r"(?:from|vendor|supplier)[:\s]+([^\n]+)", raw_text, default="Unknown Vendor")
    inv_num  = find(r"invoice[# \t]+([A-Z0-9\-]+)", raw_text, default=f"INV-{uuid.uuid4().hex[:6].upper()}")
    po_num   = find(r"po[# \t]+([A-Z0-9\-]+)", raw_text, default="")
    total    = find(r"total[:\s£$]+([0-9,]+\.?[0-9]*)", raw_text, default="0")
    subtotal = find(r"subtotal[:\s£$]+([0-9,]+\.?[0-9]*)", raw_text, default="")
    vat      = find(r"vat[:\s£$]+([0-9,]+\.?[0-9]*)", raw_text, default="0")
    sort_c   = find(r"sort\s*code[:\s]+([0-9\-]+)", raw_text, default="")
    acc_num  = find(r"account\s*(?:number|no)[:\s]+([0-9]+)", raw_text, default="")
    vat_num  = find(r"vat\s*(?:number|no|reg)[:\s]+([A-Z0-9\-]+)", raw_text, default="")

    total_f    = float(total.replace(",", "")) if total else 0.0
    vat_f      = float(vat.replace(",", "")) if vat else 0.0
    sub        = float(subtotal.replace(",", "")) if subtotal else round(total_f - vat_f, 2)

    due = (datetime.utcnow() + timedelta(days=30)).strftime("%Y-%m-%d")

    return {
        "vendor_name": vendor,
        "invoice_number": inv_num,
        "po_number": po_num,
        "subtotal": sub,
        "vat_amount": vat_f,
        "total_amount": total_f,
        "due_date": due,
        "vendor_vat_number": vat_num,
        "sort_code": sort_c,
        "account_number": acc_num,
    }


def _llm_extract(raw_text: str) -> dict:
    """
    Uses GPT-4o to extract structured invoice fields.
    Only runs when USE_REAL_LLM = True.
    """
    from langchain_openai import ChatOpenAI
    from langchain_core.prompts import ChatPromptTemplate

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)
    prompt = ChatPromptTemplate.from_messages([
        ("system", """You are an invoice data extractor. Extract the following fields from the invoice text and return ONLY valid JSON.
Fields: vendor_name, invoice_number, invoice_date (YYYY-MM-DD), due_date (YYYY-MM-DD), 
currency, subtotal, vat_amount, total_amount, po_number (or empty string), 
vendor_vat_number (or empty string), sort_code (or empty string), account_number (or empty string).
All amounts as numbers. Missing fields use empty string or 0."""),
        ("human", "{text}")
    ])
    chain = prompt | llm
    result = chain.invoke({"text": raw_text})
    # Strip markdown code fences if present
    content = result.content.strip().strip("```json").strip("```").strip()
    return json.loads(content)


# ── Main Agent Function ───────────────────────────────────────────────────────

def ingestion_agent(state: InvoiceState) -> dict:
    """
    LangGraph node: Ingestion Agent.
    
    Input:  state.raw_text (the raw invoice text)
    Output: dict of fields to update in state
    """
    console.print("\n[bold cyan]🔄 INGESTION AGENT[/bold cyan]")

    try:
        # Extract fields from raw text
        if USE_REAL_LLM:
            extracted = _llm_extract(state.raw_text)
        else:
            extracted = _mock_extract(state.raw_text)

        # Build vendor bank details if present
        bank_details = None
        if extracted.get("sort_code") or extracted.get("account_number"):
            from schemas.state import VendorBankDetails
            bank_details = VendorBankDetails(
                sort_code=extracted.get("sort_code", ""),
                account_number=extracted.get("account_number", ""),
            )

        invoice_id = str(uuid.uuid4())

        audit = AuditEntry(
            agent="ingestion_agent",
            action="EXTRACT_INVOICE",
            reasoning=(
                f"Extracted invoice {extracted.get('invoice_number')} from raw text. "
                f"Vendor: {extracted.get('vendor_name')}, "
                f"Total: £{extracted.get('total_amount', 0):.2f}."
            ),
            success=True,
        )

        console.print(f"  ✅ Extracted: {extracted.get('invoice_number')} | "
                      f"{extracted.get('vendor_name')} | £{extracted.get('total_amount', 0):.2f}")

        return {
            "invoice_id": invoice_id,
            "invoice_number": extracted.get("invoice_number", ""),
            "vendor_name": extracted.get("vendor_name", ""),
            "po_number": extracted.get("po_number", ""),
            "subtotal": float(extracted.get("subtotal", 0)),
            "vat_amount": float(extracted.get("vat_amount", 0)),
            "total_amount": float(extracted.get("total_amount", 0)),
            "due_date": extracted.get("due_date", ""),
            "vendor_vat_number": extracted.get("vendor_vat_number", ""),
            "vendor_bank_details": bank_details,
            "status": InvoiceStatus.INGESTED,
            "current_agent": "validation_agent",
            "audit_log": [audit],
        }

    except Exception as e:
        console.print(f"  ❌ Ingestion failed: {e}")
        return {
            "status": InvoiceStatus.QUARANTINED,
            "requires_human": True,
            "human_action_required": f"Ingestion agent failed to parse invoice: {e}",
            "audit_log": [AuditEntry(
                agent="ingestion_agent", action="EXTRACT_INVOICE",
                reasoning=f"Failed to extract invoice data from raw text.",
                success=False, error=str(e)
            )],
        }
