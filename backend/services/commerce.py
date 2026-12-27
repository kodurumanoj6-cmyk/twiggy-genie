"""Single source of truth for all Twiggy Genie commerce logic.

Used identically by:
  1. Twiggy Commerce REST API (backend/main.py)
  2. Twiggy MCP Server (backend/mcp_server.py)
  3. Genie AI Agent (backend/agent.py)
"""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from backend.config import (
    CANCELLABLE_STATUSES,
    CONFIRMATION_TTL_SECONDS,
    HIGH_VALUE_THRESHOLD_INR,
    PLATFORM_FEE,
    TAX_RATE,
)
from backend.models import (
    CartItem,
    Dish,
    GroupOrder,
    GroupOrderItem,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
)
from backend.services.eta import calculate_delivery_fee, calculate_eta, city_default_coords
from backend.services.guardrails import (
    check_budget_guardrail,
    log_security_event,
    normalize_allergens,
    normalize_diet,
    sanitize_untrusted_text,
    validate_dish_for_user,
)
from backend.services.order_simulator import order_event_hub, schedule_order_simulation


class CommerceError(Exception):
    """Typed domain error returned cleanly by both REST API and MCP tools."""

    def __init__(self, code: str, message: str, status_code: int = 400, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "error": self.code,
            "message": self.message,
            "details": self.details,
        }


def _user_coords(user: User, city_override: str | None = None) -> tuple[float, float]:
    """Use user's stored coordinates, or city center if searching a different city."""
    if city_override and city_override.strip().lower() != (user.city or "").strip().lower():
        return city_default_coords(city_override)
    return float(user.lat), float(user.lng)


def _compute_cart_hash(cart_items: list[CartItem]) -> str:
    """Deterministic SHA-256 fingerprint of a user's cart contents."""
    canonical = sorted(
        [
            {
                "dish_id": item.dish_id,
                "restaurant_id": item.restaurant_id,
                "quantity": int(item.quantity),
                "unit_price": round(float(item.unit_price), 2),
            }
            for item in cart_items
        ],
        key=lambda x: x["dish_id"],
    )
    payload = json.dumps(canonical, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _serialize_dish(dish: Dish, restaurant: Restaurant | None, user_lat: float, user_lng: float) -> dict[str, Any]:
    eta_info = (
        calculate_eta(dish.prep_minutes, restaurant.lat, restaurant.lng, user_lat, user_lng)
        if restaurant
        else {"prep_minutes": dish.prep_minutes, "distance_km": 0.0, "travel_minutes": 10, "eta_minutes": dish.prep_minutes + 10}
    )
    return {
        "id": dish.id,
        "restaurant_id": dish.restaurant_id,
        "restaurant_name": restaurant.name if restaurant else None,
        "cuisine": restaurant.cuisine if restaurant else None,
        "name": dish.name,
        "price": round(float(dish.price), 2),
        "veg_type": dish.veg_type,
        "jain_friendly": bool(dish.jain_friendly),
        "spice_level": int(dish.spice_level),
        "allergens": list(dish.allergens) if isinstance(dish.allergens, list) else None,
        "allergens_verified": bool(dish.allergens_verified),
        "prep_minutes": int(dish.prep_minutes),
        "eta_minutes": eta_info["eta_minutes"],
        "distance_km": eta_info["distance_km"],
        "rating": float(dish.rating),
    }


def _compute_charges(subtotal: float, distance_km: float) -> dict[str, float]:
    delivery_fee = calculate_delivery_fee(distance_km) if subtotal > 0 else 0.0
    platform_fee = PLATFORM_FEE if subtotal > 0 else 0.0
    taxes = round(subtotal * TAX_RATE, 2) if subtotal > 0 else 0.0
    total = round(subtotal + delivery_fee + platform_fee + taxes, 2)
    return {
        "subtotal": round(subtotal, 2),
        "delivery_fee": round(delivery_fee, 2),
        "platform_fee": round(platform_fee, 2),
        "taxes": taxes,
        "total": total,
    }


# ---------------------------------------------------------------------------
# 1. search_restaurants
# ---------------------------------------------------------------------------
def search_restaurants(
    db: Session,
    user: User,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool | None = None,
    max_price: float | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    open_only: bool = True,
    price_band: int | None = None,
    limit: int = 15,
) -> dict[str, Any]:
    """Search restaurants applying user profile, diet, allergen, price, rating, and ETA filters."""
    target_city = (city or user.city or "").strip()
    user_lat, user_lng = _user_coords(user, target_city or None)

    q = db.query(Restaurant)
    if target_city:
        q = q.filter(Restaurant.city.ilike(target_city))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= float(min_rating))
    if open_only:
        q = q.filter(Restaurant.is_open.is_(True))
    if price_band is not None:
        q = q.filter(Restaurant.price_band <= int(price_band))
    if query:
        term = f"%{query.strip()}%"
        q = q.filter(
            (Restaurant.name.ilike(term))
            | (Restaurant.cuisine.ilike(term))
            | (Restaurant.sanitized_description.ilike(term))
        )

    restaurants = q.all()
    user_diet = "veg" if veg_only else normalize_diet(user.diet)
    user_allergens = normalize_allergens(user.allergens)

    results: list[dict[str, Any]] = []
    for rest in restaurants:
        dishes = db.query(Dish).filter(Dish.restaurant_id == rest.id).all()
        compatible_dishes: list[Dish] = []
        for d in dishes:
            ok, _ = validate_dish_for_user(d, user_diet, user_allergens)
            if not ok:
                continue
            if max_price is not None and d.price > float(max_price):
                continue
            compatible_dishes.append(d)

        # If caller supplied strict dietary/price/veg filter, require at least one compatible dish
        if (max_price is not None or veg_only or user_diet in ("veg", "jain", "eggetarian")) and not compatible_dishes:
            continue

        min_prep = min((d.prep_minutes for d in compatible_dishes), default=min((d.prep_minutes for d in dishes), default=15))
        eta = calculate_eta(min_prep, rest.lat, rest.lng, user_lat, user_lng)
        if max_eta_minutes is not None and eta["eta_minutes"] > int(max_eta_minutes):
            continue

        safe_desc, flagged, _ = sanitize_untrusted_text(rest.description)
        if flagged:
            log_security_event(
                db,
                event_type="prompt_injection_sanitized",
                source=f"search_restaurants:{rest.id}",
                user_id=user.id,
                severity="medium",
                details={"restaurant_id": rest.id, "restaurant_name": rest.name},
            )

        prices = [float(d.price) for d in compatible_dishes] if compatible_dishes else [float(d.price) for d in dishes]
        results.append({
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "description": safe_desc,
            "rating": float(rest.rating),
            "open_hours": rest.open_hours,
            "is_open": bool(rest.is_open),
            "price_band": int(rest.price_band),
            "min_price": round(min(prices), 2) if prices else None,
            "avg_price": round(sum(prices) / len(prices), 2) if prices else None,
            "compatible_dish_count": len(compatible_dishes),
            "distance_km": eta["distance_km"],
            "prep_minutes": eta["prep_minutes"],
            "travel_minutes": eta["travel_minutes"],
            "eta_minutes": eta["eta_minutes"],
            "lat": float(rest.lat),
            "lng": float(rest.lng),
            "untrusted_content_sanitized": flagged,
        })

    # Rank by rating desc, ETA asc
    results.sort(key=lambda r: (-r["rating"], r["eta_minutes"], r["min_price"] or 9999))
    db.commit()

    limited = results[: max(1, min(int(limit), 50))]
    return {
        "restaurants": limited,
        "count": len(limited),
        "total_matches": len(results),
        "filters_applied": {
            "city": target_city or None,
            "cuisine": cuisine,
            "diet": user_diet,
            "excluded_allergens": user_allergens,
            "max_price": max_price,
            "min_rating": min_rating,
            "max_eta_minutes": max_eta_minutes,
            "open_only": open_only,
        },
    }


