# kafka-init

One-shot service: applies `topics.yaml` to Kafka, then exits. Idempotent, so run
it on every `docker compose up` (`restart: "no"`).

## Env vars

| Variable | Default |
| --- | --- |
| `KAFKA_BOOTSTRAP` | `localhost:9092` |
| `TOPICS_FILE` | `/app/topics.yaml` |
| `KAFKA_WAIT_TIMEOUT` | `60` |
| `LOG_LEVEL` | `INFO` |

## Per topic

- not found → created with its partitions, replication factor and configs;
- exists with fewer partitions → `CreatePartitions` (Kafka cannot shrink them, it warns);
- configs → re-applied in place every run.

Exit code `1` if any topic failed, so `docker compose up` shows it.
