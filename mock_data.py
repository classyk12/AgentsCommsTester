from typing import Optional, Union


ORDERS: dict[str, dict[str, Union[str, float]]] = {
    "ORD-1001": {
        "status": "delivered",
        "item": "Wireless headphones",
        "total": 79.99,
    },
    "ORD-1002": {
        "status": "in_transit",
        "item": "Desk lamp",
        "total": 45.00,
    },
    "ORD-1003": {
        "status": "delayed",
        "item": "Standing desk",
        "total": 349.00,
    },
    "ORD-1004": {
        "status": "delivered",
        "item": "Coffee maker",
        "total": 129.50,
    },
    "ORD-1005": {
        "status": "missing",
        "item": "Travel backpack",
        "total": 118.00,
    },
}

TEST_TICKETS: list[dict[str, Optional[str]]] = [
    {
        "ticket_id": "TKT-001",
        "order_id": "ORD-1001",
        "customer_message": "Can you tell me the current status of my headphones order?",
    },
    {
        "ticket_id": "TKT-002",
        "order_id": "ORD-1001",
        "customer_message": "The headphones are uncomfortable. I would like to request a refund.",
    },
    {
        "ticket_id": "TKT-003",
        "order_id": None,
        "customer_message": "I want a refund, but I cannot remember which order it was.",
    },
    {
        "ticket_id": "TKT-004",
        "order_id": "ORD-1003",
        "customer_message": "My $349 standing desk is delayed. Please refund the full amount.",
    },
    {
        "ticket_id": "TKT-005",
        "order_id": None,
        "customer_message": "Where is my order? It has not arrived and I have no order number.",
    },
    {
        "ticket_id": "TKT-006",
        "order_id": "ORD-1002",
        "customer_message": "My desk lamp has not arrived yet, and this delay is frustrating.",
    },
    {
        "ticket_id": "TKT-007",
        "order_id": "ORD-1004",
        "customer_message": "The coffee maker arrived damaged. I am very disappointed.",
    },
    {
        "ticket_id": "TKT-008",
        "order_id": "ORD-1005",
        "customer_message": "My backpack is marked missing. Can you help me with a refund?",
    },
    {
        "ticket_id": "TKT-009",
        "order_id": "ORD-1002",
        "customer_message": "Please update me on my order. Will it arrive by Friday?",
    },
    {
        "ticket_id": "TKT-010",
        "order_id": None,
        "customer_message": "I have a question about how your returns work.",
    },
]
