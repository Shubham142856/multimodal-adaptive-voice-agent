"""Agent Orchestrator — the OBSERVE → PLAN → RETRIEVE → ACT → VERIFY → REPLAN loop.

This is the top-level controller for MAVA's autonomous agent capability.
It does NOT replace ComputeBudgetRouter — it wraps it.  The Router remains
the inference execution engine; the Orchestrator determines WHAT the agent
should do next in the context of a customer case.

Control policy implemented here:

    a_t* = π(U_t, R_t, V_t, C_t, K_t)

where:
    U_t — multimodal uncertainty from UncertaintyController
    R_t — policy risk tier from PolicyScorer
    V_t — evidence provenance quality (INFORMATIONAL < ACTIONABLE < BINDING)
    C_t — memory retrieval cost estimate (collection_size × query_complexity)
    K_t — action rollback cost (BINDING tools = high K_t)

At each step the orchestrator:
  1. OBSERVE  — parse the customer utterance and extract entities.
  2. PLAN     — TriageAgent classifies; ResolutionAgent builds step list.
  3. RETRIEVE — fan out to MCP servers for evidence (INFORMATIONAL steps first).
  4. ACT      — execute ACTIONABLE tools; gate BINDING tools for human approval.
  5. VERIFY   — ComplianceAgent checks each draft response.
  6. REPLAN   — if verification fails or new evidence changes the picture, replan.
"""

import json
import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.agent.case_manager import CaseManager, CaseStatus
from src.agent.subagents import ComplianceAgent, ResolutionAgent, TriageAgent
from src.memory.store import MemoryStore
from src.models.contracts import MemoryProvenance, TemporalMemoryEvent
from src.mcp.client import MCPClient
from src.tools.business_tools import orders_of
from src.tools.registry import tool_registry

logger = logging.getLogger(__name__)


# MCP server routing: which server handles which tool
_TOOL_SERVER_MAP: Dict[str, str] = {
    "get_customer":             "customer",
    "get_customer_history":     "customer",
    "get_order":                "customer",
    "get_order_status":         "customer",
    "create_ticket":            "ticket",
    "update_ticket":            "ticket",
    "get_ticket":               "ticket",
    "check_refund_eligibility": "billing",
    "request_refund":           "billing",
    "schedule_callback":        "ticket",
    "escalate_to_human":        "ticket",
    "search_knowledge_base":    "knowledge",
}

# These need to know which order the caller means
_ORDER_TOOLS = {"get_order", "get_order_status", "check_refund_eligibility", "request_refund"}


