import os
from datetime import date
from fastapi import FastAPI, Header, HTTPException, Query
import httpx
import psycopg
from psycopg.rows import dict_row
import redis.asyncio
from neo4j import AsyncGraphDatabase
from neo4j.exceptions import GqlError

from logic import compute_attendance, week_start

app = FastAPI(title='Lab1: lowest lecture attendance')
ES_URL = os.getenv('ES_URL', 'http://practice01-elasticsearch:9200')
NEO4J_URL = os.getenv('NEO4J_URL', 'bolt://practice01-neo4j:7687')
NEO4J_USER = os.getenv('NEO4J_USER', 'neo4j')
NEO4J_PASSWORD = os.environ['NEO4J_PASSWORD']
# Без настройки драйвер повторяет подключение 30–60 с, а шлюз ждёт ответ lab1 только 25 с.
# Поэтому все ожидания Neo4j ограничены пятью секундами: при аварии пользователь быстро получит 502.
NEO4J_DRIVER_CONFIG = {
    'connection_timeout': 5,             # одно подключение по TCP
    'connection_acquisition_timeout': 5,  # ожидание свободного соединения из пула
    'max_transaction_retry_time': 5,      # общий бюджет повторов запроса
}
PG_DSN = os.environ['PG_DSN']
REDIS_URL = os.environ['REDIS_URL']
INTERNAL_TOKEN = os.environ['INTERNAL_TOKEN']

# 3. PostgreSQL: три запроса, каждый к одной таблице, без единого JOIN.
# Соединение строк выполняется в Python — функция compute_attendance в logic.py.
SQL_SCHEDULE = '''
    SELECT schedule_id, lesson_id, group_id, lesson_date
    FROM schedule
    WHERE lesson_id = ANY(%(lesson_ids)s::int[])
      AND lesson_date BETWEEN %(date_from)s AND %(date_to)s
'''
SQL_STUDENTS = '''
    SELECT student_id, record_book_number, group_id
    FROM students
    WHERE record_book_number = ANY(%(record_books)s::text[])
'''
SQL_ATTENDANCE = '''
    SELECT student_id, schedule_id, week_start_date, status
    FROM attendance
    WHERE schedule_id = ANY(%(schedule_ids)s::int[])
      AND student_id = ANY(%(student_ids)s::int[])
      AND week_start_date BETWEEN %(week_from)s AND %(week_to)s
'''

@app.get('/health')
def health():
    return {'status': 'ok'}

async def search_lectures(term: str) -> list[dict]:
    """1. Elasticsearch: Поиск фразы по полному тексту. Возвращает найденные лекции.

    ES отвечает на вопрос «где находится фраза?» и для каждой лекции предоставляет два идентификатора:
    lesson_id (необходим PostgreSQL для учета посещаемости) и course_code —
    идентификатор курса (необходим Neo4j для работы со студентами этого курса).
    В индексе отсутствует числовой идентификатор курса (course_id); курс идентифицируется по коду (course_code).
    """
    # Поиск выполняется только по лекциям: `filter` сужает круг результатов, не влияя при этом на показатель релевантности.
    es_query = {
        'size': 1000,
        '_source': ['lesson_id', 'title', 'course_code', 'course_name', 'lesson_type'],
        'query': {
            'bool': {
                'must': [{'multi_match': {
                    'query': term,
                    'fields': ['title^3', 'description^2', 'content_text', 'tags'],
                    'type': 'phrase',
                }}],
                'filter': [{'term': {'lesson_type': 'lecture'}}],
            }
        },
    }
    async with httpx.AsyncClient(timeout=15) as client:
        er = await client.post(f'{ES_URL}/lab3_learning_content/_search', json=es_query)
        er.raise_for_status()
        return [h['_source'] for h in er.json()['hits']['hits']]


async def fetch_enrollments(course_codes: list[str]) -> list[dict]:
    """2. Neo4j: студенты, записанные на найденные курсы.

    Join «студент — курс» делает граф: нашли узлы Course по коду и идём по входящим
    рёбрам STUDIES (обязательная дисциплина) и CHOOSES (электив) к узлам Student.
    Возвращает список пар «зачётка — курс»: record_book, full_name, status, course_code.
    """
    # record_book (номер зачётки) — общий идентификатор студента для Neo4j, PostgreSQL и Redis.
    query = '''
        MATCH (c:Course) WHERE c.code IN $codes
        MATCH (c)<-[:STUDIES|CHOOSES]-(s:Student)
        RETURN s.record_book AS record_book, s.full_name AS full_name,
               s.status AS status, c.code AS course_code
    '''
    async with AsyncGraphDatabase.driver(NEO4J_URL, auth=(NEO4J_USER, NEO4J_PASSWORD),
                                         **NEO4J_DRIVER_CONFIG) as driver:
        result = await driver.execute_query(query, codes=course_codes)
        return [record.data() for record in result.records]


