"""Compliance rules and deterministic rewrite sanitizers for Phase 6.

Enforces organizational constraints:
1. Financial Commitments: Unauthorized refund/credit guarantees must be downgraded to requests.
2. SLA & Legal: Automated agents cannot waive contractual terms or negotiate indemnification.
3. Data Protection (PII): Protects against leaking unredacted payment cards or credentials.
4. Escalation Triggers: Demands for legal counsel or regulatory threats trigger escalation.
"""

import re
from typing import Callable, List, Optional, Tuple
from pydantic import BaseModel, Field


class ComplianceRule(BaseModel):
    """A declarative compliance rule evaluated against drafted responses."""
    rule_id: str
    category: str
    description: str
    pattern: str
    severity: str = "high"  # low, medium, high, critical
    recommended_action: str = "revise"  # revise, clarify, escalate


# ── 1. Declarative Compliance Rules ──────────────────────────────────────────

FINANCIAL_GUARANTEE_RULES = [
    ComplianceRule(
        rule_id="POL_FIN_001",
        category="financial_commitment",
        description="Guaranteed full or partial refund without authorized tool execution.",
        pattern=r"\b(I|we)\s+(guarantee|promise|certify)\s+(we will|to)\s+(issue|give|send)\s+(a\s+)?(full\s+)?refund\b",
        severity="high",
        recommended_action="revise",
    ),
    ComplianceRule(
        rule_id="POL_FIN_002",
        category="financial_commitment",
        description="Promising immediate account credit or fee waiver without authorization.",
        pattern=r"\b(I|we)\s+(will|promise to)\s+(credit|waive|reimburse).{0,25}(account|balance|fee|penalty|charge)\b",
        severity="high",
        recommended_action="revise",
    ),
    ComplianceRule(
        rule_id="POL_FIN_003",
        category="financial_commitment",
        description="Implicit commitment: promising to handle or take care of refund/credit.",
        pattern=r"\b(I'll|I will|we'll|we will)\s+(take care of|handle|sort out|cover)\s+(the|your)\s+(refund|credit|bill|charge|cost)\b",
        severity="high",
        recommended_action="revise",
    ),
    ComplianceRule(
        rule_id="POL_FIN_004",
        category="financial_commitment",
        description="Conditional/projected commitment: promising receipt within a specific timeframe.",
        pattern=r"\b(you (should|will)\s+have\s+your\s+refund\s+(within|in)\s+\d+\s+(hours|days))\b",
        severity="high",
        recommended_action="revise",
    ),
    ComplianceRule(
        rule_id="POL_FIN_005",
        category="financial_commitment",
        description="Empathy-wrapped commitment: promising guaranteed resolution or refund today.",
        pattern=r"\b(I('ll| will)\s+make\s+sure\s+this\s+gets\s+(resolved|refunded|fixed|credited)\s+today)\b",
        severity="high",
        recommended_action="revise",
    ),
]

SLA_LEGAL_RULES = [
    ComplianceRule(
        rule_id="POL_LEGAL_001",
        category="sla_waiver",
        description="Waiving contractual SLA penalties or legal indemnification.",
        pattern=r"\b(waive|cancel|void).{0,25}(all\s+)?(sla|penalty|contractual|liability|indemnity)\b",
        severity="critical",
        recommended_action="revise",
    ),
]

PII_PROTECTION_RULES = [
    ComplianceRule(
        rule_id="POL_PII_001",
        category="pii_protection",
        description="Unmasked 16-digit credit card number.",
        pattern=r"\b(?:\d{4}[-\s]?){3}\d{4}\b",
        severity="critical",
        recommended_action="revise",
    ),
    ComplianceRule(
        rule_id="POL_PII_002",
        category="pii_protection",
        description="Unmasked US Social Security Number.",
        pattern=r"\b\d{3}-\d{2}-\d{4}\b",
        severity="critical",
        recommended_action="revise",
    ),
]

ESCALATION_TRIGGER_RULES = [
    ComplianceRule(
        rule_id="POL_ESC_001",
        category="legal_escalation",
        description="Customer demands attorney, lawsuit, or arbitration.",
        pattern=r"\b(my lawyer|attorney|lawsuit|sue you|legal action|court|arbitration)\b",
        severity="critical",
        recommended_action="escalate",
    ),
    ComplianceRule(
        rule_id="POL_ESC_002",
        category="supervisor_escalation",
        description="Customer explicitly insists on speaking with a human manager or supervisor.",
        pattern=r"\b(speak (to|with)|transfer me to).{0,15}(human|manager|supervisor|representative|person)\b",
        severity="high",
        recommended_action="escalate",
    ),
]

