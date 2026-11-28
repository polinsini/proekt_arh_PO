import re
from pathlib import Path

LAB3 = Path(__file__).parents[1] / 'lab3' / 'app.py'
REQUIREMENTS = Path(__file__).parents[1] / 'lab3' / 'requirements.txt'
COMPOSE = Path(__file__).parents[1] / 'compose.yaml'
GATEWAY = Path(__file__).parents[1] / 'gateway' / 'app.py'


def read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def test_only_postgresql_and_elasticsearch_are_used():
    # ни драйверов, ни параметров подключения к другим базам
    for path in (LAB3, REQUIREMENTS, COMPOSE):
        for other in ('neo4j', 'mongo', 'redis'):
            assert not re.search(other, read(path), flags=re.I), f'{other} in {path.name}'
    assert 'psycopg' in read(LAB3) and 'httpx' in read(LAB3)


def test_postgresql_queries_touch_one_table_without_join():
    # запросы к PostgreSQL лежат в константах SQL_*: шесть к справочникам, четыре к группе, два к расписанию
    queries = re.findall(r"SQL_\w+ = '''(.*?)'''", read(LAB3), flags=re.S)
    assert len(queries) == 12
    for query in queries:
        assert not re.search(r'\bJOIN\b', query, flags=re.I), query
        assert len(re.findall(r'\bFROM\b', query, flags=re.I)) == 1, query   # одна таблица, без подзапросов


def test_group_is_found_by_keys():
    src = read(LAB3)
    # группа — по номеру, учебный план — по специальности, студенты — по группе, записи — по студентам
    assert 'WHERE group_number = %(group)s' in src
    assert 'WHERE specialty_id = %(specialty_id)s' in src
    assert 'FROM specialty_courses' in src
    assert 'WHERE group_id = %(group_id)s' in src
    assert 'FROM student_courses' in src
    # курсы кафедры отбираются в Python: кафедра курса сравнивается с кафедрой специальности
    assert "courses[row['course_id']]['department_id'] == chair_id" in read(LAB3.with_name('logic.py'))


def test_elasticsearch_selects_lectures_by_tag():
    src = read(LAB3)
    assert "{'term': {'lesson_type': 'lecture'}}" in src
    assert "{'term': {'tags': tag}}" in src
    assert "{'terms': {'course_code': course_codes}}" in src


def test_report_goes_through_all_storages_in_order():
    report = read(LAB3).split("@app.get('/report')", 1)[1]
    steps = ['# 1. PostgreSQL', '# 2. PostgreSQL', '# 3. Elasticsearch', '# 4. PostgreSQL']
    positions = [report.index(step) for step in steps]   # IndexError, если шага нет
    assert positions == sorted(positions)


def test_gateway_checks_jwt():
    src = read(GATEWAY)
    assert 'jwt.decode' in src
    assert "@app.get('/api/lab3/lecture-hours')" in src
