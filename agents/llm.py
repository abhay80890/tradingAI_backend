"""
Shared ReAct & Deep Agent runner for all FinPilot agents.
Implements Reason + Act and Multi-Stage Deep Reasoning loops using LangChain's bind_tools() —
compatible with Google Gemini, Groq, NVIDIA NIM, and Hugging Face endpoints.
Includes automatic provider fallback and tool-output trimming to avoid 429 TPM rate limits.
"""
from typing import List, Any, Optional
from langchain_core.messages import HumanMessage, AIMessage, ToolMessage, SystemMessage, BaseMessage
from langchain_core.tools import BaseTool
from core.config import settings


def _extract_text(content: Any) -> str:
    """Normalizes string or block-list LLM content into plain text."""
    if isinstance(content, list):
        return " ".join(
            [c.get("text", "") for c in content if isinstance(c, dict) and "text" in c]
        ).strip()
    return str(content or "")


def _truncate_tool_output(result: Any, max_chars: int = 3500) -> str:
    """Caps oversized tool JSON payloads to stay well within LLM token-per-minute limits."""
    text = str(result)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "... [truncated for token budget]"


def get_llm(temperature: float = 0.0, model: Optional[str] = None, provider: str = "auto"):
    """
    Returns a configured LLM instance.
    Prioritizes Google Gemini (high TPM quota, full tool + structured output support)
    in 'auto' mode, with Groq, NVIDIA NIM, and Hugging Face as alternatives.
    """
    groq_key = (getattr(settings, "GROQ_API_KEY", None) or "").strip("'\"")
    hf_token = getattr(settings, "HUGGINGFACE_API_KEY", None) or getattr(settings, "HF_TOKEN", None)

    # 1. Google Gemini Provider (Primary in auto mode — avoids Groq 8k TPM cap)
    if (provider == "gemini" or provider == "auto") and settings.GEMINI_API_KEY:
        from langchain_google_genai import ChatGoogleGenerativeAI
        selected_model = model or "gemini-flash-lite-latest"
        return ChatGoogleGenerativeAI(
            model=selected_model,
            google_api_key=settings.GEMINI_API_KEY,
            temperature=temperature,
            max_retries=2,
        )

    # 2. Groq Provider (max_retries=1 so 429s fail fast rather than blocking 60s+)
    if (provider == "groq" or provider == "auto") and groq_key:
        from langchain_groq import ChatGroq
        selected_model = model or getattr(settings, "GROQ_MODEL", "openai/gpt-oss-20b")
        return ChatGroq(
            model=selected_model,
            groq_api_key=groq_key,
            temperature=temperature,
            max_retries=1,
        )

    # 3. NVIDIA NIM Provider
    if (provider == "nvidia" or provider == "auto") and settings.NVIDIA_API_KEY:
        from langchain_nvidia_ai_endpoints import ChatNVIDIA
        selected_model = model or getattr(settings, "NVIDIA_MODEL", "nvidia/llama-3.3-nemotron-super-49b-v1.5")
        return ChatNVIDIA(
            model=selected_model,
            nvidia_api_key=settings.NVIDIA_API_KEY,
            temperature=temperature,
        )

    # 4. Hugging Face Provider
    if (provider == "huggingface" or provider == "auto") and hf_token:
        from langchain_huggingface import ChatHuggingFace, HuggingFaceEndpoint
        selected_model = model or "meta-llama/Meta-Llama-3-8B-Instruct"
        endpoint = HuggingFaceEndpoint(
            repo_id=selected_model,
            huggingfacehub_api_token=hf_token,
            temperature=temperature,
        )
        return ChatHuggingFace(llm=endpoint)

    raise ValueError(
        "No valid LLM API key found (GEMINI_API_KEY, GROQ_API_KEY, NVIDIA_API_KEY, or HUGGINGFACE_API_KEY). "
        "Please set at least one in your .env file."
    )


def _get_fallback_llm(primary_llm: Any) -> Optional[Any]:
    """Returns a secondary provider LLM when the primary hits quota or API errors."""
    primary_name = type(primary_llm).__name__
    for candidate in ("gemini", "groq", "nvidia"):
        try:
            llm = get_llm(provider=candidate)
            if type(llm).__name__ != primary_name:
                return llm
        except Exception:
            continue
    return None


