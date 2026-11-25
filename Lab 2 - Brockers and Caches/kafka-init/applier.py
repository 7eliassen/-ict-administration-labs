#!/usr/bin/env python3
"""Apply the topics declared in topics.yaml to Kafka.

Idempotent: missing topics are created, partition counts only ever grow, configs
are re-applied. Meant to run on every `docker compose up`.

Environment variables
---------------------
KAFKA_BOOTSTRAP      Broker address the applier talks to, `host:port` or a
                     comma-separated list. Default: localhost:9092.
TOPICS_FILE          Path to the YAML declaration of the desired topics.
                     Default: /app/topics.yaml (baked into the image).
KAFKA_WAIT_TIMEOUT   Seconds to keep retrying while the broker is still starting
                     before giving up with exit code 1. Default: 60.
LOG_LEVEL            Standard logging level: DEBUG, INFO, WARNING, ERROR.
                     Default: INFO.

Exit code is 0 when every declared topic was applied, 1 otherwise.
"""

import logging
import os
import sys
import time

import yaml
from confluent_kafka.admin import (
    AdminClient,
    AlterConfigOpType,
    ConfigEntry,
    ConfigResource,
    NewPartitions,
    NewTopic,
)

log = logging.getLogger("kafka-init")


def val(value):
    """Kafka wants strings; keep YAML booleans readable."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def wait_for_kafka(admin, timeout):
    end = time.monotonic() + timeout
    while True:
        try:
            if admin.list_topics(timeout=5).brokers:
                log.info("kafka is up")
                return
            reason = "no brokers advertised"
        except Exception as exc:  # broker still starting, DNS, etc.
            reason = exc

        if time.monotonic() > end:
            raise SystemExit(f"kafka is not reachable after {timeout:.0f}s: {reason}")
        log.warning("waiting for kafka: %s", reason)
        time.sleep(2)


def apply_topic(admin, spec):
    name = spec["name"]
    partitions = spec.get("partitions", 1)
    config = {key: val(value) for key, value in (spec.get("config") or {}).items()}

    topic = admin.list_topics(timeout=10).topics.get(name)

    if topic is None or not topic.partitions:
        log.info("creating topic %s (partitions=%d, config=%s)", name, partitions, config or "{}")
        admin.create_topics(
            [
                NewTopic(
                    name,
                    num_partitions=partitions,
                    replication_factor=spec.get("replication_factor", -1),
                    config=config,
                )
            ],
            request_timeout=20,
        )[name].result(30)
        return

    current = len(topic.partitions)
    if partitions > current:
        log.info("%s: increasing partitions %d -> %d", name, current, partitions)
        # confluent-kafka signature: NewPartitions(topic, new_total_count),
        # and create_partitions() takes a *list* of them.
        admin.create_partitions([NewPartitions(name, partitions)], request_timeout=20)[name].result(30)
        current = partitions
    elif partitions < current:
        log.warning(
            "%s: has %d partitions, %d declared - Kafka cannot shrink partitions", name, current, partitions
        )

    # Always print the state, so "nothing to do" is never indistinguishable from
    # "the step did not run".
    log.info("%s: partitions %d/%d (actual/declared)", name, current, partitions)

    if config:
        log.info("%s: applying config %s", name, config)
        resource = ConfigResource(ConfigResource.Type.TOPIC, name)
        for key, value in config.items():
            resource.add_incremental_config(
                ConfigEntry(key, value, incremental_operation=AlterConfigOpType.SET)
            )
        # incremental_alter_configs takes a list of ConfigResource and returns
        # {ConfigResource: Future}.
        for future in admin.incremental_alter_configs([resource], request_timeout=20).values():
            future.result(30)


def main():
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),  # "debug" would raise ValueError
        format="%(asctime)s %(levelname)-5s %(message)s",
        datefmt="%H:%M:%S",
    )

    bootstrap = os.getenv("KAFKA_BOOTSTRAP", "localhost:9092")
    topics_file = os.getenv("TOPICS_FILE", "/app/topics.yaml")

    log.info("kafka-init: bootstrap=%s topics_file=%s", bootstrap, topics_file)
    with open(topics_file, encoding="utf-8") as handle:
        specs = yaml.safe_load(handle)["topics"]

    admin = AdminClient({"bootstrap.servers": bootstrap, "client.id": "kafka-init"})
    wait_for_kafka(admin, float(os.getenv("KAFKA_WAIT_TIMEOUT", "60")))

    failed = 0
    for spec in specs:
        try:
            apply_topic(admin, spec)
        except Exception as exc:  # report, keep going with the rest
            failed += 1
            log.error("%s: %s", spec.get("name"), exc)

    log.info("done (%d topic(s), %d failed)", len(specs), failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