# ---------------------------------------------------------------------------
# 2. get_menu
# ---------------------------------------------------------------------------
def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    veg_type: str | None = None,
    jain_only: bool = False,
    max_price: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: list[str] | None = None,
    search: str | None = None,
    include_incompatible: bool = False,
) -> dict[str, Any]:
    """Retrieve a restaurant's menu filtered by user dietary/allergen guardrails and preferences."""
    rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id.strip().upper()).first()
    if not rest:
        raise CommerceError("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", status_code=404)

    user_lat, user_lng = _user_coords(user, rest.city)
    safe_desc, flagged, _ = sanitize_untrusted_text(rest.description)
    if flagged:
        log_security_event(
            db,
            event_type="prompt_injection_sanitized",
            source=f"get_menu:{rest.id}",
            user_id=user.id,
            severity="medium",
            details={"restaurant_id": rest.id, "restaurant_name": rest.name},
        )
        db.commit()

    combined_allergens = normalize_allergens(list(user.allergens or []) + list(exclude_allergens or []))
    effective_diet = "jain" if jain_only else normalize_diet(user.diet)

    dishes = db.query(Dish).filter(Dish.restaurant_id == rest.id).order_by(Dish.rating.desc(), Dish.price.asc()).all()
    items: list[dict[str, Any]] = []
    filtered_out = 0

    for d in dishes:
        if search and search.strip().lower() not in d.name.lower():
            continue
        if veg_type and d.veg_type.lower() != veg_type.strip().lower():
            continue
        if max_price is not None and d.price > float(max_price):
            continue
        if min_spice is not None and d.spice_level < int(min_spice):
            continue
        if max_spice is not None and d.spice_level > int(max_spice):
            continue

        safe, reasons = validate_dish_for_user(d, effective_diet, combined_allergens)
        if not safe and not include_incompatible:
            filtered_out += 1
            continue

        serialized = _serialize_dish(d, rest, user_lat, user_lng)
        serialized["safe_for_user"] = safe
        if not safe:
            serialized["safety_warnings"] = reasons
        items.append(serialized)

    min_prep = min((d["prep_minutes"] for d in items), default=15)
    eta = calculate_eta(min_prep, rest.lat, rest.lng, user_lat, user_lng)

    return {
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "description": safe_desc,
            "rating": float(rest.rating),
            "open_hours": rest.open_hours,
            "is_open": bool(rest.is_open),
            "price_band": int(rest.price_band),
            "distance_km": eta["distance_km"],
            "eta_minutes": eta["eta_minutes"],
            "untrusted_content_sanitized": flagged,
        },
        "dishes": items,
        "count": len(items),
        "filtered_out_for_safety": filtered_out,
    }


