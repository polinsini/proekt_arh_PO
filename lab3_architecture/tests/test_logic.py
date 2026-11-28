from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / 'lab3'))  # импортируем logic.py без установки пакета

from logic import LECTURE_HOURS, build_report, chair_courses, course_relations, curriculum


def enrollment(student_id, course_id, kind, semester):
    """Строка student_courses в том виде, в каком её возвращает запрос."""
    return {'student_id': student_id, 'course_id': course_id, 'enrollment_type': kind, 'semester': semester}


def data():
    """Данные четырёх шагов в том виде, в каком их возвращают функции app.py."""
    reference = {
        'courses': {
            1: {'course_id': 1, 'code': '09.ПАС', 'name': 'Проектирование архитектуры ПС',
                'description': 'Теория и практика', 'department_id': 1},
            2: {'course_id': 2, 'code': '09.БД', 'name': 'Базы данных',
                'description': 'SQL и нормализация', 'department_id': 1},
            3: {'course_id': 3, 'code': '09.МА', 'name': 'Микросервисные архитектуры',
                'description': 'Стили и паттерны', 'department_id': 1},
            7: {'course_id': 7, 'code': '09.Web', 'name': 'Web-программирование',
                'description': 'HTTP и REST API', 'department_id': 2},
            8: {'course_id': 8, 'code': '09.Тест', 'name': 'Тестирование ПО',
                'description': 'Уровни тестирования', 'department_id': 2},
        },
        'specialties': {1: {'specialty_id': 1, 'code': '09.03.01',
                            'name': 'Информатика и вычислительная техника', 'department_id': 1}},
        'departments': {
            1: {'department_id': 1, 'faculty_id': 1, 'name': 'Кафедра архитектуры программных систем',
                'short_name': 'АПС'},
            2: {'department_id': 2, 'faculty_id': 1, 'name': 'Кафедра индустриального программирования',
                'short_name': 'ИП'},
        },
        'faculties': {1: {'faculty_id': 1, 'institute_id': 1, 'name': 'Факультет программной инженерии'}},
        'institutes': {1: {'institute_id': 1,
                           'name': 'Институт перспективных технологий и индустриального программирования',
                           'short_name': 'ИПТИП'}},
        'relations': [{'source_course_id': 2, 'target_course_id': 1, 'relation_type': 'prerequisite'},
                      {'source_course_id': 7, 'target_course_id': 8, 'relation_type': 'continuation'}],  # чужая связь
    }
    # учебный план специальности: три курса кафедры АПС и курс кафедры ИП
    plan_rows = [{'course_id': 1, 'semester': 6, 'course_type': 'mandatory'},
                 {'course_id': 2, 'semester': 4, 'course_type': 'mandatory'},
                 {'course_id': 3, 'semester': 6, 'course_type': 'elective'},
                 {'course_id': 7, 'semester': 5, 'course_type': 'elective'}]
    group_data = {
        'group_id': 1, 'course_number': 4, 'enrollment_year': 2022,
        'specialty': reference['specialties'][1],
        'plan': chair_courses(plan_rows, reference['courses'], 1),
        # зачётка → студент; 01002 не выбрал элективы; у 01003 нет почты
        'students': {
            '01001': {'student_id': 1, 'full_name': 'Иванов Иван Иванович', 'email': 'ivanov@example.edu',
                      'status': 'active',
                      'enrollments': {1: enrollment(1, 1, 'mandatory', 6), 2: enrollment(1, 2, 'mandatory', 4),
                                      3: enrollment(1, 3, 'elective', 6), 7: enrollment(1, 7, 'elective', 5)}},
            '01002': {'student_id': 2, 'full_name': 'Петров Пётр Петрович', 'email': 'petrov@example.edu',
                      'status': 'academic_leave',
                      'enrollments': {1: enrollment(2, 1, 'mandatory', 6), 2: enrollment(2, 2, 'mandatory', 4)}},
            '01003': {'student_id': 3, 'full_name': 'Сидоров Сидор Сидорович', 'email': None,
                      'status': 'expelled',
                      'enrollments': {1: enrollment(3, 1, 'mandatory', 6), 2: enrollment(3, 2, 'mandatory', 4),
                                      3: enrollment(3, 3, 'elective', 6)}},
        },
    }
    # лекции с тегом: у 09.ПАС и 09.МА; у 09.БД лекций с тегом нет
    lectures = [{'lesson_id': 1, 'course_code': '09.ПАС', 'title': 'Введение в архитектуру ПО'},
                {'lesson_id': 10, 'course_code': '09.МА', 'title': 'Паттерны микросервисов'}]
    timetable = {
        # лекция 1 стоит в расписании три раза; лекция 10 в расписании нет
        'schedule': [{'schedule_id': 11, 'lesson_id': 1}, {'schedule_id': 12, 'lesson_id': 1},
                     {'schedule_id': 13, 'lesson_id': 1}],
        'attendance': {(1, 11): 'attended', (1, 12): 'missed', (1, 13): 'attended',
                       (2, 11): 'missed', (2, 12): 'missed'},      # у 01003 отметок нет вовсе
    }
    return reference, plan_rows, group_data, lectures, timetable


