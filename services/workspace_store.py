"""Local SQLite workspace store for persistent paper trading and RAG document uploads."""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "finpilot_workspace.db"
DOCS_UPLOAD_DIR = BASE_DIR / "uploads" / "docs"
REPORTS_UPLOAD_DIR = BASE_DIR / "uploads" / "reports"

_DB_LOCK = threading.Lock()
_PRICE_CACHE_LOCK = threading.Lock()
_PRICE_CACHE: dict[str, tuple[float, float]] = {}
_PRICE_TTL_SECONDS = 45.0

DEFAULT_CASH = 80740.00
FALLBACK_PRICES: dict[str, float] = {
    "AAPL": 150.25,
    "MSFT": 410.12,
    "TSLA": 180.50,
    "NVDA": 138.60,
    "GOOGL": 175.40,
    "AMZN": 210.80,
    "META": 592.10,
}

SEED_HOLDINGS = [
    ("AAPL", 50, 145.20),
    ("MSFT", 25, 400.00),
    ("TSLA", 10, 200.00),
]

SEED_ORDERS = [
    ("TXN-001", "2026-09-10 14:30", "AAPL", "BUY", 50, 145.20, 7260.00),
    ("TXN-002", "2026-09-11 09:15", "MSFT", "BUY", 25, 400.00, 10000.00),
    ("TXN-003", "2026-09-11 11:45", "TSLA", "BUY", 10, 200.00, 2000.00),
]

