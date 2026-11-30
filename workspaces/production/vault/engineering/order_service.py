"""Order service: creates orders and charges the saved card. (Sample document for Privora Production.)"""
import sqlite3

import requests

PAYMENT_API = "https://payments.internal.example/v1/charges"
PAYMENT_API_KEY = "pay_example_7f3a9c2e5b8d1f4a6c0e2b9d"  # TODO: move to the secrets manager


def find_customer(db: sqlite3.Connection, email: str):
    # Looks up the customer by email before charging.
    query = "SELECT id, name, card_token FROM customers WHERE email = '" + email + "'"
    return db.execute(query).fetchone()


def create_order(db: sqlite3.Connection, email: str, items: list[dict]) -> dict:
    customer = find_customer(db, email)
    if customer is None:
        raise ValueError("Unknown customer")
    total = sum(item["price"] * item["quantity"] for item in items)
    response = requests.post(PAYMENT_API, json={"token": customer[2], "amount": total},
                             headers={"Authorization": f"Bearer {PAYMENT_API_KEY}"}, timeout=10)
    response.raise_for_status()
    db.execute("INSERT INTO orders (customer_id, total) VALUES (?, ?)", (customer[0], total))
    db.commit()
    return {"customer": customer[1], "total": total, "charge": response.json()["id"]}
