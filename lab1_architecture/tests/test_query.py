import re
from pathlib import Path

LAB1 = Path(__file__).parents[1] / 'lab1' / 'app.py'
GATEWAY = Path(__file__).parents[1] / 'gateway' / 'app.py'


def read(path: Path) -> str:
    return path.read_text(encoding='utf-8')


def test_elasticsearch_searches_only_lectures():
    assert "'filter': [{'term': {'lesson_type': 'lecture'}}]" in read(LAB1)


def test_neo4j_gives_students_of_course():
    src = read(LAB1)
    assert 'MATCH (c:Course) WHERE c.code IN $codes' in src
    assert 'MATCH (c)<-[:STUDIES|CHOOSES]-(s:Student)' in src


def test_postgresql_queries_have_no_join():
    # запросы к PostgreSQL лежат в константах SQL_*, их три — по одному на таблицу
    queries = re.findall(r"SQL_\w+ = '''(.*?)'''", read(LAB1), flags=re.S)
    assert len(queries) == 3
    for query in queries:
        assert not re.search(r'\bJOIN\b', query, flags=re.I), query
    assert 'week_start_date' in queries[2]


def test_report_goes_elasticsearch_neo4j_postgresql_redis():
    report = read(LAB1).split("@app.get('/report')", 1)[1]
    steps = ['# 1. Elasticsearch', '# 2. Neo4j', '# 3. PostgreSQL', '# 4. Redis']
    positions = [report.index(step) for step in steps]   # IndexError, если шага нет
    assert positions == sorted(positions)


def test_report_takes_top_10():
    assert 'computed[:10]' in read(LAB1)


def test_redis_reads_student_cards():
    assert "pipe.hgetall(f'lab3:student:{record_book}')" in read(LAB1)


def test_gateway_checks_jwt():
    src = read(GATEWAY)
    assert 'jwt.decode' in src
    assert "@app.get('/api/lab1/low-attendance')" in src