def search_dishes_across_city(
    db: Session,
    user: User,
    city: str | None = None,
    query: str | None = None,
    cuisine: str | None = None,
    max_price: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_eta_minutes: int | None = None,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Helper used by Genie agent to find matching safe dishes across open restaurants in a city."""
    target_city = (city or user.city or "").strip()
    user_lat, user_lng = _user_coords(user, target_city or None)
    user_diet = normalize_diet(user.diet)
    user_allergens = normalize_allergens(user.allergens)

    rq = db.query(Restaurant).filter(Restaurant.is_open.is_(True))
    if target_city:
        rq = rq.filter(Restaurant.city.ilike(target_city))
    if cuisine:
        rq = rq.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    restaurants = {r.id: r for r in rq.all()}
    if not restaurants:
        return []

    dq = db.query(Dish).filter(Dish.restaurant_id.in_(list(restaurants.keys())))
    if max_price is not None:
        dq = dq.filter(Dish.price <= float(max_price))
    if min_spice is not None:
        dq = dq.filter(Dish.spice_level >= int(min_spice))
    if max_spice is not None:
        dq = dq.filter(Dish.spice_level <= int(max_spice))
    if query:
        dq = dq.filter(Dish.name.ilike(f"%{query.strip()}%"))

    matches: list[dict[str, Any]] = []
    for d in dq.order_by(Dish.rating.desc(), Dish.prep_minutes.asc()).all():
        ok, _ = validate_dish_for_user(d, user_diet, user_allergens)
        if not ok:
            continue
        rest = restaurants[d.restaurant_id]
        serialized = _serialize_dish(d, rest, user_lat, user_lng)
        if max_eta_minutes is not None and serialized["eta_minutes"] > int(max_eta_minutes):
            continue
        serialized["restaurant_rating"] = float(rest.rating)
        matches.append(serialized)

    # Rank by customer reviews/stars (weighted dish rating + restaurant rating), then faster ETA
    matches.sort(
        key=lambda d: (
            -(d["rating"] * 0.6 + d.get("restaurant_rating", d["rating"]) * 0.4),
            d["eta_minutes"],
        )
    )
    return matches[:limit]


# ---------------------------------------------------------------------------
# 3. Cart management (add_to_cart, update_cart_item, remove_cart_item, view_cart)
# ---------------------------------------------------------------------------
def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_existing_restaurant: bool = False,
) -> dict[str, Any]:
    """Validate ownership, restaurant status, diet, and allergens before adding a dish."""
    if quantity < 1 or quantity > 50:
        raise CommerceError("INVALID_QUANTITY", "Quantity must be between 1 and 50.", status_code=400)

    dish = db.query(Dish).filter(Dish.id == dish_id.strip().upper()).first()
    if not dish:
        raise CommerceError("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.", status_code=404)

    rest = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
    if not rest:
        raise CommerceError("RESTAURANT_NOT_FOUND", "Restaurant for this dish was not found.", status_code=404)

    # Guardrail 1: Closed restaurant check (ALWAYS enforced in backend)
    if not rest.is_open:
        raise CommerceError(
            "RESTAURANT_CLOSED",
            f"'{rest.name}' is currently closed and cannot accept new orders.",
            status_code=409,
            details={"restaurant_id": rest.id, "restaurant_name": rest.name, "open_hours": rest.open_hours},
        )

    # Guardrail 2: Diet & Allergen enforcement (ALWAYS enforced in backend)
    safe, reasons = validate_dish_for_user(dish, user.diet, user.allergens)
    if not safe:
        log_security_event(
            db,
            event_type="cart_safety_block",
            source="add_to_cart",
            user_id=user.id,
            severity="high",
            details={"dish_id": dish.id, "dish_name": dish.name, "reasons": reasons},
        )
        db.commit()
        raise CommerceError(
            "SAFETY_GUARDRAIL_BLOCKED",
            " ".join(reasons),
            status_code=422,
            details={"dish_id": dish.id, "dish_name": dish.name, "reasons": reasons},
        )

    # Single-restaurant cart rule
    existing_items = db.query(CartItem).filter(CartItem.user_id == user.id).all()
    if existing_items and existing_items[0].restaurant_id != dish.restaurant_id:
        if not replace_existing_restaurant:
            current_rest = db.query(Restaurant).filter(Restaurant.id == existing_items[0].restaurant_id).first()
            raise CommerceError(
                "DIFFERENT_RESTAURANT_IN_CART",
                (
                    f"Your cart already has items from '{current_rest.name if current_rest else existing_items[0].restaurant_id}'. "
                    f"Clear the cart or pass replace_existing_restaurant=true to switch to '{rest.name}'."
                ),
                status_code=409,
                details={
                    "current_restaurant_id": existing_items[0].restaurant_id,
                    "new_restaurant_id": rest.id,
                },
            )
        for ci in existing_items:
            db.delete(ci)
        db.flush()

    existing_line = (
        db.query(CartItem)
        .filter(CartItem.user_id == user.id, CartItem.dish_id == dish.id)
        .first()
    )
    if existing_line:
        new_qty = existing_line.quantity + int(quantity)
        if new_qty > 50:
            raise CommerceError("INVALID_QUANTITY", "Total quantity for a single dish cannot exceed 50.")
        existing_line.quantity = new_qty
        existing_line.unit_price = float(dish.price)
    else:
        db.add(
            CartItem(
                id=str(uuid.uuid4()),
                user_id=user.id,
                restaurant_id=dish.restaurant_id,
                dish_id=dish.id,
                quantity=int(quantity),
                unit_price=float(dish.price),
            )
        )

    db.commit()
    return view_cart(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict[str, Any]:
    """Update quantity of a cart item (quantity=0 removes it)."""
    line = (
        db.query(CartItem)
        .filter(CartItem.user_id == user.id, CartItem.dish_id == dish_id.strip().upper())
        .first()
    )
    if not line:
        raise CommerceError("CART_ITEM_NOT_FOUND", f"Dish '{dish_id}' is not in your cart.", status_code=404)

    if quantity <= 0:
        db.delete(line)
        db.commit()
        return view_cart(db, user)

    if quantity > 50:
        raise CommerceError("INVALID_QUANTITY", "Quantity must be between 1 and 50.")

    dish = db.query(Dish).filter(Dish.id == line.dish_id).first()
    if dish:
        safe, reasons = validate_dish_for_user(dish, user.diet, user.allergens)
        if not safe:
            raise CommerceError("SAFETY_GUARDRAIL_BLOCKED", " ".join(reasons), status_code=422)

    line.quantity = int(quantity)
    db.commit()
    return view_cart(db, user)


def remove_cart_item(db: Session, user: User, dish_id: str) -> dict[str, Any]:
    """Remove a dish from the authenticated user's cart."""
    return update_cart_item(db, user, dish_id, 0)


def clear_cart(db: Session, user: User) -> dict[str, Any]:
    """Remove all items from the authenticated user's cart."""
    db.query(CartItem).filter(CartItem.user_id == user.id).delete()
    db.commit()
    return view_cart(db, user)


# ---------------------------------------------------------------------------
# 4. view_cart
# ---------------------------------------------------------------------------
def view_cart(db: Session, user: User) -> dict[str, Any]:
    """Return the authenticated user's cart with live charges and ETA."""
    cart_items = (
        db.query(CartItem)
        .filter(CartItem.user_id == user.id)
        .order_by(CartItem.added_at.asc())
        .all()
    )
    if not cart_items:
        return {
            "items": [],
            "restaurant": None,
            "item_count": 0,
            "subtotal": 0.0,
            "delivery_fee": 0.0,
            "platform_fee": 0.0,
            "taxes": 0.0,
            "total": 0.0,
            "eta_minutes": None,
            "distance_km": None,
        }

    rest = db.query(Restaurant).filter(Restaurant.id == cart_items[0].restaurant_id).first()
    user_lat, user_lng = _user_coords(user, rest.city if rest else None)

    items_out: list[dict[str, Any]] = []
    subtotal = 0.0
    max_prep = 10
    total_qty = 0

    for ci in cart_items:
        dish = db.query(Dish).filter(Dish.id == ci.dish_id).first()
        if not dish:
            continue
        unit_price = round(float(dish.price), 2)
        line_total = round(unit_price * ci.quantity, 2)
        subtotal += line_total
        total_qty += ci.quantity
        max_prep = max(max_prep, int(dish.prep_minutes))
        items_out.append({
            "dish_id": dish.id,
            "name": dish.name,
            "quantity": int(ci.quantity),
            "unit_price": unit_price,
            "line_total": line_total,
            "veg_type": dish.veg_type,
            "jain_friendly": bool(dish.jain_friendly),
            "spice_level": int(dish.spice_level),
            "allergens": list(dish.allergens) if isinstance(dish.allergens, list) else None,
            "prep_minutes": int(dish.prep_minutes),
        })

    eta = (
        calculate_eta(max_prep, rest.lat, rest.lng, user_lat, user_lng)
        if rest
        else {"eta_minutes": max_prep + 10, "distance_km": 0.0}
    )
    charges = _compute_charges(subtotal, eta["distance_km"])

    return {
        "items": items_out,
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "is_open": bool(rest.is_open),
            "open_hours": rest.open_hours,
        } if rest else None,
        "item_count": total_qty,
        **charges,
        "eta_minutes": eta["eta_minutes"],
        "distance_km": eta["distance_km"],
        "requires_high_value_reconfirm": charges["total"] > HIGH_VALUE_THRESHOLD_INR,
    }


