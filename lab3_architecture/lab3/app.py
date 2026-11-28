import os
import secrets
from collections import defaultdict

import httpx
import psycopg
from fastapi import FastAPI, Header, HTTPException, Query
from psycopg.rows import dict_row

from logic import build_report, chair_courses

app = FastAPI(title='Lab3: часы лекций студентов группы')
PG_DSN = os.environ['PG_DSN']
ES_URL = os.getenv('ES_URL', 'http://practice01-elasticsearch:9200')
INTERNAL_TOKEN = os.environ['INTERNAL_TOKEN']

# Тег из задания: в отчёт попадают только лекции со специальной дисциплиной кафедры.
SPECIAL_DISCIPLINE_TAG = 'специальная дисциплина'

# Каждый запрос к PostgreSQL обращается к одной таблице и не содержит JOIN:
# строки соединяются в Python (app.py и logic.py).

# 1. PostgreSQL: справочники. Шесть запросов, каждый к одной таблице.
SQL_COURSES = '''
    SELECT course_id, code, name, description, department_id
    FROM courses
    ORDER BY course_id
'''
SQL_SPECIALTIES = '''
    SELECT specialty_id, code, name, department_id
    FROM specialties
    ORDER BY specialty_id
'''
# Подразделения связаны внешними ключами: кафедра → факультет → институт.
SQL_DEPARTMENTS = '''
    SELECT department_id, faculty_id, name, short_name
    FROM departments
    ORDER BY department_id
'''
SQL_FACULTIES = '''
    SELECT faculty_id, institute_id, name
    FROM faculties
    ORDER BY faculty_id
'''
SQL_INSTITUTES = '''
    SELECT institute_id, name, short_name
    FROM institutes
    ORDER BY institute_id
'''
SQL_RELATIONS = '''
    SELECT source_course_id, target_course_id, relation_type
    FROM course_relations
    ORDER BY source_course_id, target_course_id
'''

# 2. PostgreSQL: группа. Четыре запроса по ключам: группа — по номеру, учебный план — по
# специальности, студенты — по группе, записи на курсы — по студентам.
SQL_GROUP = '''
    SELECT group_id, specialty_id, course_number, enrollment_year
    FROM student_groups
    WHERE group_number = %(group)s
'''
SQL_PLAN = '''
    SELECT course_id, semester, course_type
    FROM specialty_courses
    WHERE specialty_id = %(specialty_id)s
    ORDER BY course_id
'''
SQL_GROUP_STUDENTS = '''
    SELECT student_id, record_book_number, full_name, email, status
    FROM students
    WHERE group_id = %(group_id)s
    ORDER BY record_book_number
'''
SQL_ENROLLMENTS = '''
    SELECT student_id, course_id, enrollment_type, semester
    FROM student_courses
    WHERE student_id = ANY(%(student_ids)s::int[])
'''

# 4. PostgreSQL: расписание группы и посещаемость. Два запроса: группа и её студенты уже
# известны из шага 2, поэтому запросы идут сразу по их идентификаторам.
SQL_SCHEDULE = '''
    SELECT schedule_id, lesson_id
    FROM schedule
    WHERE group_id = %(group_id)s AND lesson_id = ANY(%(lesson_ids)s::int[])
'''
SQL_ATTENDANCE = '''
    SELECT student_id, schedule_id, status
    FROM attendance
    WHERE schedule_id = ANY(%(schedule_ids)s::int[])
      AND student_id = ANY(%(student_ids)s::int[])
'''

@app.get('/health')
def health():
    return {'status': 'ok'}

async def fetch_reference() -> dict:
    """1. PostgreSQL: справочники — курсы, специальности, подразделения и связи дисциплин.

    PostgreSQL — первоисточник: только здесь у курса и у специальности есть department_id,
    а кафедры, факультеты и институты связаны внешними ключами. Возвращает справочники,
    ключированные по первичному ключу, и все связи дисциплин.
    """
    async with await psycopg.AsyncConnection.connect(PG_DSN, row_factory=dict_row) as conn:
        async with conn.cursor() as cur:
            async def rows(query: str) -> list[dict]:
                await cur.execute(query)
                return await cur.fetchall()

            courses = await rows(SQL_COURSES)
            specialties = await rows(SQL_SPECIALTIES)
            departments = await rows(SQL_DEPARTMENTS)
            faculties = await rows(SQL_FACULTIES)
            institutes = await rows(SQL_INSTITUTES)
            relations = await rows(SQL_RELATIONS)
    return {
        'courses': {row['course_id']: row for row in courses},
        'specialties': {row['specialty_id']: row for row in specialties},
        'departments': {row['department_id']: row for row in departments},
        'faculties': {row['faculty_id']: row for row in faculties},
        'institutes': {row['institute_id']: row for row in institutes},
        'relations': relations,
    }

