"""Калибровка порогов сходства: при каком пороге копии находятся без ложных флагов.

    python scripts/calibrate_thresholds.py                    # встроенный синтетический набор
    python scripts/calibrate_thresholds.py --pairs-csv my.csv # ваши размеченные пары
    python scripts/calibrate_thresholds.py --max-fpr 0.05     # допустить 5% ложных флагов

Формат CSV (UTF-8, пути относительно файла CSV):
    file_a,file_b,label
    ivan/lab1.py,petr/lab1.py,copy
    ivan/lab1.py,olga/lab1.py,independent
"""

import argparse
import json
import statistics
from pathlib import Path

from app.integrity import calibration as cal


def kind_table(pairs: list[cal.PairScore]) -> list[dict]:
    rows = []
    for kind in dict.fromkeys(p.kind for p in pairs):
        scores = [p.score for p in pairs if p.kind == kind and p.score is not None]
        if scores:
            rows.append({"kind": kind, "n": len(scores), "min": min(scores),
                         "mean": statistics.fmean(scores), "max": max(scores)})
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pairs-csv", type=Path, help="CSV с размеченными парами")
    parser.add_argument("--with-builtin", action="store_true",
                        help="добавить встроенный набор к вашему CSV")
    parser.add_argument("--max-fpr", type=float, default=0.0,
                        help="допустимая доля ложных флагов среди независимых пар (по умолчанию 0)")
    parser.add_argument("--json", action="store_true", help="вывод в JSON")
    args = parser.parse_args()

    pairs: list[cal.PairScore] = []
    if args.pairs_csv:
        pairs += cal.load_pairs_csv(args.pairs_csv)
    if not args.pairs_csv or args.with_builtin:
        pairs += cal.builtin_pairs()

    negatives = cal.scores_of(pairs, cal.INDEPENDENT)
    if not negatives or not cal.scores_of(pairs, cal.COPY):
        raise SystemExit("Нужны и пары-копии, и независимые пары.")
    suggestion = cal.suggest_thresholds(negatives, args.max_fpr)
    table = cal.evaluate(pairs)
    skipped = sum(p.score is None for p in pairs)

    if args.json:
        print(json.dumps({"suggestion": suggestion, "by_kind": kind_table(pairs),
                          "thresholds": [vars(r) | {"recall": r.recall, "fpr": r.false_flag_rate,
                                                    "precision": r.precision} for r in table],
                          "uncomparable_pairs": skipped}, ensure_ascii=False, indent=2))
        return

    print(f"Пар: {len(pairs)} (копий {len(cal.scores_of(pairs, cal.COPY))}, "
          f"независимых {len(negatives)}); слишком мало кода для сравнения: {skipped}\n")
    print("Сходство по типам пар (доля совпавших отпечатков меньшей работы):")
    print(f"  {'тип':12s} {'пар':>4s} {'мин':>5s} {'средн':>6s} {'макс':>5s}")
    for r in kind_table(pairs):
        print(f"  {r['kind']:12s} {r['n']:4d} {r['min']:5.2f} {r['mean']:6.2f} {r['max']:5.2f}")
    print("\nПорог -> какую долю копий находит и какую долю честных пар ложно помечает:")
    print(f"  {'порог':>6s} {'копии найдены':>14s} {'ложные флаги':>13s} {'точность':>9s}")
    for r in table:
        print(f"  {r.threshold:6.2f} {r.recall:14.0%} {r.false_flag_rate:13.0%} {r.precision:9.0%}")
    print(f"\nСамое высокое сходство среди независимых работ: {suggestion['highest_independent_score']}")
    print("Предлагаемые пороги (запас над честными работами):")
    for level in ("low", "medium", "high"):
        print(f"  INTEGRITY_SIM_{level.upper()}={suggestion[level]}")
    print("\nМедиум и высокий уровни включаются так: INTEGRITY_HIGH_LEVELS_ENABLED=true")
    print("Набор небольшой и синтетический: перепроверьте на своих данных (--pairs-csv).")


if __name__ == "__main__":
    main()
