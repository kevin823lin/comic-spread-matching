"""Comic spread detection and chapter-local reading groups."""

from .analysis import analyze_chapter, analyze_chapters
from .features import extract_features
from .matching import match_features, match_spread
from .types import (
    ChapterAnalysis,
    ChapterPairing,
    DirectionInput,
    EvaluationStatus,
    GroupMode,
    ImageFeatures,
    ImageInput,
    IncompleteAnalysisError,
    MatchAnchor,
    MatchMethod,
    MatchResult,
    MethodResult,
    PageGroup,
    PageInput,
    PageSide,
    PairingMode,
    PairingModeInput,
    ReadingDirection,
)

__all__ = [
    "analyze_chapter", "analyze_chapters", "extract_features", "match_features", "match_spread",
    "ChapterAnalysis", "ChapterPairing", "DirectionInput", "EvaluationStatus", "GroupMode",
    "ImageFeatures", "ImageInput", "IncompleteAnalysisError", "MatchAnchor", "MatchMethod",
    "MatchResult", "MethodResult", "PageGroup", "PageInput", "PageSide", "PairingMode",
    "PairingModeInput", "ReadingDirection",
]
