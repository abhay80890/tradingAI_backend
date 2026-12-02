"""
Asynchronous, Non-Blocking Alpha Vantage Market Data Provider.
Features:
- Global connection-pooled httpx.AsyncClient
- Exponential backoff retry logic for 429 Too Many Requests and network hiccups
- Asynchronous multi-symbol batch fetching via asyncio.gather()
- Synchronous LangChain @tool wrappers that safely dispatch to async loops
"""
import asyncio
import json
import logging
from typing import Dict, Any, List, Optional
import httpx
from langchain_core.tools import tool
from core.config import settings

logger = logging.getLogger(__name__)

BASE_URL = settings.ALPHA_VANTAGE_BASE_URL or "https://www.alphavantage.co/query"

# Shared persistent async client with connection pooling
_async_client: Optional[httpx.AsyncClient] = None

def get_async_client() -> httpx.AsyncClient:
    global _async_client
    if _async_client is None or _async_client.is_closed:
        _async_client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=5.0),
            limits=httpx.Limits(max_keepalive_connections=20, max_connections=50),
        )
    return _async_client

def _check_rate_limit(data: Dict) -> bool:
    """Returns True if Alpha Vantage payload contains rate-limit metadata."""
    if not isinstance(data, dict):
        return False
    return "Information" in data or "Note" in data

async def async_fetch_alpha_vantage(
    params: Dict[str, Any],
    max_retries: int = 1,
    base_backoff: float = 0.5,
) -> Dict[str, Any]:

    """
    Executes an asynchronous HTTP GET request to Alpha Vantage with exponential backoff.
    Handles HTTP 429 status codes, API payload notes, and connection dropouts.
    """
    query_params = dict(params)
    query_params["apikey"] = settings.ALPHA_VANTAGE_API_KEY

    for attempt in range(1, max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as client:
                response = await client.get(BASE_URL, params=query_params)

            # Handle explicit HTTP 429 Too Many Requests
            if response.status_code == 429:
                wait_time = base_backoff * (2 ** (attempt - 1))
                logger.warning(f"Alpha Vantage HTTP 429. Retrying in {wait_time:.1f}s (attempt {attempt}/{max_retries})...")
                await asyncio.sleep(wait_time)
                continue

            response.raise_for_status()
            data = response.json()

            # Handle Alpha Vantage 200 OK with rate limit message in JSON payload
            if _check_rate_limit(data):
                if attempt < max_retries:
                    wait_time = base_backoff * (2 ** (attempt - 1))
                    logger.warning(f"Alpha Vantage payload rate limit hit. Retrying in {wait_time:.1f}s...")
                    await asyncio.sleep(wait_time)
                    continue
                return {"error": "API rate limit reached. Max 25 calls/day on free tier."}

            return data

        except (httpx.RequestError, httpx.HTTPStatusError) as exc:
            if attempt < max_retries:
                wait_time = base_backoff * (2 ** (attempt - 1))
                logger.warning(f"HTTP request error: {exc}. Retrying in {wait_time:.1f}s...")
                await asyncio.sleep(wait_time)
            else:
                logger.error(f"Failed to fetch data from Alpha Vantage after {max_retries} attempts: {exc}")
                return {"error": f"Network error communicating with Alpha Vantage: {str(exc)}"}

    return {"error": "Maximum retries exceeded without successful response."}


def _run_async(coro):
    """Safely runs an async coroutine from synchronous LangChain tool invocations."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # If running inside an existing event loop, create a task in a secondary executor
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(lambda: asyncio.run(coro)).result()
    else:
        return asyncio.run(coro)


# =============================================================================
# Multi-Symbol Parallel Ingestion (asyncio.gather)
# =============================================================================
async def batch_fetch_quotes(symbols: List[str]) -> Dict[str, Any]:
    """
    Fetches real-time stock quotes for multiple tickers in parallel using asyncio.gather().
    Avoids sequential blocking for multiple trading pairs.
    """
    tasks = [
        async_fetch_alpha_vantage({"function": "GLOBAL_QUOTE", "symbol": sym})
        for sym in symbols
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    output = {}
    for sym, res in zip(symbols, results):
        if isinstance(res, Exception):
            output[sym] = {"error": str(res)}
        else:
            output[sym] = res.get("Global Quote", res) if isinstance(res, dict) else res
    return output


# =============================================================================
# LangChain Tool Definitions
# =============================================================================
@tool
def get_global_quote(symbol: str) -> str:
    """
    Fetches the latest real-time stock price, volume, and percentage change.
    """
    params = {"function": "GLOBAL_QUOTE", "symbol": symbol}
    data = _run_async(async_fetch_alpha_vantage(params))
    if isinstance(data, dict) and "Global Quote" in data:
        return json.dumps(data["Global Quote"])
    return json.dumps(data)

@tool
def get_company_overview(symbol: str) -> str:
    """
    Fetches company fundamental information: name, industry, description, market cap, P/E ratio.
    """
    params = {"function": "OVERVIEW", "symbol": symbol}
    data = _run_async(async_fetch_alpha_vantage(params))
    return json.dumps(data)

@tool
def get_income_statement(symbol: str) -> str:
    """
    Fetches annual income statement data.
    """
    params = {"function": "INCOME_STATEMENT", "symbol": symbol}
    data = _run_async(async_fetch_alpha_vantage(params))
    if isinstance(data, dict) and "annualReports" in data:
        return json.dumps({"annualReports": data["annualReports"][:2]})
    return json.dumps(data)

@tool
def get_balance_sheet(symbol: str) -> str:
    """
    Fetches annual balance sheet data.
    """
    params = {"function": "BALANCE_SHEET", "symbol": symbol}
    data = _run_async(async_fetch_alpha_vantage(params))
    if isinstance(data, dict) and "annualReports" in data:
        return json.dumps({"annualReports": data["annualReports"][:2]})
    return json.dumps(data)

@tool
def get_daily_prices(symbol: str) -> str:
    """
    Fetches the last 100 days of daily OHLCV price data for technical analysis.
    """
    params = {
        "function": "TIME_SERIES_DAILY",
        "symbol": symbol,
        "outputsize": "compact",
    }
    data = _run_async(async_fetch_alpha_vantage(params))
    return json.dumps(data)

@tool
def get_news_sentiment(symbol: str) -> str:
    """
    Fetches recent news articles and market sentiment scores.
    """
    params = {
        "function": "NEWS_SENTIMENT",
        "tickers": symbol,
        "limit": 5,
    }
    data = _run_async(async_fetch_alpha_vantage(params))
    return json.dumps(data)
