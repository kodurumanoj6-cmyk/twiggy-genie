"""Order lifecycle simulator and real-time SSE broadcast hub."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from backend.config import ORDER_SIM_STEP_SECONDS, ORDER_STATUSES
from backend.database import SessionLocal
from backend.models import Order


class OrderEventHub:
    """In-memory pub/sub hub for pushing live order status updates via SSE."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def subscribe(self, user_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=50)
        self._subscribers.setdefault(user_id, set()).add(q)
        return q

    def unsubscribe(self, user_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(user_id)
        if not subs:
            return
        subs.discard(q)
        if not subs:
            self._subscribers.pop(user_id, None)

    def publish_sync(self, user_id: str, event: dict[str, Any]) -> None:
        subs = self._subscribers.get(user_id)
        if not subs:
            return
        for q in list(subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


order_event_hub = OrderEventHub()


def _advance_order_once(order_id: str) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """Advance a single order one lifecycle stage if still active."""
    with SessionLocal() as db:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order or order.status in ("CANCELLED", "DELIVERED"):
            return None, None, None
        try:
            idx = ORDER_STATUSES.index(order.status)
        except ValueError:
            return None, None, None
        if idx >= len(ORDER_STATUSES) - 1:
            return None, None, None

        next_status = ORDER_STATUSES[idx + 1]
        now_iso = datetime.now(timezone.utc).isoformat()
        history = list(order.status_history or [])
        history.append({"status": next_status, "at": now_iso})
        order.status = next_status
        order.status_history = history
        db.commit()

        payload = {
            "event": "order_status",
            "order_id": order.id,
            "restaurant_name": order.restaurant_name,
            "status": next_status,
            "status_history": history,
            "eta_minutes": order.eta_minutes,
            "updated_at": now_iso,
        }
        return order.user_id, next_status, payload


def advance_order_now(db: Session, order: Order) -> Order:
    """Manually advance an order one step (useful for demos and tests)."""
    if order.status in ("CANCELLED", "DELIVERED"):
        return order
    idx = ORDER_STATUSES.index(order.status)
    if idx < len(ORDER_STATUSES) - 1:
        next_status = ORDER_STATUSES[idx + 1]
        now_iso = datetime.now(timezone.utc).isoformat()
        history = list(order.status_history or [])
        history.append({"status": next_status, "at": now_iso})
        order.status = next_status
        order.status_history = history
        db.commit()
        db.refresh(order)
        order_event_hub.publish_sync(
            order.user_id,
            {
                "event": "order_status",
                "order_id": order.id,
                "restaurant_name": order.restaurant_name,
                "status": next_status,
                "status_history": history,
                "eta_minutes": order.eta_minutes,
                "updated_at": now_iso,
            },
        )
    return order


async def _simulate_order_lifecycle(order_id: str, step_seconds: float) -> None:
    """Background coroutine advancing order PLACED -> ACCEPTED -> ... -> DELIVERED."""
    for _ in range(len(ORDER_STATUSES) - 1):
        await asyncio.sleep(step_seconds)
        user_id, next_status, payload = _advance_order_once(order_id)
        if not user_id or not payload:
            break
        order_event_hub.publish_sync(user_id, payload)
        if next_status == "DELIVERED":
            break


_active_tasks: set[asyncio.Task[Any]] = set()


def schedule_order_simulation(order_id: str, step_seconds: float | None = None) -> None:
    """Schedule background simulation if running inside an asyncio event loop."""
    delay = ORDER_SIM_STEP_SECONDS if step_seconds is None else step_seconds
    if delay <= 0:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(_simulate_order_lifecycle(order_id, delay))
    _active_tasks.add(task)
    task.add_done_callback(_active_tasks.discard)


def format_sse(event_name: str, data: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(data)}\n\n"
