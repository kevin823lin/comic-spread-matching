"""Public feature, evidence, and pairing values."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping, Self, TypeAlias, cast

from PIL import Image

FORMAT_VERSION = 1
SAMPLING = 'edge50-strip8-box-v1'


class ReadingDirection(StrEnum):
    RTL = 'rtl'
    LTR = 'ltr'


class PairingMode(StrEnum):
    AUTO = 'auto'
    UNIFIED = 'unified'
    SINGLE = 'single'


class MatchMethod(StrEnum):
    RGB = 'rgb'
    STRIP = 'strip'
    STRIP_FALLBACK = 'strip_fallback'
    EDGE_PROFILE = 'edge_profile'


METHOD_ORDER = tuple(MatchMethod)
RGB_DISTANCE_LIMIT = 30
CORRELATION_MIN = {MatchMethod.STRIP: .93, MatchMethod.STRIP_FALLBACK: .82, MatchMethod.EDGE_PROFILE: .95}


class EvaluationStatus(StrEnum):
    NOT_EVALUATED = 'not_evaluated'
    MATCHED = 'matched'
    REJECTED = 'rejected'
    UNDEFINED = 'undefined'


class GroupMode(StrEnum):
    PAIRED = 'paired'
    SINGLE = 'single'
    NATIVE = 'native'


class PageSide(StrEnum):
    LEFT = 'left'
    RIGHT = 'right'
    CENTER = 'center'


class IncompleteAnalysisError(ValueError):
    """The saved evidence cannot yet determine the requested strategy."""


DirectionInput: TypeAlias = ReadingDirection | Literal['rtl', 'ltr']
PairingModeInput: TypeAlias = PairingMode | Literal['auto', 'unified', 'single']
ImageInput: TypeAlias = str | Path | bytes | Image.Image


def normalize_direction(value: DirectionInput) -> ReadingDirection:
    return ReadingDirection(value)


def normalize_mode(value: PairingModeInput) -> PairingMode:
    return PairingMode(value)


def _integer(value: object, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError('Expected an integer >= ' + str(minimum))
    return value


def _pages(value: Iterable[object], count: int | None = None) -> tuple[int, ...]:
    result = tuple(_integer(v) for v in value)
    if not result or (count is not None and len(result) != count):
        raise ValueError('Invalid page count')
    if any(b != a + 1 for a, b in zip(result, result[1:])):
        raise ValueError('Pages must be consecutive and ordered')
    return result


def _number(value: object) -> int | float:
    if type(value) not in (int, float) or not isfinite(cast(int | float, value)):
        raise ValueError('Expected a finite number')
    return cast(int | float, value)



def _validate_metrics(values: Mapping[str, int | float | str | None]) -> None:
    for key, value in values.items():
        if not isinstance(key, str) or (value is not None and not isinstance(value, str) and type(value) not in (int, float)):
            raise ValueError('Invalid named metric')
        if type(value) in (int, float) or (key in ('distance', 'correlation') and value is not None):
            _number(value)


def _version(data: Mapping[str, Any]) -> None:
    if type(data['version']) is not int or data['version'] != FORMAT_VERSION:
        raise ValueError('Unsupported format version')


@dataclass(frozen=True)
class ImageFeatures:
    width: int
    height: int
    left_rgb: tuple[tuple[int, int, int], ...]
    right_rgb: tuple[tuple[int, int, int], ...]
    left_strip: tuple[int, ...]
    right_strip: tuple[int, ...]
    left_edge_profile: tuple[int, ...]
    right_edge_profile: tuple[int, ...]
    version: int = FORMAT_VERSION
    sampling: str = SAMPLING

    def __post_init__(self) -> None:
        _integer(self.width, 1)
        _integer(self.height, 1)
        if type(self.version) is not int or self.version != FORMAT_VERSION or self.sampling != SAMPLING:
            raise ValueError('Unsupported feature version or sampling specification')
        for name in ('left_rgb', 'right_rgb', 'left_strip', 'right_strip',
                     'left_edge_profile', 'right_edge_profile'):
            values = tuple(tuple(rgb) for rgb in getattr(self, name)) if name.endswith('rgb') else tuple(getattr(self, name))
            if len(values) != 50:
                raise ValueError('Features require 50 samples per edge')
            flat: Iterable[object] = []
            if name.endswith('rgb'):
                if any(len(rgb) != 3 for rgb in values):
                    raise ValueError('RGB samples require three channels')
                flat = [v for rgb in values for v in rgb]
            else:
                flat = values
            if any(type(v) is not int or not 0 <= v <= 255 for v in flat):
                raise ValueError('Samples must be integers between 0 and 255')
            object.__setattr__(self, name, values)

    def to_dict(self) -> dict[str, object]:
        return dict(version=self.version, sampling=self.sampling, width=self.width, height=self.height,
                    left_rgb=[list(v) for v in self.left_rgb], right_rgb=[list(v) for v in self.right_rgb],
                    left_strip=list(self.left_strip), right_strip=list(self.right_strip),
                    left_edge_profile=list(self.left_edge_profile), right_edge_profile=list(self.right_edge_profile))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        _version(data)
        return cls(**{name: data[name] for name in cls.__dataclass_fields__})


PageInput: TypeAlias = ImageInput | ImageFeatures


@dataclass(frozen=True)
class MethodResult:
    method: MatchMethod
    status: EvaluationStatus
    metrics: Mapping[str, int | float | str | None] = field(default_factory=dict)
    reason: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, 'method', MatchMethod(self.method))
        object.__setattr__(self, 'status', EvaluationStatus(self.status))
        values = dict(self.metrics)
        _validate_metrics(values)
        if self.reason is not None and not isinstance(self.reason, str):
            raise ValueError('Invalid evaluation reason')
        if self.status == EvaluationStatus.NOT_EVALUATED and (values or self.reason is not None):
            raise ValueError('Unevaluated methods cannot contain evidence')
        if self.status == EvaluationStatus.MATCHED:
            key = 'distance' if self.method == MatchMethod.RGB else 'correlation'
            score = _number(values.get(key))
            if self.method == MatchMethod.RGB:
                valid_score = 0 <= score < RGB_DISTANCE_LIMIT
            else:
                valid_score = CORRELATION_MIN[self.method] <= score <= 1
            if not valid_score or self.reason is not None:
                raise ValueError('Matched method has an invalid score or reason')
        object.__setattr__(self, 'metrics', values)

    @property
    def matched(self) -> bool:
        return self.status == EvaluationStatus.MATCHED

    @property
    def score(self) -> int | float | None:
        return cast('int | float | None', self.metrics.get('distance' if self.method == MatchMethod.RGB else 'correlation'))

    def to_dict(self) -> dict[str, object]:
        _validate_metrics(self.metrics)
        return dict(method=self.method.value, status=self.status.value, metrics=dict(self.metrics), reason=self.reason)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(data['method'], data['status'], data['metrics'], data['reason'])


@dataclass(frozen=True)
class MatchResult:
    pages: tuple[int, int]
    methods: tuple[MethodResult, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, 'pages', _pages(self.pages, 2))
        object.__setattr__(self, 'methods', tuple(self.methods))
        if tuple(m.method for m in self.methods) != METHOD_ORDER:
            raise ValueError('Each match requires all four methods in priority order')

    @property
    def matched(self) -> bool | None:
        if any(m.matched for m in self.methods):
            return True
        return False if self.exhaustive else None

    @property
    def selected_method(self) -> MatchMethod | None:
        for result in self.methods:
            if result.status == EvaluationStatus.NOT_EVALUATED:
                return None
            if result.matched:
                return result.method
        return None

    @property
    def exhaustive(self) -> bool:
        return all(m.status != EvaluationStatus.NOT_EVALUATED for m in self.methods)

    @property
    def decision_complete(self) -> bool:
        return self.selected_method is not None or self.exhaustive

    @property
    def score(self) -> int | float | None:
        selected = self.selected_method
        return next((m.score for m in self.methods if m.method == selected), None)

    def to_dict(self) -> dict[str, object]:
        return dict(pages=list(self.pages), methods=[m.to_dict() for m in self.methods])

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(cast(tuple[int, int], tuple(data['pages'])), tuple(MethodResult.from_dict(m) for m in data['methods']))


@dataclass(frozen=True)
class MatchAnchor:
    pages: tuple[int, int]
    method: MatchMethod
    score: float

    def __post_init__(self) -> None:
        object.__setattr__(self, 'pages', _pages(self.pages, 2))
        object.__setattr__(self, 'method', MatchMethod(self.method))
        _number(self.score)

    def to_dict(self) -> dict[str, object]:
        return dict(pages=list(self.pages), method=self.method.value, score=self.score)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(cast(tuple[int, int], tuple(data['pages'])), data['method'], data['score'])


@dataclass(frozen=True)
class PageGroup:
    pages: tuple[int, ...]
    mode: GroupMode
    sides: tuple[PageSide | None, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, 'pages', _pages(self.pages))
        object.__setattr__(self, 'mode', GroupMode(self.mode))
        object.__setattr__(self, 'sides', tuple(None if s is None else PageSide(s) for s in self.sides))
        if len(self.pages) != len(self.sides):
            raise ValueError('Each page needs a side')
        if self.mode == GroupMode.PAIRED:
            if len(self.pages) != 2 or set(self.sides) != {PageSide.LEFT, PageSide.RIGHT}:
                raise ValueError('Paired groups require left and right pages')
        elif self.mode == GroupMode.SINGLE:
            if len(self.pages) != 1 or self.sides != (PageSide.CENTER,):
                raise ValueError('Single groups require one centered page')
        elif len(self.pages) != 1 or self.sides != (None,):
            raise ValueError('Native groups require one unspecified page')

    def to_dict(self) -> dict[str, object]:
        return dict(pages=list(self.pages), mode=self.mode.value,
                    sides=[s.value if s is not None else None for s in self.sides])

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(tuple(data['pages']), data['mode'], tuple(data['sides']))


@dataclass(frozen=True)
class ChapterPairing:
    mode: PairingMode
    opening_anchor: MatchAnchor | None
    body_anchor: MatchAnchor | None
    unified_anchor: MatchAnchor | None
    reason: str
    fallback_spreadshift: bool
    effective_spreadshift: bool | None
    groups: tuple[PageGroup, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, 'mode', normalize_mode(self.mode))
        object.__setattr__(self, 'groups', tuple(self.groups))
        if type(self.fallback_spreadshift) is not bool or (self.effective_spreadshift is not None and type(self.effective_spreadshift) is not bool):
            raise ValueError('Spreadshift must be boolean')
        if self.reason not in ('detected', 'opening', 'spreadshift', 'wide_image', 'empty'):
            raise ValueError('Invalid pairing reason')
        pages = tuple(p for group in self.groups for p in group.pages)
        if pages != tuple(range(len(pages))):
            raise ValueError('Groups must cover the chapter once in order')
        for anchor in (self.opening_anchor, self.body_anchor, self.unified_anchor):
            if anchor is not None and anchor.pages[-1] >= len(pages):
                raise ValueError('Anchor is outside the chapter')
        if self.mode != PairingMode.AUTO and self.opening_anchor is not None:
            raise ValueError('Opening anchor only applies to AUTO')
        if self.mode != PairingMode.UNIFIED and self.unified_anchor is not None:
            raise ValueError('Unified anchor only applies to UNIFIED')
        if self.mode == PairingMode.UNIFIED and self.body_anchor is not None:
            raise ValueError('Body anchor does not apply to UNIFIED')
        anchors = (self.opening_anchor, self.body_anchor, self.unified_anchor)
        if self.opening_anchor is not None and self.opening_anchor.pages != (0, 1):
            raise ValueError('Opening anchor must identify the first two pages')
        if self.body_anchor is not None and self.body_anchor.pages[0] < (2 if self.opening_anchor else 1):
            raise ValueError('Body anchor is outside the strategy search range')
        if self.reason in ('empty', 'wide_image'):
            if self.effective_spreadshift is not None or any(a is not None for a in anchors):
                raise ValueError('Empty and native pairing cannot have anchors or an effective shift')
            if self.reason == 'empty' and self.groups:
                raise ValueError('Empty pairing cannot contain groups')
            if self.reason == 'wide_image' and (not self.groups or any(g.mode != GroupMode.NATIVE for g in self.groups)):
                raise ValueError('Wide-image pairing requires native groups')
        else:
            if not self.groups or self.effective_spreadshift is None or any(g.mode == GroupMode.NATIVE for g in self.groups):
                raise ValueError('Non-native pairing requires groups and an effective shift')
            anchor = self.unified_anchor if self.mode == PairingMode.UNIFIED else self.body_anchor
            expected_reason = 'detected' if anchor else 'opening' if self.opening_anchor else 'spreadshift'
            expected_shift = bool(anchor.pages[0] % 2) if anchor else False if self.opening_anchor else self.fallback_spreadshift
            if self.reason != expected_reason or self.effective_spreadshift != expected_shift:
                raise ValueError('Pairing reason or shift disagrees with its anchors')
            pair_sides = None
            for group in self.groups:
                start = group.pages[0]
                expected_pair = (start + 1 < len(pages) and not (self.mode == PairingMode.SINGLE and start == 0)
                                 and (bool(start % 2) == self.effective_spreadshift or (self.opening_anchor is not None and start == 0)))
                if (group.mode == GroupMode.PAIRED) != expected_pair:
                    raise ValueError('Groups disagree with the strategy or effective shift')
                if expected_pair:
                    if pair_sides is not None and group.sides != pair_sides:
                        raise ValueError('Paired groups must have a consistent reading direction')
                    pair_sides = group.sides


    @property
    def sides(self) -> tuple[PageSide | None, ...]:
        return tuple(side for group in self.groups for side in group.sides)

    def to_dict(self) -> dict[str, object]:
        return dict(mode=self.mode.value, opening_anchor=self.opening_anchor.to_dict() if self.opening_anchor else None,
                    body_anchor=self.body_anchor.to_dict() if self.body_anchor else None,
                    unified_anchor=self.unified_anchor.to_dict() if self.unified_anchor else None,
                    reason=self.reason, fallback_spreadshift=self.fallback_spreadshift,
                    effective_spreadshift=self.effective_spreadshift, groups=[g.to_dict() for g in self.groups])

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(mode=data['mode'], **{name: MatchAnchor.from_dict(data[name]) if data[name] is not None else None
                   for name in ('opening_anchor', 'body_anchor', 'unified_anchor')},
                   reason=data['reason'], fallback_spreadshift=data['fallback_spreadshift'],
                   effective_spreadshift=data['effective_spreadshift'], groups=tuple(PageGroup.from_dict(g) for g in data['groups']))


@dataclass(frozen=True)
class ChapterAnalysis:
    page_count: int
    direction: ReadingDirection
    page_sizes: tuple[tuple[int, int], ...]
    wide_images: tuple[int, ...]
    matches: tuple[MatchResult, ...]
    completed_modes: tuple[PairingMode, ...]
    version: int = FORMAT_VERSION

    def __post_init__(self) -> None:
        _integer(self.page_count)
        if type(self.version) is not int or self.version != FORMAT_VERSION:
            raise ValueError('Unsupported analysis version')
        object.__setattr__(self, 'direction', normalize_direction(self.direction))
        sizes = tuple(tuple(_integer(v, 1) for v in size) for size in self.page_sizes)
        if len(sizes) != self.page_count or any(len(size) != 2 for size in sizes):
            raise ValueError('Invalid chapter sizes')
        object.__setattr__(self, 'page_sizes', sizes)
        object.__setattr__(self, 'wide_images', tuple(_integer(index) for index in self.wide_images))
        if self.wide_images != tuple(i for i, (w, h) in enumerate(sizes) if w >= h):
            raise ValueError('Wide image indices disagree with sizes')
        object.__setattr__(self, 'matches', tuple(self.matches))
        starts = tuple(m.pages[0] for m in self.matches)
        if starts != tuple(sorted(set(starts))) or any(m.pages[-1] >= self.page_count for m in self.matches):
            raise ValueError('Invalid or duplicate chapter candidates')
        modes = tuple(normalize_mode(m) for m in self.completed_modes)
        if len(set(modes)) != len(modes):
            raise ValueError('Duplicate completed modes')
        object.__setattr__(self, 'completed_modes', modes)

    @property
    def coverage(self) -> tuple[tuple[EvaluationStatus, ...], ...]:
        saved = {m.pages[0]: m for m in self.matches}
        return tuple(tuple(method.status for method in saved[i].methods) if i in saved
                     else (EvaluationStatus.NOT_EVALUATED,) * len(METHOD_ORDER)
                     for i in range(max(0, self.page_count - 1)))

    @property
    def exhaustive(self) -> bool:
        return all(status != EvaluationStatus.NOT_EVALUATED for row in self.coverage for status in row)

    def get_pairing(self, mode: PairingModeInput = PairingMode.AUTO, spreadshift: bool = False) -> ChapterPairing:
        from .pairing import get_pairing
        return get_pairing(self, mode=mode, spreadshift=spreadshift)

    def to_dict(self) -> dict[str, object]:
        return dict(version=self.version, page_count=self.page_count, direction=self.direction.value,
                    page_sizes=[list(s) for s in self.page_sizes], wide_images=list(self.wide_images),
                    matches=[m.to_dict() for m in self.matches], completed_modes=[m.value for m in self.completed_modes])

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        _version(data)
        result = cls(data['page_count'], data['direction'], tuple(tuple(s) for s in data['page_sizes']),
                     tuple(data['wide_images']), tuple(MatchResult.from_dict(m) for m in data['matches']),
                     tuple(data['completed_modes']), data['version'])
        from .pairing import _completed_modes
        sufficient = _completed_modes(result.page_count, result.wide_images, result.matches)
        if any(mode not in sufficient for mode in result.completed_modes):
            raise ValueError('Completed modes lack sufficient evidence')
        return result
