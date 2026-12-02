from fastapi import APIRouter, Depends, Body, BackgroundTasks, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from core.database import get_async_db
from core.security import get_current_user
from models.user import User
from models.order import Order
from models.portfolio import Portfolio, Position
from schemas.trading import OrderCreate
from services.trading_service import execute_paper_order
from services.audit_service import background_log_event

router = APIRouter(prefix='/api/v1/orders', tags=['orders'])

@router.post('/', response_model=dict)
async def place_order(
    order_data: OrderCreate,
    portfolio_id: str = Body(..., embed=True),
    background_tasks: BackgroundTasks = BackgroundTasks(),
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(get_current_user)
):
    """
    Place a paper trading order with instant background audit logging.
    """
    stmt = select(Portfolio).where(
        Portfolio.id == portfolio_id,
        Portfolio.user_id == current_user.id
    )
    result = await db.execute(stmt)
    portfolio = result.scalar_one_or_none()
    if not portfolio:
        return {"status": "error", "error_code": "NOT_FOUND", "message": "Portfolio not found"}

    current_price = 150.0

    try:
        order = await execute_paper_order(
            db=db,
            portfolio_id=portfolio.id,
            symbol=order_data.symbol,
            side=order_data.side,
            qty=order_data.quantity,
            price=current_price,
            idempotency_key=order_data.idempotency_key
        )

        # Offload audit trail logging to a background worker to minimize order execution latency
        background_tasks.add_task(
            background_log_event,
            user_id=current_user.id,
            action=f"order_{order_data.side}",
            entity_type="Order",
            entity_id=str(order.id)
        )

        return {
            "status": "success",
            "data": {
                "id": str(order.id),
                "symbol": order_data.symbol,
                "side": order.side,
                "qty": order.qty,
                "price": order.price,
                "status": order.status
            },
            "message": "Order executed successfully"
        }
    except ValueError as e:
        return {"status": "error", "error_code": "BAD_REQUEST", "message": str(e)}


@router.get('/', response_model=dict)
async def get_order_history(
    limit: int = Query(25, ge=1, le=100, description="Max orders per page"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(get_current_user)
):
    """
    List user's order history with pagination and eager-loading.
    """
    # 1. Fetch user portfolio IDs
    stmt_ports = select(Portfolio.id).where(Portfolio.user_id == current_user.id)
    res_ports = await db.execute(stmt_ports)
    portfolio_ids = res_ports.scalars().all()

    if not portfolio_ids:
        return {
            "status": "success",
            "data": [],
            "pagination": {"total": 0, "limit": limit, "offset": offset, "has_more": False},
            "message": "No portfolios found"
        }

    # 2. Count total orders for pagination metadata
    stmt_count = select(func.count(Order.id)).where(Order.portfolio_id.in_(portfolio_ids))
    res_count = await db.execute(stmt_count)
    total_orders = res_count.scalar_one()

    # 3. Select paginated orders with eager-loaded Security
    stmt_orders = (
        select(Order)
        .where(Order.portfolio_id.in_(portfolio_ids))
        .options(selectinload(Order.security))
        .order_by(Order.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    res_orders = await db.execute(stmt_orders)
    orders = res_orders.scalars().all()

    data = [
        {
            "id": str(o.id),
            "portfolio_id": str(o.portfolio_id),
            "symbol": o.security.symbol if o.security else "UNKNOWN",
            "side": o.side,
            "qty": o.qty,
            "price": o.price,
            "status": o.status,
            "created_at": o.created_at.isoformat() if o.created_at else None
        }
        for o in orders
    ]

    return {
        "status": "success",
        "data": data,
        "pagination": {
            "total": total_orders,
            "limit": limit,
            "offset": offset,
            "has_more": (offset + len(data)) < total_orders
        },
        "message": "Order history retrieved"
    }


@router.get('/positions', response_model=dict)
async def get_all_positions(
    db: AsyncSession = Depends(get_async_db),
    current_user: User = Depends(get_current_user)
):
    """List all positions across user portfolios."""
    stmt_ports = select(Portfolio.id).where(Portfolio.user_id == current_user.id)
    res_ports = await db.execute(stmt_ports)
    portfolio_ids = res_ports.scalars().all()

    if not portfolio_ids:
        return {"status": "success", "data": [], "message": "No portfolios found"}

    stmt_pos = (
        select(Position)
        .where(Position.portfolio_id.in_(portfolio_ids))
        .options(
            selectinload(Position.security),
            selectinload(Position.portfolio)
        )
    )
    res_pos = await db.execute(stmt_pos)
    positions = res_pos.scalars().all()

    data = [
        {
            "id": str(pos.id),
            "portfolio_id": str(pos.portfolio_id),
            "portfolio_name": pos.portfolio.name if pos.portfolio else "Default",
            "symbol": pos.security.symbol if pos.security else "UNKNOWN",
            "quantity": pos.quantity,
            "avg_price": pos.avg_price
        }
        for pos in positions
    ]

    return {
        "status": "success",
        "data": data,
        "message": "Positions retrieved"
    }
