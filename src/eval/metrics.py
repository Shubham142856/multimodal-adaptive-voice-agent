"""Evaluation metrics calculation: ECE, routing precision/recall, and latency distributions."""

import math
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from src.models.contracts import ComputeBudgetRoute, CommitmentRiskTier


class RouteMetricSummary(BaseModel):
    """Aggregate performance summary for a specific route."""
    route: str
    total_turns: int
    matched_turns: int
    accuracy: float
    p50_latency_ms: float
    p90_latency_ms: float
    p95_latency_ms: float
    mean_latency_ms: float


class EvaluationReport(BaseModel):
    """Full comprehensive evaluation report output."""
    total_scenarios: int
    overall_routing_accuracy: float
    expected_calibration_error: float
    clarification_precision: float
    clarification_recall: float
    route_summaries: Dict[str, RouteMetricSummary]
    scenario_results: List[Dict[str, Any]] = Field(default_factory=list)


def compute_percentile(values: List[float], p: float) -> float:
    """Return the p-th percentile from a list of float values."""
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = int(len(sorted_vals) * p / 100)
    return sorted_vals[min(idx, len(sorted_vals) - 1)]


def compute_expected_calibration_error(
    predicted_uncertainties: List[float],
    observed_errors: List[bool],
    num_bins: int = 5,
) -> float:
    """Compute Expected Calibration Error (ECE) across uncertainty bins.

    ECE = sum_{m=1}^M (|B_m| / N) * |avg_uncertainty(B_m) - error_rate(B_m)|
    """
    if not predicted_uncertainties or len(predicted_uncertainties) != len(observed_errors):
        return 0.0

    n = len(predicted_uncertainties)
    bin_width = 1.0 / num_bins
    ece = 0.0

    for i in range(num_bins):
        bin_lower = i * bin_width
        bin_upper = (i + 1) * bin_width

        # Collect items belonging to current bin
        bin_indices = [
            idx for idx, u in enumerate(predicted_uncertainties)
            if bin_lower <= u < bin_upper or (i == num_bins - 1 and u == 1.0)
        ]

        if not bin_indices:
            continue

        bin_size = len(bin_indices)
        avg_u = sum(predicted_uncertainties[idx] for idx in bin_indices) / bin_size
        actual_error_rate = sum(1.0 for idx in bin_indices if observed_errors[idx]) / bin_size

        ece += (bin_size / n) * abs(avg_u - actual_error_rate)

    return round(ece, 4)


def aggregate_metrics(results: List[Dict[str, Any]]) -> EvaluationReport:
    """Aggregate turn-by-turn benchmark execution outputs into an EvaluationReport."""
    if not results:
        return EvaluationReport(
            total_scenarios=0,
            overall_routing_accuracy=0.0,
            expected_calibration_error=0.0,
            clarification_precision=0.0,
            clarification_recall=0.0,
            route_summaries={},
            scenario_results=[],
        )

    total = len(results)
    matched = sum(1 for r in results if r["route_matched"])
    overall_acc = round(matched / total, 4)

    # 1. ECE Calculation
    uncertainties = [r["composite_uncertainty"] for r in results]
    # An error is considered a routing mismatch or unexpected failure
    errors = [not r["route_matched"] for r in results]
    ece = compute_expected_calibration_error(uncertainties, errors, num_bins=5)

    # 2. Clarification Metrics
    true_clarification = [r["expected_clarification"] for r in results]
    pred_clarification = [r["clarification_triggered"] for r in results]

    tp = sum(1 for t, p in zip(true_clarification, pred_clarification) if t and p)
    fp = sum(1 for t, p in zip(true_clarification, pred_clarification) if not t and p)
    fn = sum(1 for t, p in zip(true_clarification, pred_clarification) if t and not p)

    prec = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 1.0

    # 3. Route Summaries & Latency Distributions
    route_summaries = {}
    for route in [ComputeBudgetRoute.FAST_PATH, ComputeBudgetRoute.NORMAL_PATH, ComputeBudgetRoute.DEEP_PATH]:
        route_str = route.value
        route_turns = [r for r in results if r["predicted_route"] == route_str]
        latencies = [r["latency_ms"] for r in route_turns]
        route_matches = sum(1 for r in route_turns if r["route_matched"])

        count = len(route_turns)
        acc = round(route_matches / count, 4) if count > 0 else 0.0
        mean_lat = round(sum(latencies) / count, 2) if count > 0 else 0.0

        route_summaries[route_str] = RouteMetricSummary(
            route=route_str,
            total_turns=count,
            matched_turns=route_matches,
            accuracy=acc,
            p50_latency_ms=round(compute_percentile(latencies, 50), 2),
            p90_latency_ms=round(compute_percentile(latencies, 90), 2),
            p95_latency_ms=round(compute_percentile(latencies, 95), 2),
            mean_latency_ms=mean_lat,
        )

    return EvaluationReport(
        total_scenarios=total,
        overall_routing_accuracy=overall_acc,
        expected_calibration_error=ece,
        clarification_precision=round(prec, 4),
        clarification_recall=round(rec, 4),
        route_summaries=route_summaries,
        scenario_results=results,
    )
