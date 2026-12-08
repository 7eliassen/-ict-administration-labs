# Лабораторная 3 - Репликация базы данных

---

Лясин Илья (466570)
K3321

---

## Введение

Для выполнения этой лабораторной работы я решил использовать PostgreSQL и Docker.

## Поднимаем репликацию

Как и во всех остальных лабах, инфраструктура поднимается декларативно. В этой лабораторной работе инфраструктура поднимается с помощью Docker Compose.

Необходимо поднять primary и реплику с потоковой репликацией (streaming replication). Реплика должна получать изменения с primary и быть доступной для чтения.

`docker-compose.yaml`:
```yaml
services:
  primary:
    image: postgres:17
    container_name: postgres-primary
    environment:
      POSTGRES_USER: admin
      POSTGRES_PASSWORD: password123
      POSTGRES_DB: app
    ports:
      - "5434:5432"
    volumes:
      - primary_data:/var/lib/postgresql/data
      - ./primary/postgresql.conf:/etc/postgresql/postgresql.conf
      - ./primary/init.sql:/docker-entrypoint-initdb.d/init.sql
      - ./primary/replication-hba.sh:/docker-entrypoint-initdb.d/replication-hba.sh:ro
    command: postgres -c config_file=/etc/postgresql/postgresql.conf

  replica:
    image: postgres:17
    container_name: postgres-replica
    environment:
      PGUSER: replicator
      PGPASSWORD: replica123
      PGHOST: primary
      PGPORT: 5432
    ports:
      - "5433:5432"
    volumes:
      - replica_data:/var/lib/postgresql/data
      - ./replica/entrypoint.sh:/entrypoint.sh
    entrypoint: ["/bin/bash", "/entrypoint.sh"]
    depends_on:
      - primary

volumes:
  primary_data:
  replica_data:
```

### Конфигурация PostgreSQL

`primary/postgresql.conf`:
```conf
listen_addresses = '*'
wal_level = replica
max_wal_senders = 10
max_replication_slots = 10
wal_keep_size = 128MB
```

`primary/init.sql`:
```sql
CREATE USER replicator
WITH REPLICATION ENCRYPTED PASSWORD 'replica123';
```

`primary/replication-hba.sh`:
```bash
#!/bin/bash
set -e

echo "host replication replicator all scram-sha-256" >> "$PGDATA/pg_hba.conf"
```

`replica/entrypoint.sh`:
```bash
#!/bin/bash
set -e

if [ ! -s "$PGDATA/PG_VERSION" ]; then
    until pg_isready -h "$PGHOST" -p "$PGPORT" -d postgres; do
        sleep 2
    done

    pg_basebackup \
        -h "$PGHOST" \
        -p "$PGPORT" \
        -U "$PGUSER" \
        -D "$PGDATA" \
        -Fp -Xs -P -R
fi

exec docker-entrypoint.sh postgres
```


Затем я подключился к базам primary и replica, чтобы проверить, что реплика действительно синхронизируется с primary.

На primary я выполнил скрипт:

![Выполнение скрипта на primary](images/01-primary-write.png)

Затем я проверил, что новая запись доступна и на replica:

![Проверка записи на replica](images/02-replica-read.png)

# Replication lag

Был разработан сервис для демонстрации replication lag. Запись происходит в базу primary, а чтение с replica. Поэтому при большом потоке новых записей можно заметить, что данные на replica отстают от primary.

![Демонстрация отставания реплики](images/03-replication-lag.gif)

# CAP

Настройка в текущей реализации ближе к доступности (A). Это связано с асинхронной репликацией. Это видно из предыдущего пункта: система продолжает работать и отдавать данные, даже когда данные с реплики устаревшие.

В данном случае мы пренебрегаем согласованностью (C). Чтобы сместиться в сторону согласованности, необходимо пожертвовать доступностью. Для этого нужно обеспечить синхронную репликацию: primary будет ждать подтверждения от реплики, прежде чем считать запись завершённой.

# Failover

Проверим, как система переживает отказ основного узла.

Для этого я остановил контейнер primary:
![Остановка контейнера primary](images/04-primary-stopped.png)

При попытке создать новую запись сервис сообщил, что не может подключиться к primary.