async def fetch_group(group: str, reference: dict) -> dict | None:
    """2. PostgreSQL: группа — курсы кафедры в учебном плане, студенты и записи на курсы.

    Группа найдена по номеру, её учебный план — по специальности, студенты — по группе,
    записи на курсы — по студентам. Возвращает группу, её специальность, курсы кафедры
    из учебного плана (с семестром и типом) и студентов с их записью на курсы.
    Если группы нет — None.
    """
    async with await psycopg.AsyncConnection.connect(PG_DSN, row_factory=dict_row) as conn:
        async with conn.cursor() as cur:
            await cur.execute(SQL_GROUP, {'group': group})
            row = await cur.fetchone()
            if row is None:
                return None
            specialty = reference['specialties'][row['specialty_id']]
            await cur.execute(SQL_PLAN, {'specialty_id': row['specialty_id']})
            plan = chair_courses(await cur.fetchall(), reference['courses'], specialty['department_id'])
            await cur.execute(SQL_GROUP_STUDENTS, {'group_id': row['group_id']})
            student_rows = await cur.fetchall()
            await cur.execute(SQL_ENROLLMENTS,
                              {'student_ids': [student['student_id'] for student in student_rows]})
            enrollments = await cur.fetchall()

    # Записи на курсы группируются по студентам: строки students и student_courses соединены по student_id.
    by_student = defaultdict(list)
    for enrollment in enrollments:
        by_student[enrollment['student_id']].append(enrollment)
    students = {}
    for student in student_rows:
        students[student['record_book_number']] = {
            'student_id': student['student_id'], 'full_name': student['full_name'],
            'email': student['email'], 'status': student['status'],
            'enrollments': {enrollment['course_id']: enrollment
                            for enrollment in by_student[student['student_id']]}}
    return {'group_id': row['group_id'], 'course_number': row['course_number'],
            'enrollment_year': row['enrollment_year'], 'specialty': specialty, 'plan': plan,
            'students': students}

async def fetch_tagged_lectures(course_codes: list[str], tag: str) -> list[dict]:
    """3. Elasticsearch: лекции курсов кафедры с заданным тегом.

    Теги — это метаданные поискового индекса: отбор по тегу идёт по инвертированному индексу.
    Возвращает лекции (lesson_id, course_code, title) заданных курсов.
    """
    if not course_codes:
        return []
    es_query = {
        'size': 1000,
        '_source': ['lesson_id', 'course_code', 'title'],
        'query': {'bool': {'filter': [
            {'terms': {'course_code': course_codes}},
            {'term': {'lesson_type': 'lecture'}},
            {'term': {'tags': tag}},
        ]}},
    }
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.post(f'{ES_URL}/lab3_learning_content/_search', json=es_query)
        response.raise_for_status()
        return [hit['_source'] for hit in response.json()['hits']['hits']]

async def fetch_timetable(group: dict, lesson_ids: list[int]) -> dict:
    """4. PostgreSQL: расписание группы и посещаемость студентов.

    Расписание и посещаемость — транзакционные данные, их хранит PostgreSQL. Группа и её
    студенты уже известны из шага 2, поэтому оба запроса идут сразу по их идентификаторам.
    Возвращает занятия заданных лекций в расписании группы и отметки «студент — занятие».
    """
    student_ids = sorted(student['student_id'] for student in group['students'].values())
    async with await psycopg.AsyncConnection.connect(PG_DSN, row_factory=dict_row) as conn:
        async with conn.cursor() as cur:
            await cur.execute(SQL_SCHEDULE, {'group_id': group['group_id'], 'lesson_ids': lesson_ids})
            schedule = await cur.fetchall()
            await cur.execute(SQL_ATTENDANCE, {'schedule_ids': [row['schedule_id'] for row in schedule],
                                                'student_ids': student_ids})
            attendance = {(row['student_id'], row['schedule_id']): row['status']
                          for row in await cur.fetchall()}
    return {'schedule': schedule, 'attendance': attendance}

@app.get('/report')
async def report(group: str=Query(min_length=1, max_length=20), tag: str=Query(default=SPECIAL_DISCIPLINE_TAG, min_length=1, max_length=50), x_internal_token: str|None=Header(None)):
    if not x_internal_token or not secrets.compare_digest(x_internal_token, INTERNAL_TOKEN):
        raise HTTPException(403, 'Forbidden')
    try:
        # 1. PostgreSQL: справочники — курсы, специальности, подразделения и связи дисциплин
        reference = await fetch_reference()
        # 2. PostgreSQL: группа — курсы кафедры в учебном плане, студенты и записи на курсы
        group_data = await fetch_group(group, reference)
        if group_data is None:
            raise HTTPException(404, 'Group not found')
        course_codes = sorted({row['course_code'] for row in group_data['plan']})
        record_books = sorted(group_data['students'])
        steps = {'1_postgresql_courses':len(reference['courses']),
                 '1_postgresql_specialties':len(reference['specialties']),
                 '1_postgresql_units':sum(len(reference[name]) for name in ('departments', 'faculties', 'institutes')),
                 '1_postgresql_relations':len(reference['relations']),
                 '2_postgresql_chair_courses':len(group_data['plan']),
                 '2_postgresql_students':len(record_books),
                 '2_postgresql_enrollments':sum(len(student['enrollments']) for student in group_data['students'].values())}

        # 3. Elasticsearch: лекции курсов кафедры с заданным тегом
        lectures = await fetch_tagged_lectures(course_codes, tag)
        # 4. PostgreSQL: расписание группы и посещаемость студентов
        timetable = await fetch_timetable(group_data, sorted({lecture['lesson_id'] for lecture in lectures}))
        steps.update({'3_elasticsearch_lectures':len(lectures),
                      '4_postgresql_scheduled_lectures':len(timetable['schedule']),
                      '4_postgresql_attendance_rows':len(timetable['attendance'])})

        result = build_report(group, tag, reference, group_data, lectures, timetable)
        result['steps'] = steps
        return result
    except psycopg.Error:
        raise HTTPException(502, 'PostgreSQL request failed')
    except httpx.HTTPError:
        raise HTTPException(502, 'Elasticsearch request failed')
