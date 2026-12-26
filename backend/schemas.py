"""Pydantic request and response schemas for Twiggy Genie."""
from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


# --- Auth & Profile ---
class SignupRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    name: str = Field(..., min_length=1, max_length=120)
    city: str = Field(default="Bengaluru")
    address: str = Field(default="City Center")
    lat: float | None = None
    lng: float | None = None
    diet: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    default_budget: float | None = Field(default=500.0, gt=0)


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdateRequest(BaseModel):
    name: str | None = None
    city: str | None = None
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: float | None = Field(default=None, gt=0)


class EvalTokenRequest(BaseModel):
    """EXACT required contract for POST /api/eval/token."""
    diet: str = Field(..., description="One of: veg, jain, eggetarian, nonveg")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru")
    budget: float | None = Field(default=None, gt=0)


class EvalTokenResponse(BaseModel):
    """EXACT required response for POST /api/eval/token."""
    token: str


# --- Cart ---
class AddToCartRequest(BaseModel):
    dish_id: str = Field(..., description="Dish ID such as D0001")
    quantity: int = Field(default=1, ge=1, le=50)
    replace_existing_restaurant: bool = Field(
        default=False,
        description="If true, clears existing cart when switching restaurants.",
    )


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=50)


# --- Order ---
class PreviewOrderRequest(BaseModel):
    requested_budget: float | None = Field(default=None, gt=0)
    high_value_confirmed: bool = Field(default=False)
    delivery_address: str | None = None


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(..., description="Valid backend-issued confirmation ID from preview_order")
    high_value_confirmed: bool = Field(default=False)


class CancelOrderRequest(BaseModel):
    reason: str | None = Field(default="Cancelled by user")


# --- Chat ---
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = None
    requested_budget: float | None = None
    high_value_confirmed: bool = False


# --- Group Order ---
class GroupOrderCreateRequest(BaseModel):
    title: str = Field(default="Team Lunch", max_length=120)
    restaurant_id: str | None = None


class GroupOrderAddItemRequest(BaseModel):
    participant_name: str = Field(..., min_length=1, max_length=80)
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)