def report():
    reference, _, group_data, lectures, timetable = data()
    return build_report('ИКБО-01-22', 'специальная дисциплина', reference, group_data, lectures, timetable)


def student(result, record_book):
    return next(item for item in result['students'] if item['record_book_number'] == record_book)


def course(result, code):
    return next(item for item in result['courses'] if item['code'] == code)


def test_one_lecture_is_two_hours():
    assert LECTURE_HOURS == 2
    assert report()['hours_per_lecture'] == 2


def test_planned_hours_follow_the_timetable():
    result = report()
    # лекция 09.ПАС стоит в расписании три раза → 3 × 2 = 6 часов
    assert (course(result, '09.ПАС')['planned_lectures'], course(result, '09.ПАС')['planned_hours']) == (3, 6)
    # лекция 09.МА с тегом есть, но в расписании её нет → 0 часов
    assert (course(result, '09.МА')['planned_lectures'], course(result, '09.МА')['planned_hours']) == (0, 0)
    # у 09.БД лекций с тегом нет — курс остаётся в отчёте с нулевыми часами
    assert (course(result, '09.БД')['lectures'], course(result, '09.БД')['planned_hours']) == ([], 0)


def test_attended_hours_count_only_attended_marks():
    result = report()
    rows = {row['course_code']: row for row in student(result, '01001')['courses']}
    # посетил два занятия из трёх → 4 часа из 6
    assert (rows['09.ПАС']['attended_lectures'], rows['09.ПАС']['attended_hours']) == (2, 4)
    assert (rows['09.ПАС']['planned_lectures'], rows['09.ПАС']['planned_hours']) == (3, 6)
    # только пропуски → 0 часов; вообще без отметок → тоже 0 часов
    assert student(result, '01002')['courses'][0]['attended_hours'] == 0
    assert student(result, '01003')['courses'][0]['attended_hours'] == 0


def test_student_rows_only_for_courses_he_takes():
    # 01002 не выбрал электив — строки с ним нет
    assert [row['course_code'] for row in student(report(), '01002')['courses']] == ['09.ПАС', '09.БД']
    # у 01001 три курса кафедры с типом записи из student_courses; курс чужой кафедры в отчёт не попадает
    rows = student(report(), '01001')['courses']
    assert [(row['course_code'], row['enrollment_type']) for row in rows] == [
        ('09.ПАС', 'mandatory'), ('09.БД', 'mandatory'), ('09.МА', 'elective')]


def test_totals_sum_over_courses():
    first = student(report(), '01001')
    assert (first['planned_hours'], first['attended_hours']) == (6, 4)


def test_student_information_comes_from_postgresql():
    result = report()
    first = student(result, '01001')
    assert (first['full_name'], first['email'], first['student_status'], first['enrollment_year']) == (
        'Иванов Иван Иванович', 'ivanov@example.edu', 'active', 2022)
    assert first['specialty'] == '09.03.01 Информатика и вычислительная техника'
    assert first['department'] == 'Кафедра архитектуры программных систем'
    # почта не заполнена — в отчёте null, остальные данные студента на месте
    third = student(result, '01003')
    assert (third['full_name'], third['student_status'], third['email']) == ('Сидоров Сидор Сидорович', 'expelled', None)
    assert [item['record_book_number'] for item in result['students']] == ['01001', '01002', '01003']


