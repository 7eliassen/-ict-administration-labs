# Лабораторная 2 - Брокеры и кеширование

---

Лясин Илья (466570)
K3321

---

## Цель

В данной лабораторной работе необходимо поднять 2 сервиса и настроить Kafka для ассинхроного взаимодействия между ними.

## Поднимаем Kafka и сервисы

Я нанял программиста, чтобы он разработал 2 сервиса:

- user-service: страница пицерии, где пользователь может собрать и сделать заказ.
- picker-service: сервис, который обрабатывает заказы пользователя (вызывает sleep).

**User service** - это интерфейс, через который пользователь может заказать пиццу. После того, как выбрано нужное количество пиццы можно нажать кнопку и будет вызван эндпоинт `/order`, который отправляет в kafka новый запрос в топик `orders`.

![screenshot 01](images/01.png)

Пример запроса `POST /order`:
```json
{
    "items":[
        {"pizza_id":"pepperoni","quantity":2},
        {"pizza_id":"hawaiian","quantity":1}
    ]
}
```

**Picker service** - забирает записи из kafka из топика `orders`. Каждый раз запускается таймер на 10 секунд, для имитации бурной деятельности. Затем запрос считается обработанным и выводится на странице сервиса.

![screenshot 02](images/02.png)

Необходимо это все поднять и связать друг с другом. Для этого будет использоваться docker-compose. 

... Тут возникла проблема 🤔. *the topic and its parameters are set **in configuration**, not with a `kafka-topics.sh` command.* - требование из методички. Однако простого способа создать топик через какой-нибудь параметр я не нашел. При первом запуске все заработало, т.к. kafka автоматически создает топики, если они используются чем-либо.

Первая мысль: ~~забить~~ создать кастомный образ кафки. Т.е. взять apache/kafka как базовый образ, добавить новые переменные окружения и переопределить ENTRYPOINT так, чтобы при запуске контейнера создавались заданные топики через утилиту для кафки.

🚫 Однако возникают следующие проблемы:
- Для изменения конфигурации потребуется перезапуск Kafki. Например, мы захотим добавить новый топик, но для этого потребуется перезапустить всю кафку, из-за чего наше приложение перестанет работать на какое-то время.
- Для того, чтобы вызвать скрипт на подобии `kafka-topics.sh` нужно, чтобы кафка уже была запущена. Сделать это через ENTRYPOINT можно только максимально костыльно.

Поэтому я решил немного изменить подход. А именно добавить отдельный one-shot сервис `kafka-init`, который будет запускаться при изменении конфигурации, подключаться к кафке и выполнять там изменения.

Приступим к созданию compose файла.

В общем наже приложение состоит из 3 сервисов: user-service, picker-service и kafka, а также 1 one-shot сервиса kafka-init. 

- Все сервисы должны находиться в одной сети docker, чтобы соединяться друг с другом через доменные имена. 
- Для kafka нужно обязательно добавить healthcheck и добавить kafka в зависимости для kafka-init, чтобы kafka-init не запустился раньше самой kafka.
- Остальное как обычно: передаем параметры приложений через переменные окружений, пробрасываем порты, для kafka создаем volume, чтобы не терять данные и т.д.

