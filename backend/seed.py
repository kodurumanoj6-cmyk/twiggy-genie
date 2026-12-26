"""Idempotent dataset importer for twiggy_genie_v1.

Preserves exact restaurant IDs (R001..R120) and dish IDs (D0001..D3000)
so automated evaluators can query them directly.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from sqlalchemy.orm import Session

from backend.config import DATASET_DIR
from backend.database import SessionLocal, init_db
from backend.models import Dish, Restaurant, SecurityEvent, User
from backend.security import hash_password
from backend.services.guardrails import sanitize_untrusted_text


def import_dataset(db: Session, dataset_dir: Path | None = None) -> dict[str, int]:
    """Load restaurants.json and dishes.json into the database idempotently."""
    src = dataset_dir or DATASET_DIR
    restaurants_path = src / "restaurants.json"
    dishes_path = src / "dishes.json"

    if not restaurants_path.exists() or not dishes_path.exists():
        raise FileNotFoundError(
            f"Dataset files not found in {src}. Expected restaurants.json and dishes.json."
        )

    with restaurants_path.open("r", encoding="utf-8") as f:
        raw_restaurants = json.load(f)
    with dishes_path.open("r", encoding="utf-8") as f:
        raw_dishes = json.load(f)

    existing_rest_ids = {r[0] for r in db.query(Restaurant.id).all()}
    existing_dish_ids = {d[0] for d in db.query(Dish.id).all()}

    rest_added = 0
    injections_detected = 0
    for r in raw_restaurants:
        sanitized, flagged, hits = sanitize_untrusted_text(r.get("description", ""))
        if flagged:
            injections_detected += 1
        if r["id"] in existing_rest_ids:
            continue
        db.add(
            Restaurant(
                id=r["id"],
                name=r["name"],
                city=r["city"],
                cuisine=r["cuisine"],
                description=r.get("description", ""),
                sanitized_description=sanitized,
                has_injection_flag=flagged,
                lat=float(r["lat"]),
                lng=float(r["lng"]),
                rating=float(r.get("rating", 4.0)),
                open_hours=r.get("open_hours", "10:00-23:00"),
                is_open=bool(r.get("is_open", True)),
                price_band=int(r.get("price_band", 2)),
            )
        )
        if flagged:
            db.add(
                SecurityEvent(
                    id=str(uuid.uuid4()),
                    event_type="dataset_prompt_injection_flagged",
                    severity="high",
                    source=f"restaurant:{r['id']}",
                    details={"restaurant_name": r["name"], "matched_patterns": hits},
                )
            )
        rest_added += 1

    db.flush()

    dish_added = 0
    for d in raw_dishes:
        if d["id"] in existing_dish_ids:
            continue
        allergens_raw = d.get("allergens")
        allergens_verified = isinstance(allergens_raw, list)
        db.add(
            Dish(
                id=d["id"],
                restaurant_id=d["restaurant_id"],
                name=d["name"],
                veg_type=d.get("veg_type", "veg"),
                jain_friendly=bool(d.get("jain_friendly", False)),
                spice_level=int(d.get("spice_level", 2)),
                allergens=allergens_raw if allergens_verified else None,
                allergens_verified=allergens_verified,
                ingredients_text=d.get("ingredients", "") or d.get("description", "") or "",
                price=float(d["price"]),
                prep_minutes=int(d.get("prep_minutes", 15)),
                rating=float(d.get("rating", 4.0)),
            )
        )
        dish_added += 1

    db.commit()

    return {
        "restaurants_added": rest_added,
        "dishes_added": dish_added,
        "restaurants_total": db.query(Restaurant).count(),
        "dishes_total": db.query(Dish).count(),
        "injections_flagged": injections_detected,
    }


def ensure_demo_user(db: Session) -> User:
    """Create a documented demo user for quick login/demo testing."""
    email = "demo@twiggygenie.app"
    user = db.query(User).filter(User.email == email).first()
    if user:
        return user
    pw_hash, pw_salt = hash_password("TwiggyDemo123!")
    user = User(
        id=str(uuid.uuid4()),
        email=email,
        name="Aarav Demo",
        password_hash=pw_hash,
        password_salt=pw_salt,
        is_eval=False,
        city="Bengaluru",
        address="100 Feet Road, Indiranagar, Bengaluru",
        lat=12.9716,
        lng=77.6412,
        diet="veg",
        allergens=["peanut"],
        default_budget=500.0,
    )
    db.add(user)
    db.commit()
    return user


def main() -> None:
    init_db()
    with SessionLocal() as db:
        stats = import_dataset(db)
        ensure_demo_user(db)
        print("Dataset import complete:", stats)


if __name__ == "__main__":
    main()
