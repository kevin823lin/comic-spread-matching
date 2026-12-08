# API reference

Import public functions and types from `comic_spread_matching`. Python 3.11 or later and Pillow 11.3.0 or later are required.

## Inputs and ownership

| Type | Accepted values |
|---|---|
| `ImageInput` | `str` or `Path` image path; encoded image `bytes`; Pillow `Image.Image` |
| `PageInput` | Any `ImageInput`, or complete `ImageFeatures` |
| `DirectionInput` | `ReadingDirection.RTL` / `"rtl"`, or `ReadingDirection.LTR` / `"ltr"` |
| `PairingModeInput` | `PairingMode.AUTO` / `"auto"`, `UNIFIED` / `"unified"`, `SINGLE` / `"single"` |

Inputs are already in reading order. The caller supplies chapter boundaries and sorting; all returned page indices are zero-based. `earlier` and `later` describe reading order, rather than physical left/right position.

Images use source pixel orientation, without EXIF rotation. `bytes` means encoded image content, not a path or raw pixels.

Each input represents one page. For multi-frame images, paths and encoded bytes use frame 0 as opened by Pillow. A caller-owned Pillow image uses its currently selected frame; its frame position is preserved.

Source files and caller-owned image pixels remain unchanged. The library closes images it opens and temporary images it creates, but does not close caller-owned Pillow images. It retains Pillow's decoding safety settings.

Chapter sequences, their ordering and source contents must remain stable during analysis.

## Functions

```text
extract_features(image: ImageInput) -> ImageFeatures

match_features(
    earlier: ImageFeatures, later: ImageFeatures, *,
    direction: DirectionInput = ReadingDirection.RTL,
    exhaustive: bool = False,
) -> MatchResult

match_spread(
    earlier: PageInput, later: PageInput, *,
    direction: DirectionInput = ReadingDirection.RTL,
    exhaustive: bool = False,
) -> MatchResult

analyze_chapter(
    images: Sequence[PageInput], *,
    direction: DirectionInput = ReadingDirection.RTL,
    modes: Iterable[PairingModeInput] | None = None,
    exhaustive: bool = False,
) -> ChapterAnalysis

analyze_chapters(
    chapters: Iterable[Sequence[PageInput]], *,
    direction: DirectionInput = ReadingDirection.RTL,
    modes: Iterable[PairingModeInput] | None = None,
    exhaustive: bool = False,
    workers: int = 1,
) -> list[ChapterAnalysis]
```

### Feature extraction and two-page matching

`extract_features()` obtains all six edge sample sequences once. Features are independent of direction and pairing mode, so callers can cache and reuse them.

`match_features()` evaluates reusable features. `match_spread()` extracts features for image inputs and uses provided features directly. Both return `pages=(0, 1)` and a completed overall decision.

With `exhaustive=False`, evaluation stops at the first matching method; with `True`, all four methods are evaluated. These functions do not apply the chapter-wide NATIVE policy.

For example, extract each page once, then reuse the cached features for matching:

```python
from pathlib import Path
from comic_spread_matching import extract_features, match_features

paths = [Path("path/to/page-a.png"), Path("path/to/page-b.png")]
features = {path: extract_features(path) for path in paths}
result = match_features(features[paths[0]], features[paths[1]], direction="rtl")
print(result.matched, result.selected_method)
```

Method priority is `RGB > STRIP > STRIP_FALLBACK > EDGE_PROFILE`.

RGB score is the mean sum of three channel differences per sample. A match requires distance `< 30` plus margin and variance checks.

The other methods use Pearson correlation plus signal/distance checks. Their minimum full-height correlations are `0.93`, `0.82`, and `0.95`, respectively. Lower RGB distance and higher correlation indicate greater similarity; scores across methods have different units.

### Chapter analysis

`analyze_chapter()` first inspects every page's dimensions without requesting full pixel decoding. Each page needed for seam analysis is decoded at most once, and its complete features are reused by adjacent candidates.

Header inspection and feature extraction may each access `images[i]`; lazy sequences may therefore perform two source reads. Pixel validation covers only pages actually decoded.

`modes=None` requests sufficient evidence for all three pairing modes. A nonempty iterable requests their union; duplicates are removed.

With `exhaustive=False`, page and method work may stop once the requested anchors, methods and scores are determined. A lower-priority match does not end a search for a higher-priority anchor. Within a method, the first matching candidate wins.

`completed_modes` also includes any other modes proved complete by the saved evidence.

With `exhaustive=True`, every adjacent candidate and all four methods are evaluated, and all three modes become available regardless of `modes`.

Invalid or empty `modes` is still rejected.

If any image has `width >= height`, every mode produces NATIVE groups. The default analysis can return after dimension inspection; exhaustive analysis still collects all seam evidence.

Empty input returns a zero-page analysis with all modes available.

### Batch analysis and workers

`analyze_chapters()` preserves input chapter order. `workers=1` consumes chapters sequentially and supports the same page sequences as single-chapter analysis.

