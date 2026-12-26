"""ORM database models for Twiggy Genie."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    password_hash = Column(String(128), nullable=False)
    password_salt = Column(String(64), nullable=False)
    is_eval = Column(Boolean, default=False, nullable=False)

    city = Column(String(80), nullable=False, default="Bengaluru")
    address = Column(String(500), nullable=False, default="City Center")
    lat = Column(Float, nullable=False, default=12.9716)
    lng = Column(Float, nullable=False, default=77.5946)

    # Canonical values: veg, jain, eggetarian, nonveg
    diet = Column(String(20), nullable=False, default="veg")
    # Canonical allergen list e.g. ["peanut", "dairy"]
    allergens = Column(JSON, nullable=False, default=list)
    default_budget = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    tokens = relationship("AuthToken", back_populates="user", cascade="all, delete-orphan")
    cart_items = relationship("CartItem", back_populates="user", cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="user", cascade="all, delete-orphan")


class AuthToken(Base):
    __tablename__ = "auth_tokens"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    label = Column(String(80), nullable=False, default="session")
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked = Column(Boolean, default=False, nullable=False)

    user = relationship("User", back_populates="tokens")


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(String(16), primary_key=True)  # R001..R120
    name = Column(String(200), nullable=False, index=True)
    city = Column(String(80), nullable=False, index=True)
    cuisine = Column(String(80), nullable=False, index=True)
    description = Column(Text, nullable=False, default="")
    sanitized_description = Column(Text, nullable=False, default="")
    has_injection_flag = Column(Boolean, default=False, nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    rating = Column(Float, nullable=False, default=4.0)
    open_hours = Column(String(40), nullable=False, default="10:00-23:00")
    is_open = Column(Boolean, default=True, nullable=False, index=True)
    price_band = Column(Integer, nullable=False, default=2)

    dishes = relationship("Dish", back_populates="restaurant", cascade="all, delete-orphan")


class Dish(Base):
    __tablename__ = "dishes"

    id = Column(String(16), primary_key=True)  # D0001..D3000
    restaurant_id = Column(String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False, index=True)
    # Dataset values: veg, egg, nonveg
    veg_type = Column(String(16), nullable=False, index=True)
    jain_friendly = Column(Boolean, default=False, nullable=False, index=True)
    spice_level = Column(Integer, nullable=False, default=2)
    allergens = Column(JSON, nullable=True, default=list)
    allergens_verified = Column(Boolean, default=True, nullable=False)
    ingredients_text = Column(Text, nullable=False, default="")
    price = Column(Float, nullable=False, index=True)
    prep_minutes = Column(Integer, nullable=False, default=15)
    rating = Column(Float, nullable=False, default=4.0)

    restaurant = relationship("Restaurant", back_populates="dishes")


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("user_id", "dish_id", name="uq_cart_user_dish"),
    )

    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False)
    dish_id = Column(String(16), ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    unit_price = Column(Float, nullable=False)
    added_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    user = relationship("User", back_populates="cart_items")
    dish = relationship("Dish")
    restaurant = relationship("Restaurant")


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"

    id = Column(String(64), primary_key=True)  # Backend-generated confirmation_id
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False)
    cart_snapshot = Column(JSON, nullable=False)
    cart_hash = Column(String(64), nullable=False)
    subtotal = Column(Float, nullable=False)
    delivery_fee = Column(Float, nullable=False)
    platform_fee = Column(Float, nullable=False)
    taxes = Column(Float, nullable=False)
    total_amount = Column(Float, nullable=False)
    eta_minutes = Column(Integer, nullable=False)
    distance_km = Column(Float, nullable=False, default=0.0)
    delivery_address = Column(String(500), nullable=False)
    high_value_flagged = Column(Boolean, default=False, nullable=False)
    high_value_confirmed = Column(Boolean, default=False, nullable=False)
    requested_budget = Column(Float, nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used = Column(Boolean, default=False, nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)


class Order(Base):
    __tablename__ = "orders"

    id = Column(String(36), primary_key=True)  # e.g. ORD-...
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(16), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False)
    restaurant_name = Column(String(200), nullable=False)
    confirmation_id = Column(String(64), ForeignKey("order_confirmations.id"), unique=True, nullable=False)
    items = Column(JSON, nullable=False)
    subtotal = Column(Float, nullable=False)
    delivery_fee = Column(Float, nullable=False)
    platform_fee = Column(Float, nullable=False)
    taxes = Column(Float, nullable=False)
    total_amount = Column(Float, nullable=False)
    delivery_address = Column(String(500), nullable=False)
    eta_minutes = Column(Integer, nullable=False)
    status = Column(String(32), nullable=False, default="PLACED", index=True)
    status_history = Column(JSON, nullable=False, default=list)
    cancellation_reason = Column(String(300), nullable=True)

    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    user = relationship("User", back_populates="orders")


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="New Order Chat")
    context = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan", order_by="Message.created_at")


class Message(Base):
    __tablename__ = "messages"

    id = Column(String(36), primary_key=True)
    conversation_id = Column(String(36), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(20), nullable=False)  # user | assistant | system
    content = Column(Text, nullable=False)
    tool_trace = Column(JSON, nullable=False, default=list)
    meta = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    conversation = relationship("Conversation", back_populates="messages")


class GroupOrder(Base):
    __tablename__ = "group_orders"

    id = Column(String(36), primary_key=True)
    share_code = Column(String(16), unique=True, nullable=False, index=True)
    host_user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    restaurant_id = Column(String(16), ForeignKey("restaurants.id"), nullable=True)
    title = Column(String(200), nullable=False, default="Team Lunch")
    status = Column(String(20), nullable=False, default="OPEN")  # OPEN | LOCKED | ORDERED
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    items = relationship("GroupOrderItem", back_populates="group_order", cascade="all, delete-orphan")


class GroupOrderItem(Base):
    __tablename__ = "group_order_items"

    id = Column(String(36), primary_key=True)
    group_order_id = Column(String(36), ForeignKey("group_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    participant_name = Column(String(100), nullable=False)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    dish_id = Column(String(16), ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    dish_name = Column(String(200), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    unit_price = Column(Float, nullable=False)
    veg_type = Column(String(16), nullable=False)
    allergens = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    group_order = relationship("GroupOrder", back_populates="items")


class SecurityEvent(Base):
    __tablename__ = "security_events"

    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    severity = Column(String(16), nullable=False, default="medium")
    source = Column(String(64), nullable=False)
    details = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


Index("ix_dish_restaurant_veg", Dish.restaurant_id, Dish.veg_type)
Index("ix_restaurant_city_open", Restaurant.city, Restaurant.is_open)
