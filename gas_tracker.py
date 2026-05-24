"""
Gas Tracker for MiMo Gas Optimizer.
Tracks and records gas prices from the Ethereum network.
"""

import time
import logging
import json
import os
from typing import Dict, List, Optional
from dataclasses import dataclass, field
from datetime import datetime
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


@dataclass
class GasSnapshot:
    """Point-in-time gas price snapshot."""
    timestamp: int
    base_fee_gwei: float
    priority_fee_gwei: float
    gas_price_gwei: float
    block_number: int = 0
    pending_tx_count: int = 0
    hour_of_day: int = 0

    def __post_init__(self):
        if self.hour_of_day == 0:
            self.hour_of_day = datetime.fromtimestamp(self.timestamp).hour


@dataclass
class BlockGasData:
    """Gas data from a specific block."""
    block_number: int
    timestamp: int
    base_fee: int
    gas_used: int
    gas_limit: int
    utilization: float
    tx_count: int
    priority_fees: List[int] = field(default_factory=list)


class GasTracker:
    """Tracks gas prices and maintains historical data."""

    HISTORY_FILE = "gas_history.json"

    def __init__(self, rpc_url: str = None, history_path: str = None):
        self.rpc_url = rpc_url or "https://eth.llamarpc.com"
        self.history_path = history_path or self.HISTORY_FILE
        self._session = requests.Session()

        retry = Retry(total=3, backoff_factor=0.5, status_forcelist=[429, 500, 502, 503])
        adapter = HTTPAdapter(max_retries=retry)
        self._session.mount("http://", adapter)
        self._session.mount("https://", adapter)

        self._request_id = 0
        self._snapshots: List[GasSnapshot] = []
        self._load_history()

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _rpc_call(self, method: str, params: list = None) -> Optional[str]:
        """Make JSON-RPC call."""
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or [],
        }
        try:
            resp = self._session.post(self.rpc_url, json=payload, timeout=30)
            resp.raise_for_status()
            data = resp.json()
            if "error" in data:
                logger.error(f"RPC error: {data['error']}")
                return None
            return data.get("result")
        except Exception as e:
            logger.error(f"RPC call failed: {e}")
            return None

    def get_current_gas(self) -> GasSnapshot:
        """Get current gas prices."""
        # Get latest block for base fee
        block_result = self._rpc_call("eth_getBlockByNumber", ["latest", False])
        base_fee_gwei = 0
        block_number = 0

        if block_result:
            block = json.loads(block_result) if isinstance(block_result, str) else block_result
            if block:
                base_fee = int(block.get("baseFeePerGas", "0x0"), 16)
                base_fee_gwei = base_fee / 1e9
                block_number = int(block.get("number", "0x0"), 16)

        # Get gas price
        gas_price_result = self._rpc_call("eth_gasPrice")
        gas_price_gwei = 0
        if gas_price_result:
            gas_price = int(gas_price_result, 16)
            gas_price_gwei = gas_price / 1e9

        # Estimate priority fee
        priority_fee_gwei = max(0, gas_price_gwei - base_fee_gwei)

        snapshot = GasSnapshot(
            timestamp=int(time.time()),
            base_fee_gwei=base_fee_gwei,
            priority_fee_gwei=priority_fee_gwei,
            gas_price_gwei=gas_price_gwei,
            block_number=block_number,
        )

        self._snapshots.append(snapshot)
        self._save_history()
        return snapshot

    def get_gas_history(self, hours: int = 24) -> List[GasSnapshot]:
        """Get historical gas data."""
        cutoff = int(time.time()) - (hours * 3600)
        return [s for s in self._snapshots if s.timestamp >= cutoff]

    def get_block_gas_data(self, block_number: int) -> Optional[BlockGasData]:
        """Get detailed gas data for a specific block."""
        block_hex = hex(block_number)
        result = self._rpc_call("eth_getBlockByNumber", [block_hex, True])

        if not result:
            return None

        block = json.loads(result) if isinstance(result, str) else result
        if not block:
            return None

        base_fee = int(block.get("baseFeePerGas", "0x0"), 16)
        gas_used = int(block.get("gasUsed", "0x0"), 16)
        gas_limit = int(block.get("gasLimit", "0x0"), 16)
        timestamp = int(block.get("timestamp", "0x0"), 16)
        txs = block.get("transactions", [])

        priority_fees = []
        for tx in txs:
            if isinstance(tx, dict):
                max_fee = int(tx.get("maxFeePerGas", "0x0"), 16)
                max_priority = int(tx.get("maxPriorityFeePerGas", "0x0"), 16)
                if max_priority > 0:
                    priority_fees.append(max_priority)

        return BlockGasData(
            block_number=block_number,
            timestamp=timestamp,
            base_fee=base_fee,
            gas_used=gas_used,
            gas_limit=gas_limit,
            utilization=gas_used / gas_limit if gas_limit > 0 else 0,
            tx_count=len(txs),
            priority_fees=priority_fees,
        )

    def get_gas_statistics(self, blocks: int = 100) -> Dict:
        """Get gas statistics over recent blocks."""
        latest_result = self._rpc_call("eth_blockNumber")
        if not latest_result:
            return {}

        latest = int(latest_result, 16)
        start = latest - blocks

        all_base_fees = []
        all_priority_fees = []
        utilization_rates = []
        tx_counts = []

        # Fetch in batches
        batch_size = 20
        for i in range(start, latest, batch_size):
            end = min(i + batch_size, latest)
            for block_num in range(i, end):
                data = self.get_block_gas_data(block_num)
                if data:
                    all_base_fees.append(data.base_fee / 1e9)
                    utilization_rates.append(data.utilization)
                    tx_counts.append(data.tx_count)
                    all_priority_fees.extend([f / 1e9 for f in data.priority_fees])

        if not all_base_fees:
            return {}

        return {
            "blocks_analyzed": len(all_base_fees),
            "base_fee": {
                "min": min(all_base_fees),
                "max": max(all_base_fees),
                "avg": sum(all_base_fees) / len(all_base_fees),
                "current": all_base_fees[-1] if all_base_fees else 0,
            },
            "priority_fee": {
                "min": min(all_priority_fees) if all_priority_fees else 0,
                "max": max(all_priority_fees) if all_priority_fees else 0,
                "avg": sum(all_priority_fees) / len(all_priority_fees) if all_priority_fees else 0,
            },
            "utilization": {
                "min": min(utilization_rates) if utilization_rates else 0,
                "max": max(utilization_rates) if utilization_rates else 0,
                "avg": sum(utilization_rates) / len(utilization_rates) if utilization_rates else 0,
            },
            "avg_txs_per_block": sum(tx_counts) / len(tx_counts) if tx_counts else 0,
        }

    def get_eth_price(self) -> Optional[float]:
        """Get current ETH price in USD."""
        try:
            resp = self._session.get(
                "https://api.coingecko.com/api/v3/simple/price?ids=ethereum&vs_currencies=usd",
                timeout=10,
            )
            resp.raise_for_status()
            return resp.json().get("ethereum", {}).get("usd")
        except Exception as e:
            logger.warning(f"Failed to get ETH price: {e}")
            return None

    def track_realtime(self, interval: int = 12, duration: int = 3600):
        """Track gas prices in real-time."""
        start = time.time()
        logger.info(f"Starting real-time gas tracking (interval: {interval}s, duration: {duration}s)")

        while time.time() - start < duration:
            snapshot = self.get_current_gas()
            ts = datetime.fromtimestamp(snapshot.timestamp).strftime("%H:%M:%S")
            logger.info(f"[{ts}] Base: {snapshot.base_fee_gwei:.1f} gwei | Priority: {snapshot.priority_fee_gwei:.1f} gwei | Total: {snapshot.gas_price_gwei:.1f} gwei")
            time.sleep(interval)

    def _load_history(self):
        """Load historical snapshots from file."""
        if os.path.exists(self.history_path):
            try:
                with open(self.history_path) as f:
                    data = json.load(f)
                self._snapshots = [
                    GasSnapshot(
                        timestamp=s["timestamp"],
                        base_fee_gwei=s["base_fee_gwei"],
                        priority_fee_gwei=s["priority_fee_gwei"],
                        gas_price_gwei=s["gas_price_gwei"],
                        block_number=s.get("block_number", 0),
                    )
                    for s in data.get("snapshots", [])
                ]
                # Keep only last 7 days
                cutoff = int(time.time()) - (7 * 86400)
                self._snapshots = [s for s in self._snapshots if s.timestamp >= cutoff]
                logger.info(f"Loaded {len(self._snapshots)} historical snapshots")
            except Exception as e:
                logger.warning(f"Failed to load history: {e}")

    def _save_history(self):
        """Save snapshots to file."""
        try:
            data = {
                "snapshots": [
                    {
                        "timestamp": s.timestamp,
                        "base_fee_gwei": s.base_fee_gwei,
                        "priority_fee_gwei": s.priority_fee_gwei,
                        "gas_price_gwei": s.gas_price_gwei,
                        "block_number": s.block_number,
                    }
                    for s in self._snapshots[-1000:]  # Keep last 1000
                ],
                "updated_at": datetime.now().isoformat(),
            }
            with open(self.history_path, "w") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save history: {e}")

    def clear_history(self):
        """Clear all historical data."""
        self._snapshots = []
        if os.path.exists(self.history_path):
            os.remove(self.history_path)
        logger.info("History cleared")
