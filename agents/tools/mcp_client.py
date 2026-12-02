"""
Alpha Vantage MCP (Model Context Protocol) Client
Connects FinPilot AI agents to Alpha Vantage's official MCP server:
https://mcp.alphavantage.co/mcp?apikey={ALPHA_VANTAGE_API_KEY}
"""
import httpx
import json
from typing import Dict, Any, Optional
from langchain_core.tools import tool
from core.config import settings

MCP_ENDPOINT = "https://mcp.alphavantage.co/mcp"

def call_mcp_tool(tool_name: str, arguments: Dict[str, Any]) -> str:
    """
    Executes a tool on the official Alpha Vantage MCP Server using the JSON-RPC 2.0 protocol.
    
    Args:
        tool_name: Name of the Alpha Vantage tool (e.g. 'COMPANY_OVERVIEW', 'RSI', 'BALANCE_SHEET')
        arguments: Dictionary of arguments required by the tool.
        
    Returns:
        JSON string containing the tool response content.
    """
    if not settings.ALPHA_VANTAGE_API_KEY:
        return json.dumps({"error": "ALPHA_VANTAGE_API_KEY is not configured in .env."})

    url = f"{MCP_ENDPOINT}?apikey={settings.ALPHA_VANTAGE_API_KEY}"
    
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool_name,
            "arguments": arguments
        }
    }
    
    headers = {
        "Content-Type": "application/json",
        "mcp-protocol-version": "2024-11-05"
    }
    
    try:
        with httpx.Client(timeout=15.0) as client:
            response = client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            data = response.json()
            
            # Check for JSON-RPC level errors
            if "error" in data:
                return json.dumps({"error": data["error"].get("message", "MCP execution error")})
                
            # Extract content from MCP response result
            result = data.get("result", {})
            content_list = result.get("content", [])
            if content_list and len(content_list) > 0:
                return content_list[0].get("text", "{}")
                
            return json.dumps(result)
            
    except httpx.HTTPError as e:
        return json.dumps({"error": f"Failed to connect to Alpha Vantage MCP server: {str(e)}"})
    except Exception as e:
        return json.dumps({"error": f"Unexpected error during MCP call: {str(e)}"})


@tool
def mcp_get_company_overview(symbol: str) -> str:
    """
    Fetches comprehensive company fundamental overview via Alpha Vantage MCP server.
    Includes sector, industry, PE ratio, market capitalization, 52-week highs/lows, and margins.
    
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'IBM')
    """
    return call_mcp_tool("COMPANY_OVERVIEW", {"symbol": symbol.upper()})


@tool
def mcp_get_balance_sheet(symbol: str) -> str:
    """
    Fetches quarterly and annual balance sheets via Alpha Vantage MCP server.
    Includes cash, short-term debt, long-term debt, total assets, and shareholder equity.
    
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'IBM')
    """
    return call_mcp_tool("BALANCE_SHEET", {"symbol": symbol.upper()})


@tool
def mcp_get_income_statement(symbol: str) -> str:
    """
    Fetches annual and quarterly income statements via Alpha Vantage MCP server.
    Includes gross revenue, cost of goods sold, operating expenses, and net income.
    
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'IBM')
    """
    return call_mcp_tool("INCOME_STATEMENT", {"symbol": symbol.upper()})


@tool
def mcp_get_rsi(symbol: str, interval: str = "daily", time_period: int = 14) -> str:
    """
    Fetches Relative Strength Index (RSI) indicator values via Alpha Vantage MCP server.
    
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'IBM')
        interval: Time interval ('daily', 'weekly', 'monthly')
        time_period: Number of periods for RSI (standard is 14)
    """
    return call_mcp_tool(
        "RSI", 
        {
            "symbol": symbol.upper(),
            "interval": interval,
            "time_period": time_period,
            "series_type": "close"
        }
    )


@tool
def mcp_get_macd(symbol: str, interval: str = "daily") -> str:
    """
    Fetches Moving Average Convergence Divergence (MACD) indicator via Alpha Vantage MCP server.
    
    Args:
        symbol: Stock ticker symbol (e.g. 'AAPL', 'MSFT', 'IBM')
        interval: Time interval ('daily', 'weekly', 'monthly')
    """
    return call_mcp_tool(
        "MACD", 
        {
            "symbol": symbol.upper(),
            "interval": interval,
            "series_type": "close"
        }
    )


@tool
def mcp_get_congress_trades(symbol: Optional[str] = None) -> str:
    """
    Fetches latest US Congressional stock trades and financial disclosures via Alpha Vantage MCP server.
    
    Args:
        symbol: Optional stock ticker symbol to filter disclosures.
    """
    args = {}
    if symbol:
        args["symbol"] = symbol.upper()
    return call_mcp_tool("CONGRESS_TRADES", args)
