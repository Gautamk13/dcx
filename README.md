# CoinDCX CSV buyer

Buy crypto on [CoinDCX](https://coindcx.com) using a CSV file: one row per coin with **how many INR** to spend on that coin. Supports any number of rows (2, 10, 500, …).

## Setup

```bash
pip install -r requirements.txt
```

Copy `orders.example.csv` to `orders.csv` and edit it, or pass your own file with `--csv`.

### Connect the script to your CoinDCX account

1. **Log in** to CoinDCX in the browser.
2. Open **API** settings (often under Profile / Security / API — exact label may vary).
3. **Create API keys** with permission to **read balance** and **trade** (spot), if the UI lets you choose scopes.
4. Copy the **API Key** and **Secret**. Store the secret safely; it may be shown only once.

5. **Set environment variables** (recommended — avoids putting secrets in the file):

   **PowerShell (current session):**
   ```powershell
   $env:COINDCX_API_KEY = "your_key_here"
   $env:COINDCX_API_SECRET = "your_secret_here"
   ```

   **Command Prompt:**
   ```cmd
   set COINDCX_API_KEY=your_key_here
   set COINDCX_API_SECRET=your_secret_here
   ```

   Alternatively, edit `script.py` and set `API_KEY` / `API_SECRET` (do **not** commit real keys to git).

6. **CSV format** — columns `coin` and `amount_inr`:

   | coin | amount_inr |
   |------|------------|
   | BTC  | 5000       |
   | ETH  | 3000       |

   - Use **ticker symbols** as on CoinDCX (e.g. `BTC`, not `Bitcoin`). Markets are built as `{COIN}INR`.
   - **Duplicate coins** in the file are **merged** (amounts summed).
   - Total `amount_inr` must not exceed **98%** of your INR balance (2% buffer for fees).
   - Each row must be at least **₹200** by default (`MIN_ORDER_INR` in `script.py`).

## Usage

**Dry-run (default)** — no real orders; checks balance and prints what would happen:

```bash
python script.py
python script.py --csv path\to\orders.csv
```

**Live orders** — real market buys (you must type `yes` when prompted):

```bash
python script.py --csv orders.csv --live
```

Logs are appended to `trade_log.jsonl`.

## Config (in `script.py`)

| Setting | Meaning |
|--------|---------|
| `USE_PERCENT` | Fraction of INR balance you allow (default 0.98). |
| `MIN_ORDER_INR` | Minimum INR per coin row. |
| `ORDER_DELAY_SEC` | Pause between live orders (rate-limit friendly). |
| `QTY_PRECISION` | Decimal places for coin quantity. |

## Safety

- Always run **without** `--live` first.
- Start with **small** amounts and **few** coins.
- This is **not** financial advice; trading crypto has risk.
