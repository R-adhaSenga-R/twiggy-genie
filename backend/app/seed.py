"""Create the tables and load the dataset. Safe to run more than once."""

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from app.config import get_settings
from app.db import Base, get_engine
from app.models import Dish, Restaurant, User


def seed() -> tuple[int, int]:
    folder = get_settings().dataset_dir
    restaurants = json.loads((folder / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((folder / "dishes.json").read_text(encoding="utf-8"))
    for row in restaurants:
        row["raw_description"] = row.pop("description")

    engine = get_engine()
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        for model, rows in ((Restaurant, restaurants), (Dish, dishes)):
            stmt = insert(model)
            updates = {c.name: stmt.excluded[c.name] for c in model.__table__.c if c.name != "id"}
            conn.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=updates), rows)
        # Test users whose token has run out can never be used again. Their carts and orders go too.
        oldest = datetime.now(UTC) - timedelta(days=get_settings().mcp_token_days)
        conn.execute(delete(User).where(User.is_eval, User.created_at < oldest))
    return len(restaurants), len(dishes)


if __name__ == "__main__":
    restaurant_count, dish_count = seed()
    print(f"Loaded {restaurant_count} restaurants and {dish_count} dishes")
