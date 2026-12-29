"""Размеченный набор для калибровки: независимые решения нескольких задач.

Для каждой задачи есть несколько настоящих, по-разному написанных решений. Копии получаются
из них приёмами маскировки (см. calibration.transforms); независимые решения одной задачи
дают «трудные» ложные срабатывания: они естественно похожи.
"""

from app.demo import solutions as demo

WORDS_LOOPS = '''def count_words(text):
    counts = {}
    for word in text.lower().split():
        word = word.strip(".,!?;:")
        if word:
            counts[word] = counts.get(word, 0) + 1
    return counts


def top_words(text, n):
    counts = count_words(text)
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return items[:n]


def unique_words(text):
    return sorted(count_words(text))


def longest_word(text):
    best = ""
    for word in count_words(text):
        if len(word) > len(best):
            best = word
    return best
'''

WORDS_REGEX = '''import re
from collections import Counter


def tokens(text):
    return re.findall(r"\\w+", text.lower())


def count_words(text):
    return dict(Counter(tokens(text)))


def top_words(text, n):
    return Counter(tokens(text)).most_common(n)


def unique_words(text):
    return sorted(set(tokens(text)))


def longest_word(text):
    return max(tokens(text), key=len, default="")
'''

WORDS_WHILE = '''def count_words(text):
    result = {}
    words = text.lower().split()
    i = 0
    while i < len(words):
        w = words[i].strip(".,!?;:")
        if w:
            if w in result:
                result[w] += 1
            else:
                result[w] = 1
        i += 1
    return result


def top_words(text, n):
    result = count_words(text)
    pairs = list(result.items())
    pairs.sort(key=lambda p: p[1], reverse=True)
    return pairs[:n]


def unique_words(text):
    result = list(count_words(text).keys())
    result.sort()
    return result


def longest_word(text):
    longest = ""
    for w in unique_words(text):
        if len(w) >= len(longest):
            longest = w
    return longest
'''

NUMBERS_LOOPS = '''def is_prime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True


def primes_up_to(n):
    result = []
    for k in range(2, n + 1):
        if is_prime(k):
            result.append(k)
    return result


def fibonacci(n):
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a


def gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def digits_sum(n):
    total = 0
    while n > 0:
        total += n % 10
        n //= 10
    return total
'''

NUMBERS_FUNCTIONAL = '''from math import gcd as _gcd, isqrt


def is_prime(n):
    return n > 1 and all(n % d for d in range(2, isqrt(n) + 1))


def primes_up_to(n):
    return [k for k in range(2, n + 1) if is_prime(k)]


def fibonacci(n):
    if n < 2:
        return n
    return fibonacci(n - 1) + fibonacci(n - 2)


def gcd(a, b):
    return _gcd(a, b)


def digits_sum(n):
    return sum(int(c) for c in str(n))
'''

NUMBERS_SIEVE = '''def is_prime(n):
    if n in (2, 3):
        return True
    if n < 2 or n % 2 == 0:
        return False
    for d in range(3, int(n ** 0.5) + 1, 2):
        if n % d == 0:
            return False
    return True


def primes_up_to(n):
    sieve = [True] * (n + 1)
    sieve[:2] = [False, False][: n + 1]
    for i in range(2, int(n ** 0.5) + 1):
        if sieve[i]:
            for j in range(i * i, n + 1, i):
                sieve[j] = False
    return [i for i, ok in enumerate(sieve) if ok]


def fibonacci(n):
    seq = [0, 1]
    while len(seq) <= n:
        seq.append(seq[-1] + seq[-2])
    return seq[n]


def gcd(a, b):
    if b == 0:
        return a
    return gcd(b, a % b)


def digits_sum(n):
    s = 0
    for ch in str(n):
        s += int(ch)
    return s
'''

TASKS: dict[str, dict[str, str]] = {
    "grades": {"loops": demo.IVAN_OK, "dict_max": demo.MARIA_FIXED,
               "sorted": demo.OLEG_LATE, "statistics": demo.DMITRY_PHRASE},
    "words": {"loops": WORDS_LOOPS, "regex": WORDS_REGEX, "while": WORDS_WHILE},
    "numbers": {"loops": NUMBERS_LOOPS, "functional": NUMBERS_FUNCTIONAL, "sieve": NUMBERS_SIEVE},
}
