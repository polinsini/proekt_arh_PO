from datetime import date
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'lab1'))  # импортируем logic.py без установки пакета

from logic import compute_attendance, week_start


def facts(schedule, students, attendance):
    """Данные так, как их возвращает шаг 3 (PostgreSQL)."""
    return {'schedule': schedule, 'students': students, 'attendance': attendance}


def row(record_book, percent, scheduled, attended):
    return {'record_book_number': record_book, 'scheduled_lectures': scheduled,
            'attended_lectures': attended, 'attendance_percent': percent}


def enrolled(record_book, full_name, course_code='09.ПАС'):
    return {'record_book': record_book, 'full_name': full_name, 'course_code': course_code}


def test_week_start_is_monday():
    assert week_start(date(2026, 9, 21)) == date(2026, 9, 21)   # сам понедельник
    assert week_start(date(2026, 9, 23)) == date(2026, 9, 21)   # среда
    assert week_start(date(2026, 9, 27)) == date(2026, 9, 21)   # воскресенье
    assert week_start(date(2026, 9, 28)) == date(2026, 9, 28)   # понедельник следующей недели


def test_counts_only_own_group_schedule_of_enrolled_students():
    week = date(2026, 9, 21)
    result = compute_attendance(
        {1: '09.ПАС'},
        [enrolled('01001', 'Иванов Иван Иванович'),
         enrolled('02001', 'Петров Пётр Петрович'),
         enrolled('03001', 'Сидоров Сидор Сидорович', course_code='09.БД')],   # не записан на этот курс
        facts(
            schedule=[
                {'schedule_id': 11, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 9, 22)},
                {'schedule_id': 12, 'lesson_id': 1, 'group_id': 2, 'lesson_date': date(2026, 9, 23)},
            ],
            students=[
                {'student_id': 1, 'record_book_number': '01001', 'group_id': 1},
                {'student_id': 2, 'record_book_number': '02001', 'group_id': 2},
                {'student_id': 3, 'record_book_number': '03001', 'group_id': 1},
            ],
            attendance=[
                {'student_id': 1, 'schedule_id': 11, 'week_start_date': week, 'status': 'attended'},
                {'student_id': 1, 'schedule_id': 12, 'week_start_date': week, 'status': 'missed'},    # занятие чужой группы
                {'student_id': 2, 'schedule_id': 12, 'week_start_date': week, 'status': 'missed'},
                {'student_id': 3, 'schedule_id': 11, 'week_start_date': week, 'status': 'attended'},  # не записан на курс
            ]))
    assert result == [row('02001', 0.0, 1, 0), row('01001', 100.0, 1, 1)]


def test_lesson_is_counted_only_with_attendance_row_of_its_week():
    result = compute_attendance(
        {1: '09.ПАС'},
        [enrolled('01001', 'Иванов Иван Иванович')],
        facts(
            schedule=[
                {'schedule_id': 11, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 9, 22)},
                {'schedule_id': 12, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 9, 29)},
                {'schedule_id': 13, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 10, 6)},
            ],
            students=[{'student_id': 1, 'record_book_number': '01001', 'group_id': 1}],
            attendance=[
                # строка занятия 11 датирована другой неделей — не совпадает с неделей занятия
                {'student_id': 1, 'schedule_id': 11, 'week_start_date': date(2026, 9, 28), 'status': 'missed'},
                {'student_id': 1, 'schedule_id': 12, 'week_start_date': date(2026, 9, 28), 'status': 'attended'},
                # для занятия 13 строки посещаемости нет вообще
            ]))
    assert result == [row('01001', 100.0, 1, 1)]


def test_equal_percent_then_more_lessons_then_name():
    week = date(2026, 9, 21)
    schedule = [
        {'schedule_id': 11, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 9, 22)},
        {'schedule_id': 12, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 9, 23)},
    ]
    students = [{'student_id': n, 'record_book_number': f'0100{n}', 'group_id': 1} for n in (1, 2, 3, 4)]
    attendance = [{'student_id': 1, 'schedule_id': 11, 'week_start_date': week, 'status': 'missed'}]
    attendance += [{'student_id': n, 'schedule_id': s, 'week_start_date': week, 'status': 'missed'}
                  for n in (2, 3, 4) for s in (11, 12)]
    result = compute_attendance(
        {1: '09.ПАС'},
        [enrolled('01001', 'Андреев Андрей Андреевич'),            # 1 занятие
         enrolled('01003', 'Александров Александр Александрович'),  # 2 занятия, ФИО раньше по алфавиту
         enrolled('01004', 'Борисов Борис Борисович'),              # 2 занятия
         enrolled('01002', 'Борисов Борис Борисович')],            # 2 занятия, полная тёзка предыдущего
        facts(schedule, students, attendance))
    assert result == [row('01003', 0.0, 2, 0), row('01002', 0.0, 2, 0),
                      row('01004', 0.0, 2, 0), row('01001', 0.0, 1, 0)]


def test_percent_rounded_to_two_decimals():
    week = date(2026, 9, 21)
    schedule = [{'schedule_id': 10 + n, 'lesson_id': 1, 'group_id': 1, 'lesson_date': date(2026, 9, 22)}
                for n in (1, 2, 3)]
    attendance = [{'student_id': 1, 'schedule_id': 11, 'week_start_date': week, 'status': 'attended'},
                  {'student_id': 1, 'schedule_id': 12, 'week_start_date': week, 'status': 'missed'},
                  {'student_id': 1, 'schedule_id': 13, 'week_start_date': week, 'status': 'attended'}]
    result = compute_attendance(
        {1: '09.ПАС'}, [enrolled('01001', 'Иванов Иван Иванович')],
        facts(schedule, [{'student_id': 1, 'record_book_number': '01001', 'group_id': 1}], attendance))
    assert result == [row('01001', 66.67, 3, 2)]