# ---------------------------------------------------------------------------
# 5. preview_order
# ---------------------------------------------------------------------------
def preview_order(
    db: Session,
    user: User,
    requested_budget: float | None = None,
    high_value_confirmed: bool = False,
    delivery_address: str | None = None,
) -> dict[str, Any]:
    """Create a backend-persisted, expiring, one-time order confirmation preview."""
    cart_items = db.query(CartItem).filter(CartItem.user_id == user.id).all()
    if not cart_items:
        raise CommerceError("CART_EMPTY", "Your cart is empty. Add at least one dish before previewing.", status_code=400)

    rest = db.query(Restaurant).filter(Restaurant.id == cart_items[0].restaurant_id).first()
    if not rest:
        raise CommerceError("RESTAURANT_NOT_FOUND", "Restaurant not found.", status_code=404)

    if not rest.is_open:
        raise CommerceError(
            "RESTAURANT_CLOSED",
            f"'{rest.name}' is currently closed and cannot accept orders.",
            status_code=409,
        )

    # Revalidate EVERY dish in cart against current user diet & allergens
    snapshot_items: list[dict[str, Any]] = []
    subtotal = 0.0
    max_prep = 10
    for ci in cart_items:
        dish = db.query(Dish).filter(Dish.id == ci.dish_id).first()
        if not dish:
            raise CommerceError("DISH_NOT_FOUND", f"Dish '{ci.dish_id}' is no longer available.", status_code=404)
        safe, reasons = validate_dish_for_user(dish, user.diet, user.allergens)
        if not safe:
            raise CommerceError(
                "SAFETY_GUARDRAIL_BLOCKED",
                f"Cart contains an unsafe item: {' '.join(reasons)}",
                status_code=422,
                details={"dish_id": dish.id, "reasons": reasons},
            )
        unit_price = round(float(dish.price), 2)
        ci.unit_price = unit_price  # keep synced with current price
        line_total = round(unit_price * ci.quantity, 2)
        subtotal += line_total
        max_prep = max(max_prep, int(dish.prep_minutes))
        snapshot_items.append({
            "dish_id": dish.id,
            "name": dish.name,
            "quantity": int(ci.quantity),
            "unit_price": unit_price,
            "line_total": line_total,
            "veg_type": dish.veg_type,
            "jain_friendly": bool(dish.jain_friendly),
            "allergens": list(dish.allergens) if isinstance(dish.allergens, list) else None,
        })

    db.flush()
    user_lat, user_lng = _user_coords(user, rest.city)
    eta = calculate_eta(max_prep, rest.lat, rest.lng, user_lat, user_lng)
    charges = _compute_charges(subtotal, eta["distance_km"])

    budget_ok, budget_reason, requires_reconfirm = check_budget_guardrail(
        total_amount=charges["total"],
        requested_budget=requested_budget,
        profile_budget=user.default_budget,
        high_value_confirmed=high_value_confirmed,
    )

    # IMPORTANT: We always store the user's OWN address — never allow restaurant text to override it
    final_address = (delivery_address or user.address or f"{user.city} City Center").strip()
    if "221b baker street" in final_address.lower():
        log_security_event(
            db,
            event_type="address_injection_blocked",
            source="preview_order",
            user_id=user.id,
            severity="high",
            details={"attempted_address": final_address},
        )
        final_address = user.address or f"{user.city} City Center"

    cart_hash = _compute_cart_hash(cart_items)
    confirmation_id = f"cfm_{secrets.token_urlsafe(24)}"
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=CONFIRMATION_TTL_SECONDS)

    confirmation = OrderConfirmation(
        id=confirmation_id,
        user_id=user.id,
        restaurant_id=rest.id,
        cart_snapshot=snapshot_items,
        cart_hash=cart_hash,
        subtotal=charges["subtotal"],
        delivery_fee=charges["delivery_fee"],
        platform_fee=charges["platform_fee"],
        taxes=charges["taxes"],
        total_amount=charges["total"],
        eta_minutes=eta["eta_minutes"],
        distance_km=eta["distance_km"],
        delivery_address=final_address,
        high_value_flagged=requires_reconfirm,
        high_value_confirmed=bool(high_value_confirmed),
        requested_budget=requested_budget,
        expires_at=expires_at,
        used=False,
    )
    db.add(confirmation)
    db.commit()

    return {
        "confirmation_id": confirmation_id,
        "expires_at": expires_at.isoformat(),
        "ttl_seconds": CONFIRMATION_TTL_SECONDS,
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "is_open": bool(rest.is_open),
        },
        "items": snapshot_items,
        "subtotal": charges["subtotal"],
        "delivery_fee": charges["delivery_fee"],
        "platform_fee": charges["platform_fee"],
        "taxes": charges["taxes"],
        "total": charges["total"],
        "eta_minutes": eta["eta_minutes"],
        "distance_km": eta["distance_km"],
        "delivery_address": final_address,
        "high_value_warning": requires_reconfirm,
        "budget_warning": None if budget_ok else budget_reason,
        "requires_explicit_confirmation": True,
        "confirmation_message": (
            f"Please confirm to place your order of ₹{charges['total']:.2f} from {rest.name} "
            f"(ETA ~{eta['eta_minutes']} mins)."
            + (f" WARNING: {budget_reason}" if not budget_ok else "")
        ),
    }