```yaml
services:
  user-service:
    build: ./user-service
    image: user-service
    networks:
      - pizzeria-network
    ports:
      - "8000:8000"
    environment:
      KAFKA_BOOTSTRAP_SERVERS: kafka:9092
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 10s
      timeout: 3s
      retries: 3
      start_period: 30s

  picker-service:
    build: ./picker-service
    image: picker-servise
    networks:
      - pizzeria-network
    ports:
      - "8001:8001"
    environment:
      KAFKA_BOOTSTRAP_SERVERS: kafka:9092
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8001/health')"]
      interval: 10s
      timeout: 3s
      retries: 3
      start_period: 30s

  kafka:
    image: apache/kafka:4.4.0
    networks:
      - pizzeria-network
    ports:
      - "9092:9092"
      - "9093:9093"
    healthcheck:
      test:
        [
          "CMD-SHELL",
          "/opt/kafka/bin/kafka-broker-api-versions.sh --bootstrap-server localhost:9092 > /dev/null 2>&1"
        ]
      interval: 10s
      timeout: 20s
      retries: 5
      start_period: 30s
    environment:
      KAFKA_NODE_ID: 1
      KAFKA_PROCESS_ROLES: broker,controller

      KAFKA_LISTENERS: PLAINTEXT://:9092,CONTROLLER://:9093
      KAFKA_ADVERTISED_LISTENERS: PLAINTEXT://kafka:9092

      KAFKA_CONTROLLER_LISTENER_NAMES: CONTROLLER
      KAFKA_CONTROLLER_QUORUM_VOTERS: 1@kafka:9093

      KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR: 1

      KAFKA_AUTO_CREATE_TOPICS_ENABLE: "false"
    volumes:
      - kafka-data:/var/lib/kafka/data

  kafka-init:
    build: ./kafka-init
    image: kafka-init
    depends_on:
      kafka:
        condition: service_healthy
    networks:
      - pizzeria-network
    volumes:
      - ./kafka-init/topics.yaml:/app/topics.yaml:ro
    environment:
      KAFKA_BOOTSTRAP: kafka:9092
      LOG_LEVEL: DEBUG
volumes:
  kafka-data:

networks:
  pizzeria-network:
```

`topics.yaml` выглядит следующий образом. kafka-init считывает поля `name`, `partitions`, `replication_factor`, и `config`. Затем с этими параметрами применяет конфигурацию к kafka, адрес которой прописан в переменной окружения. Поле `config` может содержать произвольные поля т.е. можно передать все значения, которые поддерживает сама kafka для конфигурации топиков.
```yaml
topics:
  - name: orders
    partitions: 1
    replication_factor: 1
    config:
      cleanup.policy: delete
      retention.ms: 172800000 # 2 days
      segment.bytes: 1073741824 # 1 GiB
```

Все запускается 👍.

```bash
$ docker compose up -d --build
 ✔ picker-servise                                     Built 0.0s 
 ✔ user-service                                       Built 0.0s 
 ✔ kafka-init                                         Built 0.0s 
 ✔ Network lab2-brockersandcaches_pizzeria-network    Created 0.4s 
 ✔ Container lab2-brockersandcaches-user-service-1    Started 2.6s 
 ✔ Container lab2-brockersandcaches-picker-service-1  Started 2.4s 
 ✔ Container lab2-brockersandcaches-kafka-1           Healthy 19.1s 
 ✔ Container lab2-brockersandcaches-kafka-init-1      Started
 ```

## Бизнес ситуации

В первой задачке нужно увеличить количество партиций, чтобы подготовиться к всплеску заказов. 

Сейчас у нас только одна партиция. Чтобы это изменить отредачим наш `topics.yaml`, прописав `partitions: 3`. Далее необходимо выполнить `docker compose up`.

> [!NOTE]
> Сервис kafka-init завершается сразу после применения конфигурации. Следовательно сейчас имеет статус Exited и будет запущен при каждом `compose up`.

Проверим, что заказы действительно распределяются по 3 партициям:
![screenshot 03](images/03.gif)

Теперь попробуем понизить количество партиций. `partitions: 1`.

Логи kafka-init:
![screenshot 04](images/04.png)

Программа сама выводит логи, что kafka не может понижать количество партиций. После небольшого ресерча оказалось что это правда. Kafka действительно не может удалять партиции, так как это не просто конфигурация, а фактическое место хранение информации.

> [!NOTE]
> На самом деле уменьшение партиций не обязательно, для отката масштабирования достаточно уменьшать количество потребителей. Один сервис-потребитель способен работать и с тремя партициями.


