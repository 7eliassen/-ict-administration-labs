"""picker-service — consumes orders from Kafka (Lab 2, Part 2).

A Kafka consumer runs in the background as part of CONSUMER_GROUP. Every order
read from the ORDERS_TOPIC is "prepared" (a pause), and only then is its offset
committed. Several picker instances with the same CONSUMER_GROUP split the
topic's partitions between them.

The HTTP side only serves /health (docker healthcheck) and /processed (what
this instance has handled so far).
"""
import asyncio
import html
import json
import logging
import os
import socket
from collections import deque
from contextlib import asynccontextmanager, suppress

import uvicorn
from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.errors import KafkaError
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

KAFKA_BOOTSTRAP_SERVERS = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
ORDERS_TOPIC = os.environ.get("ORDERS_TOPIC", "orders")
CONSUMER_GROUP = os.environ.get("CONSUMER_GROUP", "pickers")
# Every replica is a separate container with its own hostname, so the instance
# name has to be worked out at runtime - otherwise all pickers call themselves
# "picker-1" and you cannot tell which one handled which order.
INSTANCE_NAME = os.environ.get("INSTANCE_NAME") or socket.gethostname()[:12]
PREPARE_SECONDS = float(os.environ.get("PREPARE_SECONDS", "10"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
log = logging.getLogger(INSTANCE_NAME)

# Recently processed orders, newest first, shown on /processed.
processed: deque = deque(maxlen=100)


def make_consumer() -> AIOKafkaConsumer:
    return AIOKafkaConsumer(
        ORDERS_TOPIC,
        bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS,
        group_id=CONSUMER_GROUP,
        enable_auto_commit=False,      # we commit by hand, only after the order is prepared
        auto_offset_reset="earliest",  # a brand-new group starts from the oldest message
        value_deserializer=lambda raw: json.loads(raw.decode("utf-8")),
    )


async def start_consumer() -> AIOKafkaConsumer:
    # Kafka may still be booting when we start, so keep retrying.
    while True:
        consumer = make_consumer()
        try:
            await consumer.start()
            return consumer
        except KafkaError as exc:
            await consumer.stop()
            log.warning("Kafka not ready (%s), retrying in 2s", exc)
            await asyncio.sleep(2)


async def consume(consumer: AIOKafkaConsumer) -> None:
    async for msg in consumer:
        order = msg.value
        summary = ", ".join(f"{i['quantity']}x {i['name']}" for i in order["items"])
        log.info("Order %s from partition=%d offset=%d - preparing: %s",
                 order["order_id"], msg.partition, msg.offset, summary)

        await asyncio.sleep(PREPARE_SECONDS)

        # Commit "next offset to read" for this partition. If the picker dies
        # before this line, the order is read again after restart: not lost.
        await consumer.commit({TopicPartition(msg.topic, msg.partition): msg.offset + 1})

        log.info("Order %s is ready", order["order_id"])
        processed.appendleft({
            "order_id": order["order_id"],
            "items": summary,
            "partition": msg.partition,
            "offset": msg.offset,
            "instance": INSTANCE_NAME,
        })


@asynccontextmanager
async def lifespan(app: FastAPI):
    consumer = await start_consumer()
    log.info("Joined group '%s', listening on topic '%s'", CONSUMER_GROUP, ORDERS_TOPIC)
    task = asyncio.create_task(consume(consumer))
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        await consumer.stop()


app = FastAPI(title="Picker Service", lifespan=lifespan)


@app.get("/", response_class=HTMLResponse)
def index():
    rows = "".join(
        "<tr>"
        f"<td>{html.escape(o['order_id'])}</td>"
        f"<td>{html.escape(o['items'])}</td>"
        f"<td>{o['partition']}</td>"
        f"<td>{o['offset']}</td>"
        f"<td>{html.escape(o['instance'])}</td>"
        "</tr>"
        for o in processed
    ) or '<tr><td colspan="5">No orders yet</td></tr>'

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta http-equiv="refresh" content="5">
  <title>Picker {html.escape(INSTANCE_NAME)}</title>
  <style>
    body {{ font-family: system-ui, sans-serif; max-width: 900px; margin: 40px auto; padding: 0 16px; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ border-bottom: 1px solid #ddd; padding: 8px; text-align: left; }}
    th {{ background: #f6f6f6; }}
    dl {{ display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; }}
  </style>
</head>
<body>
  <h1>Picker: {html.escape(INSTANCE_NAME)}</h1>
  <dl>
    <dt>Kafka</dt><dd>{html.escape(KAFKA_BOOTSTRAP_SERVERS)}</dd>
    <dt>Topic</dt><dd>{html.escape(ORDERS_TOPIC)}</dd>
    <dt>Consumer group</dt><dd>{html.escape(CONSUMER_GROUP)}</dd>
    <dt>Prepare time</dt><dd>{PREPARE_SECONDS:g} s</dd>
    <dt>Orders processed</dt><dd>{len(processed)}</dd>
  </dl>
  <h2>Orders</h2>
  <table>
    <tr><th>Order</th><th>Items</th><th>Partition</th><th>Offset</th><th>Picker</th></tr>
    {rows}
  </table>
</body>
</html>"""


@app.get("/processed")
def get_processed():
    return {"instance": INSTANCE_NAME, "orders": list(processed)}


@app.get("/health")
def health():
    return {"status": "ok", "instance": INSTANCE_NAME}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001, access_log=False)
