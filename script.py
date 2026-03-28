"""
CoinDCX: market buys from a CSV / DataFrame (coin + INR amount per row).

Environment (recommended):
  COINDCX_API_KEY
  COINDCX_API_SECRET

Or set API_KEY / API_SECRET below (avoid committing real keys).
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import time
from datetime import datetime, timezone

import pandas as pd
import requests

# =========================
# CONFIG
# =========================
API_KEY = os.environ.get("COINDCX_API_KEY", "your_api_key")
API_SECRET = os.environ.get("COINDCX_API_SECRET", "your_api_secret")

QUOTE = "INR"
ORDERS_CSV = "orders.csv"  # default path; override with --csv
MIN_ORDER_INR = 200
QTY_PRECISION = 8

USE_PERCENT = 0.98
ORDER_DELAY_SEC = 0.35
MAX_RETRIES = 3
RETRY_BACKOFF_SEC = 1.5

BASE_URL = "https://api.coindcx.com"
LOG_FILE = "trade_log.jsonl"
RUN_ID = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


# =========================
# HELPERS
# =========================
def sign(payload: dict, secret: str) -> tuple[str, str]:
    secret_bytes = bytes(secret, encoding="utf-8")
    json_payload = json.dumps(payload, separators=(",", ":"))
    signature = hmac.new(secret_bytes, json_payload.encode(), hashlib.sha256).hexdigest()
    return signature, json_payload


def log_result(result: dict) -> None:
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(result, default=str) + "\n")


def load_orders_dataframe(csv_path: str) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    required = {"coin", "amount_inr"}
    missing = required - set(c.lower().strip() for c in df.columns)
    if missing:
        raise ValueError(
            f"CSV must include columns {sorted(required)}. Missing: {sorted(missing)}"
        )
    col_map = {c: c.lower().strip() for c in df.columns}
    df = df.rename(columns=col_map)
    df["coin"] = df["coin"].astype(str).str.strip().str.upper()
    df["amount_inr"] = pd.to_numeric(df["amount_inr"], errors="coerce")
    df = df.dropna(subset=["coin", "amount_inr"])
    df = df[df["amount_inr"] > 0]
    if df.empty:
        raise ValueError("No valid rows after cleaning (need positive amount_inr).")
    df = df.groupby("coin", as_index=False)["amount_inr"].sum()
    return df


def ensure_credentials() -> None:
    if not API_KEY or API_KEY == "your_api_key" or not API_SECRET or API_SECRET == "your_api_secret":
        raise RuntimeError(
            "Set COINDCX_API_KEY and COINDCX_API_SECRET in the environment, "
            "or edit API_KEY / API_SECRET in script.py."
        )


def private_post(endpoint: str, payload: dict, api_key: str, api_secret: str) -> dict:
    url = BASE_URL + endpoint
    payload = dict(payload)
    payload["timestamp"] = int(time.time() * 1000)

    signature, json_payload = sign(payload, api_secret)

    headers = {
        "X-AUTH-APIKEY": api_key,
        "X-AUTH-SIGNATURE": signature,
        "Content-Type": "application/json",
    }

    for attempt in range(MAX_RETRIES):
        try:
            response = requests.post(url, data=json_payload, headers=headers, timeout=30)
        except requests.RequestException:
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF_SEC * (attempt + 1))
                continue
            raise

        if response.status_code == 429 and attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_BACKOFF_SEC * (attempt + 1))
            continue
        if 500 <= response.status_code < 600 and attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_BACKOFF_SEC * (attempt + 1))
            continue

        response.raise_for_status()
        return response.json()


# =========================
# API
# =========================
def get_inr_balance(api_key: str, api_secret: str) -> float:
    try:
        data = private_post("/exchange/v1/users/balances", {}, api_key, api_secret)
        for item in data:
            if item.get("currency") == "INR":
                return float(item["balance"])
        return 0.0
    except Exception as e:
        raise RuntimeError(f"Failed to fetch INR balance: {e}") from e


def get_price(market: str) -> float | None:
    try:
        url = BASE_URL + "/exchange/ticker"
        data = requests.get(url, timeout=30).json()
        for item in data:
            if item.get("market") == market:
                return float(item["last_price"])
        return None
    except Exception as e:
        raise RuntimeError(f"Failed to fetch price for {market}: {e}") from e


def place_market_order(symbol: str, qty: float, api_key: str, api_secret: str) -> dict:
    payload = {
        "side": "buy",
        "order_type": "market_order",
        "market": symbol,
        "total_quantity": qty,
    }
    try:
        return private_post("/exchange/v1/orders/create", payload, api_key, api_secret)
    except Exception as e:
        raise RuntimeError(f"Failed to place market order for {symbol}: {e}") from e


# =========================
# MAIN
# =========================
def run(csv_path: str, dry_run: bool) -> None:
    print("\n==============================")
    print("CoinDCX DataFrame / CSV Buyer")
    print("==============================")
    print(f"Run ID: {RUN_ID}")
    print(f"CSV: {csv_path}")
    print(f"Mode: {'DRY RUN' if dry_run else 'LIVE'}\n")

    try:
        df = load_orders_dataframe(csv_path)
    except Exception as e:
        print(f"Failed to load orders: {e}")
        return

    try:
        ensure_credentials()
    except RuntimeError as e:
        print(str(e))
        return

    try:
        balance = get_inr_balance(API_KEY, API_SECRET)
    except Exception as e:
        print(str(e))
        return

    usable = balance * USE_PERCENT
    total_target = float(df["amount_inr"].sum())

    print(f"INR balance: ₹{balance:.2f}")
    print(f"Usable ({USE_PERCENT*100:.0f}%): ₹{usable:.2f}")
    print(f"Rows (unique coins after merge): {len(df)}")
    print(f"Sum of amount_inr in CSV: ₹{total_target:.2f}")

    if total_target > usable:
        print(
            f"\nAbort: total requested ₹{total_target:.2f} exceeds usable ₹{usable:.2f}. "
            "Lower amounts or add INR."
        )
        return

    below_min = df[df["amount_inr"] < MIN_ORDER_INR]
    if not below_min.empty:
        print(f"\nAbort: {len(below_min)} row(s) below MIN_ORDER_INR (₹{MIN_ORDER_INR}).")
        print(below_min.to_string(index=False))
        return

    if not dry_run:
        confirm = input('\n LIVE MODE: Place market buys? Type "yes" to continue: ').strip().lower()
        if confirm != "yes":
            print("Aborted.")
            return

    summary: list[dict] = []
    total_estimated = 0.0
    success_count = skipped_count = failed_count = 0

    for n, (idx, row) in enumerate(df.iterrows(), start=1):
        coin = str(row["coin"]).strip().upper()
        amount_inr = float(row["amount_inr"])
        market = f"{coin}{QUOTE}"

        print(f"\n------------------------------")
        print(f"[{n}/{len(df)}] {coin} ({market})  target ₹{amount_inr:.2f}")
        print(f"------------------------------")

        try:
            price = get_price(market)
            if not price:
                result = {
                    "run_id": RUN_ID,
                    "row_index": int(idx),
                    "df_row": n,
                    "coin": coin,
                    "market": market,
                    "status": "skipped",
                    "reason": "price_not_found",
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                print("Skipped: price not found / market missing")
                log_result(result)
                summary.append(result)
                skipped_count += 1
                continue

            qty = round(amount_inr / price, QTY_PRECISION)
            if qty <= 0:
                result = {
                    "run_id": RUN_ID,
                    "row_index": int(idx),
                    "df_row": n,
                    "coin": coin,
                    "market": market,
                    "status": "skipped",
                    "reason": "qty_zero_after_rounding",
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                print("Skipped: qty 0 after rounding")
                log_result(result)
                summary.append(result)
                skipped_count += 1
                continue

            est_spend = round(qty * price, 2)
            print(f"Price: ₹{price}  Qty: {qty}  Est. spend: ₹{est_spend}")

            if dry_run:
                result = {
                    "run_id": RUN_ID,
                    "row_index": int(idx),
                    "df_row": n,
                    "coin": coin,
                    "market": market,
                    "price": price,
                    "qty": qty,
                    "amount_inr": est_spend,
                    "target_inr": amount_inr,
                    "status": "dry_run",
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                print("DRY RUN → no order")
                log_result(result)
                summary.append(result)
                total_estimated += est_spend
                success_count += 1
                continue

            order_result = place_market_order(market, qty, API_KEY, API_SECRET)
            result = {
                "run_id": RUN_ID,
                "row_index": int(idx),
                "df_row": n,
                "coin": coin,
                "market": market,
                "price": price,
                "qty": qty,
                "amount_inr": est_spend,
                "target_inr": amount_inr,
                "status": "submitted",
                "exchange_response": order_result,
                "time": datetime.now(timezone.utc).isoformat(),
            }
            print("Order submitted")
            log_result(result)
            summary.append(result)
            total_estimated += est_spend
            success_count += 1

            if ORDER_DELAY_SEC > 0:
                time.sleep(ORDER_DELAY_SEC)

        except Exception as e:
            result = {
                "run_id": RUN_ID,
                "row_index": int(idx),
                "df_row": n,
                "coin": coin,
                "market": market,
                "status": "failed",
                "reason": str(e),
                "time": datetime.now(timezone.utc).isoformat(),
            }
            print(f"FAILED → {e}")
            log_result(result)
            summary.append(result)
            failed_count += 1

    print("\n==============================")
    print("SUMMARY")
    print("==============================")
    print(f"Run ID: {RUN_ID}")
    print(f"OK / dry-run: {success_count}  Skipped: {skipped_count}  Failed: {failed_count}")
    print(f"Total estimated spend: ₹{total_estimated:.2f}")
    print("\nDetailed results:")
    print(json.dumps(summary, indent=2, default=str))


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="CoinDCX market buys from CSV (coin, amount_inr).")
    p.add_argument(
        "--csv",
        default=ORDERS_CSV,
        help=f"Path to CSV (default: {ORDERS_CSV})",
    )
    p.add_argument(
        "--live",
        action="store_true",
        help="Place real orders. Without this, dry-run only.",
    )
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    # Safe default: dry-run unless you pass --live
    run(args.csv, dry_run=not args.live)
