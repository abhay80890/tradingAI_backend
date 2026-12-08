import json
from langchain_core.tools import tool
from qdrant_client import QdrantClient
from core.config import settings
from services import workspace_store


@tool
def search_internal_documents(query: str) -> str:
    """
    Searches internal uploaded PDFs and research documents for information
    relevant to the query, checking Qdrant first and falling back cleanly to
    the local workspace document index when Qdrant is offline.

    Args:
        query: A natural language search query (e.g., 'NVDA revenue growth risks 2026')

    Returns:
        A JSON string containing found excerpts and indexed workspace document context.
    """
    # 1. Attempt Qdrant semantic search if configured and reachable
    if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY != "your_gemini_api_key_here":
        try:
            from langchain_google_genai import GoogleGenerativeAIEmbeddings

            client = QdrantClient(
                url=f"http://{settings.QDRANT_HOST}:{settings.QDRANT_PORT}",
                timeout=1.5,
            )
            collections = [c.name for c in client.get_collections().collections]

            if "finpilot_docs" in collections:
                embeddings = GoogleGenerativeAIEmbeddings(
                    model="models/embedding-001",
                    google_api_key=settings.GEMINI_API_KEY,
                )
                query_vector = embeddings.embed_query(query)
                results = client.search(
                    collection_name="finpilot_docs",
                    query_vector=query_vector,
                    limit=3,
                )
                excerpts = [
                    hit.payload["page_content"]
                    for hit in results
                    if hit.payload and "page_content" in hit.payload
                ]
                if excerpts:
                    return json.dumps(
                        {"excerpts": excerpts, "count": len(excerpts), "source": "qdrant"}
                    )
        except Exception:
            # Fall back to the local SQLite workspace library cleanly
            pass

    # 2. Local SQLite workspace document library fallback (never errors when Qdrant is down)
    try:
        docs = workspace_store.list_documents()
        terms = [t.lower() for t in query.split() if len(t) >= 2]
        matched = [
            f"Workspace Document [{doc['status'].upper()}]: {doc['name']} (uploaded {doc['date']})"
            for doc in docs
            if doc.get("status") != "failed"
            and (not terms or any(term in doc["name"].lower() for term in terms))
        ]
        return json.dumps(
            {
                "excerpts": matched[:5],
                "count": len(matched),
                "total_library_docs": len(docs),
                "source": "workspace_library",
                "message": (
                    "Matched internal workspace documents by filename."
                    if matched
                    else "No matching uploaded internal PDFs found in workspace library."
                ),
            }
        )
    except Exception:
        return json.dumps(
            {
                "excerpts": [],
                "count": 0,
                "source": "workspace_library",
                "message": "No internal PDF excerpts available.",
            }
        )
