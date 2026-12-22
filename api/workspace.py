"""Workspace REST routes for Paper Trading and Documents Library without requiring external DB services."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, File, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from jose import JWTError, jwt
from pydantic import BaseModel, EmailStr, Field

from core.config import settings
from services import workspace_store

router = APIRouter(prefix="/api/v1/workspace", tags=["workspace"])


class WorkspaceOrderRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=12)
    side: Literal["BUY", "SELL"]
    shares: int = Field(..., gt=0, le=1_000_000)


class WorkspaceRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    name: str = Field(default="Trader", min_length=1, max_length=80)
    risk_preference: Literal["conservative", "moderate", "aggressive"] = "moderate"


class WorkspaceLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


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


@router.post("/auth/register", response_model=dict)
async def register_workspace_account(payload: WorkspaceRegisterRequest):
    """Register a new FinPilot workspace user and issue a bearer JWT."""
    try:
        data = await asyncio.to_thread(
            workspace_store.register_workspace_user,
            payload.email,
            payload.password,
            payload.name,
            payload.risk_preference,
        )
        return {"status": "success", "data": data, "message": "Account created successfully."}
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}


@router.post("/auth/login", response_model=dict)
async def login_workspace_account(payload: WorkspaceLoginRequest):
    """Authenticate an existing FinPilot workspace user and issue a bearer JWT."""
    try:
        data = await asyncio.to_thread(
            workspace_store.authenticate_workspace_user,
            payload.email,
            payload.password,
        )
        return {"status": "success", "data": data, "message": "Login successful."}
    except ValueError as exc:
        return {"status": "error", "message": str(exc)}


@router.get("/auth/me", response_model=dict)
async def get_workspace_profile(authorization: str | None = Header(default=None)):
    """Decode JWT bearer token and return the active workspace trader profile."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token.")

    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token payload.")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token.")

    user = await asyncio.to_thread(workspace_store.get_workspace_user_by_id, str(user_id))
    if not user:
        raise HTTPException(status_code=401, detail="User account not found.")
    return {"status": "success", "data": user}