async def fetch_attendance_facts(record_books: list[str], lesson_ids: list[int],
                                 date_from: date, date_to: date) -> dict:
    """3. PostgreSQL: исходные строки для расчёта посещаемости, без JOIN.

    Три запроса, каждый к одной таблице: занятия найденных лекций в периоде,
    студенты с данными зачётками (их student_id и группа), строки посещаемости.
    Таблица attendance партиционирована по week_start_date — фильтр по неделе
    оставляет в работе только нужные партиции.
    """
    async with await psycopg.AsyncConnection.connect(PG_DSN, row_factory=dict_row) as conn:
        async with conn.cursor() as cur:
            await cur.execute(SQL_SCHEDULE, {'lesson_ids': lesson_ids, 'date_from': date_from, 'date_to': date_to})
            schedule = await cur.fetchall()
            await cur.execute(SQL_STUDENTS, {'record_books': record_books})
            students = await cur.fetchall()
            await cur.execute(SQL_ATTENDANCE, {
                'schedule_ids': [row['schedule_id'] for row in schedule],
                'student_ids': [row['student_id'] for row in students],
                'week_from': week_start(date_from), 'week_to': week_start(date_to),
            })
            attendance = await cur.fetchall()
    return {'schedule': schedule, 'students': students, 'attendance': attendance}


async def fetch_profiles(record_books: list[str]) -> dict[str, dict]:
    """4. Redis: карточки студентов, для которых PostgreSQL посчитал посещаемость.

    Ключ lab3:student:<зачётка> — это hash с полями full_name, group, specialty,
    department, email, status. Все ключи читаются одним запросом (pipeline).
    Возвращает словарь «зачётка → карточка»; если карточки нет, зачётки в нём не будет.
    """
    profiles = {}
    async with redis.asyncio.from_url(REDIS_URL, decode_responses=True, socket_timeout=1) as r:
        async with r.pipeline(transaction=False) as pipe:
            for record_book in record_books:
                pipe.hgetall(f'lab3:student:{record_book}')
            for record_book, profile in zip(record_books, await pipe.execute()):
                if profile:
                    profiles[record_book] = profile
    return profiles


def report_row(attendance: dict, card: dict | None) -> dict:
    """Строка отчёта: посещаемость из PostgreSQL + карточка студента из Redis."""
    card = card or {}
    return {
        'record_book_number': attendance['record_book_number'],
        'full_name': card.get('full_name'),
        'email': card.get('email'),
        'student_status': card.get('status'),
        'group_number': card.get('group'),
        'specialty': card.get('specialty'),
        'department': card.get('department'),
        'scheduled_lectures': attendance['scheduled_lectures'],
        'attended_lectures': attendance['attended_lectures'],
        'attendance_percent': attendance['attendance_percent'],
        'profile_found': bool(card),
    }

@app.get('/report')
async def report(term: str=Query(min_length=1, max_length=200), date_from: date=Query(), date_to: date=Query(), x_internal_token: str|None=Header(None)):
    import secrets
    if not x_internal_token or not secrets.compare_digest(x_internal_token, INTERNAL_TOKEN):
        raise HTTPException(403, 'Forbidden')
    if date_from > date_to:
        raise HTTPException(422, 'date_from must be <= date_to')
    try:
        # 1. Elasticsearch: лекции, найденные по фразе, и идентификатор курса каждой лекции
        lectures = await search_lectures(term)
        lecture_courses = {int(l['lesson_id']): l['course_code'] for l in lectures
                           if l.get('lesson_id') is not None and l.get('course_code')}
        lesson_ids = sorted(lecture_courses)
        course_codes = sorted(set(lecture_courses.values()))
        if not lesson_ids:
            return {'term':term,'period':{'from':str(date_from),'to':str(date_to)},
                    'matched_lectures':[], 'matched_courses':[], 'total_students':0, 'students':[],
                    'steps':{'1_elasticsearch_hits':0, '1_elasticsearch_courses':0}}
        # 2. Neo4j: кто записан на найденные курсы (join «студент — курс» делает граф)
        enrollments = await fetch_enrollments(course_codes)
        record_books = sorted({e['record_book'] for e in enrollments})
        # 3. PostgreSQL: строки трёх таблиц по отдельности, соединение и расчёт — в logic.py
        facts = await fetch_attendance_facts(record_books, lesson_ids, date_from, date_to)
        computed = compute_attendance(lecture_courses, enrollments, facts)
        # 4. Redis: карточки студентов итоговой десятки (сортировке профиль не нужен)
        top = computed[:10]
        profiles = await fetch_profiles([row['record_book_number'] for row in top])
        students = [report_row(row, profiles.get(row['record_book_number'])) for row in top]
        return {'term':term,'period':{'from':str(date_from),'to':str(date_to)},
                'matched_lectures':lectures,
                'matched_courses':course_codes,
                'total_students':len(students),'students':students,
                'steps':{'1_elasticsearch_hits':len(lectures),'1_elasticsearch_courses':len(course_codes),
                         '2_neo4j_enrollments':len(enrollments),'2_neo4j_students':len(record_books),
                         '3_postgresql_schedule_rows':len(facts['schedule']),
                         '3_postgresql_attendance_rows':len(facts['attendance']),
                         '3_postgresql_students_computed':len(computed),
                         '4_redis_profiles':len(profiles)}}
    except httpx.HTTPError:
        raise HTTPException(502, 'Elasticsearch request failed')
    except GqlError:
        raise HTTPException(502, 'Neo4j request failed')
    except psycopg.Error:
        raise HTTPException(502, 'PostgreSQL request failed')
    except redis.RedisError:
        raise HTTPException(502, 'Redis request failed')
