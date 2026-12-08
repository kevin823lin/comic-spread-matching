"""Private phase profiler for ordinary ordered image chapters.

Boundaries: source read is ``Path.read_bytes``; headers opens the in-memory
image and reads dimensions; pixel decode times explicit Pillow ``load()``;
features extracts from that same loaded image; method statistics evaluates
every candidate/method through the shared production evaluator and its
per-candidate statistics cache. Candidate search/evidence assembly replays
``analyze_chapter`` using precomputed features and evidence. Pairing calls the
public ``get_pairing``. End-to-end separately times ``analyze_chapter`` on the
original inputs. Phase times are isolated measurements with resident inputs;
do not add them or call their sum a pipeline time.

Run with ``.venv/Scripts/python.exe benchmarks/profile_analysis.py CONFIG.json``.
The JSON config contains ``{"chapters": [["page paths"], ...]}`` and may
optionally contain ``"output": "report.json"``. Keep both files ignored.
"""
from collections import Counter
from contextlib import ExitStack
from io import BytesIO
import json
from pathlib import Path
import platform
import sys
from time import perf_counter
from unittest.mock import patch

from PIL import Image, __version__ as PILLOW_VERSION

from comic_spread_matching import analyze_chapter
from comic_spread_matching.analysis import _normalize_modes
from comic_spread_matching.features import extract_features, get_image_size
from comic_spread_matching.matching import _evaluate_method
from comic_spread_matching.pairing import get_pairing
from comic_spread_matching.types import ImageFeatures, METHOD_ORDER, PairingMode, ReadingDirection, normalize_direction
import comic_spread_matching.analysis as analysis_module
import comic_spread_matching.matching as matching_module


def _timed(call):
    start = perf_counter()
    result = call()
    return result, perf_counter() - start


def _counted_stats():
    calls = Counter()
    stack = ExitStack()
    for name in ('_rgb_statistics', '_strip_statistics', '_profile_statistics'):
        original = getattr(matching_module, name)

        def counted(*args, _name=name, _original=original, **kwargs):
            calls[_name] += 1
            return _original(*args, **kwargs)

        stack.enter_context(patch.object(matching_module, name, counted))
    return stack, calls


def _measure_end_to_end(images, *, exhaustive, direction, modes):
    calls = Counter()
    original_feature = analysis_module.extract_features
    original_evaluate = analysis_module._evaluate_method

    def feature(image):
        calls['feature_extraction_calls'] += 1
        return original_feature(image)

    def evaluate(*args, **kwargs):
        calls['method_evaluations'] += 1
        return original_evaluate(*args, **kwargs)

    stack, stats = _counted_stats()
    with stack, patch.object(analysis_module, 'extract_features', feature), \
            patch.object(analysis_module, '_evaluate_method', evaluate):
        result, seconds = _timed(lambda: analyze_chapter(
            images, direction=direction, modes=modes, exhaustive=exhaustive))
    calls.update({f'statistics_{name}': count for name, count in stats.items()})
    calls.setdefault('feature_extraction_calls', 0)
    calls.setdefault('method_evaluations', 0)
    return result, seconds, dict(calls)