SEED_DOCUMENTS = [
    ("doc-seed-1", "MSFT_Q3_2026_Earnings_Call_Transcript.pdf", "2026-09-12", "ready", 2480192, None),
    ("doc-seed-2", "TSLA_Annual_Report_2025.pdf", "2026-09-11", "ready", 5120400, None),
    ("doc-seed-3", "AAPL_Investor_Deck_v4.pdf", "2026-09-14", "ingesting", 1840120, None),
    ("doc-seed-4", "Corrupted_File_Upload.pdf", "2026-09-10", "failed", 0, None),
]


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init_db() -> None:
    DOCS_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    with _DB_LOCK:
        with _connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS portfolio_account (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    cash REAL NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS holdings (
                    symbol TEXT PRIMARY KEY,
                    shares INTEGER NOT NULL,
                    avg_price REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY,
                    date TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    type TEXT NOT NULL,
                    shares INTEGER NOT NULL,
                    price REAL NOT NULL,
                    total REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    date TEXT NOT NULL,
                    status TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    file_path TEXT
                );
                CREATE TABLE IF NOT EXISTS workspace_users (
                    id TEXT PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    risk_preference TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            has_account = conn.execute("SELECT 1 FROM portfolio_account WHERE id = 1").fetchone()
            if not has_account:
                now_iso = datetime.now(timezone.utc).isoformat()
                conn.execute(
                    "INSERT INTO portfolio_account (id, cash, updated_at) VALUES (1, ?, ?)",
                    (DEFAULT_CASH, now_iso),
                )
                conn.executemany(
                    "INSERT OR IGNORE INTO holdings (symbol, shares, avg_price) VALUES (?, ?, ?)",
                    SEED_HOLDINGS,
                )
                conn.executemany(
                    "INSERT OR IGNORE INTO orders (id, date, symbol, type, shares, price, total) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    SEED_ORDERS,
                )

            has_docs = conn.execute("SELECT 1 FROM documents LIMIT 1").fetchone()
            if not has_docs:
                conn.executemany(
                    "INSERT OR IGNORE INTO documents (id, name, date, status, file_size, file_path) VALUES (?, ?, ?, ?, ?, ?)",
                    SEED_DOCUMENTS,
                )

            has_demo_user = conn.execute(
                "SELECT 1 FROM workspace_users WHERE email = ?",
                ("trader@finpilot.ai",),
            ).fetchone()
            if not has_demo_user:
                from core.security import hash_password

                conn.execute(
                    "INSERT INTO workspace_users (id, email, name, password_hash, risk_preference, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        "usr-demo-finpilot",
                        "trader@finpilot.ai",
                        "Alex Mercer",
                        hash_password("FinPilot2026!"),
                        "moderate",
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
            conn.commit()


def fetch_live_price(symbol: str, fallback: float | None = None) -> tuple[float, str]:
    """Return a live Yahoo Finance quote with a 45s cache and safe fallback."""
    ticker = symbol.strip().upper()
    now = time.time()

    with _PRICE_CACHE_LOCK:
        cached = _PRICE_CACHE.get(ticker)
        if cached and (now - cached[1]) < _PRICE_TTL_SECONDS:
            return cached[0], "live_cached"

    try:
        import yfinance as yf

        t = yf.Ticker(ticker)
        price = getattr(t.fast_info, "last_price", None)
        if price is None or float(price) <= 0:
            hist = t.history(period="2d")
            if not hist.empty:
                price = float(hist["Close"].iloc[-1])

        if price is not None and float(price) > 0:
            clean_price = round(float(price), 2)
            with _PRICE_CACHE_LOCK:
                _PRICE_CACHE[ticker] = (clean_price, now)
            return clean_price, "live"
    except Exception:
        pass

    default_price = round(fallback or FALLBACK_PRICES.get(ticker, 150.00), 2)
    return default_price, "fallback"


def _build_trading_state(conn: sqlite3.Connection) -> dict[str, Any]:
    acct = conn.execute("SELECT cash, updated_at FROM portfolio_account WHERE id = 1").fetchone()
    cash = round(float(acct["cash"]), 2) if acct else DEFAULT_CASH

    holding_rows = conn.execute(
        "SELECT symbol, shares, avg_price FROM holdings WHERE shares > 0 ORDER BY symbol ASC"
    ).fetchall()

    # Fetch live quotes concurrently for held positions
    symbols_with_avg = [(row["symbol"], float(row["avg_price"])) for row in holding_rows]
    live_prices: dict[str, float] = {}
    if symbols_with_avg:
        with ThreadPoolExecutor(max_workers=min(6, len(symbols_with_avg))) as pool:
            futures = {sym: pool.submit(fetch_live_price, sym, avg) for sym, avg in symbols_with_avg}
            for sym, fut in futures.items():
                live_prices[sym] = fut.result()[0]

    holdings: list[dict[str, Any]] = []
    holdings_value = 0.0
    for row in holding_rows:
        sym = row["symbol"]
        shares = int(row["shares"])
        avg_price = round(float(row["avg_price"]), 2)
        current_price = round(live_prices.get(sym, avg_price), 2)
        total_value = round(shares * current_price, 2)
        cost_basis = shares * avg_price
        pnl_val = round(total_value - cost_basis, 2)
        pnl_pct_val = ((pnl_val / cost_basis) * 100.0) if cost_basis > 0 else 0.0

        sign = "+" if pnl_val >= 0 else "-"
        pct_sign = "+" if pnl_pct_val >= 0 else "-"
        holdings_value += total_value

        holdings.append(
            {
                "symbol": sym,
                "shares": shares,
                "avgPrice": avg_price,
                "currentPrice": current_price,
                "totalValue": total_value,
                "pnl": f"{sign}${abs(pnl_val):,.2f}",
                "pnlPct": f"{pct_sign}{abs(pnl_pct_val):.1f}%",
                "isPositive": pnl_val >= 0,
            }
        )

    order_rows = conn.execute(
        "SELECT id, date, symbol, type, shares, price, total FROM orders ORDER BY rowid DESC LIMIT 100"
    ).fetchall()
    transactions = [
        {
            "id": row["id"],
            "date": row["date"],
            "symbol": row["symbol"],
            "type": row["type"],
            "shares": int(row["shares"]),
            "price": round(float(row["price"]), 2),
            "total": round(float(row["total"]), 2),
        }
        for row in order_rows
    ]

    total_equity = round(cash + holdings_value, 2)
    return {
        "cash": cash,
        "holdingsValue": round(holdings_value, 2),
        "totalEquity": total_equity,
        "holdings": holdings,
        "transactions": transactions,
    }


def get_trading_state() -> dict[str, Any]:
    _init_db()
    with _DB_LOCK:
        with _connect() as conn:
            return _build_trading_state(conn)


def execute_trading_order(symbol: str, side: Literal["BUY", "SELL"], shares: int) -> dict[str, Any]:
    _init_db()
    clean_symbol = re.sub(r"[^A-Z0-9.\-]", "", symbol.strip().upper())
    if not clean_symbol:
        raise ValueError("Please provide a valid ticker symbol.")
    if shares <= 0:
        raise ValueError("Share quantity must be greater than zero.")

    with _DB_LOCK:
        with _connect() as conn:
            acct = conn.execute("SELECT cash FROM portfolio_account WHERE id = 1").fetchone()
            cash = float(acct["cash"]) if acct else DEFAULT_CASH

            holding = conn.execute(
                "SELECT shares, avg_price FROM holdings WHERE symbol = ?",
                (clean_symbol,),
            ).fetchone()
            held_shares = int(holding["shares"]) if holding else 0
            held_avg = float(holding["avg_price"]) if holding else None

            unit_price, price_source = fetch_live_price(clean_symbol, fallback=held_avg)
            total_value = round(unit_price * shares, 2)

            if side == "BUY":
                if cash < total_value:
                    raise ValueError(
                        f"Insufficient cash: need ${total_value:,.2f}, available ${cash:,.2f}."
                    )
                new_cash = round(cash - total_value, 2)
                new_shares = held_shares + shares
                prev_cost = held_shares * (held_avg or unit_price)
                new_avg = round((prev_cost + total_value) / new_shares, 2)
                conn.execute(
                    """
                    INSERT INTO holdings (symbol, shares, avg_price)
                    VALUES (?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET shares = excluded.shares, avg_price = excluded.avg_price
                    """,
                    (clean_symbol, new_shares, new_avg),
                )
            else:
                if held_shares < shares:
                    raise ValueError(
                        f"Insufficient {clean_symbol} shares: held {held_shares}, requested {shares}."
                    )
                new_cash = round(cash + total_value, 2)
                remaining = held_shares - shares
                if remaining == 0:
                    conn.execute("DELETE FROM holdings WHERE symbol = ?", (clean_symbol,))
                else:
                    conn.execute(
                        "UPDATE holdings SET shares = ? WHERE symbol = ?",
                        (remaining, clean_symbol),
                    )

            order_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
            order_id = f"TXN-{order_count + 1:03d}-{uuid.uuid4().hex[:4].upper()}"
            stamp = datetime.now().strftime("%Y-%m-%d %H:%M")

            conn.execute(
                "UPDATE portfolio_account SET cash = ?, updated_at = ? WHERE id = 1",
                (new_cash, datetime.now(timezone.utc).isoformat()),
            )
            conn.execute(
                "INSERT INTO orders (id, date, symbol, type, shares, price, total) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (order_id, stamp, clean_symbol, side, shares, unit_price, total_value),
            )
            conn.commit()

            state = _build_trading_state(conn)
            return {
                "order": {
                    "id": order_id,
                    "symbol": clean_symbol,
                    "type": side,
                    "shares": shares,
                    "price": unit_price,
                    "total": total_value,
                    "priceSource": price_source,
                },
                "state": state,
            }


def reset_trading_state() -> dict[str, Any]:
    _init_db()
    with _DB_LOCK:
        with _connect() as conn:
            conn.execute("DELETE FROM holdings")
            conn.execute("DELETE FROM orders")
            conn.execute(
                "UPDATE portfolio_account SET cash = ?, updated_at = ? WHERE id = 1",
                (DEFAULT_CASH, datetime.now(timezone.utc).isoformat()),
            )
            conn.executemany(
                "INSERT INTO holdings (symbol, shares, avg_price) VALUES (?, ?, ?)",
                SEED_HOLDINGS,
            )
            conn.executemany(
                "INSERT INTO orders (id, date, symbol, type, shares, price, total) VALUES (?, ?, ?, ?, ?, ?, ?)",
                SEED_ORDERS,
            )
            conn.commit()
            return _build_trading_state(conn)


def list_documents() -> list[dict[str, Any]]:
    _init_db()
    with _DB_LOCK:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT id, name, date, status, file_size, file_path FROM documents ORDER BY rowid DESC"
            ).fetchall()
            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "date": row["date"],
                    "status": row["status"],
                    "fileSize": int(row["file_size"]),
                    "hasFile": bool(row["file_path"] and os.path.exists(row["file_path"])),
                }
                for row in rows
            ]


