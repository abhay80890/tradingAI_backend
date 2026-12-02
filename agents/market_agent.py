import sys
import os

# Ensure the backend directory is in the Python path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
"""
Agent 1 — Deep Market Research Agent (Pydantic + Deep Multi-Step Reasoning)
"""
from agents.state import AgentState
from agents.llm import get_llm, run_deep_agent
from agents.tools.alpha_vantage import get_global_quote
from agents.tools.yfinance_tool import yfinance_get_market_overview
from agents.tools.mcp_client import mcp_get_company_overview
from agents.schemas import MarketDataSchema

MARKET_TOOLS = [yfinance_get_market_overview, get_global_quote, mcp_get_company_overview]

MARKET_SYSTEM_PROMPT = """You are an Elite Institutional Equity Research Analyst specializing in Market Research.

Your mission is to perform an exhaustive, multi-step market discovery and valuation investigation for stock symbol: {symbol}.

METHODOLOGY:
1. Primary Discovery: Call yfinance_get_market_overview(symbol='{symbol}') to fetch real-time market metrics, trading price, market capitalization, 52-week range, and comprehensive business profile.
2. Cross-Verification: If any metric is missing, zero, or unverified, invoke get_global_quote(symbol='{symbol}') or mcp_get_company_overview(symbol='{symbol}') to validate and cross-reference data points.
3. Deep Audit: Cross-check trading volume, valuation ratios (P/E), daily price action, and sector positioning.
4. Resilience: If an external tool experiences rate limiting or errors, gracefully use the alternate available tool and document the source.
"""

MARKET_USER_PROMPT = """Perform deep market discovery for stock symbol: {symbol}.
Retrieve all available market data points: company name, sector/industry, business summary, current price, change percentage, day high, day low, volume, market cap, PE ratio, 52-week high, and 52-week low.
Provide clear analytical insights and verify all collected figures.
"""

def market_research_agent(state: AgentState) -> AgentState:
    symbol = state["symbol"]
    state["current_step"] = "Market Research Agent"
    try:
        llm = get_llm()
        
        # Run Deep Multi-Stage Reasoning Loop with Reflection
        raw_answer = run_deep_agent(
            llm=llm,
            tools=MARKET_TOOLS,
            prompt=MARKET_USER_PROMPT.format(symbol=symbol),
            system_prompt=MARKET_SYSTEM_PROMPT.format(symbol=symbol),
            max_steps=8,
            enable_reflection=True
        )
        
        # Enforce strict Pydantic structure
        structured_llm = llm.with_structured_output(MarketDataSchema)
        parsed = structured_llm.invoke(
            f"Extract comprehensive market data for {symbol} from this deep research analysis. "
            f"Ensure symbol, company_name, industry, description, current_price, change_percent, "
            f"day_high, day_low, volume, market_cap, pe_ratio, fifty_two_week_high, and fifty_two_week_low are populated. "
            f"Only set the 'error' field if NO valid market data could be found at all.\n\n"
            f"Deep research analysis:\n{raw_answer}"
        )
        
        data = parsed.model_dump()
        
        if data.get("error") and not data.get("current_price"):
            state["errors"].append({"agent": "Market Research", "error": data["error"]})
        else:
            state["market_data"] = data
            
    except Exception as e:
        state["errors"].append({"agent": "Market Research", "error": f"Agent failed: {str(e)}"})
    return state


