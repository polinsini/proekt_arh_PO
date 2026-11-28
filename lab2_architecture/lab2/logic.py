"""Сборка отчёта — чистая логика без обращения к базе.

На вход приходят готовые данные из графа (Neo4j):
    lessons — все занятия курсов: текст, технические средства, тип, порядок изучения
    graph   — учебный план, слушатели, занятия в расписании, подразделения, связи курсов
Здесь они соединяются в отчёт: для каждого курса — подразделения, состав,
связи с другими курсами и лекции с необходимой вместимостью аудитории.
"""
from __future__ import annotations

from collections import defaultdict

# Тип связи между курсами в графе — имя ребра; в отчёте он приводится к виду учебного плана.
RELATION_TYPES = {'PREREQUISITE_OF': 'prerequisite', 'CONTINUATION_OF': 'continuation', 'RELATED_TO': 'related'}


def select_plan(plan_rows: list[dict], course_code: str | None) -> list[dict]:
    """Строки учебного плана нужных курсов: все или только один, если задан параметр course."""
    return [row for row in plan_rows if course_code is None or row['course_code'] == course_code]


def iso(value) -> str:
    """Дата в виде строки «ГГГГ-ММ-ДД» (из Neo4j приходит объект date)."""
    return value.isoformat() if hasattr(value, 'isoformat') else value


def unit_chain(unit_rows: list[dict], course_id: int) -> dict:
    """Подразделения курса: кафедра → факультет → институт → вуз (одна строка обхода графа)."""
    row = next((row for row in unit_rows if row['course_id'] == course_id), {})
    return {
        'department': {'name': row.get('department_name'), 'short_name': row.get('department_short_name')},
        'faculty': row.get('faculty_name'),
        'institute': {'name': row.get('institute_name'), 'short_name': row.get('institute_short_name')},
        'university': {'name': row.get('university_name'), 'short_name': row.get('university_short_name'),
                       'city': row.get('university_city')},
    }


def course_composition(lessons: list[dict], course_id: int) -> list[dict]:
    """Состав курса — лекции, практики, лабораторные — по порядку изучения."""
    composition = [{key: lesson.get(key) for key in ('order_number', 'lesson_type', 'title')}
                   for lesson in lessons if lesson['course_id'] == course_id]
    return sorted(composition, key=lambda lesson: lesson['order_number'] or 0)


def course_relations(relations: list[dict], course_id: int) -> list[dict]:
    """Связи курса с другими дисциплинами: курс может быть источником ребра или его целью."""
    result = []
    for row in relations:
        relation_type = RELATION_TYPES[row['relation_type']]   # имя ребра → тип связи
        if row.get('source_course_id') == course_id:
            result.append({'relation_type': relation_type,
                           'other_course': row['target_course_code'], 'this_course_is': 'source'})
        elif row.get('target_course_id') == course_id:
            result.append({'relation_type': relation_type,
                           'other_course': row['source_course_code'], 'this_course_is': 'target'})
    return result


def build_report(semester: int, year: int, course: str | None, lessons: list[dict], graph: dict) -> dict:
    """Отчёт по курсам заданного семестра и года обучения.

    Курс попадает в отчёт, если он есть в учебном плане этого семестра хотя бы у одной
    группы этого года. Слушатели — студенты группы, записанные на курс. Вместимость
    аудитории для лекции — наибольшее число слушателей среди групп, где она читается.
    """
    plan = select_plan(graph['plan'], course)
    lectures = [lesson for lesson in lessons if lesson['technical_requirements']]
    report = {'semester': semester, 'year': year, 'course': course, 'courses': []}

    groups_of_course = defaultdict(list)   # курс → группы этого года, у которых курс в плане
    course_type = {}                       # курс → обязательный или электив
    for row in plan:
        if row['group_name'] not in groups_of_course[row['course_id']]:
            groups_of_course[row['course_id']].append(row['group_name'])
        course_type[row['course_id']] = row['course_type']

    group_row = {(row['course_id'], row['group_name']): row for row in graph['listeners']}

    classes_of_lesson = defaultdict(list)  # лекция → её занятия в расписании
    for row in graph['classes']:
        classes_of_lesson[row['lesson_id']].append(row)

    for course_id in sorted(groups_of_course):
        group_names = groups_of_course[course_id]
        units = next((row for row in graph['units'] if row['course_id'] == course_id), {})

        groups = []
        for group_name in group_names:
            row = group_row.get((course_id, group_name), {})
            groups.append({'group': group_name,
                           'listeners': row.get('listeners', 0),
                           'group_size': row.get('group_size', 0)})

        course_lectures = []
        for lecture in (item for item in lectures if item['course_id'] == course_id):
            classes = []
            # берём только занятия в группах, у которых этот курс есть в плане
            for row in classes_of_lesson.get(lecture['lesson_id'], []):
                if row['group_name'] not in group_names:
                    continue
                classes.append({'lesson_date': iso(row['lesson_date']),
                                'start_time': row['start_time'],
                                'end_time': row['end_time'],
                                'room': row['room'],
                                'group': row['group_name'],
                                'listeners': group_row.get((course_id, row['group_name']), {}).get('listeners', 0)})
            classes.sort(key=lambda item: (item['lesson_date'], item['start_time']))
            # Аудитория нужна там, где лекция стоит в расписании; если расписания нет — по всем группам курса.
            scheduled_groups = {item['group'] for item in classes} or set(group_names)
            required_capacity = max((group['listeners'] for group in groups
                                     if group['group'] in scheduled_groups), default=0)
            course_lectures.append({'lesson_id': lecture['lesson_id'],
                                    'title': lecture['title'],
                                    'description': lecture['description'],
                                    'equipment': lecture['equipment'],
                                    'technical_requirements': lecture['technical_requirements'],
                                    'required_capacity': required_capacity,
                                    'classes': classes})

        report['courses'].append({
            'course_id': course_id,
            'code': units.get('code') or next(row['course_code'] for row in plan if row['course_id'] == course_id),
            'name': units.get('name'),
            'description': units.get('description'),
            'course_type': course_type[course_id],
            **unit_chain(graph['units'], course_id),
            'composition': course_composition(lessons, course_id),
            'relations': course_relations(graph['relations'], course_id),
            'groups': groups,
            'lectures': course_lectures,
        })
    return report
