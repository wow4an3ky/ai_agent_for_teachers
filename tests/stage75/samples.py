"""Примеры кода для тестов проверки добросовестности."""

ORIGINAL = '''
"""Учёт оценок студентов."""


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
    return "\\n".join(lines)


def main():
    data = {"anna": [90, 85, 100], "boris": [70, 65, 80], "vera": [100, 95]}
    data = normalize(data)
    print(report(data))
    print(best_student(data))


if __name__ == "__main__":
    main()
'''

# То же самое: другие имена, другие комментарии, другие docstring и литералы
RENAMED = '''
# переписанная версия
def mean_value(marks):
    """Среднее значение (другой текст)."""
    s = 0
    for m in marks:
        s += m
    if len(marks) == 0:
        return 0
    return s / len(marks)


def top_pupil(table):
    # ищем лучшего
    leader = None
    leader_value = -1
    for key, marks in table.items():
        val = mean_value(marks)
        if val > leader_value:
            leader_value = val
            leader = key
    return leader, leader_value


def clean_up(table):
    out = {}
    for key, marks in table.items():
        ok = [m for m in marks if 1 <= m <= 10]
        out[key.strip().title()] = ok
    return out


def make_report(table):
    rows = []
    for key in sorted(table):
        rows.append(key + " -> " + str(round(mean_value(table[key]), 3)))
    return "|".join(rows)


def run():
    info = {"ivan": [5, 4, 3], "olga": [2, 5, 4], "petr": [3, 3]}
    info = clean_up(info)
    print(make_report(info))
    print(top_pupil(info))


if __name__ == "__main__":
    run()
'''

UNRELATED = '''
import math


class Vector:
    def __init__(self, x, y):
        self.x = x
        self.y = y

    def length(self):
        return math.sqrt(self.x ** 2 + self.y ** 2)

    def __add__(self, other):
        return Vector(self.x + other.x, self.y + other.y)

    def scale(self, k):
        return Vector(self.x * k, self.y * k)


def fib(n, memo={}):
    if n in memo:
        return memo[n]
    if n < 2:
        return n
    memo[n] = fib(n - 1) + fib(n - 2)
    return memo[n]


def is_prime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True


def primes_up_to(limit):
    return [p for p in range(limit + 1) if is_prime(p)]


print(Vector(3, 4).length(), fib(20), primes_up_to(30))
'''

STARTER = '''
import sys


def read_input(path):
    with open(path) as f:
        return [line.strip() for line in f if line.strip()]


def write_output(path, rows):
    with open(path, "w") as f:
        for row in rows:
            f.write(str(row) + "\\n")


def parse_args(argv):
    if len(argv) != 3:
        print("usage: prog input output")
        sys.exit(1)
    return argv[1], argv[2]
'''

SOLUTION_A = STARTER + '''

def solve_a(rows):
    result = []
    for row in rows:
        parts = row.split(",")
        result.append(sum(int(p) for p in parts))
    return result
'''

SOLUTION_B = STARTER + '''

def solve_b(rows):
    counts = {}
    for row in rows:
        for word in row.split():
            counts[word] = counts.get(word, 0) + 1
    return sorted(counts.items(), key=lambda kv: -kv[1])
'''


def style_plain(n: int) -> str:
    """Короткие snake_case имена, без комментариев и docstring."""
    return "\n".join(
        f"def f{n}_{i}(a, b):\n    x = a + b\n    y = x * {i + 2}\n    z = y - a\n    return z\n"
        for i in range(4)
    )


def style_fancy(n: int) -> str:
    """Длинные camelCase имена, docstring, аннотации, комментарии."""
    out = []
    for i in range(4):
        out.append(
            f"# Вычисляет итоговое значение номер {n}{i}\n"
            f"def calculateTotalValue{n}{i}(firstOperand: int, secondOperand: int) -> int:\n"
            f'    """Вычисляет итоговое значение."""\n'
            f"    # складываем операнды\n"
            f"    intermediateSum = firstOperand + secondOperand\n"
            f"    # умножаем на коэффициент\n"
            f"    scaledResult = intermediateSum * {i + 2}\n"
            f"    return scaledResult - firstOperand\n"
        )
    return "\n".join(out)


TEXT_A = " ".join(f"Слово{i % 37} и предложение номер {i % 11} про тему {i % 7}." for i in range(80))
TEXT_B = " ".join(f"Совсем другой рассказ {i * 3} о {i % 13} разных вещах {i * 5}." for i in range(80))
