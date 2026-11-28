import os
import secrets

from fastapi import FastAPI, Header, HTTPException, Query
from neo4j import AsyncGraphDatabase
from neo4j.exceptions import GqlError

from logic import build_report, select_plan

app = FastAPI(title='Lab2: необходимая аудитория для лекций')
NEO4J_URL = os.getenv('NEO4J_URL', 'bolt://practice01-neo4j:7687')
NEO4J_USER = os.getenv('NEO4J_USER', 'neo4j')
NEO4J_PASSWORD = os.environ['NEO4J_PASSWORD']
# Без настройки драйвер повторяет подключение 30–60 с, а шлюз ждёт ответ lab2 только 25 с.
# Поэтому все ожидания Neo4j ограничены пятью секундами: при аварии пользователь быстро получит 502.
NEO4J_DRIVER_CONFIG = {
    'connection_timeout': 5,             # одно подключение по TCP
    'connection_acquisition_timeout': 5,  # ожидание свободного соединения из пула
    'max_transaction_retry_time': 5,      # общий бюджет повторов запроса
}
INTERNAL_TOKEN = os.environ['INTERNAL_TOKEN']

# Все данные отчёта берутся из одного хранилища — Neo4j. Шесть запросов к графу.

# 1. Занятия курсов: текст и технические средства — свойства узла Lesson.
# Признак требований — заполненное свойство equipment у лекции.
CYPHER_LESSONS = '''
    MATCH (c:Course)-[:HAS_LESSON]->(l:Lesson)
    RETURN c.course_id AS course_id, l.lesson_id AS lesson_id, l.title AS title,
           l.description AS description, l.equipment AS equipment,
           l.order_number AS order_number, l.lesson_type AS lesson_type,
           l.lesson_type = 'lecture' AND l.equipment IS NOT NULL AND trim(l.equipment) <> ''
               AS technical_requirements
    ORDER BY course_id, order_number
'''

# 2. Учебный план: группы заданного года обучения, в плане которых курс стоит в заданном семестре.
# Семестр хранится на ребре PLAN_INCLUDES, год обучения — в свойстве группы course_number.
CYPHER_PLAN = '''
    MATCH (g:Group {course_number: $year})-[:BELONGS_TO]->(sp:Specialty)
          -[plan:PLAN_INCLUDES {semester: $semester}]->(c:Course)
    WHERE c.course_id IN $course_ids
    RETURN c.course_id AS course_id, c.code AS course_code,
           plan.course_type AS course_type, g.name AS group_name
'''

# 3. Слушатели: студенты этих групп, записанные на курс (STUDIES — обязательный, CHOOSES — электив).
# Здесь же размер группы — число рёбер MEMBER_OF.
CYPHER_LISTENERS = '''
    MATCH (g:Group {course_number: $year})<-[:MEMBER_OF]-(s:Student)-[:STUDIES|CHOOSES]->(c:Course)
    WHERE c.course_id IN $course_ids
    RETURN c.course_id AS course_id, g.name AS group_name, count(DISTINCT s) AS listeners,
           count { ()-[:MEMBER_OF]->(g) } AS group_size
'''

# 4. Занятия: узлы Schedule этих лекций в группах, у которых курс есть в плане этого семестра.
# С узлами Lesson и Group узел Schedule связан только совпадением свойств lesson_title и group.
# Номер занятия и отметки посещения из графа не берём: они не совпадают с PostgreSQL.
CYPHER_CLASSES = '''
    MATCH (c:Course)-[:HAS_LESSON]->(l:Lesson)
    WHERE c.course_id IN $course_ids AND l.lesson_id IN $lesson_ids
    MATCH (g:Group {course_number: $year})-[:BELONGS_TO]->(sp:Specialty)
          -[plan:PLAN_INCLUDES {semester: $semester}]->(c)
    MATCH (sch:Schedule)
    WHERE sch.lesson_title = l.title AND sch.group = g.name
    RETURN l.lesson_id AS lesson_id, sch.group AS group_name, sch.date AS lesson_date,
           sch.start_time AS start_time, sch.end_time AS end_time, sch.room AS room
'''

# 5. Полная информация о курсе: сам курс и цепочка подразделений в один обход
# курс → кафедра → факультет → институт → вуз.
CYPHER_UNITS = '''
    MATCH (c:Course)-[:TAUGHT_BY]->(d:Department)-[:BELONGS_TO]->(f:Faculty)
          -[:PART_OF]->(i:Institute)-[:PART_OF]->(u:University)
    WHERE c.course_id IN $course_ids
    RETURN c.course_id AS course_id, c.code AS code, c.name AS name, c.description AS description,
           d.name AS department_name, d.short_name AS department_short_name,
           f.name AS faculty_name, i.name AS institute_name, i.short_name AS institute_short_name,
           u.name AS university_name, u.short_name AS university_short_name, u.city AS university_city
'''