def _invoke_with_fallback(llm: Any, tools: List[BaseTool], messages: List[BaseMessage]) -> AIMessage:
    """Invokes bound LLM with automatic provider fallback on quota/API errors."""
    bound = llm.bind_tools(tools) if tools else llm
    try:
        return bound.invoke(messages)
    except Exception:
        fallback = _get_fallback_llm(llm)
        if not fallback:
            raise
        bound_fb = fallback.bind_tools(tools) if tools else fallback
        return bound_fb.invoke(messages)


def run_react_agent(llm: Any, tools: List[BaseTool], prompt: str, max_steps: int = 6) -> str:
    """
    Runs a standard ReAct (Reason + Act) loop for a given prompt and tool set.
    """
    tool_map = {t.name: t for t in tools}
    messages: List[BaseMessage] = [HumanMessage(content=prompt)]

    for _ in range(max_steps):
        response: AIMessage = _invoke_with_fallback(llm, tools, messages)
        messages.append(response)

        if not getattr(response, "tool_calls", None):
            return _extract_text(response.content)

        for tool_call in response.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_id = tool_call["id"]

            if tool_name not in tool_map:
                tool_result = f"Error: Unknown tool '{tool_name}'"
            else:
                try:
                    tool_result = tool_map[tool_name].invoke(tool_args)
                except Exception as e:
                    tool_result = f"Error running {tool_name}: {str(e)}"

            messages.append(
                ToolMessage(content=_truncate_tool_output(tool_result), tool_call_id=tool_id)
            )

    last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
    return _extract_text(last_ai.content) if last_ai else "Max steps reached without a final answer."


def run_deep_agent(
    llm: Any,
    tools: List[BaseTool],
    prompt: str,
    system_prompt: Optional[str] = None,
    max_steps: int = 6,
    enable_reflection: bool = True,
) -> str:
    """
    Runs a Deep Agent reasoning loop:
    1. Plan & Formulate: Decomposes objectives with deep domain context.
    2. Empirical Execution: Iteratively invokes tools with trimmed outputs & fallbacks.
    3. Self-Reflection: Audits findings for data gaps, anomalies, or contradictions.
    4. Comprehensive Synthesis: Produces a deeply reasoned, evidence-backed answer.
    """
    default_system = (
        "You are an Elite Institutional Deep Research Agent. "
        "Your methodology: (1) Formulate an analytical plan, (2) Execute tools methodically to gather empirical data, "
        "(3) Cross-check findings for anomalies or inconsistencies, and (4) Synthesize rigorous, fact-based conclusions. "
        "Never hallucinate numbers. Explicitly note missing metrics or assumptions."
    )
    effective_system = system_prompt or default_system

    messages: List[BaseMessage] = [
        SystemMessage(content=effective_system),
        HumanMessage(content=prompt),
    ]

    tool_map = {t.name: t for t in tools} if tools else {}

    # Phase 1 & 2: Iterative Reasoning + Tool Invocation
    for _ in range(max_steps):
        response: AIMessage = _invoke_with_fallback(llm, tools, messages)
        messages.append(response)

        if not getattr(response, "tool_calls", None):
            break

        for tool_call in response.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_id = tool_call["id"]

            if tool_name not in tool_map:
                tool_result = f"Error: Tool '{tool_name}' is not recognized."
            else:
                try:
                    tool_result = tool_map[tool_name].invoke(tool_args)
                except Exception as e:
                    tool_result = f"Error executing tool '{tool_name}': {str(e)}"

            messages.append(
                ToolMessage(content=_truncate_tool_output(tool_result), tool_call_id=tool_id)
            )

    # Phase 3: Self-Reflection & Gap Analysis (Deep Verification)
    if enable_reflection:
        reflection_prompt = (
            "DEEP AUDIT & REFLECTION: Review the gathered evidence against the objective. "
            "1. Did you collect all key metrics? If any tool failed or data was unavailable, note the limitation. "
            "2. Are there any conflicting signals or unusual anomalies? "
            "3. Synthesize your final exhaustive analysis with rigorous domain depth."
        )
        messages.append(HumanMessage(content=reflection_prompt))
        final_response = _invoke_with_fallback(llm, [], messages)
        messages.append(final_response)
        return _extract_text(final_response.content)

    last_ai = next((m for m in reversed(messages) if isinstance(m, AIMessage)), None)
    return _extract_text(last_ai.content) if last_ai else "Max steps reached without synthesis."
