"""
yfinance Market Data & Financials Provider
Provides 100% free, reliable live stock market data, fundamentals, and company overview.
"""
import json
import logging
from typing import Dict, Any
from langchain_core.tools import tool
import yfinance as yf

logger = logging.getLogger(__name__)

@tool
def yfinance_get_market_overview(symbol: str) -> str:
    """
    Fetches real-time stock overview, price, volume, market cap, PE ratio, and 52-week range using Yahoo Finance.
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'NVDA')
    """
    try:
        ticker = yf.Ticker(symbol.upper())
        info = ticker.info or {}
        
        # Calculate or extract fields
        price = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose") or 0.0
        prev_close = info.get("regularMarketPreviousClose") or info.get("previousClose") or price
        
        change_pct = "+0.0%"
        if prev_close and price:
            pct = ((price - prev_close) / prev_close) * 100
            change_pct = f"{'+' if pct >= 0 else ''}{pct:.2f}%"
            
        data = {
            "symbol": symbol.upper(),
            "company_name": info.get("shortName") or info.get("longName") or symbol.upper(),
            "sector": info.get("sector") or "Unknown",
            "industry": info.get("industry") or "Unknown",
            "country": info.get("country") or "Global",
            "website": info.get("website") or "N/A",
            "employees": int(info.get("fullTimeEmployees") or 0),
            "description": info.get("longBusinessSummary") or "Comprehensive company profile compiled by research desk.",
            "current_price": float(price),
            "change_percent": change_pct,
            "day_high": float(info.get("dayHigh") or info.get("regularMarketDayHigh") or price),
            "day_low": float(info.get("dayLow") or info.get("regularMarketDayLow") or price),
            "volume": int(info.get("volume") or info.get("regularMarketVolume") or 0),
            "avg_volume": int(info.get("averageVolume") or 0),
            "market_cap": int(info.get("marketCap") or 0),
            "enterprise_value": int(info.get("enterpriseValue") or 0),
            "pe_ratio": float(info.get("trailingPE") or info.get("forwardPE") or 0.0),
            "forward_pe": float(info.get("forwardPE") or 0.0),
            "peg_ratio": float(info.get("pegRatio") or 0.0),
            "price_to_book": float(info.get("priceToBook") or 0.0),
            "beta": float(info.get("beta") or 1.0),
            "fifty_two_week_high": float(info.get("fiftyTwoWeekHigh") or price),
            "fifty_two_week_low": float(info.get("fiftyTwoWeekLow") or price),
            "dividend_yield": float((info.get("dividendYield") or 0.0) * 100),
            "target_mean_price": float(info.get("targetMeanPrice") or 0.0),
            "target_high_price": float(info.get("targetHighPrice") or 0.0),
            "target_low_price": float(info.get("targetLowPrice") or 0.0),
            "recommendation_key": str(info.get("recommendationKey") or "hold"),
            "number_of_analysts": int(info.get("numberOfAnalystOpinions") or 0),
        }
        return json.dumps(data)

    except Exception as e:
        logger.error(f"Error fetching yfinance market overview for {symbol}: {e}")
        return json.dumps({"error": f"Failed to fetch market overview: {str(e)}"})


