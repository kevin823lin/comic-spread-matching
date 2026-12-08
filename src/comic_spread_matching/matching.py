"""Pure seam statistics and fixed-priority matching.

RGB scoring adapted from Mihon Desktop SharedSpreadMatching.kt, revision
3d7652e30698508aa0c17798104037708d879b02 (Apache-2.0).
Modified: Python implementation and source-orientation direction selection.
See NOTICE and third_party/Apache-2.0.txt. Strip/profile scoring is original.
"""
from statistics import correlation, pvariance, StatisticsError
from typing import TypeAlias

from .features import extract_features
from .types import (DirectionInput, EvaluationStatus, ImageFeatures, MatchMethod,
                    MatchResult, MethodResult, METHOD_ORDER, PageInput,
                    ReadingDirection, normalize_direction, RGB_DISTANCE_LIMIT, CORRELATION_MIN)


_StatisticsCache: TypeAlias = dict[tuple[int, int, ReadingDirection, str], dict[str, int | float | str | None]]


def _correlation(first, second):
    try:
        return correlation(first, second)
    except StatisticsError:
        return None


def _sides(earlier, later, name, direction):
    if direction == ReadingDirection.RTL:
        return getattr(earlier, 'left_' + name), getattr(later, 'right_' + name)
    return getattr(earlier, 'right_' + name), getattr(later, 'left_' + name)


def _rgb_statistics(first, second):
    def variance(edge):
        values = [.299 * r + .587 * g + .114 * b for r, g, b in edge]
        mean = sum(values) / 50
        return sum((value - mean) ** 2 for value in values) / 50
    total = 0
    for a, b in zip(first, second):
        total += sum(abs(x - y) for x, y in zip(a, b))
    return dict(distance=total / 50,
                first_bright_count=sum(min(rgb) > 220 for rgb in first),
                second_bright_count=sum(min(rgb) > 220 for rgb in second),
                first_dark_count=sum(max(rgb) < 50 for rgb in first),
                second_dark_count=sum(max(rgb) < 50 for rgb in second),
                first_variance=variance(first), second_variance=variance(second))


def _strip_statistics(first, second):
    pairs = [(a, b) for a, b in zip(first, second) if 20 <= a <= 235 and 20 <= b <= 235]
    a, b = zip(*pairs) if pairs else ((), ())
    corr = _correlation(first, second)
    valid_corr = _correlation(a, b)
    return dict(correlation=min(1, corr) if corr is not None else None,
                correlation_reason='zero_variance' if corr is None else None,
                mean_absolute_difference=sum(abs(x - y) for x, y in zip(first, second)) / 50,
                first_bright_count=sum(v > 220 for v in first),
                second_bright_count=sum(v > 220 for v in second),
                first_dark_count=sum(v < 50 for v in first),
                second_dark_count=sum(v < 50 for v in second),
                valid_count=len(pairs),
                first_valid_variance=pvariance(a) if a else None,
                second_valid_variance=pvariance(b) if b else None,
                valid_variance_reason='insufficient_samples' if not pairs else None,
                valid_correlation=valid_corr,
                valid_correlation_reason=('insufficient_samples' if len(pairs) < 2 else 'zero_variance') if valid_corr is None else None)


def _profile_statistics(first, second):
    changes = tuple(tuple(b - a for a, b in zip(profile, profile[1:])) for profile in (first, second))
    active = [(index, a > 0) for index, (a, b) in enumerate(zip(*changes))
              if abs(a) >= 10 and abs(b) >= 10 and a * b > 0]
    corr = _correlation(first, second)
    change_corr = _correlation(*changes)
    return dict(correlation=min(1, corr) if corr is not None else None,
                correlation_reason='zero_variance' if corr is None else None,
                mean_absolute_difference=sum(abs(a - b) for a, b in zip(first, second)) / 50,
                first_variance=pvariance(first), second_variance=pvariance(second),
                first_change_variance=pvariance(changes[0]), second_change_variance=pvariance(changes[1]),
                change_correlation=change_corr,
                change_correlation_reason='zero_variance' if change_corr is None else None,
                active_count=len(active), active_span=active[-1][0] - active[0][0] if active else 0,
                direction_reversals=sum(a[1] != b[1] for a, b in zip(active, active[1:])))


