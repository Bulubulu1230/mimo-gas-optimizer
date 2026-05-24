"""
MiMo Gas Optimizer - Gas Fee Optimization Tool
Analyzes gas prices and suggests optimal timing for transactions.
Built with MiMo V2.5 by Nous Research.
"""

import json
import time
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum

from gas_tracker import GasTracker, GasSnapshot
from predictions import GasPredictor, PredictionResult

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class Priority(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


@dataclass
class GasRecommendation:
    """Gas fee recommendation for a transaction."""
    priority: Priority
    max_fee_per_gas: int  # in gwei
    max_priority_fee: int  # in gwei
    estimated_cost_eth: float
    estimated_cost_usd: float
    estimated_wait_time: str
    confidence: float
    reasoning: str
    optimal_window: Optional[str] = None


@dataclass
class OptimizationResult:
    """Result of gas optimization analysis."""
    current_gas: GasSnapshot
    recommendations: Dict[str, GasRecommendation]
    prediction: PredictionResult
    historical_context: Dict
    savings_estimate: float
    optimal_time: Optional[str] = None


class GasOptimizer:
    """Main gas fee optimization engine."""

    # Typical gas usage for common operations
    GAS_ESTIMATES = {
        "eth_transfer": 21000,
        "erc20_transfer": 65000,
        "erc20_approve": 46000,
        "uniswap_swap": 150000,
        "nft_mint": 150000,
        "contract_deploy": 1500000,
        "aave_deposit": 200000,
        "aave_borrow": 300000,
        "compound_supply": 250000,
        "opensea_listing": 250000,
    }

    PRIORITY_CONFIGS = {
        Priority.LOW: {"percentile": 25, "multiplier": 1.0, "wait": "5-30 minutes"},
        Priority.MEDIUM: {"percentile": 50, "multiplier": 1.1, "wait": "1-5 minutes"},
        Priority.HIGH: {"percentile": 75, "multiplier": 1.25, "wait": "< 1 minute"},
        Priority.URGENT: {"percentile": 95, "multiplier": 1.5, "wait": "Next block"},
    }

    def __init__(self, rpc_url: str = None, eth_price: float = 2000.0):
        self.tracker = GasTracker(rpc_url=rpc_url)
        self.predictor = GasPredictor()
        self.eth_price = eth_price

    def optimize(
        self,
        tx_type: str = "erc20_transfer",
        custom_gas_limit: int = None,
        urgency: str = "medium",
    ) -> OptimizationResult:
        """Get optimized gas recommendations."""
        # Collect current and historical data
        current = self.tracker.get_current_gas()
        history = self.tracker.get_gas_history(hours=24)

        # Update ETH price
        self.eth_price = self.tracker.get_eth_price() or self.eth_price

        # Get prediction
        prediction = self.predictor.predict(history)

        # Calculate recommendations for each priority
        gas_limit = custom_gas_limit or self.GAS_ESTIMATES.get(tx_type, 21000)
        recommendations = {}

        for priority, config in self.PRIORITY_CONFIGS.items():
            rec = self._calculate_recommendation(
                current, history, prediction, gas_limit, priority, config
            )
            recommendations[priority.value] = rec

        # Find optimal time
        optimal_time = self._find_optimal_window(history, prediction)

        # Calculate savings (between urgent and optimal)
        urgent_cost = recommendations["urgent"].estimated_cost_usd
        low_cost = recommendations["low"].estimated_cost_usd
        savings = urgent_cost - low_cost

        # Historical context
        hist_context = self._build_historical_context(history)

        return OptimizationResult(
            current_gas=current,
            recommendations=recommendations,
            prediction=prediction,
            historical_context=hist_context,
            savings_estimate=savings,
            optimal_time=optimal_time,
        )

    def _calculate_recommendation(
        self,
        current: GasSnapshot,
        history: List[GasSnapshot],
        prediction: PredictionResult,
        gas_limit: int,
        priority: Priority,
        config: Dict,
    ) -> GasRecommendation:
        """Calculate gas recommendation for a priority level."""
        # Base fee from current state
        base_fee = current.base_fee_gwei

        # Use historical percentile
        if history:
            sorted_fees = sorted([s.base_fee_gwei for s in history])
            idx = int(len(sorted_fees) * config["percentile"] / 100)
            historical_fee = sorted_fees[min(idx, len(sorted_fees) - 1)]
        else:
            historical_fee = base_fee

        # Weight between current and prediction
        if prediction.trend == "increasing":
            weight = 0.7  # More weight on current (rising)
        elif prediction.trend == "decreasing":
            weight = 0.3  # Less weight on current (falling)
        else:
            weight = 0.5

        suggested_fee = (base_fee * weight + historical_fee * (1 - weight)) * config["multiplier"]
        max_fee = int(suggested_fee * 1.5)
        priority_fee = int(max(1, suggested_fee * 0.1))

        # Calculate costs
        cost_eth = (max_fee * gas_limit) / 1e9
        cost_usd = cost_eth * self.eth_price

        # Build reasoning
        reasoning = self._build_reasoning(priority, current, prediction, config)

        return GasRecommendation(
            priority=priority,
            max_fee_per_gas=max_fee,
            max_priority_fee=priority_fee,
            estimated_cost_eth=cost_eth,
            estimated_cost_usd=cost_usd,
            estimated_wait_time=config["wait"],
            confidence=prediction.confidence,
            reasoning=reasoning,
        )

    def _find_optimal_window(self, history: List[GasSnapshot], prediction: PredictionResult) -> Optional[str]:
        """Find the optimal time window for low gas."""
        if not history:
            return None

        # Analyze hourly patterns
        hourly_avg: Dict[int, List[float]] = {}
        for snap in history:
            hour = snap.hour_of_day
            if hour not in hourly_avg:
                hourly_avg[hour] = []
            hourly_avg[hour].append(snap.base_fee_gwei)

        # Find hours with lowest average gas
        hour_averages = {h: sum(vals)/len(vals) for h, vals in hourly_avg.items()}
        if not hour_averages:
            return None

        best_hour = min(hour_averages, key=hour_averages.get)
        current_hour = datetime.now().hour

        if best_hour > current_hour:
            hours_until = best_hour - current_hour
        elif best_hour < current_hour:
            hours_until = (24 - current_hour) + best_hour
        else:
            return "Now (current hour is historically optimal)"

        avg_fee = hour_averages[best_hour]
        return f"~{hours_until}h from now (around {best_hour:02d}:00 UTC, avg {avg_fee:.0f} gwei)"

    def _build_reasoning(self, priority: Priority, current: GasSnapshot, prediction: PredictionResult, config: Dict) -> str:
        """Build human-readable reasoning for recommendation."""
        parts = []
        parts.append(f"Priority: {priority.value.upper()}")
        parts.append(f"Current base fee: {current.base_fee_gwei:.1f} gwei")
        parts.append(f"Gas trend: {prediction.trend}")

        if prediction.trend == "decreasing":
            parts.append("Gas prices are trending down - waiting may save more.")
        elif prediction.trend == "increasing":
            parts.append("Gas prices are rising - transacting sooner is recommended.")

        parts.append(f"Confidence: {prediction.confidence:.0%}")
        return " | ".join(parts)

    def _build_historical_context(self, history: List[GasSnapshot]) -> Dict:
        """Build historical context summary."""
        if not history:
            return {}

        fees = [s.base_fee_gwei for s in history]
        return {
            "period_hours": len(history),
            "min_fee_gwei": min(fees),
            "max_fee_gwei": max(fees),
            "avg_fee_gwei": sum(fees) / len(fees),
            "current_vs_avg": fees[-1] / (sum(fees) / len(fees)) if fees else 1.0,
        }

    def estimate_operation_cost(self, operation: str, priority: str = "medium") -> Dict:
        """Estimate cost for a specific operation."""
        gas_limit = self.GAS_ESTIMATES.get(operation, 21000)
        result = self.optimize(tx_type=operation, urgency=priority)

        rec = result.recommendations.get(priority, result.recommendations["medium"])
        return {
            "operation": operation,
            "gas_limit": gas_limit,
            "max_fee_gwei": rec.max_fee_per_gas,
            "cost_eth": rec.estimated_cost_eth,
            "cost_usd": rec.estimated_cost_usd,
            "priority": priority,
        }

    def compare_priorities(self, tx_type: str = "erc20_transfer") -> List[Dict]:
        """Compare costs across all priority levels."""
        result = self.optimize(tx_type=tx_type)
        comparisons = []

        for name, rec in result.recommendations.items():
            comparisons.append({
                "priority": name,
                "max_fee_gwei": rec.max_fee_per_gas,
                "cost_eth": rec.estimated_cost_eth,
                "cost_usd": rec.estimated_cost_usd,
                "wait_time": rec.estimated_wait_time,
            })

        return comparisons

    def format_recommendation(self, result: OptimizationResult) -> str:
        """Format optimization result as readable text."""
        lines = []
        lines.append("=" * 60)
        lines.append("  MiMo Gas Optimizer - Recommendation Report")
        lines.append("=" * 60)
        lines.append(f"\n  Current Base Fee: {result.current_gas.base_fee_gwei:.1f} gwei")
        lines.append(f"  ETH Price: ${self.eth_price:,.2f}")
        lines.append(f"  Gas Trend: {result.prediction.trend}")
        lines.append(f"  Prediction Confidence: {result.prediction.confidence:.0%}")

        if result.optimal_time:
            lines.append(f"\n  🕐 Optimal Time: {result.optimal_time}")

        lines.append(f"\n  {'Priority':<10} {'Max Fee':>10} {'Cost (ETH)':>12} {'Cost (USD)':>12} {'Wait Time':>15}")
        lines.append(f"  {'-'*60}")

        for name, rec in result.recommendations.items():
            lines.append(
                f"  {name.upper():<10} {rec.max_fee_per_gas:>8} gwei "
                f"{rec.estimated_cost_eth:>12.6f} ${rec.estimated_cost_usd:>10.4f} "
                f"{rec.estimated_wait_time:>15}"
            )

        lines.append(f"\n  💰 Potential Savings: ${result.savings_estimate:.4f} (low vs urgent)")

        hist = result.historical_context
        if hist:
            lines.append(f"\n  24h Historical Context:")
            lines.append(f"    Min: {hist.get('min_fee_gwei', 0):.1f} gwei")
            lines.append(f"    Max: {hist.get('max_fee_gwei', 0):.1f} gwei")
            lines.append(f"    Avg: {hist.get('avg_fee_gwei', 0):.1f} gwei")

        lines.append("\n" + "=" * 60)
        return "\n".join(lines)

    def export_report(self, result: OptimizationResult, filepath: str):
        """Export optimization report to JSON."""
        data = {
            "current_gas": {
                "base_fee_gwei": result.current_gas.base_fee_gwei,
                "priority_fee_gwei": result.current_gas.priority_fee_gwei,
            },
            "recommendations": {
                name: {
                    "max_fee_gwei": rec.max_fee_per_gas,
                    "priority_fee_gwei": rec.max_priority_fee,
                    "cost_eth": rec.estimated_cost_eth,
                    "cost_usd": rec.estimated_cost_usd,
                    "wait_time": rec.estimated_wait_time,
                    "reasoning": rec.reasoning,
                }
                for name, rec in result.recommendations.items()
            },
            "prediction": {
                "trend": result.prediction.trend,
                "confidence": result.prediction.confidence,
                "next_hour_estimate": result.prediction.next_hour_estimate,
            },
            "savings_estimate_usd": result.savings_estimate,
            "optimal_time": result.optimal_time,
            "generated_at": datetime.now().isoformat(),
        }

        with open(filepath, "w") as f:
            json.dump(data, f, indent=2)
        logger.info(f"Report exported to {filepath}")


def main():
    """CLI entry point for gas optimizer."""
    import argparse

    parser = argparse.ArgumentParser(description="MiMo Gas Optimizer - Gas Fee Optimization Tool")
    parser.add_argument("--rpc", help="RPC URL")
    parser.add_argument("--type", default="erc20_transfer",
                       choices=list(GasOptimizer.GAS_ESTIMATES.keys()),
                       help="Transaction type")
    parser.add_argument("--urgency", default="medium", choices=["low", "medium", "high", "urgent"],
                       help="Urgency level")
    parser.add_argument("--compare", action="store_true", help="Compare all priority levels")
    parser.add_argument("--export", help="Export report to file")
    parser.add_argument("--eth-price", type=float, default=2000.0, help="ETH price in USD")

    args = parser.parse_args()

    optimizer = GasOptimizer(rpc_url=args.rpc, eth_price=args.eth_price)

    if args.compare:
        comparisons = optimizer.compare_priorities(args.type)
        print(f"\nGas Cost Comparison for {args.type}:\n")
        for c in comparisons:
            print(f"  {c['priority'].upper():<10} ${c['cost_usd']:.4f} ({c['cost_eth']:.6f} ETH) - Wait: {c['wait_time']}")
    else:
        result = optimizer.optimize(tx_type=args.type, urgency=args.urgency)
        print(optimizer.format_recommendation(result))

        if args.export:
            optimizer.export_report(result, args.export)


if __name__ == "__main__":
    main()
