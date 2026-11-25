"""user-service — the pizza shop front end, Kafka producer (Lab 2, Part 2).

Serves one small page with three pizzas. The user picks how many of each and
clicks "Create order". The browser POSTs the quantities to `/order`, which
builds an order and publishes it to the ORDERS_TOPIC. The response tells the
user which partition and offset Kafka stored the order at.
"""
import asyncio
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager

import uvicorn
from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

KAFKA_BOOTSTRAP_SERVERS = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
ORDERS_TOPIC = os.environ.get("ORDERS_TOPIC", "orders")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
log = logging.getLogger("user-service")

PIZZAS = [
    {"id": "margherita", "name": "Margherita", "price": 8},
    {"id": "pepperoni", "name": "Pepperoni", "price": 9},
    {"id": "hawaiian", "name": "Hawaiian", "price": 10},
]


async def start_producer() -> AIOKafkaProducer:
    # Kafka may still be booting when we start, so keep retrying.
    while True:
        producer = AIOKafkaProducer(
            bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
            acks="all",  # wait until the broker has the message before answering
            value_serializer=lambda value: json.dumps(value).encode("utf-8"),
        )
        try:
            await producer.start()
            return producer
        except KafkaError as exc:
            await producer.stop()
            log.warning("Kafka not ready (%s), retrying in 2s", exc)
            await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One shared producer for the whole process: it keeps its connections to
    # the brokers open and reuses them for every order.
    app.state.producer = await start_producer()
    try:
        yield
    finally:
        await app.state.producer.stop()


app = FastAPI(title="User Service", docs_url=None, lifespan=lifespan)


class OrderLine(BaseModel):
    pizza_id: str
    quantity: int


class OrderRequest(BaseModel):
    items: list[OrderLine]


PAGE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Pizza Shop</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 720px; margin: 40px auto; padding: 0 16px; }
    h1 { text-align: center; }
    .grid { display: flex; gap: 16px; justify-content: center; flex-wrap: wrap; }
    .card { border: 1px solid #ddd; border-radius: 12px; padding: 16px; width: 180px; text-align: center; }
    .card .emoji { font-size: 40px; }
    .card h2 { margin: 8px 0 4px; }
    .card p { margin: 0 0 12px; color: #666; }
    input[type=number] { width: 60px; padding: 6px; text-align: center; }
    button { display: block; margin: 24px auto; padding: 12px 24px; font-size: 16px; border: 0;
             border-radius: 8px; background: #d33; color: #fff; cursor: pointer; }
    button:hover { background: #b22; }
    pre { background: #f6f6f6; border-radius: 8px; padding: 16px; overflow: auto; }
  </style>
</head>
<body>
  <h1>🍕 Pizza Shop</h1>
  <div class="grid" id="menu"></div>
  <button id="create">Create order</button>
  <pre id="result">Your order will appear here.</pre>
  <script>
    const PIZZAS = __PIZZAS__;
    const menu = document.getElementById("menu");
    for (const p of PIZZAS) {
      const card = document.createElement("div");
      card.className = "card";
      card.innerHTML =
        '<div class="emoji">🍕</div>' +
        '<h2>' + p.name + '</h2>' +
        '<p>$' + p.price + '</p>' +
        '<input type="number" min="0" value="0" id="qty-' + p.id + '">';
      menu.appendChild(card);
    }

    document.getElementById("create").onclick = async () => {
      const items = [];
      for (const p of PIZZAS) {
        const qty = parseInt(document.getElementById("qty-" + p.id).value, 10) || 0;
        if (qty > 0) items.push({pizza_id: p.id, quantity: qty});
      }
      const result = document.getElementById("result");
      if (items.length === 0) {
        result.textContent = "Please choose at least one pizza.";
        return;
      }
      result.textContent = "Sending...";
      const res = await fetch("/order", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({items}),
      });
      result.textContent = JSON.stringify(await res.json(), null, 2);
    };
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index():
    return PAGE.replace("__PIZZAS__", json.dumps(PIZZAS))


@app.post("/order")
async def create_order(req: OrderRequest):
    lines = [line for line in req.items if line.quantity > 0]
    if not lines:
        raise HTTPException(status_code=400, detail="No pizzas selected")

    names = {p["id"]: p["name"] for p in PIZZAS}
    order = {
        "order_id": "ORD-" + uuid.uuid4().hex[:8],
        "items": [
            {"pizza_id": line.pizza_id, "name": names.get(line.pizza_id, line.pizza_id),
             "quantity": line.quantity}
            for line in lines
        ],
    }

    try:
        meta = await app.state.producer.send_and_wait(ORDERS_TOPIC, value=order)
    except KafkaError as exc:
        raise HTTPException(status_code=502, detail=f"Kafka unavailable: {exc}")

    return {"topic": meta.topic, "partition": meta.partition, "offset": meta.offset, **order}


@app.get("/health")
def health():
    return {"status": "ok"}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, access_log=False)
