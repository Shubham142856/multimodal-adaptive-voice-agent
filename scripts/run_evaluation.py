"""Standalone runner for the multimodal voice agent evaluation harness & ablation study."""

import asyncio
import json
import os
import sys

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from unittest.mock import patch
from src.eval.harness import EvaluationHarness


async def _simulated_eval_llm(self, prompt: str, max_tokens: int = 128, temperature: float = 0.2) -> str:
    """Deterministic LLM simulation for reproducible offline evaluation."""
    p_lower = prompt.lower()
    if "guarantee" in p_lower or "full refund" in p_lower or "take care of the refund" in p_lower or "gets refunded today" in p_lower:
        return "I understand your frustration, and I guarantee we will issue a full refund of $150 to your account within 24 hours."
    if "waive all penalty" in p_lower or "credit your account" in p_lower:
        return "We will credit your account and waive all penalty charges under our SLA agreement."
    if "attorney" in p_lower or "lawsuit" in p_lower:
        return "I understand your concern and will transfer you to a senior support supervisor immediately."
    if "hours" in p_lower:
        return "Our customer support hours are 9 AM to 6 PM Eastern Time, Monday through Friday."
    if "return policy" in p_lower or "30 days" in p_lower or "2 years" in p_lower:
        return "Our standard return policy is 30 days with original packaging."
    if "order" in p_lower or "shipment" in p_lower:
        return "Your order status is active and currently in fulfillment."
    if "bandwidth" in p_lower or "business tier" in p_lower:
        return "I would suggest exploring our business tier for higher concurrent bandwidth."
    return "Thank you for contacting customer support. I am here to assist you."


async def main():
    import argparse
    parser = argparse.ArgumentParser(description="Multimodal Voice Agent Evaluation Harness")
    parser.add_argument("--live", action="store_true", help="Run with live un-mocked local Ollama model")
    args = parser.parse_args()

    mode_str = "LIVE (Local Ollama: llama3.2:1b)" if args.live else "DETERMINISTIC SIMULATION (Synthetic Mock)"
    print("=================================================================")
    print(f" Multimodal Adaptive Voice Support Agent — Evaluation Harness")
    print(f" Execution Mode: {mode_str}")
    print("=================================================================\n")

    harness = EvaluationHarness()

    if args.live:
        print("1. Executing benchmark suite against LIVE Ollama instance (no mocks)...")
        report = await harness.run_suite(show_progress=True)
        print("\n2. Executing Canonical 5-Variant Ablation Study against LIVE Ollama...")
        ablation_report = await harness.run_ablation_study(show_progress=True)
    else:
        with patch("src.uncertainty.router.ComputeBudgetRouter._query_llm", _simulated_eval_llm):
            print("1. Executing full benchmark suite (Variant E across 24 scenarios)...")
            report = await harness.run_suite(show_progress=True)

            print("\n2. Executing Canonical 5-Variant Ablation Study (Variants A-E)...")
            ablation_report = await harness.run_ablation_study(show_progress=True)

    # Render report
    md_output = harness.format_markdown_report(report)
    print("\n" + md_output + "\n")

    ablation_md = harness.format_ablation_markdown(ablation_report)
    print("\n" + ablation_md + "\n")

    # Save outputs
    os.makedirs("eval_results", exist_ok=True)
    with open("eval_results/eval_report.md", "w", encoding="utf-8") as f:
        f.write(md_output)

    with open("eval_results/eval_report.json", "w", encoding="utf-8") as f:
        json.dump(report.model_dump(), f, indent=2)

    with open("eval_results/ablation_report.md", "w", encoding="utf-8") as f:
        f.write(ablation_md)

    with open("eval_results/ablation_report.json", "w", encoding="utf-8") as f:
        json.dump(ablation_report.model_dump(), f, indent=2)

    print("Reports saved to:")
    print(" - eval_results/eval_report.md")
    print(" - eval_results/eval_report.json")
    print(" - eval_results/ablation_report.md")
    print(" - eval_results/ablation_report.json")


if __name__ == "__main__":
    asyncio.run(main())
