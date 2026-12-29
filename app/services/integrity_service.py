"""Проверка добросовестности: сходство работ, стиль, правила, метаданные.

Результат — сигналы с доказательствами для преподавателя. Вердиктов и санкций нет,
студенту ничего не отправляется.
"""

import logging
import shutil
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.models import (
    Assignment,
    Attachment,
    IntegrityReview,
    IntegritySignal,
    OralDefenseCheck,
    SimilarityFinding,
    StyleProfile,
    Submission,
    SubmissionFingerprint,
)
from app.database.models.enums import IntegrityReviewStatus, SubmissionStatus
from app.integrity.config import IntegrityConfig
from app.integrity.fingerprint import (
    NORMALIZER_VERSION,
    Comparison,
    Fingerprint,
    compare,
    fingerprint_code,
    fingerprint_text,
)
from app.integrity.flagging import should_flag
from app.integrity.levels import Level, cap_level
from app.integrity.oral import generate_questions
from app.integrity.rules import generation_phrases, imports_outside_course, metadata_signals
from app.integrity.signals import Signal
from app.integrity.style import build_profile, style_drift, style_features
from app.sandbox.workspace import build_workspace
from app.services.extraction.extractors import decode_text

log = logging.getLogger(__name__)

DETECTOR_VERSION = "1"
METHODS = {"code": "ast_winnowing", "text": "text_winnowing"}
TEXT_EXT = {".txt", ".md", ".rst"}
LIMITATION_SIMILARITY = (
    "Для коротких типовых заданий высокое сходство возможно у честных студентов. "
    "Общий стартовый код задания исключён из сравнения. Решение принимает преподаватель."
)


def config_from_settings(s: Settings) -> IntegrityConfig:
    return IntegrityConfig(
        high_levels_enabled=s.integrity_high_levels_enabled,
        sim_low=s.integrity_sim_low, sim_medium=s.integrity_sim_medium,
        sim_high=s.integrity_sim_high, min_fingerprints=s.integrity_min_fingerprints,
    )


@dataclass
class AnalyzeSummary:
    analyzed: int = 0
    signals: int = 0
    flagged: int = 0
    failed_submission_ids: list[int] = field(default_factory=list)


@dataclass
class SubmissionContent:
    code_files: dict[str, str]
    text: str
    attachment_meta: list[dict]
    local_modules: set[str]


# ---------------------------------------------------------------- чтение содержимого
def read_content(db: Session, submission: Submission, storage_dir: Path) -> SubmissionContent:
    attachments = db.scalars(
        select(Attachment).where(Attachment.submission_id == submission.id).order_by(Attachment.id)
    ).all()
    raw: list[tuple[str, bytes]] = []
    texts: list[str] = []
    metas: list[dict] = []
    for att in attachments:
        meta = att.file_metadata_json or {}
        metas.append({"filename": att.filename, **meta})
        try:
            raw.append((att.filename, (storage_dir / att.storage_path).read_bytes()))
        except OSError:
            log.warning("Файл вложения %s не найден", att.id)
        is_doc = meta.get("kind") in ("docx", "pdf") or (
            meta.get("kind") == "text" and Path(att.filename).suffix.lower() in TEXT_EXT
        )
        if is_doc and att.extracted_text_path:
            try:
                texts.append((storage_dir / att.extracted_text_path).read_text(encoding="utf-8"))
            except OSError:
                pass
    ws = build_workspace(raw)
    code = {name: decode_text(data)[0] for name, data in ws.files.items() if name.endswith(".py")}
    local = {Path(n).stem for n in code}
    return SubmissionContent(code, "\n\n".join(texts), metas, local)


def starter_fingerprint(assignment: Assignment, storage_dir: Path, cfg: IntegrityConfig):
    if not assignment.starter_code_path:
        return None
    path = storage_dir / assignment.starter_code_path
    try:
        ws = build_workspace([(path.name, path.read_bytes())])
    except OSError:
        return None
    code = {n: decode_text(d)[0] for n, d in ws.files.items() if n.endswith(".py")}
    return fingerprint_code(code, cfg.kgram, cfg.window) if code else None


