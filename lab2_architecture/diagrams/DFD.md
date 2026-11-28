# ЛР №2 — диаграмма потоков данных (нотация Йордана–Кода)

Хранилище одно — `D1 Neo4j`. Процессы 2–7 — это шесть запросов к графу в `lab2/app.py`, процесс 8 — `build_report` в `lab2/logic.py`.

```mermaid
flowchart TD
  U["Внешняя сущность: пользователь"] -->|"Семестр, год обучения, курс, JWT"| P1(["1. Проверить JWT и параметры"])

  P1 -->|"Семестр, год обучения"| P2(["2. Взять занятия курсов и отобрать лекции с требованиями к техническим средствам"])
  P2 <-->|"Lesson: title, description, equipment, order_number"| D1[("D1 Neo4j")]

  P2 -->|"course_id и lesson_id лекций"| P3(["3. Найти группы года, у которых курс стоит в плане семестра"])
  P3 <-->|"PLAN_INCLUDES, BELONGS_TO, Group.course_number"| D1

  P3 -->|"course_id и названия групп"| P4(["4. Посчитать слушателей курса и размер группы"])
  P4 <-->|"STUDIES, CHOOSES, MEMBER_OF"| D1

  P4 -->|"lesson_id и названия групп"| P5(["5. Найти занятия лекций в расписании"])
  P5 <-->|"Schedule: date, start_time, end_time, room"| D1

  P5 -->|"course_id"| P6(["6. Взять курс и его подразделения"])
  P6 <-->|"TAUGHT_BY, BELONGS_TO, PART_OF"| D1

  P6 -->|"course_id"| P7(["7. Взять связи курса с другими курсами"])
  P7 <-->|"PREREQUISITE_OF, CONTINUATION_OF, RELATED_TO"| D1

  P7 -->|"Данные шести запросов"| P8(["8. Собрать отчёт: на сколько слушателей нужна аудитория"])
  P8 -->|"Полная информация о курсе, лекции, слушатели"| U
```

| Процесс | Где в коде | Что читает из D1 |
|---------|------------|------------------|
| 1 | `gateway/app.py` — `require_token` | — |
| 2 | `CYPHER_LESSONS` | узлы `Lesson`, ребро `HAS_LESSON` |
| 3 | `CYPHER_PLAN` | `Group`, `Specialty`, `Course`, ребро `PLAN_INCLUDES` с семестром |
| 4 | `CYPHER_LISTENERS` | `Student`, рёбра `MEMBER_OF`, `STUDIES`, `CHOOSES` |
| 5 | `CYPHER_CLASSES` | узлы `Schedule` (совпадение `lesson_title` и `group`) |
| 6 | `CYPHER_UNITS` | `Department`, `Faculty`, `Institute`, `University` |
| 7 | `CYPHER_RELATIONS` | рёбра между курсами |
| 8 | `logic.py` — `build_report` | — (чистая логика, базу не читает) |
