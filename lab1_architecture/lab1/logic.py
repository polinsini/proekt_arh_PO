"""Расчёт посещаемости — чистая логика без обращения к базам.

На вход приходят уже готовые данные первых шагов:
    lecture_courses — из Elasticsearch: {lesson_id: course_code}
    enrollments     — из Neo4j: список пар «студент — курс»
    facts           — из PostgreSQL: строки таблиц schedule, students, attendance по отдельности
Соединение строк, которое раньше делали JOIN в SQL, здесь выполняется в Python.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

# Какими статусами строка посещаемости учитывается в числе запланированных занятий.
SCHEDULED_STATUSES = ('attended', 'missed')


def week_start(day: date) -> date:
    """Понедельник недели, в которую попадает день. Аналог date_trunc('week', day) в PostgreSQL."""
    return day - timedelta(days=day.weekday())


def compute_attendance(lecture_courses: dict[int, str], enrollments: list[dict], facts: dict) -> list[dict]:
    """Посещаемость каждого студента по найденным лекциям за период.

    Занятие засчитывается студенту, если выполнены три условия (как в прежнем SQL):
      1) лекция входит в курс, на который студент записан (Neo4j);
      2) занятие стоит в расписании его группы (таблица schedule);
      3) есть строка посещаемости за неделю этого занятия (таблица attendance).
    Возвращает всех студентов хотя бы с одним учтённым занятием — в порядке отчёта.
    """
    # Расписание группируем по паре «группа — занятие», чтобы не искать по всему списку.
    schedule_by_group_lesson = defaultdict(list)
    for row in facts['schedule']:
        schedule_by_group_lesson[(row['group_id'], row['lesson_id'])].append(row)

    students = {row['record_book_number']: row for row in facts['students']}

    # Ключ строки посещаемости — «студент — занятие — неделя»: по нему таблицы соединяли в SQL.
    attendance = {(row['student_id'], row['schedule_id'], row['week_start_date']): row['status']
                  for row in facts['attendance']}

    lessons_by_course = defaultdict(list)
    for lesson_id, course_code in lecture_courses.items():
        lessons_by_course[course_code].append(lesson_id)

    # statuses[зачётка] = {schedule_id: статус или None, если строки посещаемости нет}
    statuses = defaultdict(dict)
    full_names = {}
    for enrollment in enrollments:
        student = students.get(enrollment['record_book'])
        if student is None:
            continue  # студента из Neo4j нет в PostgreSQL — учтён не будет, как и при JOIN в SQL
        full_names[enrollment['record_book']] = enrollment['full_name']
        for lesson_id in lessons_by_course[enrollment['course_code']]:
            for lesson in schedule_by_group_lesson.get((student['group_id'], lesson_id), ()):
                key = (student['student_id'], lesson['schedule_id'], week_start(lesson['lesson_date']))
                statuses[enrollment['record_book']][lesson['schedule_id']] = attendance.get(key)

    result = []
    for record_book, by_schedule in statuses.items():
        scheduled = sum(1 for status in by_schedule.values() if status in SCHEDULED_STATUSES)
        attended = sum(1 for status in by_schedule.values() if status == 'attended')
        if scheduled == 0:
            continue  # в прежнем SQL: HAVING ... > 0
        result.append({'record_book_number': record_book,
                       'scheduled_lectures': scheduled,
                       'attended_lectures': attended,
                       'attendance_percent': round(100.0 * attended / scheduled, 2)})

    # Порядок как в прежнем SQL: процент по возрастанию, при равенстве — больше занятий, затем ФИО.
    # Полные тёзки при этом шли в произвольном порядке, поэтому добавлен последний критерий — зачётка.
    result.sort(key=lambda row: (row['attendance_percent'], -row['scheduled_lectures'],
                                 full_names[row['record_book_number']], row['record_book_number']))
    return result