def test_curriculum_lists_enrolled_courses():
    result = report()
    # персональный план — все курсы студента, включая курс чужой кафедры
    assert student(result, '01001')['curriculum'] == '09.ПАС(6,обяз) 09.БД(4,обяз) 09.МА(6,электив) 09.Web(5,электив)'
    assert student(result, '01002')['curriculum'] == '09.ПАС(6,обяз) 09.БД(4,обяз)'
    assert curriculum({}, data()[0]['courses']) == ''


def test_course_and_group_information():
    result = report()
    pas = course(result, '09.ПАС')
    assert (pas['name'], pas['description'], pas['course_type'], pas['semester']) == (
        'Проектирование архитектуры ПС', 'Теория и практика', 'mandatory', 6)
    assert pas['department'] == {'name': 'Кафедра архитектуры программных систем', 'short_name': 'АПС'}
    assert pas['lectures'] == [{'lesson_id': 1, 'title': 'Введение в архитектуру ПО'}]
    assert pas['relations'] == [{'relation_type': 'prerequisite', 'other_course': '09.БД', 'this_course_is': 'target'}]
    # курсы в отчёте — только кафедры группы, в порядке учебного плана
    assert [item['code'] for item in result['courses']] == ['09.ПАС', '09.БД', '09.МА']
    info = result['group_info']
    assert (info['group'], info['course_number'], info['enrollment_year']) == ('ИКБО-01-22', 4, 2022)
    assert info['specialty'] == {'code': '09.03.01', 'name': 'Информатика и вычислительная техника'}
    assert (info['department'], info['institute']) == ('Кафедра архитектуры программных систем', 'ИПТИП')
    assert (result['group'], result['tag']) == ('ИКБО-01-22', 'специальная дисциплина')


def test_group_without_courses_of_its_chair():
    reference, plan_rows, group_data, lectures, timetable = data()
    group_data['plan'] = []   # например, ИСТ-01-22: в её плане нет курсов кафедры вычислительной техники
    result = build_report('ИСТ-01-22', 'специальная дисциплина', reference, group_data, lectures, timetable)
    assert result['courses'] == []
    assert all((item['courses'], item['planned_hours'], item['attended_hours']) == ([], 0, 0) for item in result['students'])
    assert result['group_info']['specialty']['code'] == '09.03.01'
    # персональный учебный план студента не зависит от того, есть ли в нём курсы кафедры группы
    assert student(result, '01001')['curriculum'].startswith('09.ПАС(6,обяз)')


def test_chair_courses_belong_to_department_of_specialty():
    reference, plan_rows, _, _, _ = data()
    # кафедра специальности — АПС: остаются три её курса, курс кафедры ИП отбрасывается
    chair = chair_courses(plan_rows, reference['courses'], reference['specialties'][1]['department_id'])
    assert [(row['course_id'], row['course_code'], row['semester'], row['course_type']) for row in chair] == [
        (1, '09.ПАС', 6, 'mandatory'), (2, '09.БД', 4, 'mandatory'), (3, '09.МА', 6, 'elective')]
    other_chair = chair_courses(plan_rows, reference['courses'], 2)
    assert [row['course_code'] for row in other_chair] == ['09.Web']
    assert chair_courses(plan_rows, reference['courses'], 3) == []


def test_course_relations_ignore_other_courses():
    relations = data()[0]['relations']
    courses = data()[0]['courses']
    assert course_relations(relations, '09.БД', courses) == [
        {'relation_type': 'prerequisite', 'other_course': '09.ПАС', 'this_course_is': 'source'}]
    assert course_relations(relations, '09.ПАС', courses) == [
        {'relation_type': 'prerequisite', 'other_course': '09.БД', 'this_course_is': 'target'}]
    assert course_relations(relations, '09.МА', courses) == []
    assert course_relations(relations, 'XX.XXX', courses) == []
