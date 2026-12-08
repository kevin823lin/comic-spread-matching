"""External consumer typing smoke; checked by mypy, without running image I/O."""
from collections.abc import Mapping
from pathlib import Path
from typing import assert_type

from PIL import Image

from comic_spread_matching import (
    ChapterAnalysis, ChapterPairing, DirectionInput, EvaluationStatus, ImageFeatures,
    ImageInput, MatchAnchor, MatchMethod, MatchResult, MethodResult, PageGroup,
    PageInput, PageSide, PairingModeInput, extract_features, match_features,
    match_spread, analyze_chapter, analyze_chapters,
)


def public_api(image: Image.Image, encoded: bytes, path: Path) -> None:
    direction: DirectionInput = "rtl"
    mode: PairingModeInput = "single"
    inputs: list[ImageInput] = [image, encoded, path, "page.png"]
    feature = assert_type(extract_features(inputs[0]), ImageFeatures)
    pages: list[PageInput] = [feature, image, encoded, path]
    match = assert_type(match_features(feature, feature, direction=direction), MatchResult)
    assert_type(match_spread(pages[0], pages[1], exhaustive=True), MatchResult)
    analysis = assert_type(analyze_chapter(pages, modes=[mode], exhaustive=True), ChapterAnalysis)
    assert_type(analyze_chapters([pages], workers=1), list[ChapterAnalysis])
    assert_type(analyze_chapters([[feature], [path, encoded]], workers=2), list[ChapterAnalysis])
    assert_type(match.matched, bool | None)
    assert_type(match.selected_method, MatchMethod | None)
    assert_type(match.score, int | float | None)
    assert_type(match.decision_complete, bool)
    assert_type(match.exhaustive, bool)
    method = assert_type(match.methods[0], MethodResult)
    assert_type(method.matched, bool)
    assert_type(method.score, int | float | None)
    assert_type(method.metrics, Mapping[str, int | float | str | None])
    assert_type(analysis.coverage, tuple[tuple[EvaluationStatus, ...], ...])
    assert_type(analysis.exhaustive, bool)
    pairing = assert_type(analysis.get_pairing(mode=mode, spreadshift=True), ChapterPairing)
    assert_type(pairing.sides, tuple[PageSide | None, ...])
    group = assert_type(pairing.groups[0], PageGroup)
    assert_type(group.pages, tuple[int, ...])
    assert_type(ImageFeatures.from_dict(feature.to_dict()), ImageFeatures)
    assert_type(MethodResult.from_dict(method.to_dict()), MethodResult)
    assert_type(MatchResult.from_dict(match.to_dict()), MatchResult)
    assert_type(PageGroup.from_dict(group.to_dict()), PageGroup)
    assert_type(ChapterPairing.from_dict(pairing.to_dict()), ChapterPairing)
    assert_type(ChapterAnalysis.from_dict(analysis.to_dict()), ChapterAnalysis)
    anchor = pairing.body_anchor
    if anchor is not None:
        assert_type(anchor, MatchAnchor)
        assert_type(anchor.score, float)
        assert_type(MatchAnchor.from_dict(anchor.to_dict()), MatchAnchor)
