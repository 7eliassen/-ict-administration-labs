# Лабораторная 4 - Развернуть ELK и потрогать Эластик руками

---

Лясин Илья (466570)
K3321

---

## Введение

В этой лабе мне придется поднимать укороченный ELK-стек. Т. е. только Elasticsearch и Kibana.

ELK-стек состоит из следующих компонентов:

- Logstash: Получает логи из разных источников, обрабатывает их и отправляет дальше в Elasticsearch.
- Elasticsearch: База. Индексирует полученные данные и хранит их. Благодаря чему мы можем выполнять быстрые поисковые запросы.
- Kibana: Пользовательский интерфейс для отображения данных из Elasticsearch.

Тут явно напрашивается аналогия с Grafana/Prometheus. Также есть сервис, который хранит данные и отдельное приложение для их отображения.

Также мы уже работали с логами в первой лабе. Зачем снова это делать? В первой лабе мы использовали Promtail/Loki. Это вполне рабочий подход, который может использоваться в продакшене. Однако Elasticsearch дает гораздо более гибкий поиск и анализ. Это полезно не только для поиска ошибок, но также для аналитики и чего-то подобного.

## Поднимаем ELK

К сожалению, дедлайн сильно поджимает, поэтому в этой лабе обойдемся докером, без кубернетеса :(

Создал compose-файл для поднятия Elasticsearch и Kibana:
```yaml
services:
  elasticsearch:
    image: docker.elastic.co/elasticsearch/elasticsearch:9.5.6
    container_name: elasticsearch
    environment:
      discovery.type: single-node
      xpack.security.enabled: "false"
      ES_JAVA_OPTS: -Xms512m -Xmx512m
    ports:
      - "9200:9200"
    volumes:
      - elasticsearch-data:/usr/share/elasticsearch/data
    healthcheck:
      test: ["CMD-SHELL", "curl -fs http://localhost:9200/_cluster/health || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 12
      start_period: 30s

  kibana:
    image: docker.elastic.co/kibana/kibana:9.5.6
    container_name: kibana
    environment:
      ELASTICSEARCH_HOSTS: http://elasticsearch:9200
    ports:
      - "5601:5601"
    depends_on:
      elasticsearch:
        condition: service_healthy

volumes:
  elasticsearch-data:
```

Kibana открывается в браузере:
![Главная страница Kibana](images/01-kibana-home.png)

Запрос `GET _cluster/health` к Elasticsearch показывает статус кластера green:
![Статус кластера green](images/02-cluster-health-green.png)

Статус green означает, что все первичные шарды и реплики размещены. Почему уже изначально у меня статус green? Для этого необходимо, чтобы были размещены реплики, но они не могут подняться на той же ноде.

Проверим, какое сейчас стоит количество реплик. Выполним запрос `GET http://localhost:9200/_cat/indices?v&expand_wildcards=all&h=index,health,pri,rep`.

![Количество реплик по индексам](images/03-cat-indices-replicas.png)
Видим, что для всех индексов rep = 0. Т. е. реплик как таковых и не должно быть.

## Данные, индекс и поиск

Далее я попросил нейронку сгенерировать файл, имитирующий логи сервиса.
`logs.ndjson`:
```json
{"index":{"_index":"app-logs"}}
{"timestamp":"2026-12-09T07:58:01.112Z","level":"INFO","service":"gateway","message":"Incoming POST /api/v1/orders from 203.0.113.42","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736"}
{"index":{"_index":"app-logs"}}
{"timestamp":"2026-12-09T07:58:01.145Z","level":"INFO","service":"auth-service","message":"Access token validated for user_id=u-1042, scopes=[orders:write]","trace_id":"4bf92f3577b34da6a3ce929d0e0e4736"}
...
```

Отчет Иишки по сгенерированным логам:
```
40 записей, формат NDJSON (JSON Lines) — уже с action-строками для bulk API;
поля ровно как в задании: timestamp, level, service, message, trace_id;
уровни: INFO — 23, WARN — 8, ERROR — 9;
6 сервисов: gateway, auth-service, orders-api, payments-api, inventory-service, notification-service;
14 разных trace_id, причём часть трасс сквозные (один trace_id встречается в нескольких сервисах) — удобно показывать поиск по трассе;
время: 2026-12-09T07:58 — 2026-12-09T09:45Z, так что для запроса по диапазону подойдёт, например, 08:00–09:00.
```

Создадим индекс с маппингом через Dev Tools в Kibana. Для этого выполним следующий запрос:
![Создание индекса с маппингом](images/04-create-index-mapping.png)

- timestamp: date — чтобы мы могли использовать поле как время и создавать фильтры по временному диапазону.
- level, service, trace_id: keyword — эти поля являются точными значениями-идентификаторами.
- message: text — сообщение об ошибке, наоборот, стоит разбивать на слова анализатором, чтобы мы могли найти документ по части сообщения.

Далее заливаем наши логи в Elasticsearch через Bulk API, чтобы не вставлять все вручную:
![Загрузка логов через Bulk API](images/05-bulk-load-logs.png)

Выполним несколько запросов в Kibana.

**Полнотекстовый поиск по message**:

Запрос:
```json
GET app-logs/_search
{
  "query": {
    "match": {
      "message": "timeout"
    }
  }
}
```

Ответ:
```json
{
  "took": 2,
  "timed_out": false,
  "_shards": {
    "total": 1,
    "successful": 1,
    "skipped": 0,
    "failed": 0
  },
  "hits": {
    "total": {
      "value": 2,
      "relation": "eq"
    },
    "max_score": 2.6578817,
    "hits": [
      {
        "_index": "app-logs",
        "_id": "vMRzWaIBrKUciCp9aYEu",
        "_score": 2.6578817,
        "_source": {
          "timestamp": "2026-12-09T08:29:58.220Z",
          "level": "ERROR",
          "service": "payments-api",
          "message": "Payment gateway timeout after 5000ms, order_id=ord-88320, provider=acme-pay",
          "trace_id": "abcdef0123456789abcdef0123456789"
        }
      },
      {
        "_index": "app-logs",
        "_id": "vsRzWaIBrKUciCp9aYEu",
        "_score": 2.4616077,
        "_source": {
          "timestamp": "2026-12-09T08:30:00.240Z",
          "level": "ERROR",
          "service": "payments-api",
          "message": "Payment gateway timeout after 5000ms, order_id=ord-88320, provider=acme-pay, attempt=2",
          "trace_id": "abcdef0123456789abcdef0123456789"
        }
      }
    ]
  }
}
```

**Фильтр по level = ERROR и по временно́му диапазону**:

Запрос:
```json
GET app-logs/_search
{
  "query": {
    "bool": {
      "filter": [
        { "term": { "level": "ERROR" } },
        {
          "range": {
            "timestamp": {
              "gte": "2026-12-09T08:00:00Z",
              "lte": "2026-12-09T09:00:00Z"
            }
          }
        }
      ]
    }
  }
}
```

Ответ:
```json
{
  "took": 1,
  "timed_out": false,
  "_shards": {
    "total": 1,
    "successful": 1,
    "skipped": 0,
    "failed": 0
  },
  "hits": {
    "total": {
      "value": 5,
      "relation": "eq"
    },
    "max_score": 0,
    "hits": [
      {
        "_index": "app-logs",
        "_id": "tsRzWaIBrKUciCp9aYEu",
        "_score": 0,
        "_source": {
          "timestamp": "2026-12-09T08:11:48.013Z",
          "level": "ERROR",
          "service": "auth-service",
          "message": "JWT signature verification failed: token kid=key-2024-05 not found in JWKS",
          "trace_id": "9a1c2e3f4b5d6a7b8c9d0e1f2a3b4c5d"
        }
      },
      {
        "_index": "app-logs",
        "_id": "vMRzWaIBrKUciCp9aYEu",
        "_score": 0,
        "_source": {
          "timestamp": "2026-12-09T08:29:58.220Z",
          "level": "ERROR",
          "service": "payments-api",
          "message": "Payment gateway timeout after 5000ms, order_id=ord-88320, provider=acme-pay",
          "trace_id": "abcdef0123456789abcdef0123456789"
        }
      },
      {
        "_index": "app-logs",
        "_id": "vsRzWaIBrKUciCp9aYEu",
        "_score": 0,
        "_source": {
          "timestamp": "2026-12-09T08:30:00.240Z",
          "level": "ERROR",
          "service": "payments-api",
          "message": "Payment gateway timeout after 5000ms, order_id=ord-88320, provider=acme-pay, attempt=2",
          "trace_id": "abcdef0123456789abcdef0123456789"
        }
      },
      {
        "_index": "app-logs",
        "_id": "v8RzWaIBrKUciCp9aYEu",
        "_score": 0,
        "_source": {
          "timestamp": "2026-12-09T08:30:05.260Z",
          "level": "ERROR",
          "service": "orders-api",
          "message": "Order ord-88320 failed: payment could not be processed after 2 attempts",
          "trace_id": "abcdef0123456789abcdef0123456789"
        }
      },
      {
        "_index": "app-logs",
        "_id": "wMRzWaIBrKUciCp9aYEu",
        "_score": 0,
        "_source": {
          "timestamp": "2026-12-09T08:30:05.301Z",
          "level": "ERROR",
          "service": "gateway",
          "message": "POST /api/v1/orders returned 502 for request_id=req-77120",
          "trace_id": "abcdef0123456789abcdef0123456789"
        }
      }
    ]
  }
}
```

**Поиск по конкретному trace_id**:

Запрос:
```json
GET app-logs/_search
{
  "query": {
    "term": {
      "trace_id": "abcdef0123456789abcdef0123456789"
    }
  },
  "sort": [
    { "timestamp": "asc" }
  ]
}
```

Ответ:
```json
{
  "took": 1,
  "timed_out": false,
  "_shards": {
    "total": 1,
    "successful": 1,
    "skipped": 0,
    "failed": 0
  },
  "hits": {
    "total": {
      "value": 5,
      "relation": "eq"
    },
    "max_score": null,
    "hits": [
      {
        "_index": "app-logs",
        "_id": "vMRzWaIBrKUciCp9aYEu",
        "_score": null,
        "_source": {
          "timestamp": "2026-12-09T08:29:58.220Z",
          "level": "ERROR",
          "service": "payments-api",
          "message": "Payment gateway timeout after 5000ms, order_id=ord-88320, provider=acme-pay",
          "trace_id": "abcdef0123456789abcdef0123456789"
        },
        "sort": [
          1796804998220
        ]
      },
      {
        "_index": "app-logs",
        "_id": "vcRzWaIBrKUciCp9aYEu",
        "_score": null,
        "_source": {
          "timestamp": "2026-12-09T08:29:58.225Z",
          "level": "WARN",
          "service": "orders-api",
          "message": "Payment attempt 1 failed for order_id=ord-88320, scheduling retry in 2000ms",
          "trace_id": "abcdef0123456789abcdef0123456789"
        },
        "sort": [
          1796804998225
        ]
      },
      {
        "_index": "app-logs",
        "_id": "vsRzWaIBrKUciCp9aYEu",
        "_score": null,
        "_source": {
          "timestamp": "2026-12-09T08:30:00.240Z",
          "level": "ERROR",
          "service": "payments-api",
          "message": "Payment gateway timeout after 5000ms, order_id=ord-88320, provider=acme-pay, attempt=2",
          "trace_id": "abcdef0123456789abcdef0123456789"
        },
        "sort": [
          1796805000240
        ]
      },
      {
        "_index": "app-logs",
        "_id": "v8RzWaIBrKUciCp9aYEu",
        "_score": null,
        "_source": {
          "timestamp": "2026-12-09T08:30:05.260Z",
          "level": "ERROR",
          "service": "orders-api",
          "message": "Order ord-88320 failed: payment could not be processed after 2 attempts",
          "trace_id": "abcdef0123456789abcdef0123456789"
        },
        "sort": [
          1796805005260
        ]
      },
      {
        "_index": "app-logs",
        "_id": "wMRzWaIBrKUciCp9aYEu",
        "_score": null,
        "_source": {
          "timestamp": "2026-12-09T08:30:05.301Z",
          "level": "ERROR",
          "service": "gateway",
          "message": "POST /api/v1/orders returned 502 for request_id=req-77120",
          "trace_id": "abcdef0123456789abcdef0123456789"
        },
        "sort": [
          1796805005301
        ]
      }
    ]
  }
}
```

Также сделаем одну агрегацию по уровням логов.


Запрос:
```json
GET app-logs/_search
{
  "size": 0,
  "aggs": {
    "by_level": {
      "terms": {
        "field": "level"
      }
    }
  }
}
```

Ответ:
```json
{
  "took": 9,
  "timed_out": false,
  "_shards": {
    "total": 1,
    "successful": 1,
    "skipped": 0,
    "failed": 0
  },
  "hits": {
    "total": {
      "value": 40,
      "relation": "eq"
    },
    "max_score": null,
    "hits": []
  },
  "aggregations": {
    "by_level": {
      "doc_count_error_upper_bound": 0,
      "sum_other_doc_count": 0,
      "buckets": [
        {
          "key": "INFO",
          "doc_count": 23
        },
        {
          "key": "ERROR",
          "doc_count": 9
        },
        {
          "key": "WARN",
          "doc_count": 8
        }
      ]
    }
  }
}
```

Для агрегации по уровням логов нужно добавить визуализацию. Для этого создадим data view:
![Создание data view](images/06-create-data-view.png)

Далее добавим dashboard. В нашем случае достаточно перенести поле level в центр экрана, и программа сама определит остальные значения.
![Визуализация по уровням логов](images/07-kibana-dashboard-level.png)

## Минимальный ILM + rollover

Добавим новую политику через dev tools. Rollover срабатывает, когда индекс дошел до 1 МБ или старше одного дня. Старый индекс будет удален через час.

```json
PUT _ilm/policy/app-logs-policy
{
  "policy": {
    "phases": {
      "hot": {
        "actions": {
          "rollover": {
            "max_size": "1mb",
            "max_age": "1d"
          }
        }
      },
      "delete": {
        "min_age": "1h",
        "actions": {
          "delete": {}
        }
      }
    }
  }
}
```

Теперь создаём первый физический индекс. Благодаря шаблону он сам получит настройки и маппинг:
```json
PUT _index_template/app-logs-template
{
  "index_patterns": ["app-logs-*"],
  "template": {
    "settings": {
      "number_of_shards": 1,
      "number_of_replicas": 0,
      "index.lifecycle.name": "app-logs-policy",
      "index.lifecycle.rollover_alias": "app-logs-write"
    },
    "mappings": {
      "properties": {
        "timestamp": { "type": "date" },
        "level":     { "type": "keyword" },
        "service":   { "type": "keyword" },
        "message":   { "type": "text" },
        "trace_id":  { "type": "keyword" }
      }
    }
  }
}
```

Теперь необходимо проверить работоспособность rollover. Для этого запишем логи, используя index как alias `app-logs-write`. Для этого был сгенерирован второй файлик `logs-write.ndjson`.

Снова используем Bulk API для загрузки большого количества данных:
![Загрузка логов через алиас](images/08-bulk-load-via-alias.png)

И убедимся, что документы попали в правильный индекс:
![Документы в write-индексе](images/09-docs-in-write-index.png)

Поскольку ждать целый день я не хочу, изменим условия rollover:
![Изменение условий rollover](images/10-rollover-conditions-changed.png)

Далее я создал новый файл `logs-write2.ndjson`, в котором всего 5 логов и снова залил их через Bulk API, используя тот же alias.
![Загрузка пяти логов](images/11-bulk-load-5-logs.png)

Новые логи записались в app-logs-000002:
![Новые логи в app-logs-000002](images/12-new-index-000002.png)

Чтобы продемонстрировать, что старый индекс удалится, уменьшим значение min_age в app-logs-policy до 2 минут, а также интервал проверки ILM до 10 секунд.

```json
PUT _ilm/policy/app-logs-policy
{
  "policy": {
    "phases": {
      "hot": {
        "actions": {
          "rollover": {
            "max_size": "1mb",
            "max_age": "1d"
          }
        }
      },
      "delete": {
        "min_age": "2m",
        "actions": {
          "delete": {}
        }
      }
    }
  }
}
```

```json
PUT _cluster/settings
{
  "persistent": {
    "indices.lifecycle.poll_interval": "10s"
  }
}
```

Спустя пару секунд старый индекс был удален:
![Старый индекс удалён](images/13-old-index-deleted.png)

## Мониторинг

Для сбора метрик с Elasticsearch нужно подключить elasticsearch-exporter. Grafana и Prometheus подключаются так же, как и в предыдущих лабах.

```yaml
 elasticsearch-exporter:
    image: prometheuscommunity/elasticsearch-exporter:v1.11.0
    container_name: elasticsearch-exporter
    command:
      - --es.uri=http://elasticsearch:9200
      - --es.all
      - --es.indices
      - --es.shards
    ports:
      - "9114:9114"
    depends_on:
      elasticsearch:
        condition: service_healthy

  prometheus:
    image: prom/prometheus:v3.16.0
    container_name: prometheus
    ports:
      - "9090:9090"
    volumes:
      - ./prometheus:/etc/prometheus:ro
      - prometheus-data:/prometheus
    command:
      - --config.file=/etc/prometheus/prometheus.yml
    depends_on:
      - elasticsearch-exporter

  grafana:
    image: grafana/grafana:13.3-slim
    container_name: grafana
    environment:
      GF_SECURITY_ADMIN_USER: admin
      GF_SECURITY_ADMIN_PASSWORD: admin
    ports:
      - "3000:3000"
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning:ro
      - grafana-data:/var/lib/grafana
    depends_on:
      - prometheus
```

Для дашборда я решил использовать следующие метрики:
- Cluster status: необходим для отслеживания состояния кластера. По метрике сразу видно, есть ли инцидент.
- Unassigned shards: сигнализирует о том, что какой-то шард остался неразмещённым.
- Documents. Нужен для планирования ёмкости и проверки, что ILM/rollover и retention реально работают.
- Free disk space: запас места под индексы.
- JVM heap used: при высоких значениях есть риск завершения работы Elasticsearch из-за OOM.

Алерты, которые я бы добавил:
- Состояние кластера RED > 1 минуты. Т. к. в данном случае primary-шарды не размещены и некоторая часть данных недоступна.
- JVM heap выше 85% > 5 минут. В такой ситуации может замедляться работа сервиса, и даже есть риск аварийного завершения контейнера.
- Свободное место на диске меньше 15%. Ну тут вроде очевидно. Чтобы не закончилось место. Т. к. в таком случае логи будет некуда заливать.

## Выводы

В этой лабе я ознакомился со стеком ELK (ну почти). Поднял Elasticsearch и Kibana. Для меня это был новый опыт, ранее с этими сервисами я не работал.

Было сложно вникать в устройство Elasticsearch, шарды, реплики, индексы, rollover — пришлось по каждой теме расспрашивать иишку, чтобы в этом хоть немного разобраться.

Теперь я понимаю, зачем вообще нужен Elasticsearch. Логи я собирал еще в первой лабе, но Elasticsearch дает гораздо большую глубину для анализа. Однако следует понимать, что не всегда он является оптимальным решением. Вероятно, для небольших сервисов он будет избыточен и там хватит Loki + Grafana.