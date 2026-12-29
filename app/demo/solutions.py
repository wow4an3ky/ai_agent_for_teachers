"""Демо-данные: тесты преподавателя и решения студентов (все написаны для демонстрации)."""

TESTS_SOURCE = r'''from lab1 import average, best_student, normalize, report


def test_average():
    assert average([90, 80]) == 85


def test_average_of_empty_list_is_zero():
    assert average([]) == 0


def test_best_student():
    assert best_student({"a": [50], "b": [90, 100]}) == ("b", 95)


def test_normalize_filters_and_titles():
    assert normalize({" anna ": [90, 120, -5, 70]}) == {"Anna": [90, 70]}


def test_report_is_sorted_by_name():
    assert report({"b": [100], "a": [50, 60]}) == "a: 55.0\nb: 100.0"
'''

# Иван: образцовое решение
IVAN_OK = r'''"""Учёт оценок студентов."""


def average(grades):
    """Средняя оценка."""
    total = 0
    for g in grades:
        total += g
    if len(grades) == 0:
        return 0
    return total / len(grades)


def best_student(records):
    best_name = None
    best_score = -1
    for name, grades in records.items():
        score = average(grades)
        if score > best_score:
            best_score = score
            best_name = name
    return best_name, best_score


def normalize(records):
    result = {}
    for name, grades in records.items():
        cleaned = [g for g in grades if 0 <= g <= 100]
        result[name.strip().title()] = cleaned
    return result


def report(records):
    lines = []
    for name in sorted(records):
        lines.append(name + ": " + str(round(average(records[name]), 2)))
    return "\n".join(lines)


def main():
    data = {"anna": [90, 85, 100], "boris": [70, 65, 80], "vera": [100, 95]}
    data = normalize(data)
    print(report(data))
    print(best_student(data))


if __name__ == "__main__":
    main()
'''

# Пётр: то же решение с переименованными переменными и другими комментариями
PETR_COPY = r'''# моя версия лабораторной
def average(grades):
    """Возвращает среднее."""
    s = 0
    for x in grades:
        s += x
    if len(grades) == 0:
        return 0
    return s / len(grades)


def best_student(records):
    leader = None
    top = -1
    for key, marks in records.items():
        value = average(marks)
        if value > top:
            top = value
            leader = key
    return leader, top


def normalize(records):
    out = {}
    for key, marks in records.items():
        good = [m for m in marks if 0 <= m <= 100]
        out[key.strip().title()] = good
    return out


def report(records):
    rows = []
    for key in sorted(records):
        rows.append(key + ": " + str(round(average(records[key]), 2)))
    return "\n".join(rows)


def main():
    data = {"ivan": [5, 4, 5], "olga": [4, 4], "petr": [3, 5, 4]}
    data = normalize(data)
    print(report(data))
    print(best_student(data))


if __name__ == "__main__":
    main()
'''

# Мария: первая попытка с ошибками, вторая исправленная
MARIA_PARTIAL = r'''def average(grades):
    return sum(grades) / len(grades)


def best_student(records):
    name = list(records)[0]
    return name, average(records[name])


def normalize(records):
    return {k.strip(): v for k, v in records.items()}


def report(records):
    return "\n".join(f"{k}: {round(average(v), 2)}" for k, v in sorted(records.items()))
'''
MARIA_FIXED = r'''def average(grades):
    return sum(grades) / len(grades) if grades else 0


def best_student(records):
    scores = {name: average(marks) for name, marks in records.items()}
    best = max(scores, key=scores.get)
    return best, scores[best]


def normalize(records):
    return {
        name.strip().title(): [g for g in marks if 0 <= g <= 100]
        for name, marks in records.items()
    }


def report(records):
    return "\n".join(f"{n}: {round(average(m), 2)}" for n, m in sorted(records.items()))
'''

# Олег: верное решение, но сданное с опозданием
OLEG_LATE = r'''def average(grades):
    if not grades:
        return 0
    return sum(grades) / len(grades)


def best_student(records):
    ranking = sorted(((average(g), n) for n, g in records.items()), reverse=True)
    score, name = ranking[0]
    return name, score


def normalize(records):
    result = {}
    for name, grades in records.items():
        result[name.strip().title()] = list(filter(lambda g: 0 <= g <= 100, grades))
    return result


def report(records):
    lines = []
    for name in sorted(records):
        avg = average(records[name])
        lines.append("{}: {}".format(name, round(avg, 2)))
    return "\n".join(lines)
'''

# Дмитрий: верное решение с фразой из ответа чат-бота в комментарии
DMITRY_PHRASE = r'''# Here's the code you asked for
from statistics import mean


def average(grades):
    """Calculate the average grade of a student."""
    return float(mean(grades)) if grades else 0


def best_student(records):
    """Return the best student and the score."""
    best = max(records, key=lambda name: average(records[name]))
    return best, average(records[best])


def normalize(records):
    """Clean the records."""
    cleaned = {}
    for name, grades in records.items():
        cleaned[name.strip().title()] = [g for g in grades if 0 <= g <= 100]
    return cleaned


def report(records):
    """Build the text report."""
    return "\n".join(
        name + ": " + str(round(average(records[name]), 2)) for name in sorted(records)
    )
'''
