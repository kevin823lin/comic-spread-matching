from dataclasses import replace
import unittest
from unittest.mock import patch

from PIL import Image
from comic_spread_matching import extract_features, match_features, match_spread
from comic_spread_matching.matching import _evaluate_method, _decide, _strip_statistics
from comic_spread_matching.types import EvaluationStatus, ImageFeatures, MatchMethod


def features(rgb=None, strip=None, profile=None):
    rgb = rgb if rgb is not None else [(60, 60, 60) if i % 2 else (180, 180, 180) for i in range(50)]
    strip = strip if strip is not None else [80 if i % 2 else 170 for i in range(50)]
    profile = profile if profile is not None else strip
    return ImageFeatures(20, 50, tuple(rgb), tuple(rgb), tuple(strip), tuple(strip), tuple(profile), tuple(profile))


class MatchingTests(unittest.TestCase):
    def test_rgb_distance_threshold_and_variance(self):
        first = features()
        for offset, expected in ((9, 27), (10, None)):
            second = features(rgb=[tuple(v + offset for v in rgb) for rgb in first.left_rgb])
            result = _evaluate_method(first, second, 'rgb')
            self.assertEqual(result.score if result.matched else None, expected)
        for signal in ([255] * 40 + [0] * 10, [0] * 40 + [255] * 10, [100, 101] * 25):
            f = features(rgb=[(v,) * 3 for v in signal])
            self.assertFalse(_evaluate_method(f, f, 'rgb').matched)
        flat = features(rgb=[(120,) * 3] * 50)
        varied = features(rgb=[(120, 102 if i % 2 else 138, 120) for i in range(50)])
        self.assertEqual(_evaluate_method(flat, varied, 'rgb').score, 18)
        self.assertTrue(_evaluate_method(flat, varied, 'rgb').matched)

    def test_strict_and_fallback_share_statistics_and_keep_raw_evidence(self):
        signal = [80 if i % 2 else 170 for i in range(50)]
        noisy = [value + (35, -35, 0)[i % 3] for i, value in enumerate(signal)]
        first, second = features(strip=signal), features(strip=noisy)
        cache = {}
        with patch('comic_spread_matching.matching._strip_statistics', wraps=_strip_statistics) as statistics:
            strict = _evaluate_method(first, second, 'strip', cache=cache)
            fallback = _evaluate_method(first, second, 'strip_fallback', cache=cache)
        self.assertEqual(statistics.call_count, 1)
        self.assertFalse(strict.matched)
        self.assertTrue(fallback.matched)
        self.assertEqual(strict.metrics, fallback.metrics)
        blank = features(strip=[255] * 50)
        rejected = _evaluate_method(blank, blank, 'strip')
        self.assertEqual(rejected.status, EvaluationStatus.REJECTED)
        self.assertEqual(rejected.metrics['valid_count'], 0)
        self.assertIsNone(rejected.metrics['correlation'])
        self.assertEqual(rejected.metrics['correlation_reason'], 'zero_variance')
        self.assertEqual(rejected.metrics['mean_absolute_difference'], 0)

    def test_profile_requires_independent_contours(self):
        profile = [0] * 20 + [160] + [0] * 26 + [40, 160, 150]
        first, second = features(profile=profile), features(profile=[v + 3 for v in profile])
        result = _evaluate_method(first, second, 'edge_profile')
        self.assertTrue(result.matched)
        self.assertAlmostEqual(result.score, 1)
        for other in ([255] * 50, list(range(0, 250, 5)), [0] * 25 + [160] * 25,
                      [0] * 20 + [40, 160] + [160] * 5 + [40, 0] + [0] * 21,
                      [0] * 20 + [40, 160, 40, 160, 0] + [0] * 25):
            f = features(profile=other)
            self.assertFalse(_evaluate_method(f, f, 'edge_profile').matched)
        self.assertFalse(_evaluate_method(first, features(profile=[v + 17 for v in profile]), 'edge_profile').matched)

    def test_direction_and_priority_pruning(self):
        a, b = features(), features(rgb=[(0, 0, 0)] * 50)
        first = replace(a, right_rgb=b.right_rgb)
        second = replace(b, right_rgb=a.left_rgb)
        rtl = match_features(first, second)
        self.assertEqual(rtl.selected_method, MatchMethod.RGB)
        self.assertEqual(rtl.score, 0)
        self.assertFalse(rtl.exhaustive)
        self.assertTrue(rtl.decision_complete)
        self.assertTrue(all(m.status == EvaluationStatus.NOT_EVALUATED for m in rtl.methods[1:]))
        ltr = match_features(first, second, direction='ltr', exhaustive=True)
        self.assertFalse(ltr.methods[0].matched)
        self.assertTrue(ltr.exhaustive)
        full = match_features(first, second, exhaustive=True)
        self.assertEqual(full.selected_method, rtl.selected_method)
        self.assertEqual(full.score, rtl.score)
        with Image.new('RGB', (20, 50), 'white') as image:
            self.assertEqual(match_spread(image, extract_features(image), exhaustive=True),
                             match_features(extract_features(image), extract_features(image), exhaustive=True))
        for kwargs in ({'direction': 'vertical'}, {'exhaustive': 1}):
            with self.assertRaises(ValueError):
                match_features(a, b, **kwargs)
        with self.assertRaises(TypeError):
            match_features('invalid', a)

    def test_fixed_threshold_equalities_and_neighboring_values(self):
        rgb = dict(_evaluate_method(features(), features(), 'rgb').metrics)
        for key, good, bad in [('distance', 29.999, 30), ('first_variance', 100, 99.999)]:
            base = dict(rgb)
            if key == 'first_variance':
                base['second_variance'] = 0
            self.assertTrue(_decide(MatchMethod.RGB, dict(base, **{key: good})).matched)
            self.assertFalse(_decide(MatchMethod.RGB, dict(base, **{key: bad})).matched)
        strip = dict(_evaluate_method(features(), features(), 'strip').metrics)
        for method, limits in [(MatchMethod.STRIP, (16, .93, .80)), (MatchMethod.STRIP_FALLBACK, (25, .82, .60))]:
            for key, good, bad in [('mean_absolute_difference', limits[0], limits[0] + .001),
                                   ('correlation', limits[1], limits[1] - .001),
                                   ('valid_correlation', limits[2], limits[2] - .001),
                                   ('first_valid_variance', 100, 99.999),
                                   ('second_valid_variance', 100, 99.999), ('valid_count', 15, 14)]:
                with self.subTest(method=method, key=key):
                    self.assertTrue(_decide(method, dict(strip, **{key: good})).matched)
                    self.assertFalse(_decide(method, dict(strip, **{key: bad})).matched)
        profile = [0] * 20 + [160] + [0] * 26 + [40, 160, 150]
        base = dict(_evaluate_method(features(profile=profile), features(profile=profile), 'edge_profile').metrics)
        for key, good, bad in [('mean_absolute_difference', 16, 16.001), ('correlation', .95, .949),
                               ('change_correlation', .85, .849), ('active_count', 4, 3),
                               ('active_span', 12, 11), ('direction_reversals', 2, 1),
                               ('first_variance', 100, 99), ('second_variance', 100, 99),
                               ('first_change_variance', 100, 99), ('second_change_variance', 100, 99)]:
            with self.subTest(key=key):
                self.assertTrue(_decide(MatchMethod.EDGE_PROFILE, dict(base, **{key: good})).matched)
                self.assertFalse(_decide(MatchMethod.EDGE_PROFILE, dict(base, **{key: bad})).matched)


if __name__ == '__main__':
    unittest.main()