def _decide(method, metrics):
    """Apply thresholds separately from statistics; known rejection beats undefined."""
    m = metrics
    reasons = []
    undefined = False
    if method == MatchMethod.RGB:
        if m['distance'] >= RGB_DISTANCE_LIMIT:
            reasons.append('distance')
        if m['first_bright_count'] >= 40 and m['second_bright_count'] >= 40:
            reasons.append('bright_margin')
        if m['first_dark_count'] >= 40 and m['second_dark_count'] >= 40:
            reasons.append('dark_margin')
        if m['first_variance'] < 100 and m['second_variance'] < 100:
            reasons.append('low_variance')
    elif method in (MatchMethod.STRIP, MatchMethod.STRIP_FALLBACK):
        fallback = method == MatchMethod.STRIP_FALLBACK
        if m['first_bright_count'] >= 40 and m['second_bright_count'] >= 40:
            reasons.append('bright_margin')
        if m['first_dark_count'] >= 40 and m['second_dark_count'] >= 40:
            reasons.append('dark_margin')
        if m['valid_count'] < 15:
            reasons.append('insufficient_valid_samples')
        if m['mean_absolute_difference'] > (25 if fallback else 16):
            reasons.append('distance')
        for key in ('first_valid_variance', 'second_valid_variance'):
            if m[key] is None:
                undefined = True
            elif m[key] < 100:
                reasons.append('low_variance')
        for key, threshold in (('valid_correlation', .60 if fallback else .80),
                               ('correlation', CORRELATION_MIN[method])):
            if m[key] is None:
                undefined = True
            elif m[key] < threshold:
                reasons.append(key)
    else:
        if m['mean_absolute_difference'] > 16:
            reasons.append('distance')
        # A single shared border or horizontal band is not independent artwork.
        if m['active_count'] < 4 or m['active_span'] < 12 or m['direction_reversals'] < 2:
            reasons.append('insufficient_contours')
        if min(m[key] for key in ('first_variance', 'second_variance', 'first_change_variance', 'second_change_variance')) < 100:
            reasons.append('low_variance')
        for key, threshold in (('change_correlation', .85), ('correlation', CORRELATION_MIN[method])):
            if m[key] is None:
                undefined = True
            elif m[key] < threshold:
                reasons.append(key)
    if reasons:
        return MethodResult(method, EvaluationStatus.REJECTED, m, reasons[0])
    if undefined:
        return MethodResult(method, EvaluationStatus.UNDEFINED, m, 'undefined_statistics')
    return MethodResult(method, EvaluationStatus.MATCHED, m)


def _evaluate_method(earlier: ImageFeatures, later: ImageFeatures, method: MatchMethod, *,
                     direction: DirectionInput = ReadingDirection.RTL, cache: _StatisticsCache | None = None) -> MethodResult:
    direction = normalize_direction(direction)
    method = MatchMethod(method)
    if not isinstance(earlier, ImageFeatures) or not isinstance(later, ImageFeatures):
        raise TypeError('match_features requires complete ImageFeatures')
    if cache is None:
        cache = {}
    kind = 'rgb' if method == MatchMethod.RGB else 'edge_profile' if method == MatchMethod.EDGE_PROFILE else 'strip'
    key = (id(earlier), id(later), direction, kind)
    if key not in cache:
        first, second = _sides(earlier, later, kind, direction)
        statistics = _rgb_statistics if kind == 'rgb' else _profile_statistics if kind == 'edge_profile' else _strip_statistics
        cache[key] = statistics(first, second)
    return _decide(method, cache[key])


def match_features(earlier: ImageFeatures, later: ImageFeatures, *,
                   direction: DirectionInput = ReadingDirection.RTL,
                   exhaustive: bool = False) -> MatchResult:
    """Match already extracted features, stopping at the first successful method."""
    direction = normalize_direction(direction)
    if type(exhaustive) is not bool:
        raise ValueError('exhaustive must be boolean')
    cache: _StatisticsCache = {}
    methods = []
    stopped = False
    for method in METHOD_ORDER:
        result = (MethodResult(method, EvaluationStatus.NOT_EVALUATED) if stopped else
                  _evaluate_method(earlier, later, method, direction=direction, cache=cache))
        methods.append(result)
        if result.matched and not exhaustive:
            stopped = True
    return MatchResult((0, 1), tuple(methods))


def match_spread(earlier: PageInput, later: PageInput, *,
                 direction: DirectionInput = ReadingDirection.RTL,
                 exhaustive: bool = False) -> MatchResult:
    """Match two images or reusable features in reading order."""
    direction = normalize_direction(direction)
    if type(exhaustive) is not bool:
        raise ValueError('exhaustive must be boolean')
    first = earlier if isinstance(earlier, ImageFeatures) else extract_features(earlier)
    second = later if isinstance(later, ImageFeatures) else extract_features(later)
    return match_features(first, second, direction=direction, exhaustive=exhaustive)