![Ошибка записи при отказе primary](images/05-write-failure.png)

Чтобы восстановить работу сервиса, нужно повысить replica до primary.

Я подключился к replica и вызвал встроенную функцию `pg_promote()`.
![Повышение replica до primary](images/06-replica-promoted.png)

В docker-compose заменим переменную PRIMARY_URL на
```yaml
  app:
    ...
    environment:
      PORT: 3000
      PRIMARY_URL: postgres://admin:password123@replica:5432/app
      REPLICA_URL: postgres://admin:password123@replica:5432/app
```

После этого сервис снова заработал, а предыдущие данные сохранились.

![Работа сервиса после переключения на новый primary](images/07-service-after-failover.gif)

### Что происходило с записью и чтением

| Шаг | Запись | Чтение |
| --- | --- | --- |
| До отказа | в primary | с replica, может отставать |
| Primary остановлен | не работает | работает; replica доступна только для чтения и может отставать |
| `pg_promote()` | не работает, сервис смотрит на старый адрес | работает с нового primary |
| Обновили `PRIMARY_URL` | работает | работает, лага нет |

### Если старый primary вернётся

Он запустится как primary, поскольку не знает, что его заменили. Возникнут два primary (split-brain), и данные разойдутся. Подключить старый узел обратно можно с помощью `pg_rewind` или повторно скопировав данные с нового primary.

Поэтому в production старый primary перед переключением выключают или изолируют.

### Как это делают в проде

В production для управления кластером PostgreSQL используют специальные инструменты автоматизации failover, например Patroni.

### Мониторинг: Prometheus + Grafana

По аналогии со второй лабораторной я развернул `postgres_exporter` для primary и replica, Prometheus и Grafana с готовым дашбордом. Grafana доступна на порту 3001, поскольку порт 3000 занят сервисом записей.

В compose добавил экспортеры:
```yaml
  postgres-exporter-primary:
    image: prometheuscommunity/postgres-exporter:v0.21.1
    environment:
      DATA_SOURCE_USER: admin
      DATA_SOURCE_PASS: password123
    command:
      - --datasource.uri=primary:5432/app?sslmode=disable

  postgres-exporter-replica:
    image: prometheuscommunity/postgres-exporter:v0.21.1
    environment:
      DATA_SOURCE_USER: admin
      DATA_SOURCE_PASS: password123
    command:
      - --datasource.uri=replica:5432/app?sslmode=disable
```

И grafana с prometheus:
```yaml
  prometheus:
    image: prom/prometheus:v3.16.0
    ports:
      - "9090:9090"
    command:
      - --config.file=/etc/prometheus/prometheus.yml
    volumes:
      - ./prometheus:/etc/prometheus:ro
      - prometheus-data:/prometheus
    depends_on:
      - postgres-exporter-primary
      - postgres-exporter-replica

  grafana:
    image: grafana/grafana:13.3-slim
    ports:
      - "3001:3000"
    depends_on:
      - prometheus
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning:ro
      - ./grafana/dashboards:/var/lib/grafana/dashboards:ro
      - grafana-data:/var/lib/grafana
```

Дашборд показывает:

- экспортёры — `pg_up`. Эта метрика позволяет настроить алерт при отказе primary или реплики;
- лаг репликации — `pg_stat_replication_pg_wal_lsn_diff` (байты) и `pg_replication_lag_seconds` (секунды). По этим метрикам можно настроить алерт, если реплика слишком отстаёт от primary: в этом случае пользователь может получить устаревшие данные;
- размер БД — `pg_database_size_bytes`;
- размер WAL — `pg_wal_size_bytes`. Эта метрика помогает заметить накопление WAL, например, если реплика не успевает получать изменения.

Дашборд:
![Дашборд мониторинга PostgreSQL в Grafana](images/08-monitoring-dashboard.png)

## Выводы

В ходе лабораторной работы я на практике изучил репликацию баз данных, её назначение и связанные с ней проблемы: replication lag и split-brain, когда обе базы считают себя primary.

Также я изучил теорему CAP и компромиссы, на которые приходится идти в зависимости от того, какой параметр важнее в данной конфигурации: согласованность, доступность или устойчивость к разделению сети.