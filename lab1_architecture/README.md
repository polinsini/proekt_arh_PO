# ЛР №1 — 10 студентов с минимальной посещаемостью лекций по фразе

## Что реализовано

`gateway` — FastAPI: выдаёт JWT по `/auth/login`, проверяет JWT на `/api/lab1/low-attendance` и проксирует запрос в сервис. `lab1` — отдельный контейнер, собирает отчёт четырьмя запросами по очереди, каждый в свою базу:

| Шаг | База | Что делает | Что отдаёт |
|-----|------|------------|------------|
| 1 | Elasticsearch, индекс `lab3_learning_content` | полнотекстовый поиск фразы в лекциях | найденные лекции: `lesson_id` и идентификатор курса `course_code` |
| 2 | Neo4j | join «студент — курс» по идентификатору курса: обход рёбер `STUDIES` и `CHOOSES` | студентов курса: номер зачётки, ФИО, статус |
| 3 | PostgreSQL, база `practice_db` | три запроса без JOIN, каждый к одной таблице: `schedule`, `students`, `attendance` | исходные строки; соединение строк и расчёт процентов выполняются в Python (`lab1/logic.py`) |
| 4 | Redis | читает карточки студентов по ключам `lab3:student:<зачётка>` | ФИО, группа, специальность, кафедра, почта, статус |

MongoDB в этом запросе не участвует. Схемы: `diagrams/C4.md` — контейнеры и базы, `diagrams/DFD.md` — порядок шагов.

**Никакие таблицы, индексы или данные исходных БД проект не меняет.** Он читает существующие данные. `rebuild_all.sh` перед работой запускается отдельно, если необходимо заполнить БД.

## Структура кода

- `lab1/app.py` — четыре шага (`search_lectures`, `fetch_enrollments`, `fetch_attendance_facts`, `fetch_profiles`) и `/report`, который проходит их по порядку.
- `lab1/logic.py` — расчёт посещаемости без обращения к базам: соединяет строки трёх таблиц и считает проценты.
- `gateway/app.py` — JWT и проксирование.
- `tests/test_logic.py` — расчёт на маленьких наборах данных, базы не нужны.
- `tests/test_query.py` — порядок шагов и отсутствие JOIN в запросах к PostgreSQL.

## Запуск на macOS

1. Запустите существующие пять БД привычными `docker compose up -d` в их папках. Убедитесь, что контейнеры называются `practice01-postgres`, `practice01-redis`, `practice01-mongodb`, `practice01-neo4j`, `practice01-elasticsearch`.
2. Создайте общую Docker-сеть и подключите к ней требуемые БД (каждый `connect` выполняется лишь один раз; ошибка `already exists` безопасна):

```bash
docker network create lab1-shared
docker network connect lab1-shared practice01-postgres
docker network connect lab1-shared practice01-elasticsearch
docker network connect lab1-shared practice01-redis
docker network connect lab1-shared practice01-neo4j
```

3. В папке с этой работой:

```bash
cp .env.example .env
# В .env замените секреты, пароли баз данных и демо-пароль.
# Подобрать надёжные секреты: openssl rand -hex 32
docker compose up --build -d
docker compose ps
```

4. Откройте http://localhost:8000/docs (Swagger UI). Выдайте JWT:

```bash
curl -sS -X POST http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"student","password":"ПАРОЛЬ_ИЗ_ENV"}'
```

5. Вставьте выданный `access_token` в запрос (или в Swagger нажмите `Authorize` при наличии UI auth controls):

```bash
TOKEN='ВСТАВЬТЕ_ACCESS_TOKEN'
curl -sS -G http://localhost:8000/api/lab1/low-attendance \
  -H "Authorization: Bearer $TOKEN" \
  --data-urlencode 'term=архитектура' \
  --data-urlencode 'date_from=2026-09-21' \
  --data-urlencode 'date_to=2026-09-27'
```

## Проверка шагов