def store_starter(db: Session, assignment: Assignment, filename: str, data: bytes,
                  storage_dir: Path) -> None:
    ext = Path(filename).suffix.lower()
    if ext not in (".py", ".zip"):
        raise ValueError("Нужен файл .py или .zip")
    if len(data) > 2 * 1024 * 1024:
        raise ValueError("Файл слишком большой (максимум 2 МБ)")
    if not build_workspace([(f"starter{ext}", data)]).has_python:
        raise ValueError("В файле нет Python-кода")
    folder = storage_dir / "starter" / str(assignment.id)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if old.is_dir():
            shutil.rmtree(old, ignore_errors=True)
        else:
            old.unlink()
    (folder / f"starter{ext}").write_bytes(data)
    assignment.starter_code_path = f"starter/{assignment.id}/starter{ext}"
    db.commit()


# ---------------------------------------------------------------- сигналы сходства
def similarity_level(score: float, cfg: IntegrityConfig) -> Level | None:
    if score >= cfg.sim_high:
        return Level.HIGH
    if score >= cfg.sim_medium:
        return Level.MEDIUM
    if score >= cfg.sim_low:
        return Level.LOW
    return None


def similarity_signal(kind: str, cmp: Comparison, level: Level, other: Submission,
                      this_id: int, this_assignment_id: int, swap: bool = False) -> Signal:
    pct = round(cmp.containment * 100)
    what = "по структуре кода" if kind == "code" else "по тексту"
    this_ranges, other_ranges = (cmp.ranges_b, cmp.ranges_a) if swap else (cmp.ranges_a, cmp.ranges_b)
    note = (" Совпадение сохраняется при переименовании переменных и удалении комментариев."
            if kind == "code" else "")
    return Signal(
        signal_type=f"peer_similarity_{kind}",
        level=level,
        score=round(cmp.containment, 3),
        explanation=f"Работы совпадают {what} на {pct}% (общих фрагментов: {cmp.shared}).{note}",
        limitations=LIMITATION_SIMILARITY,
        evidence={
            "kind": kind, "other_submission_id": other.id, "other_student_id": other.student_id,
            "other_assignment_id": other.assignment_id,
            "same_assignment": other.assignment_id == this_assignment_id,
            "containment": round(cmp.containment, 3), "jaccard": round(cmp.jaccard, 3),
            "shared": cmp.shared, "ranges_this": this_ranges, "ranges_other": other_ranges,
        },
    )


def _signal_row(submission_id: int, s: Signal, cfg: IntegrityConfig) -> IntegritySignal:
    level = cap_level(s.level, cfg.high_levels_enabled)
    evidence = dict(s.evidence)
    explanation = s.explanation
    if level != s.level:
        evidence["uncapped_level"] = s.level.value
        explanation += " (Уровень ограничен: пороги ещё не откалиброваны на ваших данных.)"
    return IntegritySignal(
        submission_id=submission_id, signal_type=s.signal_type, level=level, score=s.score,
        evidence_json=evidence, explanation=explanation, limitations=s.limitations,
        detector_version=DETECTOR_VERSION,
    )


def _save_fingerprint(db: Session, submission_id: int, kind: str, fp: Fingerprint,
                      features: dict | None = None) -> None:
    db.execute(delete(SubmissionFingerprint).where(
        SubmissionFingerprint.submission_id == submission_id, SubmissionFingerprint.kind == kind))
    db.add(SubmissionFingerprint(
        submission_id=submission_id, kind=kind, items_json=fp.to_json(), token_count=fp.tokens,
        features_json=features, normalizer_version=NORMALIZER_VERSION))


def _candidate_assignment_ids(db: Session, assignment: Assignment) -> list[int]:
    ids = [assignment.id]
    if assignment.code:  # то же задание в других группах и годах — архив
        ids += list(db.scalars(select(Assignment.id).where(
            Assignment.code == assignment.code, Assignment.id != assignment.id)))
    return ids


def _starter_union(db: Session, assignment_ids: list[int], storage_dir: Path,
                   cfg: IntegrityConfig) -> Fingerprint:
    union = Fingerprint()
    for a in db.scalars(select(Assignment).where(Assignment.id.in_(assignment_ids))):
        fp = starter_fingerprint(a, storage_dir, cfg)
        if fp:
            union.items.update(fp.items)
    return union


