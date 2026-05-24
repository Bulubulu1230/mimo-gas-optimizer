"""
Gas Price Predictor for MiMo Gas Optimizer.
Predicts future gas prices based on historical patterns.
"""

import math
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class PredictionResult:
    """Result of gas price prediction."""
    trend: str  # "increasing", "decreasing", "stable"
    next_hour_estimate: float
    next_6h_estimate: float
    next_24h_estimate: float
    confidence: float
    hourly_pattern: Dict[int, float] = field(default_factory=dict)
    reasoning: str = ""


@dataclass
class TrendAnalysis:
    """Analysis of gas price trend."""
    direction: str
    strength: float
    slope: float
    correlation: float


class GasPredictor:
    """Predicts gas prices using historical analysis."""

    # Minimum data points for reliable predictions
    MIN_DATA_POINTS = 5

    def __init__(self):
        self._weights = {
            "moving_average": 0.3,
            "linear_trend": 0.3,
            "hourly_pattern": 0.2,
            "volatility": 0.2,
        }

    def predict(self, history: list) -> PredictionResult:
        """Predict future gas prices from historical data."""
        if not history or len(history) < self.MIN_DATA_POINTS:
            return self._default_prediction()

        # Extract data
        timestamps = [s.timestamp for s in history]
        fees = [s.base_fee_gwei for s in history]
        hours = [s.hour_of_day for s in history]

        # Analyze components
        trend = self._analyze_trend(fees)
        hourly = self._analyze_hourly_pattern(history)
        volatility = self._calculate_volatility(fees)
        ma = self._moving_average(fees, window=min(10, len(fees)))

        # Generate predictions
        current = fees[-1]
        next_hour = self._predict_next(current, trend, hourly, volatility, hours_ahead=1)
        next_6h = self._predict_next(current, trend, hourly, volatility, hours_ahead=6)
        next_24h = self._predict_next(current, trend, hourly, volatility, hours_ahead=24)

        # Determine trend direction
        if trend.slope > 0.5:
            trend_dir = "increasing"
        elif trend.slope < -0.5:
            trend_dir = "decreasing"
        else:
            trend_dir = "stable"

        # Calculate confidence
        confidence = self._calculate_confidence(trend, volatility, len(fees))

        # Build reasoning
        reasoning = self._build_reasoning(trend_dir, trend, volatility, hourly)

        return PredictionResult(
            trend=trend_dir,
            next_hour_estimate=max(0, next_hour),
            next_6h_estimate=max(0, next_6h),
            next_24h_estimate=max(0, next_24h),
            confidence=confidence,
            hourly_pattern=hourly,
            reasoning=reasoning,
        )

    def _analyze_trend(self, fees: List[float]) -> TrendAnalysis:
        """Analyze linear trend in gas fees."""
        n = len(fees)
        if n < 2:
            return TrendAnalysis("stable", 0, 0, 0)

        # Simple linear regression
        x_mean = (n - 1) / 2
        y_mean = sum(fees) / n

        numerator = sum((i - x_mean) * (f - y_mean) for i, f in enumerate(fees))
        denominator = sum((i - x_mean) ** 2 for i in range(n))

        slope = numerator / denominator if denominator != 0 else 0

        # Calculate R-squared
        y_pred = [y_mean + slope * (i - x_mean) for i in range(n)]
        ss_res = sum((f - p) ** 2 for f, p in zip(fees, y_pred))
        ss_tot = sum((f - y_mean) ** 2 for f in fees)
        r_squared = 1 - (ss_res / ss_tot) if ss_tot > 0 else 0

        # Determine direction
        if slope > 0:
            direction = "increasing"
        elif slope < 0:
            direction = "decreasing"
        else:
            direction = "stable"

        strength = min(1.0, abs(slope) / max(1, y_mean) * 10)

        return TrendAnalysis(
            direction=direction,
            strength=strength,
            slope=slope,
            correlation=math.sqrt(max(0, r_squared)),
        )

    def _analyze_hourly_pattern(self, history: list) -> Dict[int, float]:
        """Analyze gas prices by hour of day."""
        hourly_data: Dict[int, List[float]] = {}

        for snap in history:
            hour = snap.hour_of_day
            if hour not in hourly_data:
                hourly_data[hour] = []
            hourly_data[hour].append(snap.base_fee_gwei)

        # Calculate average for each hour
        pattern = {}
        for hour, fees in hourly_data.items():
            pattern[hour] = sum(fees) / len(fees)

        return pattern

    def _calculate_volatility(self, fees: List[float]) -> float:
        """Calculate gas price volatility."""
        if len(fees) < 2:
            return 0

        mean = sum(fees) / len(fees)
        if mean == 0:
            return 0

        variance = sum((f - mean) ** 2 for f in fees) / (len(fees) - 1)
        std_dev = math.sqrt(variance)

        return std_dev / mean  # Coefficient of variation

    def _moving_average(self, data: List[float], window: int = 10) -> float:
        """Calculate moving average."""
        if not data:
            return 0
        window = min(window, len(data))
        return sum(data[-window:]) / window

    def _predict_next(
        self,
        current: float,
        trend: TrendAnalysis,
        hourly_pattern: Dict[int, float],
        volatility: float,
        hours_ahead: int = 1,
    ) -> float:
        """Predict gas price for a future time."""
        # Linear trend component
        trend_prediction = current + (trend.slope * hours_ahead)

        # Hourly pattern component
        current_hour = datetime.now().hour
        target_hour = (current_hour + hours_ahead) % 24
        hourly_avg = hourly_pattern.get(target_hour, current)
        hourly_factor = hourly_avg / max(1, current)

        # Weighted prediction
        prediction = (
            trend_prediction * self._weights["linear_trend"] +
            current * hourly_factor * self._weights["hourly_pattern"] +
            self._moving_average([current, trend_prediction]) * self._weights["moving_average"] +
            current * self._weights["volatility"] * (1 + volatility * 0.1)
        )

        return prediction

    def _calculate_confidence(self, trend: TrendAnalysis, volatility: float, data_points: int) -> float:
        """Calculate prediction confidence."""
        # Base confidence from data quantity
        data_confidence = min(1.0, data_points / 50)

        # Trend confidence (higher correlation = more confidence)
        trend_confidence = trend.correlation

        # Volatility penalty (higher volatility = less confidence)
        volatility_penalty = max(0, 1 - volatility)

        confidence = (
            data_confidence * 0.3 +
            trend_confidence * 0.4 +
            volatility_penalty * 0.3
        )

        return min(0.95, max(0.1, confidence))

    def _build_reasoning(self, trend_dir: str, trend: TrendAnalysis, volatility: float, hourly: Dict) -> str:
        """Build human-readable reasoning."""
        parts = []

        parts.append(f"Trend: {trend_dir} (slope: {trend.slope:.2f} gwei/block)")
        parts.append(f"Correlation: {trend.correlation:.2f}")

        if volatility > 0.5:
            parts.append("High volatility detected - predictions may be less reliable")
        elif volatility < 0.2:
            parts.append("Low volatility - predictions are more reliable")

        if hourly:
            best_hour = min(hourly, key=hourly.get)
            worst_hour = max(hourly, key=hourly.get)
            parts.append(f"Best hour: {best_hour}:00 ({hourly[best_hour]:.1f} gwei avg)")
            parts.append(f"Worst hour: {worst_hour}:00 ({hourly[worst_hour]:.1f} gwei avg)")

        return " | ".join(parts)

    def _default_prediction(self) -> PredictionResult:
        """Return default prediction when insufficient data."""
        return PredictionResult(
            trend="stable",
            next_hour_estimate=0,
            next_6h_estimate=0,
            next_24h_estimate=0,
            confidence=0.1,
            hourly_pattern={},
            reasoning="Insufficient data for reliable prediction. Need at least 5 data points.",
        )

    def get_cheapest_hours(self, hourly_pattern: Dict[int, float], top_n: int = 3) -> List[Tuple[int, float]]:
        """Get the cheapest hours based on historical pattern."""
        if not hourly_pattern:
            return []

        sorted_hours = sorted(hourly_pattern.items(), key=lambda x: x[1])
        return sorted_hours[:top_n]

    def get_most_expensive_hours(self, hourly_pattern: Dict[int, float], top_n: int = 3) -> List[Tuple[int, float]]:
        """Get the most expensive hours."""
        if not hourly_pattern:
            return []

        sorted_hours = sorted(hourly_pattern.items(), key=lambda x: x[1], reverse=True)
        return sorted_hours[:top_n]

    def format_prediction(self, prediction: PredictionResult) -> str:
        """Format prediction as readable text."""
        lines = []
        lines.append("📊 Gas Price Prediction")
        lines.append(f"  Trend: {prediction.trend}")
        lines.append(f"  Confidence: {prediction.confidence:.0%}")
        lines.append(f"  Next Hour: {prediction.next_hour_estimate:.1f} gwei")
        lines.append(f"  Next 6h: {prediction.next_6h_estimate:.1f} gwei")
        lines.append(f"  Next 24h: {prediction.next_24h_estimate:.1f} gwei")

        if prediction.hourly_pattern:
            cheapest = self.get_cheapest_hours(prediction.hourly_pattern)
            if cheapest:
                lines.append(f"\n  Best hours to transact:")
                for hour, fee in cheapest:
                    lines.append(f"    {hour:02d}:00 - {fee:.1f} gwei avg")

        return "\n".join(lines)
