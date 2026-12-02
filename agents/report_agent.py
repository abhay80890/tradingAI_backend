import os
from agents.state import AgentState
from agents.llm import get_llm
from agents.schemas import FinalReportSchema
from services.pdf_generator import generate_pdf_report

REPORT_PROMPT = """You are an elite Wall Street Equity Analyst.

Your job is to write a highly professional, cohesive Markdown investment report for {symbol} based strictly on the structured data provided below. Do not invent new data.

DATA COMPILED:
- Market Data: {market_data}
- Financials: {financial_metrics}
- Technicals: {technical_signals}
- News Sentiment: {news_sentiment}
- Document Evidence: {rag_evidence}
- Risk Profile: {risk_score}
- Portfolio Strategy: {portfolio_plan}

INSTRUCTIONS:
1. Write a professional Markdown document.
2. Include sections like:
   - "Executive Summary" (Business model, what the company does, recent corporate developments)
   - "Company History & Strategic Moat"
   - "Financial Health & Valuation Analysis"
   - "Technical & Market Sentiment"
   - "Risk Factors & Headwinds"
   - "Final Investment Recommendation"
3. Use bullet points and bold text for readability.
4. Output the complete markdown string into the `markdown_report` field of the required JSON schema.
"""

def report_generation_agent(state: AgentState) -> AgentState:
    symbol = state["symbol"]
    state["current_step"] = "Report Generation Agent"
    try:
        llm = get_llm()
        
        prompt = REPORT_PROMPT.format(
            symbol=symbol,
            market_data=state.get("market_data", "No data"),
            financial_metrics=state.get("financial_metrics", "No data"),
            technical_signals=state.get("technical_signals", "No data"),
            news_sentiment=state.get("news_sentiment", "No data"),
            rag_evidence=state.get("rag_evidence", "No data"),
            risk_score=state.get("risk_score", "No data"),
            portfolio_plan=state.get("portfolio_plan", "No data")
        )
        
        structured_llm = llm.with_structured_output(FinalReportSchema)
        parsed = structured_llm.invoke(prompt)
        
        data = parsed.model_dump()
        
        if data.get("error"):
            state["errors"].append({"agent": "Report Generation", "error": data["error"]})
        else:
            state["final_report"] = data.get("markdown_report", "Report generation failed.")
            state["report_sections"] = {
                "executive_summary": data.get("executive_summary", ""),
                "company_history_and_moat": data.get("company_history_and_moat", ""),
                "valuation_analysis": data.get("valuation_analysis", ""),
                "financial_analysis": data.get("financial_analysis", ""),
                "technical_analysis": data.get("technical_analysis", ""),
                "risk_factors": data.get("risk_factors", ""),
                "final_recommendation": data.get("final_recommendation", ""),
            }
            
        # Automatically generate comprehensive PDF report
        try:
            pdf_path = generate_pdf_report(state)
            state["pdf_path"] = pdf_path
            state["pdf_url"] = f"/api/v1/research/reports/{os.path.basename(pdf_path)}"
        except Exception as pdf_err:
            state["errors"].append({"agent": "PDF Generation", "error": f"PDF creation failed: {str(pdf_err)}"})
            
    except Exception as e:
        state["errors"].append({"agent": "Report Generation", "error": f"Agent failed: {str(e)}"})
        
    return state

