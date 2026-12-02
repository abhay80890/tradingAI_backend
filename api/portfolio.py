import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Body
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from core.database import get_async_db
from core.security import get_current_user
from models.user import User
from models.portfolio import Portfolio, Position
from models.security import Security
from services.audit_service import log_event

router = APIRouter(prefix='/api/v1/portfolios', tags=['portfolios'])

@router.get('/', response_model=dict)
async def get_portfolios(
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(get_current_user)
):
    """
    Get all user's portfolios and their respective positions.
    Optimized with selectinload to completely eliminate N+1 queries.
    """
    # Eager-load positions and each position's security in an optimized batch query
    stmt = (
        select(Portfolio)
        .where(Portfolio.user_id == current_user.id)
        .options(
            selectinload(Portfolio.positions).selectinload(Position.security)
        )
    )
    result = await db.execute(stmt)
    portfolios = result.scalars().all()

    data = []
    for p in portfolios:
        pos_data = [
            {
                "id": str(pos.id),
                "symbol": pos.security.symbol if pos.security else "UNKNOWN",
                "quantity": pos.quantity,
                "avg_price": pos.avg_price
            }
            for pos in p.positions
        ]
        data.append({
            "id": str(p.id),
            "name": p.name,
            "cash": p.cash,
            "risk_profile": p.risk_profile,
            "positions": pos_data
        })

    return {
        "status": "success",
        "data": data,
        "message": "Portfolios retrieved"
    }

@router.post('/', response_model=dict)
async def create_portfolio(
    name: str = Body(..., embed=True),
    initial_cash: float = Body(100000.0, embed=True),
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(get_current_user)
):
    """Create a new portfolio with async transaction management."""
    portfolio = Portfolio(
        id=uuid.uuid4(),
        user_id=current_user.id,
        name=name,
        cash=initial_cash,
        created_at=datetime.now(timezone.utc)
    )
    db.add(portfolio)
    await db.commit()
    await db.refresh(portfolio)

    return {
        "status": "success",
        "data": {"id": str(portfolio.id), "name": portfolio.name, "cash": portfolio.cash},
        "message": "Portfolio created"
    }