def _drop_previous(db: Session, submission_id: int, other_ids: list[int]) -> None:
    db.execute(delete(IntegritySignal).where(
        IntegritySignal.submission_id == submission_id,
        IntegritySignal.detector_version == DETECTOR_VERSION))
    db.execute(delete(SimilarityFinding).where(
        or_(SimilarityFinding.submission_a_id == submission_id,
            SimilarityFinding.submission_b_id == submission_id),
        SimilarityFinding.detector_version == DETECTOR_VERSION))
    if other_ids:  # обратные сигналы у других работ, ссылающиеся на эту
        for sig in db.scalars(select(IntegritySignal).where(
                IntegritySignal.submission_id.in_(other_ids),
                IntegritySignal.signal_type.like("peer_similarity%"),
                IntegritySignal.detector_version == DETECTOR_VERSION)):
            if (sig.evidence_json or {}).get("other_submission_id") == submission_id:
                db.delete(sig)


def _flag_if_needed(db: Session, submission_id: int) -> bool:
    signals = db.scalars(select(IntegritySignal).where(
        IntegritySignal.submission_id == submission_id,
        IntegritySignal.detector_version == DETECTOR_VERSION)).all()
    if not should_flag([(s.signal_type, s.level) for s in signals]):
        return False
    exists = db.scalar(select(IntegrityReview.id).where(IntegrityReview.submission_id == submission_id))
    if exists:
        return False
    db.add(IntegrityReview(submission_id=submission_id, status=IntegrityReviewStatus.PENDING))
    return True


# ---------------------------------------------------------------- анализ одной работы
def analyze_submission(db: Session, submission: Submission, storage_dir: Path,
                       cfg: IntegrityConfig) -> tuple[int, int]:
    """Возвращает (создано сигналов, создано флагов)."""
    assignment = db.get(Assignment, submission.assignment_id)
    content = read_content(db, submission, storage_dir)
    assignment_ids = _candidate_assignment_ids(db, assignment)
    starter = _starter_union(db, assignment_ids, storage_dir, cfg)

    prints: dict[str, Fingerprint] = {}
    if content.code_files:
        prints["code"] = fingerprint_code(content.code_files, cfg.kgram, cfg.window)
    if len(content.text.split()) >= cfg.text_min_words:
        prints["text"] = fingerprint_text(content.text)

    features = style_features(content.code_files) if content.code_files else None
    for kind in ("code", "text"):
        if kind in prints:
            _save_fingerprint(db, submission.id, kind, prints[kind],
                              features if kind == "code" else None)
    db.flush()

    # --- сходство с работами других студентов (в том числе из архива)
    others = db.scalars(select(Submission).where(
        Submission.id != submission.id, Submission.student_id != submission.student_id,
        Submission.assignment_id.in_(assignment_ids))).all()
    other_by_id = {o.id: o for o in others}
    _drop_previous(db, submission.id, list(other_by_id))

    new_signals: list[IntegritySignal] = []
    reverse_signals: list[tuple[int, IntegritySignal]] = []
    for kind, mine in prints.items():
        mine_clean = mine.minus(starter) if kind == "code" else mine
        best: dict[int, tuple[float, Comparison, Submission]] = {}
        rows = db.scalars(select(SubmissionFingerprint).where(
            SubmissionFingerprint.kind == kind,
            SubmissionFingerprint.submission_id.in_(list(other_by_id) or [0]))).all()
        for row in rows:
            theirs = Fingerprint.from_json(row.items_json or [], row.token_count)
            theirs_clean = theirs.minus(starter) if kind == "code" else theirs
            if min(len(mine_clean), len(theirs_clean)) < cfg.min_fingerprints:
                continue
            cmp = compare(mine_clean, theirs_clean)
            other = other_by_id[row.submission_id]
            if cmp.containment >= cfg.sim_low and (
                    other.student_id not in best or cmp.containment > best[other.student_id][0]):
                best[other.student_id] = (cmp.containment, cmp, other)
        top = sorted(best.values(), key=lambda t: -t[0])[: cfg.max_findings_per_submission]
        for score, cmp, other in top:
            level = similarity_level(score, cfg)
            a_id, b_id = sorted([submission.id, other.id])
            swap = a_id != submission.id
            db.add(SimilarityFinding(
                assignment_id=assignment.id, submission_a_id=a_id, submission_b_id=b_id,
                method=METHODS[kind], score=round(score, 4),
                matched_fragments_json={
                    "kind": kind, "containment": round(cmp.containment, 3),
                    "jaccard": round(cmp.jaccard, 3), "shared": cmp.shared,
                    "other_assignment_id": other.assignment_id,
                    "ranges": {str(a_id): cmp.ranges_b if swap else cmp.ranges_a,
                               str(b_id): cmp.ranges_a if swap else cmp.ranges_b},
                },
                detector_version=DETECTOR_VERSION))
            new_signals.append(_signal_row(
                submission.id, similarity_signal(kind, cmp, level, other, submission.id,
                                                 assignment.id), cfg))
            reverse_signals.append((other.id, _signal_row(
                other.id, similarity_signal(kind, cmp, level, submission, other.id,
                                            other.assignment_id, swap=True), cfg)))

    # --- остальные детекторы
    extra: list[Signal] = []
    if content.code_files:
        for s in (generation_phrases(content.code_files),
                  imports_outside_course(content.code_files, assignment.allowed_imports_json,
                                         content.local_modules)):
            if s:
                extra.append(s)
        if features:
            history = _style_history(db, submission)
            drift = style_drift(features, history)
            if drift:
                extra.append(drift)
            _update_profile(db, submission.student_id, history + [features])
    extra += metadata_signals(content.attachment_meta, submission.submitted_at)
    new_signals += [_signal_row(submission.id, s, cfg) for s in extra]

    for row in new_signals:
        db.add(row)
    for other_id, row in reverse_signals:
        db.add(row)
    db.flush()

    flagged = int(_flag_if_needed(db, submission.id))
    for other_id in {oid for oid, _ in reverse_signals}:
        flagged += int(_flag_if_needed(db, other_id))
    submission.integrity_analyzed_at = datetime.now(UTC)
    db.commit()
    return len(new_signals), flagged


