from datetime import date
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'lab2'))  # импортируем logic.py без установки пакета

from logic import build_report, course_relations, select_plan, unit_chain


def lesson(lesson_id, course_id, title, lesson_type='lecture', order_number=1, equipment='Проектор, презентационный экран.'):
    return {'lesson_id': lesson_id, 'course_id': course_id, 'title': title,
            'description': f'Описание занятия «{title}»', 'equipment': equipment,
            'order_number': order_number, 'lesson_type': lesson_type,
            'technical_requirements': lesson_type == 'lecture' and bool(equipment)}


def scheduled(lesson_id, group, day, room='А-301'):
    return {'lesson_id': lesson_id, 'group_name': group, 'lesson_date': date(2026, 9, day),
            'start_time': '09:00', 'end_time': '10:30', 'room': room}


def unit(course_id, code, name, department, department_short, institute, institute_short):
    return {'course_id': course_id, 'code': code, 'name': name, 'description': f'Описание курса {code}',
            'department_name': department, 'department_short_name': department_short,
            'faculty_name': 'Факультет программной инженерии',
            'institute_name': institute, 'institute_short_name': institute_short,
            'university_name': 'Российский технологический университет', 'university_short_name': 'РТУ МИРЭА',
            'university_city': 'Москва'}


def data():
    """Данные графа в том виде, в каком их возвращают функции app.py."""
    lessons = [lesson(1, 1, 'Введение в архитектуру ПО'),
               lesson(2, 1, 'Проектирование микросервисов', 'practice', 2, 'Компьютерный класс'),
               lesson(4, 2, 'Реляционная модель данных'),
               lesson(5, 2, 'Лекция без оборудования', 'lecture', 2, None)]
    graph = {
        # учебный план: ИКБО-01-22 изучает оба курса, ИКБО-04-22 — только первый
        'plan': [
            {'course_id': 1, 'course_code': '09.ПАС', 'course_type': 'mandatory', 'group_name': 'ИКБО-01-22'},
            {'course_id': 1, 'course_code': '09.ПАС', 'course_type': 'mandatory', 'group_name': 'ИКБО-04-22'},
            {'course_id': 2, 'course_code': '09.БД', 'course_type': 'elective', 'group_name': 'ИКБО-01-22'},
        ],
        'listeners': [
            {'course_id': 1, 'group_name': 'ИКБО-01-22', 'listeners': 30, 'group_size': 30},
            {'course_id': 1, 'group_name': 'ИКБО-04-22', 'listeners': 29, 'group_size': 29},
            {'course_id': 2, 'group_name': 'ИКБО-01-22', 'listeners': 16, 'group_size': 30},   # электив выбрали 16 из 30
            {'course_id': 2, 'group_name': 'ИП-02-23', 'listeners': 14, 'group_size': 29},    # группа другого года — не в плане
        ],
        # занятие в ИСТ-05-23 — группа, у которой первого курса нет в плане
        'classes': [scheduled(1, 'ИКБО-01-22', 21), scheduled(1, 'ИКБО-04-22', 23, 'В-405'),
                    scheduled(1, 'ИСТ-05-23', 24)],
        'units': [
            unit(1, '09.ПАС', 'Проектирование архитектуры ПС', 'Кафедра АПС', 'АПС',
                 'Институт перспективных технологий и индустриального программирования', 'ИПТИП'),
            unit(2, '09.БД', 'Базы данных', 'Кафедра АПС', 'АПС',
                 'Институт перспективных технологий и индустриального программирования', 'ИПТИП'),
        ],
        'relations': [
            {'source_course_id': 2, 'source_course_code': '09.БД', 'target_course_id': 1,
             'target_course_code': '09.ПАС', 'relation_type': 'PREREQUISITE_OF'},
            {'source_course_id': 1, 'source_course_code': '09.ПАС', 'target_course_id': 4,
             'target_course_code': '09.МА', 'relation_type': 'CONTINUATION_OF'},
            {'source_course_id': 7, 'source_course_code': '09.Web', 'target_course_id': 8,
             'target_course_code': '09.Тест', 'relation_type': 'RELATED_TO'},  # чужая связь
        ],
    }
    return lessons, graph


def report_for(course=None):
    lessons, graph = data()
    return build_report(6, 4, course, lessons, graph)


