"""The shop sample database on a MongoDB server: two throwaway databases, one
with an ordinary shape and one of awkward documents, and a user who may only
read them."""

import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from bson import Decimal128, Int64, ObjectId
from pymongo import MongoClient

DEFAULT_ADMIN_URL = "mongodb://datalyst:datalyst@127.0.0.1:27018"
PASSWORD = "Datalyst_ro1"
CITIES = ["Pune", "Delhi", "Köln"]
STATUSES = ["pending", "paid", "shipped", "cancelled"]
SKIPPED = 3  # customers without orders
RARE_AT = 300  # the only order with a field no first or last document has


def admin_url() -> str:
    return os.getenv("DATALYST_TEST_MONGODB_URL", DEFAULT_ADMIN_URL)


def connect(url: str) -> MongoClient:
    client: MongoClient = MongoClient(
        url, serverSelectionTimeoutMS=5000, uuidRepresentation="standard"
    )
    client.admin.command("ping")
    return client


@dataclass
class MongoShop:
    address: str
    name: str
    ops: str
    reader: str
    admin: MongoClient
    customers: list[ObjectId] = field(default_factory=list)

    def url(self, user: str = "", password: str = PASSWORD, database: str = "") -> str:
        return (
            f"mongodb://{user or self.reader}:{password}@{self.address}"
            f"/{database or self.name}?authSource={self.name}"
        )


def _fill(shop: MongoShop) -> None:
    db = shop.admin[shop.name]
    db.create_collection(
        "customers",
        validator={
            "$jsonSchema": {
                "description": "People who can order.",
                "properties": {
                    "tier": {"bsonType": "string", "description": "Loyalty level"},
                    "referredBy": {"bsonType": "objectId"},
                },
            }
        },
    )
    customers = [
        {
            "_id": ObjectId(),
            "name": f"Customer {i}",
            "email": f"c{i}@example.com",
            "tier": ["gold", "silver"][i % 2],
            "address": {"city": CITIES[i % 3], "zip": f"{i:05d}"},
            "createdAt": datetime(2024, 1, 1) + timedelta(days=i),
        }
        for i in range(60)
    ]
    shop.customers = [one["_id"] for one in customers]
    db.customers.insert_many(customers)
    db.products.insert_many(
        {
            "_id": i,
            "name": f"Product {i}",
            "category": ["books", "toys"][i % 2],
            "price": Decimal128(f"{5 + i}.50"),
        }
        for i in range(1, 21)
    )
    orders = [
        {
            "customer_id": shop.customers[i % (60 - SKIPPED)],
            "status": STATUSES[i % 4],
            "orderedAt": datetime(2025, 1, 1) + timedelta(hours=6 * i),
            "items": [
                {"product_id": i % 20 + 1, "qty": 1, "price": 10},
                {"product_id": (i + 1) % 20 + 1, "qty": 2, "price": 2.5},
            ],
            "tags": ["web", "gift"][: i % 3],
            "coupon": "SAVE10" if i % 10 == 0 else None,
        }
        for i in range(600)
    ]
    orders[RARE_AT]["giftNote"] = "Happy birthday"
    db.orders.insert_many(orders)
    # The customer's id was written as a text here, as happens.
    db.visits.insert_many(
        {"customer": str(shop.customers[i % 40]), "seconds": Int64(i * 7)}
        for i in range(200)
    )
    db.create_collection(
        "paid_orders", viewOn="orders", pipeline=[{"$match": {"status": "paid"}}]
    )
    db.create_collection("empty")

    ops = shop.admin[shop.ops]
    ops["Sales Targets"].insert_many(
        {"_id": city, "target": 1000 * i} for i, city in enumerate(CITIES)
    )
    ops["app.events"].insert_many(
        {
            "kind": ["click", 7][i % 2],
            "counts": {f"day-{i}-{j}": j for j in range(3)},
            "deep": {"a": {"b": {"c": {"d": {"e": {"f": {"g": 1}}}}}}},
            "raw": bytes([i]),
            "uid": uuid.UUID(int=i),
            "flag": i % 2 == 0,
            "none": None,
        }
        for i in range(60)
    )


@contextmanager
def mongodb_shop_on(url: str) -> Iterator[MongoShop]:
    tag = uuid.uuid4().hex[:8]
    admin = connect(url)
    shop = MongoShop(
        address=url.rpartition("@")[2].split("/")[0],
        name=f"dl_shop_{tag}",
        ops=f"dl_ops_{tag}",
        reader=f"dl_ro_{tag}",
        admin=admin,
    )
    try:
        _fill(shop)
        admin[shop.name].command(
            "createUser",
            shop.reader,
            pwd=PASSWORD,
            roles=[{"role": "read", "db": db} for db in (shop.name, shop.ops)],
        )
        yield shop
    finally:
        admin[shop.name].command("dropAllUsersFromDatabase")
        for database in (shop.name, shop.ops):
            admin.drop_database(database)
        admin.close()
