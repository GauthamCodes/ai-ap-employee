"""
agents/supervisor.py
--------------------
This is the brain of the system: a LangGraph state machine (graph) that
connects all specialist agents.

How it works:
  1. Each agent is a "node" in the graph.
  2. Edges between nodes are controlled by a router function.
  3. The router reads state.current_agent to decide where to go next.
  4. The graph runs until it reaches the END node.

Think of it like a flowchart that executes automatically.
"""

from langgraph.graph import StateGraph, END
from schemas.state import InvoiceState, InvoiceStatus

from agents.ingestion  import ingestion_agent
from agents.validation import validation_agent
from agents.matching   import matching_agent
from agents.approval   import approval_agent
from agents.accounting import accounting_agent, payment_agent

from rich.console import Console

console = Console()


# ── Router function ───────────────────────────────────────────────────────────

def route(state: InvoiceState) -> str:
    """
    Decides which node to visit next.
    
    This runs after every node completes.
    It reads state.current_agent and returns the name of the next node,
    or END if we're done.
    """
    # If the invoice hit a terminal state, stop
    terminal_statuses = {
        InvoiceStatus.COMPLETE,
        InvoiceStatus.QUARANTINED,
        InvoiceStatus.VALIDATION_FAILED,
        InvoiceStatus.MATCHING_FAILED,
        InvoiceStatus.REJECTED,
    }
    if state.status in terminal_statuses:
        return END

    # Otherwise, follow current_agent pointer
    next_agent = state.current_agent
    if next_agent == "end" or not next_agent:
        return END

    return next_agent


# ── Build the graph ───────────────────────────────────────────────────────────

def build_graph() -> StateGraph:
    """
    Constructs and compiles the LangGraph state machine.
    
    Node names match the values that agents set in state.current_agent,
    so the router can find them.
    """
    graph = StateGraph(InvoiceState)

    # Register all agent nodes
    graph.add_node("ingestion_agent",  ingestion_agent)
    graph.add_node("validation_agent", validation_agent)
    graph.add_node("matching_agent",   matching_agent)
    graph.add_node("approval_agent",   approval_agent)
    graph.add_node("accounting_agent", accounting_agent)
    graph.add_node("payment_agent",    payment_agent)

    # The graph starts at ingestion
    graph.set_entry_point("ingestion_agent")

    # After each node, call route() to decide the next step
    graph.add_conditional_edges("ingestion_agent",  route)
    graph.add_conditional_edges("validation_agent", route)
    graph.add_conditional_edges("matching_agent",   route)
    graph.add_conditional_edges("approval_agent",   route)
    graph.add_conditional_edges("accounting_agent", route)
    graph.add_conditional_edges("payment_agent",    route)

    return graph.compile()


# ── Run the pipeline ──────────────────────────────────────────────────────────

def run_invoice(raw_text: str, tenant_id: str = "demo-tenant") -> InvoiceState:
    """
    Entry point: takes raw invoice text, runs it through the full pipeline,
    and returns the final InvoiceState.
    
    Args:
        raw_text:  The raw text from an invoice email or PDF.
        tenant_id: Which company this invoice belongs to.
    
    Returns:
        The final InvoiceState after all agents have run.
    """
    app = build_graph()

    # Initial state — just the raw text and tenant
    initial_state = InvoiceState(
        raw_text=raw_text,
        tenant_id=tenant_id,
        current_agent="ingestion_agent",
    )

    console.print("\n[bold white on blue]  AP AGENT PIPELINE STARTING  [/bold white on blue]")
    console.print(f"Tenant: {tenant_id}\n")

    # Run the graph — this blocks until END is reached
    final_state_dict = app.invoke(initial_state)

    # LangGraph returns a dict; convert back to our Pydantic model
    final_state = InvoiceState(**final_state_dict)

    return final_state
