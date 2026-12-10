# Лабораторная 5 - GitLab, единый вход и nginx

---

Лясин Илья (466570)
K3321

---

## Поднимаем стенд

GitLab, Keycloak, Grafana и nginx поднимаю через Docker Compose (`docker-compose.yaml`). Для динамического раннера использую отдельный кластер kind.

```powershell
docker compose up -d
docker compose ps
```

GitLab открывается на `https://gitlab.localhost`, Keycloak — на `http://keycloak.localhost:8080`, Grafana — на `http://localhost:3000`.

## Вход через Keycloak

Создал realm `ict-lab` и два клиента, `gitlab` и `grafana`. Realm хранит пользователей и их сессии, а клиент задаёт, какое приложение может отправить пользователя на вход и куда вернуть его после авторизации. Настройки лежат в экспорте realm (`keycloak/realm-export.json`), gitlab.rb (`gitlab/gitlab.rb`) и Compose.

При входе GitLab перенаправляет браузер в Keycloak. После входа Keycloak возвращает браузер обратно с кодом. GitLab обменивает код на токены через внутренний адрес `keycloak:8080` и создаёт пользователя. Grafana использует ту же схему.

В `gitlab.rb` указал публичный адрес Keycloak для браузера и внутренний адрес для запроса токенов. Здесь `discovery: false`, поэтому адреса прописал вручную.

```ruby
issuer: 'http://keycloak.localhost:8080/realms/ict-lab',
discovery: false,
```

Первая проверка — вход в GitLab под `testuser`. На первом снимке форма Keycloak, на втором уже открытый GitLab.

![Вход в GitLab через Keycloak](images/03-keycloak-gitlab-login.jpeg)

![GitLab после входа](images/02-gitlab-signed-in.jpeg)

Затем открыл Grafana и выбрал вход через Keycloak. Пароль повторно вводить не пришлось, потому что сессия уже была. Чтобы показать форму входа на снимке, открыл её с `prompt=login`. В профиле Grafana видно, что учётная запись получила роль Viewer.

![Вход в Grafana через Keycloak](images/05-keycloak-grafana-login.jpeg)

![Grafana после входа](images/04-grafana-signed-in.jpeg)

![Профиль пользователя Grafana](images/06-grafana-profile.jpeg)

## nginx перед GitLab

Внешний nginx переводит HTTP на HTTPS и принимает запросы с самоподписанным сертификатом. Дальше он отправляет их на `gitlab:8929` по HTTP и передаёт исходную схему в `X-Forwarded-Proto`. Registry доступен по HTTPS на порту 5050. Правила лежат в gitlab.conf (`nginx/gitlab.conf`).

- `/users/sign_up` возвращает 403. Пользователи создаются при входе через Keycloak.
- Для страницы входа и маршрутов авторизации поставил лимит 10 запросов в минуту с burst 5. При превышении nginx отвечает 429. Это замедляет перебор паролей.
- `/admin` доступен с loopback и из частных сетей. На локальном стенде проверил запрет на `/users/sign_up`.

Проверил редирект и сравнил ответы обычной страницы с закрытым маршрутом:


На HTTP nginx вернул 301, вход по HTTPS открылся, а регистрация вернула 403.

![GitLab за nginx по HTTPS](images/07-nginx-https.jpeg)

![Запрет регистрации в GitLab](images/08-nginx-denied.jpeg)

## Запускаем pipeline

В проекте `root/lab6-service` зарегистрировал два раннера через `POST /api/v4/user/runners` и назначил им теги `static` и `dynamic`. Токены оставил в локальном `.env`. Compose подставляет токен в конфиг статического раннера (`runner-static/config.template.toml`). Для второго вручную поднял kind, подключил узел к сети Compose и создал секреты с сертификатом GitLab и токеном. Сам раннер установил через Helm с values.yaml (`runner-dynamic/values.yaml`).

- `dynamic` запускает `lint` и три группы тестов. Это независимые задания, поэтому их удобно выполнять параллельно в отдельных pod.
- `static` собирает образ, отправляет его в registry и проверяет `/healthz`. Сборщик сохраняет слои Docker в томе между запусками.

Статические задания подключаются к отдельному Docker builder через Unix socket. Поэтому в `build` и `verify` используется один и тот же сборщик, хотя сами задания запускаются в разных контейнерах. В pipeline (`app/.gitlab-ci.yml`) хватило указать адрес socket:

```yaml
DOCKER_HOST: unix:///run/lab6-docker/docker.sock
```