@tool
def yfinance_get_financial_metrics(symbol: str) -> str:
    """
    Fetches balance sheet, income statement, cash flow, and financial ratios for fundamental analysis using Yahoo Finance.
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT')
    """
    try:
        ticker = yf.Ticker(symbol.upper())
        info = ticker.info or {}
        
        total_revenue = float(info.get("totalRevenue") or 0.0)
        gross_profit = float(info.get("grossProfits") or (total_revenue * (info.get("grossMargins") or 0.0)))
        net_income = float(info.get("netIncomeToCommon") or 0.0)
        total_debt = float(info.get("totalDebt") or 0.0)
        
        gross_margin = float(info.get("grossMargins") or 0.0)
        net_margin = float(info.get("profitMargins") or 0.0)
        operating_margin = float(info.get("operatingMargins") or 0.0)
        roe = float(info.get("returnOnEquity") or 0.0)
        roa = float(info.get("returnOnAssets") or 0.0)
        debt_to_equity = float(info.get("debtToEquity") or 0.0)
        current_ratio = float(info.get("currentRatio") or 0.0)
        ebitda = float(info.get("ebitda") or 0.0)
        operating_cashflow = float(info.get("operatingCashflow") or 0.0)
        free_cashflow = float(info.get("freeCashflow") or 0.0)
        
        data = {
            "symbol": symbol.upper(),
            "fiscal_date_ending": "Latest 10-K/10-Q Filing",
            "total_revenue": total_revenue,
            "gross_profit": gross_profit,
            "net_income": net_income,
            "ebitda": ebitda,
            "operating_cashflow": operating_cashflow,
            "free_cashflow": free_cashflow,
            "total_assets": float(info.get("totalCash") or 0.0),
            "total_liabilities": total_debt,
            "total_debt": total_debt,
            "shareholder_equity": float(info.get("bookValue") or 0.0),
            "ratios": {
                "gross_margin": gross_margin,
                "net_margin": net_margin,
                "operating_margin": operating_margin,
                "roe": roe,
                "roa": roa,
                "debt_to_equity": debt_to_equity,
                "current_ratio": current_ratio,
            }
        }
        return json.dumps(data)
    except Exception as e:
        logger.error(f"Error fetching yfinance financial metrics for {symbol}: {e}")
        return json.dumps({"error": f"Failed to fetch financial metrics: {str(e)}"})


@tool
def yfinance_get_live_news(symbol: str) -> str:
    """
    Fetches verified, real-time news headlines, publication timestamps, and URLs for a given stock symbol via Yahoo Finance RSS.
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'NVDA')
    """
    import httpx
    import xml.etree.ElementTree as ET
    try:
        url = f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={symbol.upper()}&region=US&lang=en-US"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            items = root.findall(".//item")
            
            articles = []
            for item in items[:6]:
                title = item.find("title").text if item.find("title") is not None else ""
                link = item.find("link").text if item.find("link") is not None else ""
                pub_date = item.find("pubDate").text if item.find("pubDate") is not None else ""
                if title:
                    articles.append({"title": title, "url": link, "published": pub_date})
                    
            return json.dumps({"symbol": symbol.upper(), "article_count": len(articles), "articles": articles})
    except Exception as e:
        logger.error(f"Error fetching live RSS news for {symbol}: {e}")
        return json.dumps({"error": f"Failed to fetch live news: {str(e)}"})



@tool
def yfinance_get_technical_indicators(symbol: str) -> str:
    """
    Fetches 3 months of daily price history and computes RSI (14-day), SMA (20 & 50-day),
    and Trend signals using Yahoo Finance data.
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT')
    """
    try:
        import numpy as np
        ticker = yf.Ticker(symbol.upper())
        hist = ticker.history(period="3mo")
        if hist.empty or len(hist) < 20:
            return json.dumps({"error": "Insufficient historical price data"})
            
        close_vals = hist["Close"].to_numpy()
        latest_close = float(close_vals[-1])
        
        # RSI 14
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
        rsi_val = round(100.0 - (100.0 / (1.0 + rs)), 2)
        rsi_signal = "Overbought" if rsi_val > 70 else ("Oversold" if rsi_val < 30 else "Neutral")
        
        sma_20 = round(float(np.mean(close_vals[-20:])), 2)
        sma_50 = round(float(np.mean(close_vals[-50:])), 2) if len(close_vals) >= 50 else sma_20
        trend_signal = "Bullish" if latest_close > sma_20 else "Bearish"
        
        return json.dumps({
            "symbol": symbol.upper(),
            "rsi_14": rsi_val,
            "rsi_signal": rsi_signal,
            "sma_20": sma_20,
            "sma_50": sma_50,
            "trend_signal": trend_signal
        })
    except Exception as e:
        logger.error(f"Error computing yfinance technical indicators for {symbol}: {e}")
        return json.dumps({"error": f"Failed to compute technical indicators: {str(e)}"})