Далее необходимо масштабировать picker-service до двух экземпляров. Для этого используем возможности docker compose:
```bash
docker compose up -d --scale picker-service=2
```

Демонстрация:
![screenshot 05](images/05.gif)

Теперь перейдем к следующему важному свойству kafka - гарантия доставки и сохранности сообщения. Проверим, что заказы не пропадут если picker-service упадет и что picker-service сможет обработать заказ после восстановления.

Остановим picker-service и сделаем заказ на 7 гавайских пицц.

```bash
docker compose down picker-service
```

Делаем заказ:
```json
{
  "topic": "orders",
  "partition": 1,
  "offset": 3,
  "order_id": "ORD-89042962",
  "items": [
    {
      "pizza_id": "hawaiian",
      "name": "Hawaiian",
      "quantity": 7
    }
  ]
}
```

Подождем какое-то время... Затем поднимем picker-service и видим, что первым делом обработан наш заказ:
![screenshot 06](images/06.png)

Теперь даже если все picker сервисы упадут, то пользователи будут в состоянии заказывать пиццу и даже не поймут, что что-то пошло не так.

## Kafka UI

Необходимо добавить графический интерфейс, через который мы сможем взаимодействовать с kafka.

Добавим в compose новый сервис:
```yaml
  kafka-ui:
    image: provectuslabs/kafka-ui:v0.7.2
    networks:
      - pizzeria-network
    environment:
      KAFKA_CLUSTERS_0_BOOTSTRAPSERVERS: kafka:9092
      KAFKA_CLUSTERS_0_NAME: "pizzeria"
    ports:
      - "8080:8080"
```

В интерфейсе можно найти все сообщения из топика. Пример, последнего сообщения:
![screenshot 07](images/07.png)

Также посмотрим на consumer группу:
![screenshot 08](images/08.png)

В группе picker всего 1 участник, т.к. всего 1 контейнер поднят. Один picker-service подписан на обе партиции:
![screenshot 09](images/09.png)

## Бизнес ситуации (Kafka UI)

Предположим возникла следующая ситуация: в пиццерию поступило очень много заказов. В это время один из пользователей пишей обращение в поддержку т.к. слишком долго ждет заказ. У тех.поддержки есть `order_id: "ORD-8c722dc4"`.

Проверим, что заказ отработался user-service и сохранился в kafka:
![screenshot 10](images/10.png)

Запомним, что offset = 30 а партиция = 1.

Теперь проверим, обработался ли заказ picker сервимом. Для этого проверим Consumer lag и offset:
![screenshot 11](images/11.png)

Для первой партиции offset = 38, а lag = 0. Пока я разбирался с UI проблема решилась сама собой.

Допустим по какой-то причине нам нужно прогнать заказы с начала. Для этого сбросим offset'ы для обеих партиций:
![screenshot 12](images/12.png)

Но перед этим нужно остановить picker-service.

```bash
docker compose down picker-service
```

Теперь consumer заново проходит по сообщениям:
![screenshot 13](images/13.png)

> [!NOTE]
> Такой функционал доступен в kafka т.к. в ней сообщения не удалаются после обработки. Kafka использует offset, чтобы указывать на последнее сообщение в партиции вместо этого.

Теперь, допустим, мы столкнулись с ситуацией, что наш диск засорился устаревшими сообщениями. Чтобы это исправить нужно изменить значение retention. Я сделаю это через конфиг `topics.yaml`, изенив значение `retention.ms: 60000` (1 минута для показательности).

Далее обновим конфигурацию:
```bash
docker compose up -d
```

Логи kafka-init:
![screenshot 14](images/14.png)

В kafka UI значение также обновилось:
![screenshot 15](images/15.png)

Через какое-то время все сообщения из топика orders были удалены:
![screenshot 16](images/16.png)

## Метрики

Теперь необходимо прикрутить метрики, чтобы следить за состоянием kafka. Kafka сама по себе не отдает логов, поэтому необходимо добавить сервис-экспортер.