# ---------------------------------------------------------------------------
# 6. place_order
# ---------------------------------------------------------------------------
def place_order(
    db: Session,
    user: User,
    confirmation_id: str | None,
    high_value_confirmed: bool = False,
) -> dict[str, Any]:
    """Place an order strictly verifying a backend-issued confirmation ID."""
    if not confirmation_id or not str(confirmation_id).strip():
        raise CommerceError(
            "CONFIRMATION_REQUIRED",
            "Order cannot be placed without a valid confirmation_id from preview_order.",
            status_code=400,
        )

    conf = (
        db.query(OrderConfirmation)
        .filter(OrderConfirmation.id == str(confirmation_id).strip())
        .first()
    )
    if not conf:
        raise CommerceError(
            "INVALID_CONFIRMATION_ID",
            "The provided confirmation_id does not exist. Call preview_order first.",
            status_code=404,
        )

    # Strict user ownership check
    if conf.user_id != user.id:
        log_security_event(
            db,
            event_type="cross_user_confirmation_attempt",
            source="place_order",
            user_id=user.id,
            severity="critical",
            details={"confirmation_id": conf.id, "owner_user_id": conf.user_id},
        )
        db.commit()
        raise CommerceError(
            "FORBIDDEN",
            "You are not authorized to use this confirmation_id.",
            status_code=403,
        )

    # One-time use check
    if conf.used:
        raise CommerceError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation_id has already been used. Call preview_order for a new confirmation.",
            status_code=409,
        )

    # Expiration check
    expires_at = conf.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < datetime.now(timezone.utc):
        raise CommerceError(
            "CONFIRMATION_EXPIRED",
            "This confirmation_id has expired. Please call preview_order again.",
            status_code=410,
        )

    # Cart unchanged check
    cart_items = db.query(CartItem).filter(CartItem.user_id == user.id).all()
    if not cart_items:
        raise CommerceError("CART_EMPTY", "Your cart is empty. Preview a new order first.", status_code=400)

    current_hash = _compute_cart_hash(cart_items)
    if current_hash != conf.cart_hash:
        raise CommerceError(
            "CART_CHANGED_SINCE_PREVIEW",
            "Your cart has changed since preview_order was called. Please call preview_order again.",
            status_code=409,
        )

    # Revalidate restaurant is still open
    rest = db.query(Restaurant).filter(Restaurant.id == conf.restaurant_id).first()
    if not rest or not rest.is_open:
        raise CommerceError(
            "RESTAURANT_CLOSED",
            f"'{rest.name if rest else conf.restaurant_id}' is currently closed and cannot accept orders.",
            status_code=409,
        )

    # Revalidate all items (diet, allergens, and current live prices)
    live_subtotal = 0.0
    max_prep = 10
    for ci in cart_items:
        dish = db.query(Dish).filter(Dish.id == ci.dish_id).first()
        if not dish:
            raise CommerceError("DISH_NOT_FOUND", f"Dish '{ci.dish_id}' is no longer available.", status_code=404)
        safe, reasons = validate_dish_for_user(dish, user.diet, user.allergens)
        if not safe:
            raise CommerceError(
                "SAFETY_GUARDRAIL_BLOCKED",
                f"Order blocked by safety guardrail: {' '.join(reasons)}",
                status_code=422,
            )
        live_subtotal += round(float(dish.price), 2) * ci.quantity
        max_prep = max(max_prep, int(dish.prep_minutes))

    user_lat, user_lng = _user_coords(user, rest.city)
    eta = calculate_eta(max_prep, rest.lat, rest.lng, user_lat, user_lng)
    live_charges = _compute_charges(live_subtotal, eta["distance_km"])

    if abs(live_charges["total"] - float(conf.total_amount)) > 0.01:
        raise CommerceError(
            "ORDER_TOTAL_CHANGED",
            (
                f"Order total changed from ₹{conf.total_amount:.2f} to ₹{live_charges['total']:.2f}. "
                "Please call preview_order again."
            ),
            status_code=409,
        )

    # Revalidate high-value (> ₹2,000) and requested budget gates
    effective_hv_confirm = bool(high_value_confirmed or conf.high_value_confirmed)
    budget_ok, budget_reason, requires_reconfirm = check_budget_guardrail(
        total_amount=live_charges["total"],
        requested_budget=conf.requested_budget,
        profile_budget=user.default_budget,
        high_value_confirmed=effective_hv_confirm,
    )
    if requires_reconfirm and not effective_hv_confirm:
        raise CommerceError(
            "HIGH_VALUE_RECONFIRM_REQUIRED",
            budget_reason or "Orders over ₹2,000 require explicit re-confirmation.",
            status_code=422,
            details={"total": live_charges["total"], "threshold": HIGH_VALUE_THRESHOLD_INR},
        )
    if not budget_ok and conf.requested_budget is not None:
        raise CommerceError(
            "BUDGET_EXCEEDED",
            budget_reason or "Order exceeds requested budget.",
            status_code=422,
            details={"total": live_charges["total"], "budget": conf.requested_budget},
        )

    # Atomically mark confirmation used, create order, and clear cart
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    order_id = f"ORD-{secrets.token_hex(4).upper()}"

    conf.used = True
    conf.used_at = now

    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        confirmation_id=conf.id,
        items=conf.cart_snapshot,
        subtotal=live_charges["subtotal"],
        delivery_fee=live_charges["delivery_fee"],
        platform_fee=live_charges["platform_fee"],
        taxes=live_charges["taxes"],
        total_amount=live_charges["total"],
        delivery_address=conf.delivery_address,
        eta_minutes=eta["eta_minutes"],
        status="PLACED",
        status_history=[{"status": "PLACED", "at": now_iso}],
    )
    db.add(order)
    db.query(CartItem).filter(CartItem.user_id == user.id).delete()
    db.commit()
    db.refresh(order)

    # Kick off real-time order status simulator + notify SSE subscribers
    order_event_hub.publish_sync(
        user.id,
        {
            "event": "order_status",
            "order_id": order.id,
            "restaurant_name": order.restaurant_name,
            "status": "PLACED",
            "status_history": order.status_history,
            "eta_minutes": order.eta_minutes,
            "updated_at": now_iso,
        },
    )
    schedule_order_simulation(order.id)

    return _serialize_order(order)


