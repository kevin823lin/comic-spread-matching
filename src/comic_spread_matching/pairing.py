"""Pure chapter pairing from saved adjacent-candidate evidence."""
from collections.abc import Mapping, Sequence
from typing import cast

from .types import (
    ChapterAnalysis, ChapterPairing, EvaluationStatus, GroupMode,
    IncompleteAnalysisError, MatchAnchor, MatchResult, METHOD_ORDER,
    PageGroup, PageSide, PairingMode, PairingModeInput, ReadingDirection, normalize_mode,
)


def _search(matches: Mapping[int, MatchResult], start: int, stop: int) -> tuple[bool, MatchAnchor | None]:
    """Return whether a strongest/first anchor is proved, and that anchor."""
    for method in METHOD_ORDER:
        for index in range(start, stop):
            candidate = matches.get(index)
            result = next((r for r in candidate.methods if r.method == method), None) if candidate else None
            if result is None or result.status == EvaluationStatus.NOT_EVALUATED:
                return False, None
            if result.status == EvaluationStatus.MATCHED:
                return True, MatchAnchor((index, index + 1), method, cast(float, result.score))
    return True, None


def _anchors(page_count: int, matches: Mapping[int, MatchResult], mode: PairingMode) -> tuple[bool, tuple[MatchAnchor | None, MatchAnchor | None, MatchAnchor | None]]:
    stop = max(0, page_count - 1)
    if mode == PairingMode.AUTO:
        complete, opening = _search(matches, 0, min(1, stop))
        if not complete:
            return False, (None, None, None)
        complete, body = _search(matches, 2 if opening else 1, stop)
        return complete, (opening, body, None)
    start = 0 if mode == PairingMode.UNIFIED else 1
    complete, anchor = _search(matches, start, stop)
    return complete, (None, None, anchor) if mode == PairingMode.UNIFIED else (None, anchor, None)


def _completed_modes(page_count: int, wide_images: Sequence[int], matches: Sequence[MatchResult]) -> tuple[PairingMode, ...]:
    """Prove mode completeness without treating missing evidence as rejection."""
    if wide_images or not page_count:
        return tuple(PairingMode)
    by_index = {match.pages[0]: match for match in matches}
    return tuple(mode for mode in PairingMode if _anchors(page_count, by_index, mode)[0])


def get_pairing(
    analysis: ChapterAnalysis, *, mode: PairingModeInput = PairingMode.AUTO, spreadshift: bool = False,
) -> ChapterPairing:
    """Derive ordered groups without reading source images."""
    mode = normalize_mode(mode)
    if type(spreadshift) is not bool:
        raise ValueError('spreadshift must be a bool')
    if mode not in analysis.completed_modes:
        raise IncompleteAnalysisError(f'Analysis is incomplete for {mode.value}')
    opening = body = unified = None
    shift = None
    if not analysis.page_count:
        reason = 'empty'
    elif analysis.wide_images:
        reason = 'wide_image'
    else:
        complete, (opening, body, unified) = _anchors(
            analysis.page_count, {m.pages[0]: m for m in analysis.matches}, mode)
        if not complete:
            raise IncompleteAnalysisError(f'Analysis is incomplete for {mode.value}')
        anchor = unified if mode == PairingMode.UNIFIED else body
        shift = bool(anchor.pages[0] % 2) if anchor else False if opening else spreadshift
        reason = 'detected' if anchor else 'opening' if opening else 'spreadshift'
    groups = []
    sides = ((PageSide.RIGHT, PageSide.LEFT) if analysis.direction == ReadingDirection.RTL
             else (PageSide.LEFT, PageSide.RIGHT))
    index = 0
    while index < analysis.page_count:
        if analysis.wide_images:
            groups.append(PageGroup((index,), GroupMode.NATIVE, (None,)))
            index += 1
            continue
        paired = (index + 1 < analysis.page_count
                  and not (mode == PairingMode.SINGLE and index == 0)
                  and (bool(index % 2) == shift or (opening is not None and index == 0)))
        pages = (index, index + 1) if paired else (index,)
        groups.append(PageGroup(pages, GroupMode.PAIRED if paired else GroupMode.SINGLE,
                                sides if paired else (PageSide.CENTER,)))
        index += len(pages)
    return ChapterPairing(mode, opening, body, unified, reason, spreadshift, shift, tuple(groups))