def profile_chapter(images, *, direction=ReadingDirection.RTL, modes=None,
                    end_to_end_order=('false', 'true')):
    """Return equality-checked separated phases and true end-to-end timings.

    ``pixel_decode.pages_loaded`` counts explicit Pillow ``load()`` calls; an
    already loaded caller-owned Pillow image may need no further pixel work.
    Phase timings use bytes/decoded images/evidence already resident between
    phases. Their sum is not an application pipeline time; ``end_to_end``
    separately measures analyze_chapter on the original caller inputs.
    """
    direction = normalize_direction(direction)
    modes = _normalize_modes(modes)
    page_count = len(images)

    source_buffers, source_read_seconds = _timed(lambda: [
        image if isinstance(image, (bytes, ImageFeatures, Image.Image)) else Path(image).read_bytes()
        for image in images
    ])
    source_pages_read = sum(not isinstance(image, (bytes, ImageFeatures, Image.Image)) for image in images)

    def prepare_features():
        opened = []
        try:
            def read_headers():
                sizes = []
                page_images = []
                for item in source_buffers:
                    if isinstance(item, ImageFeatures):
                        sizes.append((item.width, item.height))
                        page_images.append(item)
                    else:
                        image = item if isinstance(item, Image.Image) else Image.open(BytesIO(item))
                        if image is not item:
                            opened.append(image)
                        sizes.append(get_image_size(image))
                        page_images.append(image)
                return sizes, page_images

            (sizes, page_images), header_seconds = _timed(read_headers)

            def decode_pixels():
                count = 0
                for image in page_images:
                    if isinstance(image, Image.Image):
                        image.load()
                        count += 1
                return count

            decoded_count, decode_seconds = _timed(decode_pixels)
            features = []

            def feature_phase():
                count = 0
                for image in page_images:
                    if isinstance(image, ImageFeatures):
                        features.append(image)
                    else:
                        features.append(extract_features(image))
                        count += 1
                return count

            featured_count, feature_seconds = _timed(feature_phase)
            return sizes, header_seconds, decoded_count, decode_seconds, features, featured_count, feature_seconds
        finally:
            for image in opened:
                image.close()

    (sizes, header_seconds, decoded_count, decode_seconds, features,
     featured_count, feature_seconds) = prepare_features()
    evidence = {}
    stats_stack, stats_counts = _counted_stats()
    method_evaluation_count = 0

    def evaluate_all():
        nonlocal method_evaluation_count
        for index in range(max(0, page_count - 1)):
            cache = {}
            for method in METHOD_ORDER:
                method_evaluation_count += 1
                evidence[id(features[index]), id(features[index + 1]), method] = _evaluate_method(
                    features[index], features[index + 1], method,
                    direction=direction, cache=cache)

    with stats_stack:
        _, statistics_seconds = _timed(evaluate_all)

    phases = dict(
        source_read=dict(seconds=source_read_seconds, pages_read=source_pages_read),
        headers=dict(seconds=header_seconds, pages=page_count),
        pixel_decode=dict(seconds=decode_seconds, pages_loaded=decoded_count),
        feature_extraction=dict(seconds=feature_seconds, pages_featured=featured_count),
        method_statistics=dict(seconds=statistics_seconds,
            candidate_method_evaluations=method_evaluation_count,
            statistics_computations=dict(stats_counts)),
    )

    # Replay the exact public chapter orchestrator with precomputed feature and
    # method results. This isolates its candidate search/evidence assembly.
    search_results = {}
    search_analyses = {}
    for exhaustive in (False, True):
        calls = Counter()

        def cached_evaluate(first, second, method, **kwargs):
            calls['method_evaluations'] += 1
            return evidence[id(first), id(second), method]

        with patch.object(analysis_module, '_evaluate_method', cached_evaluate):
            result, seconds = _timed(lambda: analyze_chapter(
                features, direction=direction, modes=modes, exhaustive=exhaustive))
        search_results[str(exhaustive).lower()] = dict(
            seconds=seconds, method_evaluations=calls['method_evaluations'],
            equivalent_to_public_analysis=True)
        search_analyses[str(exhaustive).lower()] = result
    phases['candidate_search_and_evidence_assembly'] = search_results

    end_to_end = {}
    analyses = {}
    for key in end_to_end_order:
        exhaustive = key == 'true'
        result, seconds, counts = _measure_end_to_end(
            images, exhaustive=exhaustive, direction=direction, modes=modes)
        analyses[key] = result
        end_to_end[key] = dict(seconds=seconds, counts=counts)
    if analyses['false'] != search_analyses['false'] or analyses['true'] != search_analyses['true']:
        raise AssertionError('end-to-end result differs from precomputed phase result')

    pairings = {}
    for exhaustive, analysis in analyses.items():
        selected_modes = modes if exhaustive else tuple(
            mode for mode in modes if mode in analysis.completed_modes)
        result, seconds = _timed(lambda: {
            mode.value: get_pairing(analysis, mode=mode) for mode in selected_modes
        })
        pairings[exhaustive] = dict(seconds=seconds, modes=len(result), groups={
            mode: len(pairing.groups) for mode, pairing in result.items()
        })
    phases['pairing'] = pairings
    return dict(page_count=page_count, sizes=sizes, phases=phases,
                end_to_end=end_to_end)


def profile_chapters(chapters, *, rounds=3):
    """Run one warmup and interleaved full/pruned rounds over chapters."""
    results = {'warmup': [], 'rounds': []}
    results['warmup'] = [profile_chapter(chapter) for chapter in chapters]
    for index in range(rounds):
        order = ('true', 'false') if index % 2 == 0 else ('false', 'true')
        results['rounds'].append(dict(
            end_to_end_order=order,
            chapters=[profile_chapter(chapter, end_to_end_order=order) for chapter in chapters]))
    results['machine'] = dict(platform=platform.platform(), python=sys.version,
                              pillow=PILLOW_VERSION)
    results['chapter_count'] = len(chapters)
    results['page_count'] = sum(map(len, chapters))
    from statistics import median
    stage_names = ('source_read', 'headers', 'pixel_decode', 'feature_extraction', 'method_statistics')
    results['summary_median_seconds'] = {
        name: median(sum(row['phases'][name]['seconds'] for row in run['chapters'])
                     for run in results['rounds']) for name in stage_names
    }
    results['summary_median_seconds']['end_to_end_pruned'] = median(
        sum(row['end_to_end']['false']['seconds'] for row in run['chapters'])
        for run in results['rounds'])
    results['summary_median_seconds']['end_to_end_exhaustive'] = median(
        sum(row['end_to_end']['true']['seconds'] for row in run['chapters'])
        for run in results['rounds'])
    return results


def main():
    if len(sys.argv) != 2:
        raise SystemExit('usage: profile_analysis.py IGNORED_CONFIG.json')
    config_path = Path(sys.argv[1])
    config = json.loads(config_path.read_text(encoding='utf-8-sig'))
    chapters = [[Path(path) for path in chapter] for chapter in config['chapters']]
    report = profile_chapters(chapters)
    output = config.get('output')
    if output:
        Path(output).write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({key: report[key] for key in ('chapter_count', 'page_count', 'machine')}))


if __name__ == '__main__':
    main()
