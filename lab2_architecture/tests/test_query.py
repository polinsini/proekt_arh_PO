import re
from pathlib import Path

LAB2 = Path(__file__).parents[1] / 'lab2' / 'app.py'
GATEWAY = Path(__file__).parents[1] / 'gateway' / 'app.py'


def read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def test_only_neo4j_is_used():
    src = read(LAB2)
    # ни одного драйвера, кроме Neo4j
    assert 'neo4j' in src
    for other in ('psycopg', 'pymongo', 'redis', 'httpx'):
        assert other not in src, other
    # все запросы к базе — это запросы к графу
    queries = re.findall(r"CYPHER_\w+ = '''(.*?)'''", src, flags=re.S)
    assert len(queries) == 6
    assert all(query.strip().startswith(('MATCH',)) for query in queries)


def test_technical_requirements_is_filled_equipment():
    src = read(LAB2)
    assert "l.lesson_type = 'lecture'" in src
    assert "trim(l.equipment) <> ''" in src
    assert 'AS technical_requirements' in src


def test_units_are_one_traversal():
    src = read(LAB2)
    assert '(c:Course)-[:TAUGHT_BY]->(d:Department)-[:BELONGS_TO]->(f:Faculty)' in src
    assert '-[:PART_OF]->(i:Institute)-[:PART_OF]->(u:University)' in src


def test_neo4j_uses_plan_semester_group_year_and_enrollment():
    src = read(LAB2)
    assert '[plan:PLAN_INCLUDES {semester: $semester}]->(c:Course)' in src
    assert '(g:Group {course_number: $year})' in src
    assert '[:STUDIES|CHOOSES]->(c:Course)' in src
    assert 'count(DISTINCT s) AS listeners' in src


def test_report_goes_to_neo4j_only():
    report = read(LAB2).split("@app.get('/report')", 1)[1]
    assert '# 1. Neo4j' in report and '# 2. Neo4j' in report
    for other in ('PostgreSQL', 'MongoDB', 'Redis', 'Elasticsearch'):
        assert other not in report, other


def test_gateway_checks_jwt():
    src = read(GATEWAY)
    assert 'jwt.decode' in src
    assert "@app.get('/api/lab2/room-capacity')" in src