With `workers>1`, analysis uses a spawn process pool. Its scheduling window has at most `workers` submitted or completed-but-undelivered chapters, and the outer iterable remains lazy.

Each chapter must be an ordinary `list` or `tuple` containing paths, encoded `bytes`, or `ImageFeatures`. Caller-owned Pillow images and custom/lazy chapter sequences require `workers=1`. Results match sequential analysis.

A failure stops further submission, cancels work that has not started, waits for running workers, and propagates the error with chapter context.

Call parallel analysis from an importable Python script with the usual entry-point guard:

```python
from PIL import Image
from comic_spread_matching import analyze_chapters, extract_features


def main():
    with Image.new("RGB", (20, 50), "white") as image:
        feature = extract_features(image)
    results = analyze_chapters([[feature] * 4, [feature] * 2], workers=2)
    print([result.page_count for result in results])  # [4, 2]


if __name__ == "__main__":
    main()
```

## Evidence and value types

Public value types are frozen dataclasses. Feature samples and stored sequences are tuples. `MethodResult.metrics` is an ordinary dictionary of named finite numbers, strings or `None`.

### `ImageFeatures`

Stored fields:

| Field | Meaning |
|---|---|
| `width`, `height` | Positive source dimensions |
| `left_rgb`, `right_rgb` | Each contains 50 RGB triples, with integer channels in `0..255` |
| `left_strip`, `right_strip` | Each contains 50 grayscale samples in `0..255` from strips up to 8 pixels wide |
| `left_edge_profile`, `right_edge_profile` | Each contains 50 grayscale samples from the outermost 1-pixel column |
| `version` | Feature format version, currently `1` |
| `sampling` | Currently `"edge50-strip8-box-v1"` |

RGB samples use source x coordinates `min(2, width - 1)` and `max(0, width - 3)`, with y coordinates `i * height // 50`. Grayscale strips use white alpha composition and BOX resampling. Sixteen-bit grayscale samples retain the existing division-by-256 conversion.

### `MethodResult`

Stored fields are `method: MatchMethod`, `status: EvaluationStatus`, `metrics`, and `reason: str | None`. Methods use the lowercase strings `rgb`, `strip`, `strip_fallback`, and `edge_profile`.

| Status | Meaning |
|---|---|
| `NOT_EVALUATED` (`not_evaluated`) | No evaluation; empty metrics and no reason |
| `MATCHED` (`matched`) | Valid positive evidence |
| `REJECTED` (`rejected`) | At least one known rejection condition holds |
| `UNDEFINED` (`undefined`) | Evaluation attempted, but required statistics are undefined and no known rejection condition holds |

The `matched` property is true only for `MATCHED`.

`score` reads `distance` for RGB or `correlation` for other methods, even when the method was rejected. Inspect status before interpreting it as a match.

Metrics preserve available statistics even after rejection:

- **RGB:** distance, bright/dark counts, and weighted brightness variances.
- **Strips:** full-height correlation, mean absolute difference, margin counts, valid sample count, valid variances, and valid correlation. Strict and fallback methods share these statistics.
- **Profiles:** correlation, mean absolute difference, brightness/change variances, change correlation, active contour count/span, and direction reversals.

Undefined statistics use `None`, with accompanying named reason metrics where applicable.

### `MatchResult`

Stored fields are `pages: tuple[int, int]` and `methods: tuple[MethodResult, ...]`. Every candidate has four method entries in priority order, including unevaluated entries.

| Property | Meaning |
|---|---|
| `matched` | `True` if any method matched; `False` if all methods finished without a match; otherwise `None` |
| `selected_method` | First matching method only when every higher-priority method has finished without matching; otherwise `None` |
| `decision_complete` | A selected method is known, or every method finished without a match |
| `exhaustive` | No method remains `NOT_EVALUATED` |
| `score` | Selected method's raw score, or `None` when no method is selected |

A lower-priority match with an unevaluated higher-priority method has `matched=True`, `selected_method=None`, and `decision_complete=False`.

All-UNDEFINED evidence has `matched=False` and a complete decision: no valid match was found.

Chapter pruning may save incomplete candidates; the two-page functions always finish the overall decision.

### `ChapterAnalysis`

Stored fields are `page_count`, `direction`, `page_sizes: tuple[tuple[int, int], ...]`, `wide_images: tuple[int, ...]`, `matches: tuple[MatchResult, ...]`, `completed_modes: tuple[PairingMode, ...]`, and `version=1`.

`matches` contains saved adjacent candidates in page order.

`coverage` returns one row per possible adjacent candidate, with four `EvaluationStatus` values in method priority order. Absent candidates appear as entirely `NOT_EVALUATED`.

`exhaustive` is derived from this coverage. It is true when there are no adjacent candidates, including zero- and one-page chapters.

```text
analysis.get_pairing(
    mode: PairingModeInput = PairingMode.AUTO,
    spreadshift: bool = False,
) -> ChapterPairing
```