- `GET /health` — API Gateway работает.
- `POST /auth/login` — получен JWT; без него отчёт должен отвечать 401.
- Шаг 1, Elasticsearch: Kibana Dev Tools — `GET lab3_learning_content/_count`; полнотекстовый запрос по `архитектура` находит две лекции (`09.ПАС` и `09.Web`).
- Шаг 2, Neo4j Browser (http://localhost:7474): `MATCH (c:Course {code:'09.ПАС'})<-[:STUDIES|CHOOSES]-(s:Student) RETURN count(s);` — 478 студентов.
- Шаг 3, PostgreSQL: pgAdmin — `SELECT COUNT(*) FROM attendance;` (6000), `SELECT COUNT(*) FROM schedule;` (204).
- Шаг 4, Redis: `docker exec practice01-redis redis-cli -a mypassword --no-auth-warning HGETALL lab3:student:01001`.
- `GET /api/lab1/low-attendance` — JSON: `matched_lectures`, `matched_courses`, `students`, `steps` (счётчики всех четырёх шагов), процент посещения и период.
- `docker compose logs gateway lab1` — диагностические сообщения при ошибках подключения.
- Тесты: `python3 -m pytest tests` — запускаются без баз.

## Правила расчёта

- Отбираются **только лекции**, для которых Elasticsearch нашёл заданную фразу в `title`, `description`, `content_text` или `tags`. Фраза ищется целиком: её слова должны стоять рядом.
- Берутся студенты, записанные на курс найденной лекции (в Neo4j это рёбра `STUDIES` или `CHOOSES`).
- Занятие засчитывается студенту, если оно стоит в расписании **его группы** в заданном периоде и есть строка посещаемости за неделю этого занятия со статусом `attended` или `missed`.
- Процент = `посещено / запланировано * 100`, с округлением до двух знаков.
- Студенты без учтённых занятий в отчёт не попадают.
- Порядок: процент по возрастанию, при равенстве — больше занятий, затем ФИО по алфавиту, у полных тёзок — по номеру зачётки. Итог — 10 студентов.
- Для имеющегося примера данных все занятия относятся к 21.09–02.10.2026; запрос вне этих дат возвращает пустой список.
- Поле `matched_lectures` показывает найденные лекции независимо от даты. Поле `students` — результат отбора по периоду.

## Ограничения и важные замечания

- Из `rebuild_all.sh` известны пути к исходным файлам, но сами `init_lab3.*` здесь не предоставлены. Поэтому ожидается, что схемы/индексы в БД соответствуют практической №3 и `practice3.docx`. Проверяйте реальные имена таблиц в pgAdmin.
- В индексе Elasticsearch нет числового `course_id`, курс идентифицируется полем `course_code`. У узла `Course` в Neo4j свойство `code` имеет то же значение.
- Не для каждой фразы есть лекции: «архитектура», «алгоритмы», «тестирование» находятся, а «базы данных» встречаются только в тексте лабораторной работы — отчёт будет пустым.
- Elasticsearch для поиска возвращает до 1000 документов; для крупной базы потребуется `search_after` / пагинация.
- Если любая из четырёх баз недоступна, отчёт отвечает 502 с именем базы в сообщении. Neo4j ждёт не дольше 7 секунд (таймауты `NEO4J_DRIVER_CONFIG`), остальные базы — доли секунды.
- В карточке Redis нет факультета, института и вуза, поэтому этих полей в отчёте больше нет: раньше они приходили из PostgreSQL через JOIN.
- У 266 студентов из 1000 почта в карточке Redis записана в другой транслитерации, чем в PostgreSQL. В отчёт попадает вариант из Redis.
- Здесь используется учебный аккаунт из .env; для production нужна БД пользователей, хеширование паролей, управление ролями, HTTPS.
- `lab1` внутри Docker не публикует порт наружу и проверяет `X-Internal-Token`; только `gateway` доступен с хоста.
- Схема не требует синхронизации/CDC, поскольку это ЛР №1, а CDC вводится в следующих лабораторных работах.
