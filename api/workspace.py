"""Workspace REST routes for Paper Trading and Documents Library without requiring external DB services."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from services import workspace_store

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


class WorkspaceOrderRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=12)
    side: Literal["BUY", "SELL"]
    shares: int = Field(..., gt=0, le=1_000_000)


@router.get("/trading/state", response_model=dict)
async def get_trading_state():
    """Fetch simulated cash, holdings with live market quotes, and order history."""
    state = await asyncio.to_thread(workspace_store.get_trading_state)
    return {"status": "success", "data": state}


@router.get("/trading/quote", response_model=dict)
async def get_symbol_quote(symbol: str = Query(..., min_length=1, max_length=12)):
    """Fetch a live unit price quote for any stock symbol."""
    clean = symbol.strip().upper()
    price, source = await asyncio.to_thread(workspace_store.fetch_live_price, clean)
    return {
        "status": "success",
        "data": {"symbol": clean, "price": price, "source": source},
    }


@router.post("/trading/orders", response_model=dict)
async def create_trading_order(payload: WorkspaceOrderRequest):
    """Execute a persistent BUY or SELL simulated market order at live price."""
    try:
        result = await asyncio.to_thread(
            workspace_store.execute_trading_order,
            payload.symbol,
            payload.side,
            payload.shares,
        )
        return {"status": "success", "data": result}
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}


@router.post("/trading/reset", response_model=dict)
async def reset_trading_account():
    """Restore paper trading cash, holdings, and ledger to baseline state."""
    state = await asyncio.to_thread(workspace_store.reset_trading_state)
    return {"status": "success", "data": state}


@router.get("/documents", response_model=dict)
async def list_workspace_documents():
    """List persisted PDF documents in the local workspace store."""
    docs = await asyncio.to_thread(workspace_store.list_documents)
    return {"status": "success", "data": docs}


@router.post("/documents", response_model=dict)
async def upload_workspace_document(file: UploadFile = File(...)):
    """Upload and persist a PDF financial document to disk and workspace DB."""
    content = await file.read()
    try:
        doc = await asyncio.to_thread(
            workspace_store.save_uploaded_document,
            file.filename or "document.pdf",
            content,
        )
        return {"status": "success", "data": doc}
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}


@router.get("/documents/{doc_id}/download")
async def download_workspace_document(doc_id: str):
    """Download a persisted uploaded PDF document."""
    found = await asyncio.to_thread(workspace_store.get_document_path, doc_id)
    if not found:
        raise HTTPException(status_code=404, detail="Uploaded file not found on disk.")
    file_path, filename = found
    return FileResponse(path=file_path, media_type="application/pdf", filename=filename)


@router.delete("/documents/{doc_id}", response_model=dict)
async def delete_workspace_document(doc_id: str):
    """Remove a document from the workspace database and delete its local file."""
    deleted = await asyncio.to_thread(workspace_store.delete_document, doc_id)
    if not deleted:
        return {"status": "error", "message": "Document not found."}
    return {"status": "success", "message": "Document deleted."}


@router.get("/reports", response_model=dict)
async def list_workspace_reports():
    """List generated LangGraph equity research PDF reports newest-first."""
    reports = await asyncio.to_thread(workspace_store.list_generated_reports)
    return {"status": "success", "data": reports}