С Kubernetes было сложнее. Имя `gitlab.localhost` внутри pod указывало на loopback. Добавил адрес nginx `172.22.0.10` через `hostAliases`. Для скачивания кода отдельно указал тот же адрес в `http.curloptResolve`, так как Git использует libcurl со специальной обработкой `.localhost`.

Команды для установки раннера на новом кластере:

```powershell
$env:KUBECONFIG = "$env:TEMP\lab6-kubeconfig"
kind create cluster --name lab6 --image kindest/node:v1.32.0 --wait 180s
docker network connect lab5-gitlabnginxaccess_default lab6-control-plane
kubectl create namespace gitlab-runner
kubectl create secret generic gitlab-ca -n gitlab-runner --from-file=gitlab.localhost.crt
$token = ((Get-Content .env | Where-Object { $_ -like 'DYNAMIC_RUNNER_TOKEN=*' }) -split '=', 2)[1]
kubectl create secret generic dynamic-runner-token -n gitlab-runner "--from-literal=runner-token=$token" --from-literal=runner-registration-token=
helm repo add gitlab https://charts.gitlab.io
helm upgrade --install lab6-dynamic gitlab/gitlab-runner -n gitlab-runner --version 0.95.2 -f runner-dynamic/values.yaml
```

Если кластер и секреты уже есть, достаточно последней команды.

В pipeline №5 прошли все 6 заданий. В registry появились теги `d43f7617` и `latest`.

![Успешный pipeline №5](images/09-pipeline-runners.jpeg)

За pod следил из PowerShell:

```powershell
kubectl --kubeconfig "$env:TEMP\lab6-kubeconfig" get pods -n gitlab-runner -w
```

Одновременно работали три pod. С загруженными образами подготовка занимала 3–4 секунды, при первом запуске около 24 секунд. После заданий pod удалились, а менеджер и статический раннер остались запущены. Строки `Error` появились после `Terminating`. В GitLab все задания отмечены как успешные.

![Динамические pod под нагрузкой](images/10-dynamic-pods.png)

При повторном запуске пять шагов сборки взялись из кеша. Время задания `build` сократилось с 40,8 до 8,1 секунды. В первый запуск также входило скачивание служебного образа. Для частых сборок оставил бы статический раннер ради кеша. Для параллельных проверок удобнее Kubernetes: у каждого задания своё окружение, а после проверки pod освобождает ресурсы.

## Мониторинг nginx

Выбрал nginx, потому что через него идут запросы к GitLab и registry. Экспортёр читает `stub_status` по внутреннему порту 8080, Prometheus собирает метрики каждые 5 секунд. В Grafana вывел статус nginx и экспортёра, запросы в секунду и состояние соединений. Проверил в Prometheus, что `nginx_up = 1`.

Проверить сбор метрик можно из контейнера Prometheus:

```powershell
docker compose exec -T prometheus wget -qO- 'http://localhost:9090/api/v1/query?query=nginx_up'
```

Источник данных и дашборд (`grafana/dashboards/nginx.json`) Grafana подхватывает при запуске. На графике запросов использую `rate(nginx_http_requests_total[1m])`, чтобы видеть запросы в секунду. Активные соединения вынес отдельно и разбил по состояниям: чтение, запись и ожидание.

Для алертов выбрал три метрики:

- `up{job="nginx"} = 0` — Prometheus потерял связь с экспортёром, графики перестали обновляться.
- `nginx_up = 0` — экспортёр отвечает, но не может прочитать статистику nginx.
- Разница между приростом `nginx_connections_accepted` и `nginx_connections_handled` больше нуля за 5 минут — часть соединений не обрабатывается. Проверил бы лимиты и нагрузку.

![Мониторинг nginx в Grafana](images/11-nginx-dashboard.jpeg)

## Выводы

В этой лабе я настроил вход в GitLab и Grafana через один аккаунт Keycloak. Заодно разобрался, как nginx принимает HTTPS, передаёт запросы в GitLab и ограничивает доступ к отдельным страницам.

Больше всего времени ушло на раннеры. Kubernetes уже создавал pod, но задания падали на скачивании кода из-за того, как внутри pod разрешался адрес GitLab. Когда поправил адрес, стало видно, зачем нужны оба типа раннеров. На статическом повторная сборка прошла быстрее благодаря прогретому окружению и кешу слоёв. В Kubernetes удобно запускать несколько проверок одновременно и удалять их окружения после выполнения.

Для nginx собрал дашборд в Grafana. По нему можно увидеть, отвечает ли nginx, сколько запросов через него проходит и не перестал ли Prometheus получать данные от экспортёра.