# 6. Связи курса с другими дисциплинами: курс может быть источником ребра или его целью.
CYPHER_RELATIONS = '''
    MATCH (a:Course)-[r:PREREQUISITE_OF|CONTINUATION_OF|RELATED_TO]->(b:Course)
    WHERE a.course_id IN $course_ids OR b.course_id IN $course_ids
    RETURN a.course_id AS source_course_id, a.code AS source_course_code,
           b.course_id AS target_course_id, b.code AS target_course_code, type(r) AS relation_type
    ORDER BY source_course_id, target_course_id
'''

@app.get('/health')
def health():
    return {'status': 'ok'}

async def fetch_lessons() -> list[dict]:
    """1. Neo4j: занятия курсов с описанием и техническими средствами.

    Возвращает все занятия курсов; у лекции с заполненным equipment признак
    technical_requirements = true (в отчёт попадают только такие).
    """
    async with AsyncGraphDatabase.driver(NEO4J_URL, auth=(NEO4J_USER, NEO4J_PASSWORD),
                                         **NEO4J_DRIVER_CONFIG) as driver:
        result = await driver.execute_query(CYPHER_LESSONS)
        return [record.data() for record in result.records]

async def fetch_graph(course_ids: list[int], lecture_courses: dict[int, int],
                      semester: int, year: int, course: str | None) -> dict:
    """2–6. Neo4j: учебный план, слушатели, занятия, подразделения и связи курсов.

    Возвращает:
    plan — группы этого года, у которых курс есть в плане этого семестра;
    listeners — сколько студентов каждой группы записаны на курс и размер группы;
    classes — занятия лекций в расписании: дата, время, аудитория;
    units — курс и его цепочка подразделений;
    relations — связи курсов.
    """
    graph = {'plan': [], 'listeners': [], 'classes': [], 'units': [], 'relations': []}
    async with AsyncGraphDatabase.driver(NEO4J_URL, auth=(NEO4J_USER, NEO4J_PASSWORD),
                                         **NEO4J_DRIVER_CONFIG) as driver:
        async def rows(query: str, **params) -> list[dict]:
            result = await driver.execute_query(query, **params)
            return [record.data() for record in result.records]

        plan = select_plan(await rows(CYPHER_PLAN, year=year, semester=semester, course_ids=course_ids), course)
        graph['plan'] = plan
        if not plan:
            return graph
        course_ids = sorted({row['course_id'] for row in plan})
        lesson_ids = sorted(lesson_id for lesson_id, course_id in lecture_courses.items()
                            if course_id in course_ids)
        graph['listeners'] = await rows(CYPHER_LISTENERS, year=year, course_ids=course_ids)
        graph['classes'] = await rows(CYPHER_CLASSES, year=year, semester=semester,
                                      course_ids=course_ids, lesson_ids=lesson_ids)
        graph['units'] = await rows(CYPHER_UNITS, course_ids=course_ids)
        graph['relations'] = await rows(CYPHER_RELATIONS, course_ids=course_ids)
    return graph

@app.get('/report')
async def report(semester: int=Query(ge=1, le=12), year: int=Query(ge=1, le=6), course: str|None=Query(None, max_length=20), x_internal_token: str|None=Header(None)):
    if not x_internal_token or not secrets.compare_digest(x_internal_token, INTERNAL_TOKEN):
        raise HTTPException(403, 'Forbidden')
    try:
        # 1. Neo4j: занятия курсов; лекции с требованиями к техническим средствам
        lessons = await fetch_lessons()
        lectures = [lesson for lesson in lessons if lesson['technical_requirements']]
        lecture_courses = {lecture['lesson_id']: lecture['course_id'] for lecture in lectures}
        steps = {'1_neo4j_lectures':len(lectures)}
        if not lectures:
            return {'semester':semester,'year':year,'course':course,'courses':[], 'steps':steps}

        # 2. Neo4j: группы этого года с курсом в плане этого семестра, слушатели,
        #    занятия, подразделения и связи курсов
        graph = await fetch_graph(sorted(set(lecture_courses.values())), lecture_courses, semester, year, course)
        steps.update({'2_neo4j_plan_rows':len(graph['plan']),'2_neo4j_groups':len({row['group_name'] for row in graph['plan']}),
                      '2_neo4j_classes':len(graph['classes']), '2_neo4j_units':len(graph['units']),
                      '2_neo4j_group_sizes':len(graph['listeners']), '2_neo4j_relations':len(graph['relations'])})
        if not graph['plan']:
            return {'semester':semester,'year':year,'course':course,'courses':[], 'steps':steps}

        result = build_report(semester, year, course, lessons, graph)
        result['steps'] = steps
        return result
    except GqlError:
        raise HTTPException(502, 'Neo4j request failed')
