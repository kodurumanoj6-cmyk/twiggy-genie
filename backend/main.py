"""Twiggy Genie — Main FastAPI Application.

Serves:
  - Exact evaluation endpoint: POST /api/eval/token
  - Auth & Profile API: /api/auth/*, /api/profile
  - Commerce REST API: /api/restaurants, /api/cart, /api/orders, /api/orders/events (SSE)
  - Genie AI Agent Chat: /api/chat (SSE streaming), /api/chat/sync, /api/conversations
  - Bonus APIs: /api/suggestions/time, /api/profile/usuals, /api/group-orders/*
  - Security Audit Log: /api/security/events
  - Remote Streamable HTTP MCP Server: exact path /mcp (Bearer-token auth, 0 redirects)
  - Built React SPA frontend (when frontend/dist exists)
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.agent import run_agent_turn, stream_agent_turn
from backend.config import APP_NAME, APP_VERSION, CORS_ORIGINS, ROOT_DIR
from backend.database import SessionLocal, get_db, init_db
from backend.mcp_server import MCP_TOOL_NAMES, build_mcp_asgi_app, mcp as mcp_instance
from backend.models import Conversation, Message, SecurityEvent, User
from backend.schemas import (
    AddToCartRequest,
    CancelOrderRequest,
    ChatRequest,
    EvalTokenRequest,
    EvalTokenResponse,
    GroupOrderAddItemRequest,
    GroupOrderCreateRequest,
    LoginRequest,
    PlaceOrderRequest,
    PreviewOrderRequest,
    ProfileUpdateRequest,
    SignupRequest,
    UpdateCartItemRequest,
)
from backend.security import (
    hash_password,
    issue_token,
    resolve_user_from_token,
    revoke_token,
    verify_password,
)
from backend.seed import ensure_demo_user, import_dataset
from backend.services import commerce
from backend.services.commerce import CommerceError
from backend.services.eta import city_default_coords
from backend.services.guardrails import normalize_allergens, normalize_diet
from backend.services.order_simulator import advance_order_now, format_sse, order_event_hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("twiggy_genie")

# Build MCP ASGI app once so we can manage its lifespan inside FastAPI
mcp_inner_app, mcp_authed_app = build_mcp_asgi_app()


class ExactPathMCPDispatcher:
    """Dispatch exact `/mcp` and `/mcp/` directly to the MCP Streamable HTTP app
    WITHOUT Starlette's 307 trailing-slash redirect (critical for POST clients).
    """

    def __init__(self, app: ASGIApp, mcp_app: ASGIApp) -> None:
        self.app = app
        self.mcp_app = mcp_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path") in ("/mcp", "/mcp/"):
            new_scope = dict(scope)
            new_scope["path"] = "/"
            new_scope["raw_path"] = b"/"
            await self.mcp_app(new_scope, receive, send)
            return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize DB, seed dataset idempotently, and run MCP session manager."""
    init_db()
    with SessionLocal() as db:
        try:
            stats = import_dataset(db)
            ensure_demo_user(db)
            logger.info("Twiggy Genie startup complete: %s", stats)
        except Exception as exc:
            logger.warning("Dataset seed skipped/failed at startup: %s", exc)

    # Start official MCP Streamable HTTP session manager
    async with mcp_inner_app.router.lifespan_context(mcp_inner_app):
        yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="AI-native food-ordering platform with Commerce API, remote MCP server (/mcp), and Genie Web Agent.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS if CORS_ORIGINS else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Error handler mapping domain errors to clean HTTP status codes