def save_uploaded_document(filename: str, content: bytes) -> dict[str, Any]:
    _init_db()
    safe_name = os.path.basename(filename).strip() or "document.pdf"
    if not safe_name.lower().endswith(".pdf"):
        raise ValueError("Only PDF documents (.pdf) are supported.")
    if len(content) > 50 * 1024 * 1024:
        raise ValueError("File exceeds the 50MB size limit.")

    doc_id = f"doc-{uuid.uuid4().hex[:10]}"
    stored_path = DOCS_UPLOAD_DIR / f"{doc_id}_{re.sub(r'[^A-Za-z0-9._-]', '_', safe_name)}"
    stored_path.write_bytes(content)

    # Empty files are flagged as failed; valid non-empty PDFs are marked ready
    status = "ready" if len(content) > 0 else "failed"
    today = datetime.now().strftime("%Y-%m-%d")

    with _DB_LOCK:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO documents (id, name, date, status, file_size, file_path) VALUES (?, ?, ?, ?, ?, ?)",
                (doc_id, safe_name, today, status, len(content), str(stored_path)),
            )
            conn.commit()

    return {
        "id": doc_id,
        "name": safe_name,
        "date": today,
        "status": status,
        "fileSize": len(content),
        "hasFile": True,
    }


def delete_document(doc_id: str) -> bool:
    _init_db()
    with _DB_LOCK:
        with _connect() as conn:
            row = conn.execute("SELECT file_path FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if not row:
                return False
            file_path = row["file_path"]
            conn.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
            conn.commit()

    if file_path and os.path.exists(file_path):
        try:
            os.remove(file_path)
        except OSError:
            pass
    return True


def get_document_path(doc_id: str) -> tuple[str, str] | None:
    _init_db()
    with _DB_LOCK:
        with _connect() as conn:
            row = conn.execute("SELECT name, file_path FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if not row or not row["file_path"] or not os.path.exists(row["file_path"]):
                return None
            return row["file_path"], row["name"]


def list_generated_reports(limit: int = 12) -> list[dict[str, Any]]:
    """List generated equity research PDFs from uploads/reports newest-first."""
    candidate_dirs = [
        REPORTS_UPLOAD_DIR,
        BASE_DIR.parent / "uploads" / "reports",
    ]
    seen: dict[str, Path] = {}
    for folder in candidate_dirs:
        if not folder.exists():
            continue
        for pdf_path in folder.glob("*.pdf"):
            seen.setdefault(pdf_path.name, pdf_path)

    pdfs = sorted(
        seen.values(),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:limit]

    reports: list[dict[str, Any]] = []
    for path in pdfs:
        stat = path.stat()
        stem = path.stem
        symbol = stem.split("_")[0].upper() if "_" in stem else "EQUITY"
        created_date = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M")
        reports.append(
            {
                "id": path.name,
                "symbol": symbol,
                "filename": path.name,
                "title": f"{symbol} Institutional Research Briefing",
                "date": created_date,
                "sizeBytes": stat.st_size,
                "pdfUrl": f"/api/backend/v1/research/reports/{path.name}",
            }
        )
    return reports


def _format_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "risk_preference": row["risk_preference"],
        "created_at": row["created_at"],
    }


def register_workspace_user(
    email: str,
    password: str,
    name: str,
    risk_preference: str = "moderate",
) -> dict[str, Any]:
    """Create a new local workspace trader account and return profile + JWT."""
    from core.security import create_access_token, hash_password

    _init_db()
    clean_email = email.strip().lower()
    clean_name = name.strip() or clean_email.split("@")[0].title()
    clean_risk = risk_preference if risk_preference in ("conservative", "moderate", "aggressive") else "moderate"

    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters long.")

    user_id = f"usr-{uuid.uuid4().hex[:12]}"
    created_at = datetime.now(timezone.utc).isoformat()

    with _DB_LOCK:
        with _connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM workspace_users WHERE email = ?",
                (clean_email,),
            ).fetchone()
            if exists:
                raise ValueError("An account with this email already exists.")

            conn.execute(
                "INSERT INTO workspace_users (id, email, name, password_hash, risk_preference, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, clean_email, clean_name, hash_password(password), clean_risk, created_at),
            )
            conn.commit()
            row = conn.execute(
                "SELECT id, email, name, risk_preference, created_at FROM workspace_users WHERE id = ?",
                (user_id,),
            ).fetchone()

    token = create_access_token(data={"sub": user_id})
    return {"access_token": token, "token_type": "bearer", "user": _format_user(row)}


def authenticate_workspace_user(email: str, password: str) -> dict[str, Any]:
    """Verify trader credentials against SQLite workspace_users and issue JWT."""
    from core.security import create_access_token, verify_password

    _init_db()
    clean_email = email.strip().lower()
    with _DB_LOCK:
        with _connect() as conn:
            row = conn.execute(
                "SELECT id, email, name, password_hash, risk_preference, created_at FROM workspace_users WHERE email = ?",
                (clean_email,),
            ).fetchone()

    if not row or not verify_password(password, row["password_hash"]):
        raise ValueError("Invalid email or password.")

    token = create_access_token(data={"sub": row["id"]})
    return {"access_token": token, "token_type": "bearer", "user": _format_user(row)}


def get_workspace_user_by_id(user_id: str) -> dict[str, Any] | None:
    """Return workspace user profile for an authenticated JWT subject."""
    _init_db()
    with _DB_LOCK:
        with _connect() as conn:
            row = conn.execute(
                "SELECT id, email, name, risk_preference, created_at FROM workspace_users WHERE id = ?",
                (user_id,),
            ).fetchone()
    return _format_user(row) if row else None
