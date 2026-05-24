# MiMo Gas Optimizer

Gas fee optimization tool that analyzes gas prices and suggests optimal timing for transactions on Ethereum.

## Features

- **Real-Time Tracking**: Monitor current gas prices
- **Price Prediction**: Predict future gas prices using trend analysis
- **Optimal Timing**: Find the best hours to transact
- **Priority Levels**: Low, Medium, High, and Urgent recommendations
- **Cost Estimation**: USD and ETH cost estimates for common operations
- **Historical Analysis**: 24-hour historical context with hourly patterns
- **Multiple Operations**: Support for ETH transfers, ERC-20, DeFi, NFTs, and more

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Get Recommendations
```bash
python optimizer.py --type erc20_transfer --urgency medium
```

### Compare All Priorities
```bash
python optimizer.py --type uniswap_swap --compare
```

### Python API
```python
from optimizer import GasOptimizer

optimizer = GasOptimizer(eth_price=2000.0)

result = optimizer.optimize(tx_type="erc20_transfer")
print(optimizer.format_recommendation(result))

# Estimate specific operation
cost = optimizer.estimate_operation_cost("uniswap_swap", priority="low")
```

## Supported Operations

| Operation | Gas Limit |
|-----------|-----------|
| ETH Transfer | 21,000 |
| ERC-20 Transfer | 65,000 |
| ERC-20 Approve | 46,000 |
| Uniswap Swap | 150,000 |
| NFT Mint | 150,000 |
| Contract Deploy | 1,500,000 |
| Aave Deposit | 200,000 |
| Compound Supply | 250,000 |

## Project Structure

```
mimo-gas-optimizer/
├── optimizer.py     # Main optimization engine
├── gas_tracker.py   # Gas price tracking
├── predictions.py   # Price prediction model
├── requirements.txt # Dependencies
└── README.md        # Documentation
```

---

*Built with MiMo V2.5 by Nous Research*