def test_select_plan_returns_all_or_one_course():
    plan = data()[1]['plan']
    assert len(select_plan(plan, None)) == 3
    assert [row['course_id'] for row in select_plan(plan, '09.БД')] == [2]


def test_unit_chain_is_taken_from_course_row():
    chain = unit_chain(data()[1]['units'], 1)
    assert chain == {
        'department': {'name': 'Кафедра АПС', 'short_name': 'АПС'},
        'faculty': 'Факультет программной инженерии',
        'institute': {'name': 'Институт перспективных технологий и индустриального программирования',
                      'short_name': 'ИПТИП'},
        'university': {'name': 'Российский технологический университет', 'short_name': 'РТУ МИРЭА',
                       'city': 'Москва'},
    }
    # курса нет в результате обхода — пустая цепочка, без ошибки
    assert unit_chain(data()[1]['units'], 999)['department'] == {'name': None, 'short_name': None}


def test_report_lists_only_courses_of_the_plan():
    report = report_for()
    assert (report['semester'], report['year'], report['course']) == (6, 4, None)
    assert [course['code'] for course in report['courses']] == ['09.ПАС', '09.БД']
    assert [course['code'] for course in report_for('09.БД')['courses']] == ['09.БД']


def test_course_carries_full_information():
    course = report_for('09.ПАС')['courses'][0]
    assert (course['name'], course['description'], course['course_type']) == (
        'Проектирование архитектуры ПС', 'Описание курса 09.ПАС', 'mandatory')
    assert course['department'] == {'name': 'Кафедра АПС', 'short_name': 'АПС'}
    assert course['university']['short_name'] == 'РТУ МИРЭА'
    assert course['institute']['short_name'] == 'ИПТИП' and course['faculty'] == 'Факультет программной инженерии'
    # состав курса — только его занятия, по порядку изучения
    assert [(item['order_number'], item['lesson_type']) for item in course['composition']] == [(1, 'lecture'), (2, 'practice')]
    # связи: курс может быть целью ребра или его источником
    assert course['relations'] == [
        {'relation_type': 'prerequisite', 'other_course': '09.БД', 'this_course_is': 'target'},
        {'relation_type': 'continuation', 'other_course': '09.МА', 'this_course_is': 'source'}]   # ПАС — продолжение идёт от него


def test_listeners_are_enrolled_students():
    course = report_for('09.ПАС')['courses'][0]
    assert course['groups'] == [
        {'group': 'ИКБО-01-22', 'listeners': 30, 'group_size': 30},
        {'group': 'ИКБО-04-22', 'listeners': 29, 'group_size': 29},
    ]
    assert report_for('09.БД')['courses'][0]['groups'][0]['listeners'] == 16


def test_lecture_capacity_uses_classes_of_own_groups_only():
    lecture = report_for('09.ПАС')['courses'][0]['lectures'][0]
    assert lecture['technical_requirements'] is True
    assert lecture['required_capacity'] == 30
    assert lecture['classes'] == [
        {'lesson_date': '2026-09-21', 'start_time': '09:00', 'end_time': '10:30', 'room': 'А-301',
         'group': 'ИКБО-01-22', 'listeners': 30},
        {'lesson_date': '2026-09-23', 'start_time': '09:00', 'end_time': '10:30', 'room': 'В-405',
         'group': 'ИКБО-04-22', 'listeners': 29},
    ]


def test_lecture_without_schedule_uses_all_groups_of_course():
    lectures = report_for('09.БД')['courses'][0]['lectures']
    assert [lecture['title'] for lecture in lectures] == ['Реляционная модель данных']   # без оборудования — не в отчёте
    assert lectures[0]['classes'] == []
    assert lectures[0]['required_capacity'] == 16


def test_course_relations_ignore_other_courses():
    assert course_relations(data()[1]['relations'], 8) == [
        {'relation_type': 'related', 'other_course': '09.Web', 'this_course_is': 'target'}]
    assert course_relations(data()[1]['relations'], 999) == []


def test_report_is_empty_without_matching_plan():
    lessons, graph = data()
    graph['plan'] = []
    assert build_report(1, 1, None, lessons, graph) == {'semester': 1, 'year': 1, 'course': None, 'courses': []}
