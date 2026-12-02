from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, or_, func
from core.database import get_async_db
from core.cache import cache_response
from models.security import Security

router = APIRouter(prefix='/api/v1/securities', tags=['securities'])

@router.get('/search', response_model=dict)
@cache_response(expire_seconds=5, key_prefix="sec_search")
async def search_securities(
    q: str = Query(..., min_length=1, description="Ticker symbol or company name prefix"),
    limit: int = Query(20, ge=1, le=100, description="Max items to return"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: AsyncSession = Depends(get_async_db)
):
    """
    Search securities by ticker symbol or company name.
    Features:
    - Redis cached (5-second TTL) for burst lookups
    - Efficient async query execution
    - Offset/limit pagination to prevent memory bloat
    """
    search_term = f"%{q}%"
    filter_cond = or_(Security.symbol.ilike(search_term), Security.name.ilike(search_term))

    # 1. Count total matches
    count_stmt = select(func.count(Security.id)).where(filter_cond)
    count_res = await db.execute(count_stmt)
    total_count = count_res.scalar_one()

    # 2. Paginated item fetch
    stmt = (
        select(Security)
        .where(filter_cond)
        .order_by(Security.symbol.asc())
        .offset(offset)
        .limit(limit)
    )
    result = await db.execute(stmt)
    securities = result.scalars().all()

    data = [
        {"id": str(sec.id), "symbol": sec.symbol, "name": sec.name, "exchange": sec.exchange}
        for sec in securities
    ]

    return {
        "status": "success",
        "data": data,
        "pagination": {
            "total": total_count,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(data)) < total_count
        },
        "message": "Securities retrieved"
    }

@router.get('/{security_id}', response_model=dict)
@cache_response(expire_seconds=10, key_prefix="sec_detail")
async def get_security(
    security_id: str,
    db: AsyncSession = Depends(get_async_db)
):
    """Get security profile by UUID with 10s caching."""
    stmt = select(Security).where(Security.id == security_id)
    result = await db.execute(stmt)
    sec = result.scalar_one_or_none()

    if not sec:
        return {"status": "error", "error_code": "NOT_FOUND", "message": "Security not found"}

    return {
        "status": "success",
        "data": {
            "id": str(sec.id), "symbol": sec.symbol, "name": sec.name,
            "exchange": sec.exchange, "sector": sec.sector, "currency": sec.currency
        },
        "message": "Security retrieved"
    }
