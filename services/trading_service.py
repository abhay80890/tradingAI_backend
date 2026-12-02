"""
High-throughput Trading Execution Service.
Optimized with SQLAlchemy 2.0 async syntax, row-level locking (with_for_update),
and atomic transaction safety.
"""
import uuid
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from models.order import Order
from models.portfolio import Portfolio, Position
from models.security import Security

async def execute_paper_order(
    db: AsyncSession,
    portfolio_id: uuid.UUID,
    symbol: str,
    side: str,
    qty: int,
    price: float,
    idempotency_key: str
) -> Order:
    """
    Execute a paper trading order atomically with row-level locks and async execution.

    Args:
        db: SQLAlchemy AsyncSession
        portfolio_id: Target portfolio UUID
        symbol: Ticker symbol (e.g. 'AAPL')
        side: 'buy' or 'sell'
        qty: Number of shares to transact
        price: Execution price
        idempotency_key: Unique transaction deduplication key

    Returns:
        The created Order instance

    Raises:
        ValueError: If validation, balance, or concurrency verification fails
    """
    # 1. Check idempotency key to prevent double execution on retry bursts
    stmt_existing = select(Order).where(Order.idempotency_key == idempotency_key)
    res_existing = await db.execute(stmt_existing)
    existing_order = res_existing.scalar_one_or_none()
    if existing_order:
        return existing_order

    # 2. Find security
    stmt_sec = select(Security).where(Security.symbol.ilike(symbol))
    res_sec = await db.execute(stmt_sec)
    sec = res_sec.scalar_one_or_none()
    if not sec:
        raise ValueError(f"Security with symbol '{symbol}' not found")

    # 3. Lock portfolio row with FOR UPDATE to prevent race conditions during cash deduction
    stmt_portfolio = (
        select(Portfolio)
        .where(Portfolio.id == portfolio_id)
        .with_for_update()
    )
    res_portfolio = await db.execute(stmt_portfolio)
    portfolio = res_portfolio.scalar_one_or_none()
    if not portfolio:
        raise ValueError("Portfolio not found")

    total_value = qty * price

    # 4. Lock position row with FOR UPDATE
    stmt_pos = (
        select(Position)
        .where(
            Position.portfolio_id == portfolio_id,
            Position.security_id == sec.id
        )
        .with_for_update()
    )
    res_pos = await db.execute(stmt_pos)
    position = res_pos.scalar_one_or_none()

    # 5. Process execution logic based on order side
    if side == "buy":
        if portfolio.cash < total_value:
            raise ValueError(f"Insufficient funds. Required: ${total_value:,.2f}, Available: ${portfolio.cash:,.2f}")

        portfolio.cash -= total_value

        if position:
            new_qty = position.quantity + qty
            position.avg_price = ((position.quantity * position.avg_price) + total_value) / new_qty
            position.quantity = new_qty
        else:
            position = Position(
                id=uuid.uuid4(),
                portfolio_id=portfolio_id,
                security_id=sec.id,
                quantity=qty,
                avg_price=price,
            )
            db.add(position)

    elif side == "sell":
        if not position or position.quantity < qty:
            available = position.quantity if position else 0
            raise ValueError(f"Insufficient shares to sell. Requested: {qty}, Available: {available}")

        portfolio.cash += total_value
        position.quantity -= qty

        if position.quantity == 0:
            await db.delete(position)
    else:
        raise ValueError(f"Invalid order side: '{side}'. Must be 'buy' or 'sell'")

    # 6. Create executed Order record
    order = Order(
        id=uuid.uuid4(),
        portfolio_id=portfolio_id,
        security_id=sec.id,
        side=side,
        qty=qty,
        price=price,
        status="filled",
        idempotency_key=idempotency_key,
        created_at=datetime.now(timezone.utc),
    )
    db.add(order)

    # 7. Commit transaction atomically
    try:
        await db.commit()
        await db.refresh(order)
        return order
    except IntegrityError:
        await db.rollback()
        raise ValueError("Transaction failed due to concurrent modification or duplicate key conflict")
