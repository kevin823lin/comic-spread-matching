"""Adjacent chapter analysis with reusable features and method evidence."""
from collections.abc import Iterable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from multiprocessing import get_context
from pathlib import Path

from .features import extract_features, get_image_size
from .matching import _evaluate_method, _StatisticsCache
from .pairing import _completed_modes
from .types import (
    ChapterAnalysis, DirectionInput, EvaluationStatus, ImageFeatures,
    MatchMethod, MatchResult, MethodResult, METHOD_ORDER, PageInput, PairingMode,
    PairingModeInput, ReadingDirection, normalize_direction, normalize_mode,
)


def _normalize_modes(modes):
    if modes is None:
        return tuple(PairingMode)
    result = tuple(dict.fromkeys(normalize_mode(mode) for mode in modes))
    if not result:
        raise ValueError('modes must contain at least one pairing mode')
    return result


def analyze_chapter(
    images: Sequence[PageInput], *, direction: DirectionInput = ReadingDirection.RTL,
    modes: Iterable[PairingModeInput] | None = None, exhaustive: bool = False,
) -> ChapterAnalysis:
    """Inspect all headers, then obtain sufficient adjacent evidence for modes."""
    direction = normalize_direction(direction)
    modes = _normalize_modes(modes)
    if type(exhaustive) is not bool:
        raise ValueError('exhaustive must be a bool')
    count = len(images)
    sizes = []
    for index in range(count):
        try:
            sizes.append(get_image_size(images[index]))
        except Exception as error:
            error.add_note(f'Chapter page index: {index}')
            raise
    wide = tuple(index for index, (width, height) in enumerate(sizes) if width >= height)
    features = {}
    evidence: dict[int, dict[MatchMethod, MethodResult]] = {}
    statistics: dict[int, _StatisticsCache] = {}

    def feature(index):
        if index not in features:
            try:
                image = images[index]
                features[index] = image if isinstance(image, ImageFeatures) else extract_features(image)
            except Exception as error:
                error.add_note(f'Chapter page index: {index}')
                raise
        return features[index]

    def evaluate(index, method):
        results = evidence.setdefault(index, {})
        if method not in results:
            results[method] = _evaluate_method(
                feature(index), feature(index + 1), method, direction=direction,
                cache=statistics.setdefault(index, {}))
        return results[method]

    def search(start, stop):
        for method in METHOD_ORDER:
            for index in range(start, stop):
                if evaluate(index, method).status == EvaluationStatus.MATCHED:
                    return index
        return None

    stop = max(0, count - 1)
    if exhaustive:
        for index in range(stop):
            for method in METHOD_ORDER:
                evaluate(index, method)
    elif not wide:
        # All searches share feature and method evidence, including the opening.
        if PairingMode.AUTO in modes:
            opening = search(0, min(1, stop))
            search(2 if opening is not None else 1, stop)
        if PairingMode.UNIFIED in modes:
            search(0, stop)
        if PairingMode.SINGLE in modes:
            search(1, stop)
    matches = tuple(
        MatchResult((index, index + 1), tuple(
            results.get(method, MethodResult(method, EvaluationStatus.NOT_EVALUATED, {}))
            for method in METHOD_ORDER))
        for index, results in sorted(evidence.items()))
    completed = _completed_modes(count, wide, matches)
    return ChapterAnalysis(count, direction, tuple(sizes), wide, matches, completed)


def analyze_chapters(
    chapters: Iterable[Sequence[PageInput]], *,
    direction: DirectionInput = ReadingDirection.RTL,
    modes: Iterable[PairingModeInput] | None = None,
    exhaustive: bool = False, workers: int = 1,
) -> list[ChapterAnalysis]:
    """Analyze chapters in order, with a bounded spawn pool when workers > 1."""
    if type(workers) is not int or workers < 1:
        raise ValueError('workers must be a positive integer')
    direction = normalize_direction(direction)
    modes = _normalize_modes(modes)
    if type(exhaustive) is not bool:
        raise ValueError('exhaustive must be a bool')
    if workers > 1:
        return _analyze_parallel(chapters, direction, modes, exhaustive, workers)
    results: list[ChapterAnalysis] = []
    for index, chapter in enumerate(chapters):
        try:
            results.append(analyze_chapter(chapter, direction=direction, modes=modes, exhaustive=exhaustive))
        except Exception as error:
            error.add_note(f'Chapter index: {index}')
            raise
    return results

def _analyze_parallel(chapters, direction, modes, exhaustive, workers):
    """Keep submitted work plus results awaiting their turn within one window."""
    chapters = iter(chapters)
    executor = ProcessPoolExecutor(max_workers=workers, mp_context=get_context('spawn'))
    pending: dict[Future[ChapterAnalysis], int] = {}
    buffered: dict[int, ChapterAnalysis] = {}
    results: list[ChapterAnalysis] = []
    exhausted = False
    submitted = 0

    def fill_window():
        nonlocal exhausted, submitted
        while not exhausted and len(pending) + len(buffered) < workers:
            try:
                chapter = next(chapters)
            except StopIteration:
                exhausted = True
                break
            except Exception as error:
                error.add_note(f'Chapter index: {submitted}')
                raise
            try:
                if type(chapter) not in (list, tuple):
                    raise TypeError('Parallel chapters must be ordinary lists or tuples; use workers=1 for lazy sequences')
                for index, page in enumerate(chapter):
                    if not isinstance(page, (str, Path, bytes, ImageFeatures)):
                        raise TypeError(f'Parallel page index {index} must be a path, encoded bytes, or ImageFeatures; use workers=1 for Pillow images')
                future = executor.submit(analyze_chapter, chapter, direction=direction,
                                         modes=modes, exhaustive=exhaustive)
            except Exception as error:
                error.add_note(f'Chapter index: {submitted}')
                raise
            pending[future] = submitted
            submitted += 1

    try:
        fill_window()
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            # Inspect the entire completed batch before submitting any new work.
            for future in done:
                index = pending.pop(future)
                try:
                    buffered[index] = future.result()
                except Exception as error:
                    error.add_note(f'Chapter index: {index}')
                    raise
            while len(results) in buffered:
                results.append(buffered.pop(len(results)))
            fill_window()
        return results
    finally:
        for future in pending:
            future.cancel()
        executor.shutdown(wait=True, cancel_futures=True)