Для этого пропишем новый сервис в compose:
```yaml
  kafka-exporter:
    image: danielqsj/kafka-exporter:v1.11.0
    networks:
      - pizzeria-network
    command:
      - --kafka.server=kafka:9092
      - --web.listen-address=:9308
    ports:
      - "9308:9308"
    depends_on:
      kafka:
        condition: service_healthy
```

Проверим, что экспортер работает и возвращает метрики в формате prometheus:
![screenshot 17](images/17.png)

Теперь нужно поднять Grafana и Prometheus. Для этого пропишем в compose соответствующие сервисы. Также необходимо подключить конфиги, чтобы не настраивать ничего вручную.
```yaml
  grafana:
    image: grafana/grafana:13.3-slim
    networks:
      - pizzeria-network
    ports:
      - "3000:3000"
    depends_on:
      - prometheus
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning:ro # Тут содержатся конфиги, настраивающие сбор информации (откуда брать метрики и дашборды)
      - ./grafana/dashboards:/var/lib/grafana/dashboards:ro # Тут будет лежать сам дашборд
      - grafana-data:/var/lib/grafana

  prometheus:
    image: prom/prometheus:v3.16.0
    networks:
      - pizzeria-network
    command:
      - --config.file=/etc/prometheus/prometheus.yml # В конфиге прописано откуда и как собирать метрики
    volumes:
      - ./prometheus:/etc/prometheus:ro
      - prometheus-data:/prometheus
    ports:
      - "9090:9090"
```

Вот конфиги графаны:
```yaml
# datasources/prometheus.yml
# Просто подключаем прометеус как источним метрик, аналогично как в прошлой лабе
apiVersion: 1
datasources: # Определяем источники метрик
  - name: Prometheus
    uid: prometheus
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true

# dashboards/dashboards.yml
# Подключаем дашборды из файлов. 
apiVersion: 1
providers: # Определяем источник дашбордов
  - name: pizzeria
    orgId: 1
    folder: Pizzeria
    type: file # Дашборды представляются в виде файлов
    disableDeletion: false
    updateIntervalSeconds: 10 # Ставим интервал но проверку изменения дашборда (чтобы можно было поменять файлик и ничего не перезапускать)
    allowUiUpdates: true
    options:
      path: /var/lib/grafana/dashboards
```

И вот для prometheus:
Тут мы просто определяем настройки сбора логов: каждые 15 секунд собирать с kafka exporter.
```yaml
#prometheus.yml
global:
  scrape_interval: 15s

scrape_configs:
  - job_name: kafka-exporter
    static_configs:
      - targets: ["kafka-exporter:9308"]
```

Теперь необходимо создать сам dashboard, но сперва нужно определить, что мы хотим мониторить.

Я выделил следующие метрики для кафки:

- **Consumer lag** - Метрика, показывающая сколько сообщений еще не обработано. Равна разнице latest message offset - commited message offset. Помогает понять насколько picker отстает от последних заказов.
- **Messages in/out per second** Т.е. сколько появляется новых сообщений, и сколько обрабатывается в секунду.
- **Consumers amount** - Количество потребителей. Полезная метрика, чтобы заметить, если какие-то из picker сервисов не выполняют свою роль.

Дашборд выглядит следующим образов и сохранен в файле `/grafana/dashboards/pizzeria-kafka.json`.
![screenshot 18](images/18.png)

## Выводы

В ходе выполнения лабы я впервые поработал с kafka, узналы основы ее работы: что такое топики, партиции, pub/sub. На практике понял зачем брокеры вообще нужны и как они обеспечивают масштабируемость и сохранность данных.
Еще освежил память по докеру, т.к. решил эту лабу поделать с помощью compose а не кубера.
Снова столкнулся с проблемой подтверждения информации. Для каждого компонента своя документация со своей структурой и искать информацию по какому-нибудь параметру бывает очень затруднительно. Правда сейчас и это может делать нейронка.