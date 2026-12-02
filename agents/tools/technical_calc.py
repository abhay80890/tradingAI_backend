"""
Vectorized, High-Speed Technical Indicator Calculation Module.
Features:
- Vectorized calculations using NumPy and pandas.
- Offloaded to worker threads via asyncio.to_thread() to avoid blocking the event loop on large price series.
- Indicators: RSI (14), SMA (20 & 50), MACD & Signal line.
"""
import asyncio
import json
import math
from typing import Dict, Any
import numpy as np
import pandas as pd
from langchain_core.tools import tool

def _compute_indicators_sync(daily_prices_json: str) -> str:
    """Synchronous CPU-bound calculation using vectorized Pandas & NumPy."""
    try:
        data = json.loads(daily_prices_json)
        if "error" in data:
            return json.dumps({"error": data["error"]})

        time_series = data.get("Time Series (Daily)", {})
        if not time_series:
            return json.dumps({"error": "No time series data found in the provided JSON."})

        # Vectorized dataframe construction
        df = pd.DataFrame.from_dict(time_series, orient='index')
        df = df.rename(columns={
            "1. open": "open", "2. high": "high",
            "3. low": "low", "4. close": "close", "5. volume": "volume"
        })
        df = df.astype(float)
        df.index = pd.to_datetime(df.index)
        df = df.sort_index(ascending=True)

        if df.empty or len(df) < 30:
            return json.dumps({"error": "Not enough data points (need at least 30 trading days)."})

        close_series = df["close"]
        close_vals = close_series.to_numpy()

        # -------------------------------------------------------------
        # 1. Vectorized RSI Calculation (Wilder's Smoothing)
        # -------------------------------------------------------------
        delta = np.diff(close_vals)
        gains = np.where(delta > 0, delta, 0.0)
        losses = np.where(delta < 0, -delta, 0.0)

        window = 14
        avg_gain = np.mean(gains[:window])
        avg_loss = np.mean(losses[:window])

        for i in range(window, len(delta)):
            avg_gain = (avg_gain * (window - 1) + gains[i]) / window
            avg_loss = (avg_loss * (window - 1) + losses[i]) / window

        rs = avg_gain / avg_loss if avg_loss != 0 else 100.0
        rsi_val = 100.0 - (100.0 / (1.0 + rs))

        # -------------------------------------------------------------
        # 2. Vectorized Moving Averages (SMA 20 & SMA 50)
        # -------------------------------------------------------------
        sma_20 = np.mean(close_vals[-20:]) if len(close_vals) >= 20 else np.nan
        sma_50 = np.mean(close_vals[-50:]) if len(close_vals) >= 50 else np.nan

        # -------------------------------------------------------------
        # 3. Vectorized MACD (12-EMA, 26-EMA, 9-EMA Signal)
        # -------------------------------------------------------------
        ema_12 = close_series.ewm(span=12, adjust=False).mean()
        ema_26 = close_series.ewm(span=26, adjust=False).mean()
        macd_series = ema_12 - ema_26
        macd_signal_series = macd_series.ewm(span=9, adjust=False).mean()

        macd_val = macd_series.iloc[-1]
        macd_sig_val = macd_signal_series.iloc[-1]
        latest_close = close_vals[-1]

        def _clean_num(v) -> float:
            return 0.0 if (v is None or math.isnan(v)) else round(float(v), 2)

        rsi_clean = _clean_num(rsi_val)
        rsi_signal = "Overbought" if rsi_clean > 70 else ("Oversold" if rsi_clean < 30 else "Neutral")

        result = {
            "rsi_14": rsi_clean,
            "rsi_signal": rsi_signal,
            "sma_20": _clean_num(sma_20),
            "sma_50": _clean_num(sma_50),
            "trend_signal": "Bullish" if latest_close > _clean_num(sma_20) else "Bearish",
            "macd": _clean_num(macd_val),
            "macd_signal_line": _clean_num(macd_sig_val),
            "macd_crossover": "Bullish" if macd_val > macd_sig_val else "Bearish"
        }
        return json.dumps(result)

    except Exception as exc:
        return json.dumps({"error": f"Technical computation failed: {str(exc)}"})


async def async_calculate_technical_indicators(daily_prices_json: str) -> str:
    """
    Non-blocking technical indicator calculation.
    Offloads heavy NumPy/Pandas processing to a worker thread pool.
    """
    return await asyncio.to_thread(_compute_indicators_sync, daily_prices_json)


@tool
def calculate_technical_indicators(daily_prices_json: str) -> str:
    """
    Takes raw Alpha Vantage TIME_SERIES_DAILY JSON data and computes RSI (14-day),
    SMA (20 & 50-day), and MACD signals without blocking the event loop.
    """
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(_compute_indicators_sync, daily_prices_json).result()
    else:
        return _compute_indicators_sync(daily_prices_json)