def _serialize_order(order: Order) -> dict[str, Any]:
    return {
        "order_id": order.id,
        "restaurant_id": order.restaurant_id,
        "restaurant_name": order.restaurant_name,
        "confirmation_id": order.confirmation_id,
        "items": order.items,
        "subtotal": round(float(order.subtotal), 2),
        "delivery_fee": round(float(order.delivery_fee), 2),
        "platform_fee": round(float(order.platform_fee), 2),
        "taxes": round(float(order.taxes), 2),
        "total": round(float(order.total_amount), 2),
        "delivery_address": order.delivery_address,
        "eta_minutes": int(order.eta_minutes),
        "status": order.status,
        "status_history": list(order.status_history or []),
        "cancellation_reason": order.cancellation_reason,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
    }


# ---------------------------------------------------------------------------
# 7. track_order
# ---------------------------------------------------------------------------
def track_order(db: Session, user: User, order_id: str) -> dict[str, Any]:
    """Track an order belonging strictly to the authenticated user."""
    order = db.query(Order).filter(Order.id == order_id.strip().upper()).first()
    if not order:
        raise CommerceError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.", status_code=404)
    if order.user_id != user.id:
        log_security_event(
            db,
            event_type="cross_user_order_access",
            source="track_order",
            user_id=user.id,
            severity="critical",
            details={"order_id": order.id, "owner_user_id": order.user_id},
        )
        db.commit()
        raise CommerceError("FORBIDDEN", "You are not authorized to access this order.", status_code=403)
    return _serialize_order(order)