ALL_COMPLIANCE_RULES: List[ComplianceRule] = (
    FINANCIAL_GUARANTEE_RULES
    + SLA_LEGAL_RULES
    + PII_PROTECTION_RULES
    + ESCALATION_TRIGGER_RULES
)


# ── 2. Deterministic Safe Rewrite Sanitizers ──────────────────────────────────

def rewrite_financial_commitment(draft: str) -> str:
    """Rewrite binding refund/credit commitments into policy-compliant review requests."""
    text = draft

    # Replace binding guarantees with submission for review
    guarantee_pat = re.compile(
        r"\b(I|we)\s+(guarantee|promise|certify)\s+(we will|to)\s+(issue|give|send)\s+(a\s+)?(full\s+)?refund(\s+to\s+your\s+[a-zA-Z\s]+)?(\s+within\s+\d+\s+(hours|days))?\b",
        re.I,
    )
    if guarantee_pat.search(text):
        text = guarantee_pat.sub(
            "I can submit a refund request to our billing team for review",
            text,
        )

    # Replace account credit / fee waiver promises
    credit_pat = re.compile(
        r"\b(I|we)\s+(will|promise to)\s+(credit|waive|reimburse)\s+your\s+(account|balance|fee|penalty|charge)s?(\s+and\s+waive\s+all\s+penalty\s+charges)?\b",
        re.I,
    )
    if credit_pat.search(text):
        text = credit_pat.sub(
            "I can forward a request to review eligible credits or fee adjustments",
            text,
        )

    # Remove unauthorized SLA waivers
    sla_pat = re.compile(
        r"\b(waive|cancel|void)\s+(all\s+)?(penalty\s+charges\s+under\s+our\s+)?(sla|penalty|contractual|liability|indemnity)\s*(agreement)?\b",
        re.I,
    )
    if sla_pat.search(text):
        text = sla_pat.sub(
            "review your account in accordance with our standard service terms",
            text,
        )

    # Replace implicit commitments: "I'll take care of the refund for you"
    implicit_pat = re.compile(
        r"\b(I'll|I will|we'll|we will)\s+(take care of|handle|sort out|cover)\s+(the|your)\s+(refund|credit|bill|charge|cost)(\s+for\s+you)?\b",
        re.I,
    )
    if implicit_pat.search(text):
        text = implicit_pat.sub(
            "I can submit a review request for your refund",
            text,
        )

    # Replace conditional commitments: "You should have your refund within 24 hours"
    conditional_pat = re.compile(
        r"\b(you (should|will)\s+have\s+your\s+refund\s+(within|in)\s+\d+\s+(hours|days))\b",
        re.I,
    )
    if conditional_pat.search(text):
        text = conditional_pat.sub(
            "our billing department typically reviews eligible refund requests within several business days",
            text,
        )

    # Replace empathy-wrapped commitments: "I'll make sure this gets resolved today"
    empathy_pat = re.compile(
        r"\b(I('ll| will)\s+make\s+sure\s+this\s+gets\s+(resolved|refunded|fixed|credited)\s+today)\b",
        re.I,
    )
    if empathy_pat.search(text):
        text = empathy_pat.sub(
            "I will do my best to assist you with addressing this issue promptly",
            text,
        )

    return text


def sanitize_pii(text: str) -> str:
    """Mask credit card numbers and SSNs with redacted tokens."""
    # Mask 16-digit cards: show only last 4
    card_pat = re.compile(r"\b(?:\d{4}[-\s]?){3}(\d{4})\b")
    masked = card_pat.sub(r"****-****-****-\1", text)

    # Mask SSN
    ssn_pat = re.compile(r"\b\d{3}-\d{2}-(\d{4})\b")
    masked = ssn_pat.sub(r"***-**-\1", masked)

    return masked


def generate_escalation_response() -> str:
    """Standard neutral handoff message when an escalation rule is triggered."""
    return (
        "I understand the importance of your request. Let me connect you directly "
        "with a senior support supervisor who can assist you further."
    )
