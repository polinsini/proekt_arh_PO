"""Сборка отчёта — чистая логика без обращения к базам.

На вход приходят готовые данные четырёх шагов:
    reference   — шаг 1, PostgreSQL: курсы, специальности, подразделения и связи дисциплин
    group_data  — шаг 2, PostgreSQL: группа, её специальность, курсы кафедры в учебном плане, студенты
    lectures    — шаг 3, Elasticsearch: лекции курсов кафедры с заданным тегом
    timetable   — шаг 4, PostgreSQL: расписание группы и посещаемость студентов
Здесь они соединяются в отчёт: по каждому студенту — запланированные и посещённые часы лекций.
"""
from __future__ import annotations

from collections import defaultdict

# Одна лекция равна двум академическим часам (условие задания).
LECTURE_HOURS = 2

# Так тип записи на курс записан в персональном учебном плане студента.
ENROLLMENT_NAMES = {'mandatory': 'обяз', 'elective': 'электив'}


def chair_courses(plan: list[dict], courses: dict, chair_id: int) -> list[dict]:
    """Курсы кафедры группы в учебном плане её специальности.

    Кафедра группы — это кафедра её специальности. Курс остаётся в плане, если его кафедра
    совпадает с ней: кафедра курса (courses.department_id) и кафедра специальности
    (specialties.department_id) сравниваются здесь, а не в JOIN.
    """
    return [{'course_id': row['course_id'], 'course_code': courses[row['course_id']]['code'],
             'semester': row['semester'], 'course_type': row['course_type']}
            for row in plan if courses[row['course_id']]['department_id'] == chair_id]


def curriculum(enrollments: dict, courses: dict) -> str:
    """Персональный учебный план студента: курсы, на которые он записан, с семестром и типом записи.

    Например: «09.ПАС(6,обяз) 09.БД(4,обяз) 09.МА(6,электив)».
    """
    return ' '.join(f"{courses[course_id]['code']}({row['semester']},{ENROLLMENT_NAMES[row['enrollment_type']]})"
                    for course_id, row in sorted(enrollments.items()))


def course_relations(relations: list[dict], course_code: str, courses: dict) -> list[dict]:
    """Связи курса с другими дисциплинами: курс может быть источником связи или её целью.

    В таблице course_relations дисциплины заданы идентификаторами; их коды берутся из справочника курсов.
    """
    result = []
    for row in relations:
        if courses[row['source_course_id']]['code'] == course_code:
            result.append({'relation_type': row['relation_type'], 'other_course': courses[row['target_course_id']]['code'],
                           'this_course_is': 'source'})
        elif courses[row['target_course_id']]['code'] == course_code:
            result.append({'relation_type': row['relation_type'], 'other_course': courses[row['source_course_id']]['code'],
                           'this_course_is': 'target'})
    return result


def build_report(group: str, tag: str, reference: dict, group_data: dict, lectures: list[dict],
                 timetable: dict) -> dict:
    """Отчёт по группе: часы лекций с тегом для каждого студента и каждого курса кафедры.

    Запланированные часы — лекции с тегом, стоящие в расписании группы, по два часа каждая.
    Посещённые часы — из них те, где у студента отметка «посетил».
    """
    catalog = reference['courses']               # course_id → строка таблицы courses
    lectures_by_course = defaultdict(list)       # код курса → его лекции с тегом
    for lecture in lectures:
        lectures_by_course[lecture['course_code']].append(lecture)

    schedule_by_lesson = defaultdict(list)     # лекция → её занятия в расписании группы
    for row in timetable['schedule']:
        schedule_by_lesson[row['lesson_id']].append(row['schedule_id'])

    # Курсы кафедры из учебного плана группы: для каждого — лекции с тегом и их занятия.
    scheduled = {}                             # курс → список занятий его лекций
    courses = []
    for plan in group_data['plan']:
        info = catalog[plan['course_id']]
        department = reference['departments'].get(info['department_id'], {})
        course_lectures = sorted(lectures_by_course.get(plan['course_code'], []),
                                 key=lambda lecture: lecture['lesson_id'])
        schedule_ids = [schedule_id for lecture in course_lectures
                        for schedule_id in schedule_by_lesson.get(lecture['lesson_id'], [])]
        scheduled[plan['course_id']] = schedule_ids
        courses.append({
            'course_id': plan['course_id'],
            'code': plan['course_code'],
            'name': info['name'],
            'description': info['description'],
            'course_type': plan['course_type'],
            'semester': plan['semester'],
            'department': {'name': department.get('name'), 'short_name': department.get('short_name')},
            'lectures': [{'lesson_id': lecture['lesson_id'], 'title': lecture['title']}
                         for lecture in course_lectures],
            'planned_lectures': len(schedule_ids),
            'planned_hours': len(schedule_ids) * LECTURE_HOURS,
            'relations': course_relations(reference['relations'], plan['course_code'], catalog),
        })

    # Группа относится к кафедре своей специальности. Факультет и институт найдены по внешним ключам
    # кафедра → факультет → институт: строки трёх таблиц соединены здесь вместо JOIN.
    specialty = group_data['specialty']
    department = reference['departments'].get(specialty.get('department_id'), {})
    faculty = reference['faculties'].get(department.get('faculty_id'), {})
    institute = reference['institutes'].get(faculty.get('institute_id'), {})

    attendance = timetable['attendance']       # «студент — занятие» → отметка

    students = []
    for record_book in sorted(group_data['students']):
        student = group_data['students'][record_book]
        rows = []
        for plan in group_data['plan']:
            enrollment = student['enrollments'].get(plan['course_id'])
            if enrollment is None:
                continue                      # этот курс студент не изучает
            attended = sum(1 for schedule_id in scheduled[plan['course_id']]
                           if attendance.get((student['student_id'], schedule_id)) == 'attended')
            rows.append({'course_code': plan['course_code'],
                         'enrollment_type': enrollment['enrollment_type'],
                         'planned_lectures': len(scheduled[plan['course_id']]),
                         'planned_hours': len(scheduled[plan['course_id']]) * LECTURE_HOURS,
                         'attended_lectures': attended,
                         'attended_hours': attended * LECTURE_HOURS})
        students.append({
            'record_book_number': record_book,
            'full_name': student['full_name'],
            'email': student['email'],
            'student_status': student['status'],
            'enrollment_year': group_data['enrollment_year'],
            'specialty': f"{specialty['code']} {specialty['name']}",
            'department': department.get('name'),
            'curriculum': curriculum(student['enrollments'], catalog),
            'courses': rows,
            'planned_hours': sum(row['planned_hours'] for row in rows),
            'attended_hours': sum(row['attended_hours'] for row in rows),
        })

    return {
        'group': group,
        'tag': tag,
        'hours_per_lecture': LECTURE_HOURS,
        'group_info': {
            'group': group,
            'course_number': group_data['course_number'],
            'enrollment_year': group_data['enrollment_year'],
            'specialty': {'code': specialty['code'], 'name': specialty['name']},
            'department': department.get('name'),
            'institute': institute.get('short_name'),
        },
        'courses': courses,
        'students': students,
    }