@app.exception_handler(CommerceError)
async def commerce_error_handler(_request: Request, exc: CommerceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------
def _extract_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def get_current_user(
    authorization: str | None = Header(default=None),
    token: str | None = Query(default=None),  # allows SSE EventSource query param fallback
    db: Session = Depends(get_db),
) -> User:
    raw = _extract_bearer(authorization) or token
    user = resolve_user_from_token(db, raw)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Supply Authorization: Bearer <token>.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    raw = _extract_bearer(authorization)
    if not raw:
        return None
    return resolve_user_from_token(db, raw)


def _serialize_user(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "name": user.name,
        "city": user.city,
        "address": user.address,
        "lat": float(user.lat),
        "lng": float(user.lng),
        "diet": user.diet,
        "allergens": list(user.allergens or []),
        "default_budget": float(user.default_budget) if user.default_budget is not None else None,
        "is_eval": bool(user.is_eval),
    }


# ---------------------------------------------------------------------------
# Health & info
# ---------------------------------------------------------------------------
@app.get("/api/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": APP_NAME,
        "version": APP_VERSION,
        "mcp_endpoint": "/mcp",
        "mcp_tools": MCP_TOOL_NAMES,
    }


# ---------------------------------------------------------------------------
# CRITICAL EVALUATION ENDPOINT: POST /api/eval/token
# ---------------------------------------------------------------------------
@app.post("/api/eval/token", response_model=EvalTokenResponse)
def create_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)) -> EvalTokenResponse:
    """Create a fresh evaluation user with the supplied profile and return a bearer token."""
    try:
        diet = normalize_diet(payload.diet)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    allergens = normalize_allergens(payload.allergens)
    city = (payload.city or "Bengaluru").strip()
    lat, lng = city_default_coords(city)
    uid = str(uuid.uuid4())
    pw_hash, pw_salt = hash_password(f"eval-{uid}")

    user = User(
        id=uid,
        email=f"eval-{uid[:12]}@eval.twiggygenie.local",
        name=f"Eval User ({city})",
        password_hash=pw_hash,
        password_salt=pw_salt,
        is_eval=True,
        city=city,
        address=f"{city} City Center",
        lat=lat,
        lng=lng,
        diet=diet,
        allergens=allergens,
        default_budget=float(payload.budget) if payload.budget is not None else None,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = issue_token(db, user, label="eval")
    return EvalTokenResponse(token=token)


# ---------------------------------------------------------------------------
# Authentication & User Profile
# ---------------------------------------------------------------------------
@app.post("/api/auth/signup", status_code=201)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")
    try:
        diet = normalize_diet(payload.diet)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    city = payload.city.strip() or "Bengaluru"
    default_lat, default_lng = city_default_coords(city)
    pw_hash, pw_salt = hash_password(payload.password)

    user = User(
        id=str(uuid.uuid4()),
        email=email,
        name=payload.name.strip(),
        password_hash=pw_hash,
        password_salt=pw_salt,
        is_eval=False,
        city=city,
        address=payload.address.strip() or f"{city} City Center",
        lat=float(payload.lat) if payload.lat is not None else default_lat,
        lng=float(payload.lng) if payload.lng is not None else default_lng,
        diet=diet,
        allergens=normalize_allergens(payload.allergens),
        default_budget=payload.default_budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = issue_token(db, user, label="web-signup")
    return {"token": token, "user": _serialize_user(user)}


@app.post("/api/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash, user.password_salt):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    token = issue_token(db, user, label="web-login")
    return {"token": token, "user": _serialize_user(user)}


@app.post("/api/auth/logout")
def logout(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    raw = _extract_bearer(authorization)
    if raw:
        revoke_token(db, raw)
    return {"ok": True}


@app.get("/api/auth/me")
@app.get("/api/profile")
def get_profile(user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _serialize_user(user)


@app.put("/api/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    prev_city = (user.city or "").strip().lower()
    prev_diet = (user.diet or "").strip().lower()
    prev_allergens = sorted(normalize_allergens(user.allergens))
    city_changed = False
    safety_changed = False
    cart_cleared = False

    if payload.name is not None:
        user.name = payload.name.strip() or user.name
    if payload.city is not None:
        new_city = payload.city.strip() or user.city
        if new_city.lower() != prev_city:
            city_changed = True
            user.city = new_city
            if payload.lat is None or payload.lng is None:
                lat, lng = city_default_coords(user.city)
                user.lat = lat
                user.lng = lng
            # If user didn't supply a custom address for the new city, reset address to new city center
            if payload.address is None or payload.address.strip().lower().endswith(prev_city) or "city center" in (payload.address or "").lower():
                user.address = f"{new_city} City Center"
            else:
                user.address = payload.address.strip()
        elif payload.address is not None:
            user.address = payload.address.strip() or user.address
    elif payload.address is not None:
        user.address = payload.address.strip() or user.address

    if payload.lat is not None:
        user.lat = float(payload.lat)
    if payload.lng is not None:
        user.lng = float(payload.lng)
    if payload.diet is not None:
        try:
            new_diet = normalize_diet(payload.diet)
            if new_diet != prev_diet:
                safety_changed = True
            user.diet = new_diet
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
    if payload.allergens is not None:
        new_algs = normalize_allergens(payload.allergens)
        if sorted(new_algs) != prev_allergens:
            safety_changed = True
        user.allergens = new_algs
    if payload.default_budget is not None:
        user.default_budget = float(payload.default_budget)

    # Clear stale cart items from the old city so cross-city ETAs/fees can never happen
    if city_changed:
        current_cart = commerce.view_cart(db, user)
        if current_cart.get("restaurant") and current_cart["restaurant"]["city"].strip().lower() != user.city.strip().lower():
            commerce.clear_cart(db, user)
            cart_cleared = True

    # Reset stale search city / pending confirmations across active conversations
    if city_changed or safety_changed:
        convs = db.query(Conversation).filter(Conversation.user_id == user.id).all()
        for conv in convs:
            ctx = dict(conv.context or {})
            if city_changed:
                ctx["last_city"] = user.city
                ctx.pop("last_dishes", None)
                ctx.pop("last_restaurant_id", None)
                ctx.pop("last_dish_id", None)
                ctx.pop("last_search_active", None)
            ctx.pop("pending_confirmation_id", None)
            ctx.pop("high_value_pending", None)
            ctx.pop("last_budget", None)
            ctx.pop("offered_dish_id", None)
            conv.context = ctx

    db.commit()
    db.refresh(user)
    out = _serialize_user(user)
    out["city_changed"] = city_changed
    out["cart_cleared"] = cart_cleared
    if city_changed or safety_changed:
        # Return deduplicated Top 5 safe dishes & prices for the updated city/profile
        raw_top = commerce.search_dishes_across_city(db, user, city=user.city, limit=40)
        deduped = []
        seen_names: set[tuple[str, str]] = set()
        for d in raw_top:
            key = ((d.get("restaurant_name") or "").lower(), (d.get("name") or "").lower())
            if key in seen_names:
                continue
            seen_names.add(key)
            deduped.append(d)
            if len(deduped) >= 5:
                break
        out["top_dishes"] = deduped
    return out


# ---------------------------------------------------------------------------
# Commerce REST API
# ---------------------------------------------------------------------------
@app.get("/api/restaurants")
def api_search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    open_only: bool = True,
    price_band: int | None = None,
    limit: int = Query(default=20, ge=1, le=120),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.search_restaurants(
        db,
        user,
        city=city,
        cuisine=cuisine,
        query=query,
        veg_only=veg_only,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        open_only=open_only,
        price_band=price_band,
        limit=limit,
    )


@app.get("/api/restaurants/{restaurant_id}/menu")
def api_get_menu(
    restaurant_id: str,
    veg_type: str | None = None,
    jain_only: bool = False,
    max_price: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    search: str | None = None,
    include_incompatible: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.get_menu(
        db,
        user,
        restaurant_id=restaurant_id,
        veg_type=veg_type,
        jain_only=jain_only,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        search=search,
        include_incompatible=include_incompatible,
    )


@app.get("/api/dishes/search")
def api_search_dishes(
    city: str | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    max_price: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta_minutes: int | None = None,
    unique: bool = False,
    limit: int = Query(default=15, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    raw_dishes = commerce.search_dishes_across_city(
        db,
        user,
        city=city,
        query=query,
        cuisine=cuisine,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        max_eta_minutes=max_eta_minutes,
        limit=max(limit * 4, 40) if unique else limit,
    )
    if unique:
        dishes = []
        seen: set[tuple[str, str]] = set()
        for d in raw_dishes:
            key = ((d.get("restaurant_name") or "").lower(), (d.get("name") or "").lower())
            if key in seen:
                continue
            seen.add(key)
            dishes.append(d)
            if len(dishes) >= limit:
                break
    else:
        dishes = raw_dishes[:limit]
    return {"dishes": dishes, "count": len(dishes)}


@app.get("/api/cart")
def api_view_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return commerce.view_cart(db, user)


@app.post("/api/cart/items")
def api_add_to_cart(
    payload: AddToCartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.add_to_cart(
        db,
        user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        replace_existing_restaurant=payload.replace_existing_restaurant,
    )


@app.put("/api/cart/items/{dish_id}")
def api_update_cart_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.update_cart_item(db, user, dish_id=dish_id, quantity=payload.quantity)


@app.delete("/api/cart/items/{dish_id}")
def api_remove_cart_item(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.remove_cart_item(db, user, dish_id=dish_id)


@app.delete("/api/cart")
def api_clear_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return commerce.clear_cart(db, user)


@app.post("/api/orders/preview")
def api_preview_order(
    payload: PreviewOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.preview_order(
        db,
        user,
        requested_budget=payload.requested_budget,
        high_value_confirmed=payload.high_value_confirmed,
        delivery_address=payload.delivery_address,
    )


@app.post("/api/orders/place", status_code=201)
def api_place_order(
    payload: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.place_order(
        db,
        user,
        confirmation_id=payload.confirmation_id,
        high_value_confirmed=payload.high_value_confirmed,
    )


@app.get("/api/orders")
def api_list_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    orders = commerce.list_orders(db, user)
    return {"orders": orders, "count": len(orders)}


@app.get("/api/orders/events")
async def api_order_events_sse(user: User = Depends(get_current_user)):
    """Real-time SSE stream pushing live order status updates into the chat/tracker."""
    queue = order_event_hub.subscribe(user.id)

    async def event_generator():
        try:
            yield format_sse("connected", {"user_id": user.id})
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield format_sse("order_status", ev)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            order_event_hub.unsubscribe(user.id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/orders/{order_id}")
def api_track_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.track_order(db, user, order_id=order_id)


@app.post("/api/orders/{order_id}/cancel")
def api_cancel_order(
    order_id: str,
    payload: CancelOrderRequest | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.cancel_order(db, user, order_id=order_id, reason=payload.reason if payload else None)


@app.post("/api/orders/{order_id}/advance")
def api_advance_order(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Advance an order one simulated stage (demo/testing convenience)."""
    order = commerce.track_order(db, user, order_id=order_id)
    from backend.models import Order
    row = db.query(Order).filter(Order.id == order["order_id"]).first()
    if row:
        advance_order_now(db, row)
    return commerce.track_order(db, user, order_id=order_id)


# ---------------------------------------------------------------------------
# Genie AI Agent Chat (SSE streaming + sync)
# ---------------------------------------------------------------------------
@app.post("/api/chat")
async def api_chat_stream(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Stream Genie AI Agent responses, tool traces, cart state, and order previews via SSE."""
    return StreamingResponse(
        stream_agent_turn(
            db=db,
            user=user,
            message=payload.message,
            conversation_id=payload.conversation_id,
            requested_budget=payload.requested_budget,
            high_value_confirmed=payload.high_value_confirmed,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/chat/sync")
async def api_chat_sync(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Non-streaming chat endpoint (convenient for evaluation scripts and automated tests)."""
    return await run_agent_turn(
        db=db,
        user=user,
        message=payload.message,
        conversation_id=payload.conversation_id,
        requested_budget=payload.requested_budget,
        high_value_confirmed=payload.high_value_confirmed,
    )


@app.get("/api/conversations")
def api_list_conversations(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        db.query(Conversation)
        .filter(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
        .limit(20)
        .all()
    )
    return {
        "conversations": [
            {
                "id": c.id,
                "title": c.title,
                "message_count": len(c.messages),
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            }
            for c in rows
        ]
    }


@app.get("/api/conversations/{conversation_id}")
def api_get_conversation(
    conversation_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = (
        db.query(Conversation)
        .filter(Conversation.id == conversation_id, Conversation.user_id == user.id)
        .first()
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    msgs = (
        db.query(Message)
        .filter(Message.conversation_id == conv.id)
        .order_by(Message.created_at.asc())
        .all()
    )
    return {
        "id": conv.id,
        "title": conv.title,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "tool_trace": m.tool_trace or [],
                "meta": m.meta or {},
                "created_at": m.created_at.isoformat() if m.created_at else None,
            }
            for m in msgs
        ],
    }


# ---------------------------------------------------------------------------
# Good-to-have & Bonus features
# ---------------------------------------------------------------------------
@app.get("/api/profile/usuals")
def api_get_usuals(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"usuals": commerce.get_usual_orders(db, user, limit=5)}


@app.get("/api/suggestions/time")
def api_time_suggestions(
    hour: int | None = Query(default=None, ge=0, le=23),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.get_time_suggestions(db, user, hour_override=hour)


@app.post("/api/group-orders", status_code=201)
def api_create_group_order(
    payload: GroupOrderCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.create_group_order(db, user, title=payload.title, restaurant_id=payload.restaurant_id)


@app.get("/api/group-orders/{share_code}")
def api_get_group_order(share_code: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return commerce.get_group_order(db, share_code)


@app.post("/api/group-orders/{share_code}/items")
def api_add_group_item(
    share_code: str,
    payload: GroupOrderAddItemRequest,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.add_group_order_item(
        db,
        share_code=share_code,
        participant_name=payload.participant_name,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        user=user,
    )


@app.delete("/api/group-orders/{share_code}/items/{item_id}")
def api_remove_group_item(
    share_code: str,
    item_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.remove_group_order_item(db, share_code=share_code, item_id=item_id)


@app.post("/api/group-orders/{share_code}/checkout")
def api_checkout_group_order(
    share_code: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return commerce.checkout_group_order(db, user=user, share_code=share_code)


@app.get("/api/voice/status")
def api_voice_status() -> dict[str, Any]:
    from backend.config import GEMINI_API_KEY, OPENAI_API_KEY
    enabled = bool(GEMINI_API_KEY or OPENAI_API_KEY)
    provider = "gemini" if GEMINI_API_KEY else ("openai" if OPENAI_API_KEY else None)
    return {"server_transcription_enabled": enabled, "provider": provider}


@app.post("/api/voice/transcribe")
async def api_voice_transcribe(
    audio: UploadFile = File(...),
    language: str = Form(default="en-IN"),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Real audio transcription endpoint using Gemini Audio or OpenAI Whisper.

    Never fakes transcription: returns HTTP 503 if no speech-capable API key is configured.
    """
    import base64
    import httpx
    from backend.config import GEMINI_API_KEY, OPENAI_API_KEY

    raw_bytes = await audio.read()
    if not raw_bytes or len(raw_bytes) < 512:
        raise HTTPException(status_code=400, detail="Audio recording was empty or too short. Please speak clearly and try again.")
    if len(raw_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Audio clip exceeds 10 MB limit.")

    mime = audio.content_type or "audio/webm"
    if GEMINI_API_KEY:
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={GEMINI_API_KEY}"
        body = {
            "contents": [{
                "parts": [
                    {"text": f"Transcribe this food-ordering voice clip ({language}) into plain text only. No extra commentary."},
                    {"inline_data": {"mime_type": mime, "data": b64}},
                ]
            }]
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
                .strip()
            )
            return {"text": text, "provider": "gemini"}

    if OPENAI_API_KEY:
        async with httpx.AsyncClient(timeout=30.0) as client:
            files = {"file": (audio.filename or "audio.webm", raw_bytes, mime)}
            data = {"model": "whisper-1", "language": language.split("-")[0]}
            resp = await client.post(
                "https://api.openai.com/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {OPENAI_API_KEY}"},
                files=files,
                data=data,
            )
            resp.raise_for_status()
            return {"text": (resp.json().get("text") or "").strip(), "provider": "openai-whisper"}

    raise HTTPException(
        status_code=503,
        detail="Server voice transcription is unavailable because GEMINI_API_KEY or OPENAI_API_KEY is not set. Use Chrome/Edge directly on http://localhost:8080 for browser speech recognition, or configure GEMINI_API_KEY in .env.",
    )


@app.get("/api/security/events")
def api_security_events(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        db.query(SecurityEvent)
        .filter((SecurityEvent.user_id == user.id) | (SecurityEvent.event_type == "dataset_prompt_injection_flagged"))
        .order_by(SecurityEvent.created_at.desc())
        .limit(50)
        .all()
    )
    return {
        "events": [
            {
                "id": e.id,
                "event_type": e.event_type,
                "severity": e.severity,
                "source": e.source,
                "details": e.details,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in rows
        ]
    }


# ---------------------------------------------------------------------------
# Serve built React SPA if frontend/dist exists
# ---------------------------------------------------------------------------
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        if full_path.startswith("api/") or full_path == "mcp":
            raise HTTPException(status_code=404, detail="Not found")
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        index_file = FRONTEND_DIST / "index.html"
        if index_file.exists():
            return FileResponse(
                str(index_file),
                headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"},
            )
        raise HTTPException(status_code=404, detail="Frontend build not found")


# Wrap FastAPI app with ExactPathMCPDispatcher so `/mcp` works directly with zero 307 redirects
application = ExactPathMCPDispatcher(app, mcp_authed_app)
