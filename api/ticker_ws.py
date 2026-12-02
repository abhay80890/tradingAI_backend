"""
Real-Time Market Ticker WebSocket Manager & Endpoint.
Replaces HTTP polling with an event-driven broadcast architecture.
Allows trading terminals to subscribe to live price ticks over persistent WebSocket connections.
"""
import asyncio
import json
import logging
from typing import Dict, Set
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from core.cache import get_redis_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix='/api/v1/ws', tags=['websockets'])

class TickerConnectionManager:
    """Manages active WebSocket connections grouped by symbol subscription channels."""

    def __init__(self):
        # Maps symbol ticker (e.g., 'AAPL') -> Set of active WebSockets
        self.active_subscriptions: Dict[str, Set[WebSocket]] = {}
        self.lock = asyncio.Lock()

    async def connect(self, symbol: str, websocket: WebSocket):
        await websocket.accept()
        symbol = symbol.upper()
        async with self.lock:
            if symbol not in self.active_subscriptions:
                self.active_subscriptions[symbol] = set()
            self.active_subscriptions[symbol].add(websocket)
        logger.info(f"Client connected to live ticker WS for {symbol}")

    async def disconnect(self, symbol: str, websocket: WebSocket):
        symbol = symbol.upper()
        async with self.lock:
            if symbol in self.active_subscriptions:
                self.active_subscriptions[symbol].discard(websocket)
                if not self.active_subscriptions[symbol]:
                    del self.active_subscriptions[symbol]
        logger.info(f"Client disconnected from WS ticker for {symbol}")

    async def broadcast(self, symbol: str, message: dict):
        """Broadcasts a price tick event to all subscribed connections."""
        symbol = symbol.upper()
        async with self.lock:
            sockets = list(self.active_subscriptions.get(symbol, []))

        payload = json.dumps(message)
        dead_sockets = []

        for ws in sockets:
            try:
                await ws.send_text(payload)
            except Exception:
                dead_sockets.append(ws)

        # Clean up any broken pipe sockets
        if dead_sockets:
            async with self.lock:
                for ws in dead_sockets:
                    if symbol in self.active_subscriptions:
                        self.active_subscriptions[symbol].discard(ws)


manager = TickerConnectionManager()


@router.websocket('/ticker/{symbol}')
async def websocket_ticker_endpoint(websocket: WebSocket, symbol: str):
    """
    Subscribes a client to real-time price updates for a stock ticker.
    Sends an immediate snapshot if cached in Redis, then pushes updates continuously.
    """
    symbol = symbol.upper()
    await manager.connect(symbol, websocket)

    # 1. Send immediate price cache snapshot upon connection
    redis = get_redis_client()
    try:
        cached_quote = await redis.get(f"ticker:live:{symbol}")
        if cached_quote:
            await websocket.send_text(cached_quote)
    except Exception:
        pass

    try:
        # Keep connection alive & handle incoming client signals (e.g. ping/heartbeats)
        while True:
            client_msg = await websocket.receive_text()
            if client_msg.strip() == "ping":
                await websocket.send_text(json.dumps({"event": "pong"}))

    except WebSocketDisconnect:
        await manager.disconnect(symbol, websocket)
    except Exception as exc:
        logger.warning(f"WebSocket error for symbol {symbol}: {exc}")
        await manager.disconnect(symbol, websocket)