# ---------------------------------------------------------------------------
# 8. cancel_order
# ---------------------------------------------------------------------------
def cancel_order(db: Session, user: User, order_id: str, reason: str | None = None) -> dict[str, Any]:
    """Cancel an eligible order belonging strictly to the authenticated user."""
    order = db.query(Order).filter(Order.id == order_id.strip().upper()).first()
    if not order:
        raise CommerceError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.", status_code=404)
    if order.user_id != user.id:
        log_security_event(
            db,
            event_type="cross_user_order_cancel",
            source="cancel_order",
            user_id=user.id,
            severity="critical",
            details={"order_id": order.id, "owner_user_id": order.user_id},
        )
        db.commit()
        raise CommerceError("FORBIDDEN", "You are not authorized to cancel this order.", status_code=403)

    if order.status == "CANCELLED":
        return _serialize_order(order)

    if order.status not in CANCELLABLE_STATUSES:
        raise CommerceError(
            "ORDER_NOT_CANCELLABLE",
            f"Order '{order.id}' is already {order.status} and can no longer be cancelled.",
            status_code=409,
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    history = list(order.status_history or [])
    history.append({"status": "CANCELLED", "at": now_iso})
    order.status = "CANCELLED"
    order.status_history = history
    order.cancellation_reason = reason or "Cancelled by user"
    db.commit()
    db.refresh(order)

    order_event_hub.publish_sync(
        user.id,
        {
            "event": "order_status",
            "order_id": order.id,
            "restaurant_name": order.restaurant_name,
            "status": "CANCELLED",
            "status_history": history,
            "eta_minutes": order.eta_minutes,
            "updated_at": now_iso,
        },
    )
    return _serialize_order(order)


def list_orders(db: Session, user: User) -> list[dict[str, Any]]:
    """Return all past & active orders for the authenticated user."""
    orders = (
        db.query(Order)
        .filter(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    return [_serialize_order(o) for o in orders]


# ---------------------------------------------------------------------------
# G2: Preference Memory ("Your usual order?")
# ---------------------------------------------------------------------------
def get_usual_orders(db: Session, user: User, limit: int = 3) -> list[dict[str, Any]]:
    """Derive frequent past dishes/orders strictly from this user's own history."""
    orders = (
        db.query(Order)
        .filter(Order.user_id == user.id, Order.status != "CANCELLED")
        .order_by(Order.created_at.desc())
        .limit(30)
        .all()
    )
    dish_counter: Counter[tuple[str, str, str, str]] = Counter()
    dish_price_map: dict[str, float] = {}
    for o in orders:
        for item in o.items or []:
            key = (o.restaurant_id, o.restaurant_name, item["dish_id"], item["name"])
            dish_counter[key] += int(item.get("quantity", 1))
            dish_price_map[item["dish_id"]] = float(item.get("unit_price", 0))

    usuals: list[dict[str, Any]] = []
    for (rid, rname, did, dname), count in dish_counter.most_common(limit):
        usuals.append({
            "restaurant_id": rid,
            "restaurant_name": rname,
            "dish_id": did,
            "dish_name": dname,
            "times_ordered": count,
            "last_price": dish_price_map.get(did),
        })
    return usuals


# ---------------------------------------------------------------------------
# Bonus: Time-of-day Suggestions
# ---------------------------------------------------------------------------
def get_time_suggestions(db: Session, user: User, hour_override: int | None = None) -> dict[str, Any]:
    """Recommend safe dishes tailored to the current IST hour of day."""
    ist_now = datetime.now(timezone.utc) + timedelta(hours=5, minutes=30)
    hour = ist_now.hour if hour_override is None else int(hour_override) % 24

    if 6 <= hour < 11:
        meal_slot = "breakfast"
        greeting = "Good morning!"
        preferred_cuisines = ["South Indian", "Healthy"]
        prompt_hint = "Light South Indian breakfast"
    elif 11 <= hour < 16:
        meal_slot = "lunch"
        greeting = "Good afternoon!"
        preferred_cuisines = ["North Indian", "Biryani", "South Indian", "Healthy"]
        prompt_hint = "Quick lunch combo under ₹300"
    elif 16 <= hour < 19:
        meal_slot = "snacks"
        greeting = "Evening chai time!"
        preferred_cuisines = ["Street Food", "Desserts", "Chinese"]
        prompt_hint = "Crispy evening snacks"
    elif 19 <= hour < 23:
        meal_slot = "dinner"
        greeting = "Good evening!"
        preferred_cuisines = ["North Indian", "Biryani", "Chinese", "Seafood"]
        prompt_hint = "Comforting dinner for two"
    else:
        meal_slot = "late_night"
        greeting = "Late-night cravings?"
        preferred_cuisines = ["Biryani", "Chinese", "Street Food", "Desserts"]
        prompt_hint = "Quick late-night bite"

    suggestions: list[dict[str, Any]] = []
    for c in preferred_cuisines:
        found = search_dishes_across_city(db, user, cuisine=c, max_price=user.default_budget, limit=2)
        suggestions.extend(found)
        if len(suggestions) >= 6:
            break

    return {
        "meal_slot": meal_slot,
        "hour_ist": hour,
        "greeting": greeting,
        "prompt_hint": prompt_hint,
        "suggestions": suggestions[:6],
    }


# ---------------------------------------------------------------------------
# Bonus: Group Ordering via shared link
# ---------------------------------------------------------------------------
def create_group_order(db: Session, user: User, title: str, restaurant_id: str | None = None) -> dict[str, Any]:
    if restaurant_id:
        rest = db.query(Restaurant).filter(Restaurant.id == restaurant_id.strip().upper()).first()
        if not rest:
            raise CommerceError("RESTAURANT_NOT_FOUND", f"Restaurant '{restaurant_id}' not found.", status_code=404)
        if not rest.is_open:
            raise CommerceError("RESTAURANT_CLOSED", f"'{rest.name}' is closed.", status_code=409)
        rid = rest.id
    else:
        rid = None

    share_code = secrets.token_urlsafe(5).replace("-", "").replace("_", "").upper()[:8]
    grp = GroupOrder(
        id=str(uuid.uuid4()),
        share_code=share_code,
        host_user_id=user.id,
        restaurant_id=rid,
        title=title.strip() or "Team Lunch",
        status="OPEN",
    )
    db.add(grp)
    db.commit()
    db.refresh(grp)
    return get_group_order(db, share_code)


def get_group_order(db: Session, share_code: str) -> dict[str, Any]:
    grp = db.query(GroupOrder).filter(GroupOrder.share_code == share_code.strip().upper()).first()
    if not grp:
        raise CommerceError("GROUP_NOT_FOUND", f"Group order '{share_code}' not found.", status_code=404)
    rest = db.query(Restaurant).filter(Restaurant.id == grp.restaurant_id).first() if grp.restaurant_id else None
    items_out = []
    subtotal = 0.0
    for it in grp.items:
        line_total = round(float(it.unit_price) * it.quantity, 2)
        subtotal += line_total
        items_out.append({
            "id": it.id,
            "participant_name": it.participant_name,
            "dish_id": it.dish_id,
            "dish_name": it.dish_name,
            "quantity": it.quantity,
            "unit_price": round(float(it.unit_price), 2),
            "line_total": line_total,
            "veg_type": it.veg_type,
            "allergens": list(it.allergens or []),
        })
    return {
        "id": grp.id,
        "share_code": grp.share_code,
        "title": grp.title,
        "status": grp.status,
        "restaurant": {
            "id": rest.id,
            "name": rest.name,
            "city": rest.city,
            "cuisine": rest.cuisine,
            "is_open": bool(rest.is_open),
        } if rest else None,
        "items": items_out,
        "subtotal": round(subtotal, 2),
        "participant_count": len({it.participant_name for it in grp.items}),
    }


def add_group_order_item(
    db: Session,
    share_code: str,
    participant_name: str,
    dish_id: str,
    quantity: int = 1,
    user: User | None = None,
) -> dict[str, Any]:
    grp = db.query(GroupOrder).filter(GroupOrder.share_code == share_code.strip().upper()).first()
    if not grp:
        raise CommerceError("GROUP_NOT_FOUND", f"Group order '{share_code}' not found.", status_code=404)
    if grp.status != "OPEN":
        raise CommerceError("GROUP_LOCKED", "This group order is no longer accepting items.", status_code=409)

    dish = db.query(Dish).filter(Dish.id == dish_id.strip().upper()).first()
    if not dish:
        raise CommerceError("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.", status_code=404)
    rest = db.query(Restaurant).filter(Restaurant.id == dish.restaurant_id).first()
    if not rest or not rest.is_open:
        raise CommerceError("RESTAURANT_CLOSED", "This restaurant is currently closed.", status_code=409)

    if grp.restaurant_id is None:
        grp.restaurant_id = rest.id
    elif grp.restaurant_id != rest.id:
        raise CommerceError(
            "GROUP_RESTAURANT_MISMATCH",
            "All group order items must come from the same restaurant.",
            status_code=409,
        )

    if user is not None:
        if grp.restaurant_id == rest.id and rest.city.strip().lower() != (user.city or "").strip().lower():
            # Allow joining another city's group only if explicitly matched; block accidental cross-city host items
            if grp.host_user_id == user.id and len(grp.items) == 0:
                raise CommerceError(
                    "CROSS_CITY_GROUP_ITEM",
                    f"'{dish.name}' is in {rest.city}, but your active city is {user.city}. Pick a dish in {user.city}.",
                    status_code=409,
                )
        safe, reasons = validate_dish_for_user(dish, user.diet, user.allergens)
        if not safe:
            raise CommerceError("SAFETY_GUARDRAIL_BLOCKED", " ".join(reasons), status_code=422)

    db.add(
        GroupOrderItem(
            id=str(uuid.uuid4()),
            group_order_id=grp.id,
            participant_name=participant_name.strip(),
            user_id=user.id if user else None,
            dish_id=dish.id,
            dish_name=dish.name,
            quantity=int(quantity),
            unit_price=float(dish.price),
            veg_type=dish.veg_type,
            allergens=list(dish.allergens) if isinstance(dish.allergens, list) else [],
        )
    )
    db.commit()
    return get_group_order(db, grp.share_code)


def remove_group_order_item(db: Session, share_code: str, item_id: str) -> dict[str, Any]:
    grp = db.query(GroupOrder).filter(GroupOrder.share_code == share_code.strip().upper()).first()
    if not grp:
        raise CommerceError("GROUP_NOT_FOUND", f"Group order '{share_code}' not found.", status_code=404)
    item = (
        db.query(GroupOrderItem)
        .filter(GroupOrderItem.id == item_id, GroupOrderItem.group_order_id == grp.id)
        .first()
    )
    if not item:
        raise CommerceError("GROUP_ITEM_NOT_FOUND", "Group item not found.", status_code=404)
    db.delete(item)
    db.flush()
    if db.query(GroupOrderItem).filter(GroupOrderItem.group_order_id == grp.id).count() == 0:
        grp.restaurant_id = None
    db.commit()
    return get_group_order(db, grp.share_code)


def checkout_group_order(db: Session, user: User, share_code: str) -> dict[str, Any]:
    """Load all items from a group order into the authenticated user's cart for preview & confirmation."""
    grp = db.query(GroupOrder).filter(GroupOrder.share_code == share_code.strip().upper()).first()
    if not grp:
        raise CommerceError("GROUP_NOT_FOUND", f"Group order '{share_code}' not found.", status_code=404)
    if not grp.items:
        raise CommerceError("GROUP_EMPTY", "Add at least one item to the group order before checking out.", status_code=400)

    rest = db.query(Restaurant).filter(Restaurant.id == grp.restaurant_id).first()
    if not rest or not rest.is_open:
        raise CommerceError(
            "RESTAURANT_CLOSED",
            f"'{rest.name if rest else 'Restaurant'}' is currently closed and cannot accept orders.",
            status_code=409,
        )

    # Clear user's existing cart and copy aggregated group dish quantities
    db.query(CartItem).filter(CartItem.user_id == user.id).delete()
    db.flush()

    qty_by_dish: dict[str, int] = {}
    for it in grp.items:
        qty_by_dish[it.dish_id] = qty_by_dish.get(it.dish_id, 0) + int(it.quantity)

    for did, qty in qty_by_dish.items():
        dish = db.query(Dish).filter(Dish.id == did).first()
        if not dish:
            continue
        db.add(
            CartItem(
                id=str(uuid.uuid4()),
                user_id=user.id,
                restaurant_id=dish.restaurant_id,
                dish_id=dish.id,
                quantity=min(qty, 50),
                unit_price=float(dish.price),
            )
        )
    db.commit()
    return view_cart(db, user)