def _style_history(db: Session, submission: Submission) -> list[dict]:
    """Признаки стиля прошлых работ студента (по одной на задание, самая поздняя)."""
    rows = db.execute(
        select(Submission.assignment_id, Submission.id, SubmissionFingerprint.features_json)
        .join(SubmissionFingerprint, SubmissionFingerprint.submission_id == Submission.id)
        .where(Submission.student_id == submission.student_id, Submission.id < submission.id,
               SubmissionFingerprint.kind == "code",
               SubmissionFingerprint.features_json.is_not(None))
        .order_by(Submission.id)).all()
    latest: dict[int | None, dict] = {}
    for assignment_id, _sid, feats in rows:
        if feats:  # JSON null (слишком мало кода) пропускаем
            latest[assignment_id] = feats
    return list(latest.values())


def _update_profile(db: Session, student_id: int, history: list[dict]) -> None:
    profile = build_profile(history)
    row = db.scalar(select(StyleProfile).where(StyleProfile.student_id == student_id))
    if row is None:
        db.add(StyleProfile(student_id=student_id, features_json=profile, based_on_n=len(history)))
    else:
        row.features_json = profile
        row.based_on_n = len(history)


# ---------------------------------------------------------------- пакетный запуск
def analyze_pending(db: Session, storage_dir: Path, cfg: IntegrityConfig, *, limit: int = 50,
                    force: bool = False, submission_id: int | None = None) -> AnalyzeSummary:
    query = select(Submission.id).where(
        Submission.status == SubmissionStatus.REGISTERED, Submission.assignment_id.is_not(None))
    if submission_id is not None:
        query = query.where(Submission.id == submission_id)
    elif not force:
        query = query.where(Submission.integrity_analyzed_at.is_(None))
    ids = list(db.scalars(query.order_by(Submission.id).limit(limit)))
    summary = AnalyzeSummary()
    for sid in ids:
        try:
            signals, flagged = analyze_submission(db, db.get(Submission, sid), storage_dir, cfg)
        except Exception:
            db.rollback()
            log.exception("Не удалось проанализировать сдачу %s", sid)
            summary.failed_submission_ids.append(sid)
            continue
        summary.analyzed += 1
        summary.signals += signals
        summary.flagged += flagged
    return summary


# ---------------------------------------------------------------- вопросы к защите
def create_oral_defense(db: Session, submission: Submission, storage_dir: Path) -> OralDefenseCheck:
    content = read_content(db, submission, storage_dir)
    check = OralDefenseCheck(submission_id=submission.id,
                             questions_json=generate_questions(content.code_files))
    db.add(check)
    db.commit()
    db.refresh(check)
    return check