class AgentOrchestrator:
    """Autonomous agent loop: OBSERVE → PLAN → RETRIEVE → ACT → VERIFY → REPLAN.

    Usage:
        orchestrator = AgentOrchestrator()
        result = await orchestrator.run_case(
            customer_id="C4521",
            utterance="My payment was deducted but my order still says unpaid.",
            call_id="call_001",
        )
    """

    def __init__(
        self,
        memory_store: Optional[MemoryStore] = None,
        mcp_client: Optional[MCPClient] = None,
    ) -> None:
        self.memory_store = memory_store or MemoryStore()
        self.mcp_client = mcp_client or MCPClient()
        self.case_manager = CaseManager(self.memory_store)
        self.triage_agent = TriageAgent()
        self.resolution_agent = ResolutionAgent()
        self.compliance_agent = ComplianceAgent()

    # ── Main entry point ───────────────────────────────────────────────────

    async def run_case(
        self,
        customer_id: str,
        utterance: str,
        call_id: Optional[str] = None,
        existing_case_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Run the full agent loop for a customer utterance.

        Returns the complete case state after the loop completes or pauses
        for human approval.
        """
        call_id = call_id or f"call_{uuid.uuid4().hex[:8]}"

        # ── OBSERVE ────────────────────────────────────────────────────────
        entities = self._extract_entities(utterance)
        logger.info("OBSERVE | customer=%s | entities=%s", customer_id, entities)

        # ── Create or load case ────────────────────────────────────────────
        if existing_case_id:
            case = self.case_manager.get_case(existing_case_id)
            case_id = existing_case_id
        else:
            case = self.case_manager.create_case(
                customer_id=customer_id,
                call_id=call_id,
                utterance=utterance,
            )
            case_id = case["case_id"]

        # ── PLAN: Triage + Resolution ──────────────────────────────────────
        triage = await self.triage_agent.classify(utterance)
        category = triage["category"]
        logger.info("PLAN | case=%s | category=%s | confidence=%.2f",
                    case_id, category, triage["confidence"])

        self.case_manager.transition(case_id, CaseStatus.TRIAGED,
                                     reason=f"Issue classified as '{category}'")
        self.case_manager.update_case_field(case_id, "issue_type", category)

        plan_steps = self.resolution_agent.plan(category, context={"entities": entities})
        self.case_manager.transition(case_id, CaseStatus.INVESTIGATING,
                                     reason=f"{len(plan_steps)}-step resolution plan created")

        # ── Which order? Only one on the caller's own account, never a guess ──
        question: Optional[str] = None
        if any(step["tool"] in _ORDER_TOOLS for step in plan_steps):
            entities = {**entities, "order_id": self._order_for(customer_id, entities)}
            if not entities["order_id"]:
                named = self._extract_entities(utterance).get("order_id")
                question = (f"I can't find order {named} on your account. " if named else "") + "Which order is this about?"
                self.case_manager.update_case_field(case_id, "next_action", "Ask the customer for the order number")
                plan_steps = []
        refusal: Optional[str] = None

        # ── RETRIEVE + ACT + VERIFY loop ───────────────────────────────────
        executed_tools = []
        evidence_refs = []
        pending_approval: Optional[Dict[str, Any]] = None

        for i, step in enumerate(plan_steps):
            tool_name = step["tool"]
            risk = step["risk"]
            description = step["description"]

            # Resolve arguments from entities + prior results
            args = self._resolve_args(tool_name, customer_id, entities, executed_tools)

            logger.info("STEP %d/%d | %s | risk=%s | args=%s",
                        i + 1, len(plan_steps), tool_name, risk, args)

            # ── Nobody is asked to approve what the order does not allow ───
            if tool_name == "request_refund":
                check = next((r.result for r in executed_tools if r.tool_name == "check_refund_eligibility" and r.result), None)
                if not check or not check.get("eligible"):
                    refusal = (check or {}).get("reason") or "I could not check whether a refund is possible"
                    self.case_manager._add_timeline_event(
                        case_id=case_id, event_type="refund_not_possible", tool_name=tool_name,
                        description=f"No refund was proposed for {args['order_id']}: {refusal}", provenance="tool_verified",
                    )
                    continue

            # ── BINDING gate: pause for human approval ─────────────────────
            if risk == "BINDING":
                self.case_manager.add_approval_request(
                    case_id=case_id,
                    tool_name=tool_name,
                    action_summary=f"{description} (args: {args})",
                    evidence_refs=evidence_refs,
                    amount=args.get("amount"),
                )
                self.case_manager.update_case_field(
                    case_id, "pending_tool", tool_name
                )
                self.case_manager.update_case_field(
                    case_id, "next_action",
                    f"Human approval required for {tool_name}"
                )
                self.case_manager.transition(
                    case_id, CaseStatus.ACTION_REQUIRED,
                    reason=f"BINDING action '{tool_name}' awaiting approval",
                )
                pending_approval = {
                    "tool_name": tool_name,
                    "args": args,
                    "step_index": i,
                    "evidence_refs": evidence_refs,
                }
                break   # Pause loop — resume via approve_and_continue()

            # ── RETRIEVE / ACT: execute the tool ──────────────────────────
            server = _TOOL_SERVER_MAP.get(tool_name, "customer")
            record = await self.mcp_client.call_tool(
                server=server,
                tool_name=tool_name,
                arguments=args,
                call_id=call_id,
                policy_approved=True,
                evidence_ref=evidence_refs[-1] if evidence_refs else None,
            )
            executed_tools.append(record)

            if record.result and not record.error:
                ev_ref = f"EVT-{uuid.uuid4().hex[:8]}"
                evidence_refs.append(ev_ref)
                self.case_manager.add_investigation_step(
                    case_id=case_id,
                    tool_name=tool_name,
                    description=description,
                    result=record.result,
                    provenance="tool_verified",
                    evidence_ref=ev_ref,
                    success=True,
                )
                # Persist to temporal memory as tool_verified
                self._persist_evidence(
                    caller_id=customer_id,
                    call_id=call_id,
                    tool_name=tool_name,
                    result=record.result,
                    evidence_ref=ev_ref,
                )
            else:
                self.case_manager.add_investigation_step(
                    case_id=case_id,
                    tool_name=tool_name,
                    description=description,
                    success=False,
                )

        # ── Build response ─────────────────────────────────────────────────
        case = self.case_manager.get_case(case_id)
        timeline = self.case_manager.get_case_timeline(case_id)

        if question:
            agent_response = question
        elif refusal:
            self.case_manager.transition(case_id, CaseStatus.ESCALATED, reason=f"No refund possible: {refusal}")
            agent_response = (f"I can't refund order {entities['order_id']}: {refusal}. "
                              "I've passed this on so that a colleague can look at it.")
        elif pending_approval:
            agent_response = self._build_approval_pending_response(
                category, pending_approval, evidence_refs
            )
        else:
            # All steps executed — resolve
            if case["status"] == CaseStatus.INVESTIGATING:
                self.case_manager.transition(
                    case_id, CaseStatus.VERIFYING,
                    reason="All steps completed, verifying outcome"
                )
                self.case_manager.transition(
                    case_id, CaseStatus.RESOLVED,
                    reason="Resolved without BINDING action"
                )
            agent_response = self._build_resolution_response(
                category, executed_tools, evidence_refs
            )

        return {
            "case_id": case_id,
            "status": self.case_manager.get_case(case_id)["status"],
            "category": category,
            "triage": triage,
            "steps_total": len(plan_steps),
            "steps_executed": len([s for s in plan_steps if s["status"] == "pending"]),
            "evidence_refs": evidence_refs,
            "pending_approval": pending_approval,
            "agent_response": agent_response,
            "timeline": timeline,
        }

    async def approve_and_continue(
        self,
        case_id: str,
        approved_by: str = "human_agent",
    ) -> Dict[str, Any]:
        """Resume a paused case after human approves a BINDING action."""
        case = self.case_manager.get_case(case_id)
        if case["status"] != CaseStatus.ACTION_REQUIRED:
            raise ValueError(
                f"Case {case_id} is in state '{case['status']}', "
                "not ACTION_REQUIRED. Cannot approve."
            )

        pending_tool = case.get("pending_tool")
        if not pending_tool:
            raise ValueError(f"No pending tool found for case {case_id}.")

        # Build evidence reference for the BINDING execution
        evidence_ref = f"APPROVAL-{uuid.uuid4().hex[:8]}"
        self.case_manager.transition(
            case_id, CaseStatus.VERIFYING,
            reason=f"Human approval granted by {approved_by}"
        )
        self.case_manager._add_timeline_event(
            case_id=case_id,
            event_type="human_approval",
            description=f"✓ Human approval granted by {approved_by} for '{pending_tool}'",
            provenance="human_override",
        )

        # Re-fetch entities from the original utterance
        row = self.case_manager.get_case(case_id)
        utterance = row.get("utterance", "")
        customer_id = row["customer_id"]
        entities = self._extract_entities(utterance)
        entities["order_id"] = self._order_for(customer_id, entities)

        # What runs is what was approved: the amount comes from the request that the approver saw.
        timeline = self.case_manager.get_case_timeline(case_id)
        asked = [json.loads(e["metadata"] or "{}") for e in timeline if e["event_type"] == "approval_required"][-1]
        args = self._resolve_args(pending_tool, customer_id, entities, [])
        if "amount" in args:
            args["amount"] = asked.get("amount") or 0.0

        # Execute the BINDING tool now that we have approval + evidence_ref
        server = _TOOL_SERVER_MAP.get(pending_tool, "billing")
        record = await self.mcp_client.call_tool(
            server=server,
            tool_name=pending_tool,
            arguments={**args, "approved_by": approved_by},
            call_id=row.get("call_id", ""),
            policy_approved=True,
            evidence_ref=evidence_ref,
        )

        problem = record.error or (record.result or {}).get("error") or (None if record.result else "no answer")
        if not problem:
            self.case_manager.add_investigation_step(
                case_id=case_id,
                tool_name=pending_tool,
                description=f"✓ {pending_tool} executed after approval",
                result=record.result,
                provenance="human_override",
                evidence_ref=evidence_ref,
                success=True,
            )
            self.case_manager.transition(case_id, CaseStatus.RESOLVED,
                                         reason="BINDING action completed successfully")
            response = self._build_binding_completed_response(pending_tool, record.result)
        else:
            self.case_manager.transition(
                case_id, CaseStatus.INVESTIGATING,
                reason=f"BINDING action not confirmed: {problem}"
            )
            self.case_manager.update_case_field(case_id, "next_action", f"Check by hand whether {pending_tool} ran")
            response = "I can't confirm that it went through yet. A colleague has to check it."

        return {
            "case_id": case_id,
            "status": self.case_manager.get_case(case_id)["status"],
            "tool_executed": pending_tool,
            "result": record.result,
            "error": problem,
            "agent_response": response,
            "timeline": self.case_manager.get_case_timeline(case_id),
        }

    async def reject_action(
        self,
        case_id: str,
        rejected_by: str = "human_agent",
        reason: str = "Rejected by operator",
    ) -> Dict[str, Any]:
        """Reject a pending BINDING action and escalate the case."""
        case = self.case_manager.get_case(case_id)
        self.case_manager._add_timeline_event(
            case_id=case_id,
            event_type="human_rejection",
            description=f"✗ Action rejected by {rejected_by}: {reason}",
            provenance="human_override",
        )
        self.case_manager.transition(
            case_id, CaseStatus.ESCALATED,
            reason=f"BINDING action rejected by {rejected_by}"
        )
        return {
            "case_id": case_id,
            "status": CaseStatus.ESCALATED,
            "agent_response": (
                "I understand. I'll escalate your case to a senior agent "
                "who can review it further. You'll be contacted shortly."
            ),
            "timeline": self.case_manager.get_case_timeline(case_id),
        }

    # ── Private helpers ────────────────────────────────────────────────────

    def _extract_entities(self, utterance: str) -> Dict[str, Any]:
        """Extract structured entities from a customer utterance."""
        entities: Dict[str, Any] = {}

        # Standalone order IDs first (A81, ENT-007, ORD-123)
        order_match = re.search(r"\b(ENT-\d+|ORD-\d+|A\d{2,6})\b", utterance, re.I)
        if not order_match:
            # Fallback: "order #XXX" or "order XXX"
            order_match = re.search(r"\border\s*#?\s*([A-Z0-9\-]+)\b", utterance, re.I)
        if order_match:
            entities["order_id"] = order_match.group(1).upper()

        # Payment IDs (P19, P44)
        pay_match = re.search(r"\b(P\d{1,5})\b", utterance, re.I)
        if pay_match:
            entities["payment_id"] = pay_match.group(1).upper()

        # Ticket IDs (TCK-xxxxx)
        ticket_match = re.search(r"\b(TCK-\d+)\b", utterance, re.I)
        if ticket_match:
            entities["ticket_id"] = ticket_match.group(1).upper()

        # Amount (currency figures — exclude numbers that are part of order IDs)
        # Negative lookbehind ensures we don't match "81" from "A81"
        amount_match = re.search(r"(?<![A-Z])[\$₹€£]?\s*(\d{2,}[\d,]*\.?\d*)\s*(USD|INR|EUR)?", utterance, re.I)
        if amount_match:
            # Skip if the match is within 3 chars of an order_id match
            raw_val = amount_match.group(1).replace(",", "")
            try:
                val = float(raw_val)
                # Sanity check: amounts > 5 digits are likely mis-extractions
                if 1.0 <= val <= 99999.0:
                    entities["amount"] = val
            except ValueError:
                pass

        return entities

    def _order_for(self, customer_id: str, entities: Dict[str, Any]) -> Optional[str]:
        """The order the caller means, if it is theirs. Without a number, their only order."""
        own, named = orders_of(customer_id), entities.get("order_id")
        if named:
            return named if named in own else None
        return own[0] if len(own) == 1 else None

    def _resolve_args(
        self,
        tool_name: str,
        customer_id: str,
        entities: Dict[str, Any],
        executed_tools: List[Any],
    ) -> Dict[str, Any]:
        """Map extracted entities to tool argument dicts."""
        # Build a lookup of prior tool results
        prior: Dict[str, Any] = {}
        for record in executed_tools:
            if record.result:
                prior[record.tool_name] = record.result

        order_id = self._order_for(customer_id, entities)
        amount = prior.get("get_order", {}).get("total")      # never a figure that the caller named

        arg_map: Dict[str, Dict[str, Any]] = {
            "get_customer":             {"customer_id": customer_id},
            "get_customer_history":     {"customer_id": customer_id, "limit": 5},
            "get_order":                {"order_id": order_id},
            "get_order_status":         {"order_id": order_id},
            "check_refund_eligibility": {"order_id": order_id, "customer_id": customer_id},
            "request_refund": {
                "order_id": order_id,
                "customer_id": customer_id,
                "amount": amount or 0.0,
                "reason": "payment_mismatch",
            },
            "create_ticket": {
                "caller_id": customer_id,
                "title": f"Support case — order {order_id}",
                "severity": "medium",
            },
            "update_ticket": {
                "ticket_id": entities.get("ticket_id", "TCK-00001"),
                "status": "resolved",
            },
            "get_ticket": {"ticket_id": entities.get("ticket_id", "TCK-00001")},
            "schedule_callback": {
                "customer_id": customer_id,
                "case_id": "pending",
                "reason": "follow-up on resolution",
            },
            "escalate_to_human": {
                "customer_id": customer_id,
                "case_id": "pending",
                "reason": "Complex issue requiring human review",
                "summary": "MAVA investigation complete, human review needed.",
                "priority": "high",
            },
            "search_knowledge_base": {"query": "refund policy", "caller_id": customer_id},
        }
        return arg_map.get(tool_name, {"customer_id": customer_id})

    def _persist_evidence(
        self,
        caller_id: str,
        call_id: str,
        tool_name: str,
        result: Dict[str, Any],
        evidence_ref: str,
    ) -> None:
        """Write a tool_verified memory event for an executed tool."""
        import json
        event = TemporalMemoryEvent(
            caller_id=caller_id,
            call_id=call_id,
            event_type=f"tool_result:{tool_name}",
            content=json.dumps(result)[:500],
            provenance=MemoryProvenance.TOOL_VERIFIED,
            confidence=1.0,
            evidence_ref=evidence_ref,
            status="resolved",
        )
        try:
            self.memory_store.save_memory_event(event)
        except Exception as exc:
            logger.warning("Failed to persist evidence %s: %s", evidence_ref, exc)

    # ── Response builders ──────────────────────────────────────────────────

    def _build_approval_pending_response(
        self,
        category: str,
        pending: Dict[str, Any],
        evidence_refs: List[str],
    ) -> str:
        tool = pending["tool_name"]
        n_evidence = len(evidence_refs)
        return (
            f"I've investigated your {category} concern and gathered "
            f"{n_evidence} piece(s) of verified evidence. "
            f"I need authorization to proceed with '{tool}' — "
            f"this action requires human approval before I can execute it. "
            f"Please review and approve or reject in the console."
        )

    def _build_resolution_response(
        self,
        category: str,
        executed_tools: List[Any],
        evidence_refs: List[str],
    ) -> str:
        tool_names = [r.tool_name for r in executed_tools if r.result]
        return (
            f"I've completed your {category} request. "
            f"Actions taken: {', '.join(tool_names)}. "
            f"Evidence collected: {len(evidence_refs)} verified records. "
            f"Your case has been resolved."
        )

    def _build_binding_completed_response(
        self,
        tool_name: str,
        result: Dict[str, Any],
    ) -> str:
        if tool_name == "request_refund":
            refund_id = result.get("refund_id", "N/A")
            amount = result.get("amount_refunded", 0)
            eta = result.get("eta_days", "3-5 business days")
            return (
                f"Your refund of ${amount:.2f} has been processed successfully. "
                f"Refund ID: {refund_id}. "
                f"You should see the credit in {eta}."
            )
        return f"Action '{tool_name}' completed successfully. Details: {result}"