`get_pairing()` reads saved evidence only. It can be called repeatedly with different completed modes and fallback values. An unfinished mode raises `IncompleteAnalysisError`.

### `ChapterPairing`, `MatchAnchor`, and `PageGroup`

`ChapterPairing` stores `mode`, `opening_anchor`, `body_anchor`, `unified_anchor`, `reason`, `fallback_spreadshift`, `effective_spreadshift`, and `groups: tuple[PageGroup, ...]`. Its `sides` property flattens group sides in page order.

Each anchor is `MatchAnchor(pages, method, score)`. AUTO uses opening/body anchors; SINGLE uses a body anchor; UNIFIED uses a unified anchor. Nonapplicable anchors are `None`. `reason` is `detected`, `opening`, `spreadshift`, `wide_image`, or `empty`.

Each `PageGroup` stores `pages`, `mode: GroupMode`, and `sides`. PAIRED groups contain two consecutive pages; RTL sides are `(RIGHT, LEFT)` and LTR sides `(LEFT, RIGHT)`. SINGLE groups contain one page with `(CENTER,)`. NATIVE groups contain one page with `(None,)`. Groups cover the chapter once in original order.

## Pairing modes and short chapters

| Mode | Anchor search and grouping |
|---|---|
| `AUTO` | Evaluate `(0, 1)` independently. Preserve that opening pair if it matches; search the body from `(2, 3)`, or from `(1, 2)` when the opening does not match. Body evidence determines parity; opening-only evidence starts pairing at index 0. |
| `UNIFIED` | Search all adjacent pairs from `(0, 1)` and apply the selected anchor's parity to the entire chapter. |
| `SINGLE` | Keep index 0 single; search from `(1, 2)`. Keep original chapter indices when applying the body parity. |

`spreadshift` supplies fallback parity only: `False` starts pairs at even zero-based indices; `True` starts at odd indices. Detected evidence overrides it. `fallback_spreadshift` records the argument, while `effective_spreadshift` records the chosen parity. Empty and NATIVE pairings have no effective parity (`None`) and no anchors.

Without matches, group page indices are:

| Page count | AUTO/UNIFIED, false | AUTO/UNIFIED, true | SINGLE, false | SINGLE, true |
|---:|---|---|---|---|
| 0 | `[]` | `[]` | `[]` | `[]` |
| 1 | `[[0]]` | `[[0]]` | `[[0]]` | `[[0]]` |
| 2 | `[[0,1]]` | `[[0],[1]]` | `[[0],[1]]` | `[[0],[1]]` |
| 3 | `[[0,1],[2]]` | `[[0],[1,2]]` | `[[0],[1],[2]]` | `[[0],[1,2]]` |
| 4 | `[[0,1],[2,3]]` | `[[0],[1,2],[3]]` | `[[0],[1],[2,3]]` | `[[0],[1,2],[3]]` |

A two-page opening match makes AUTO/UNIFIED pair `(0, 1)` regardless of fallback; SINGLE still yields two single pages. A wide or square image anywhere in a chapter overrides all three strategies with NATIVE groups, including the first page in SINGLE mode.

## Serialization

All seven value types provide `to_dict()` and `from_dict(data)`. Dictionaries use enum strings and JSON arrays for tuple sequences. Nested values are serialized recursively.

Features and chapter analyses carry `version=1`; features also carry the sampling identifier. Derived properties are recomputed, rather than stored.

```python
import json
from PIL import Image
from comic_spread_matching import ChapterAnalysis, ImageFeatures, analyze_chapter, extract_features

with Image.new("RGB", (20, 50), "white") as image:
    feature = extract_features(image)
feature = ImageFeatures.from_dict(json.loads(json.dumps(feature.to_dict())))
analysis = analyze_chapter([feature] * 3, exhaustive=True)
restored = ChapterAnalysis.from_dict(json.loads(json.dumps(analysis.to_dict())))
pairing = restored.get_pairing(mode="single", spreadshift=True)
assert [group.pages for group in pairing.groups] == [(0,), (1, 2)]
```

Deserialization validates supported versions, sampling specifications, dimensions, sample counts/ranges, finite numbers, indices, method order, matched score ranges, completed-mode evidence and pairing/group consistency.

Callers own cache storage and the mapping from features to original sources.

## Errors

| Exception | Typical cause |
|---|---|
| `ValueError` | Invalid direction/mode; empty `modes`; non-boolean `exhaustive`/`spreadshift`; non-positive or boolean `workers`; multiframe image; invalid value or serialized format |
| `IncompleteAnalysisError` (a `ValueError`) | `get_pairing()` requested an uncompleted mode |
| `TypeError` | Unsupported image input; non-feature input to `match_features()`; unsupported parallel chapter/page input |
| `KeyError` | Missing required field during deserialization |
| Original file/Pillow exception | Unreadable file, invalid encoded image or decoding failure |

Chapter input errors retain their original exception and receive a page-index note when available; batch errors add the chapter index.

Worker failures preserve remote traceback information through the exception cause. Valid images that do not match return evidence rather than raising an error.
