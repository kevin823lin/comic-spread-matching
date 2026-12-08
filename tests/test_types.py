from dataclasses import FrozenInstanceError, replace
import json
import unittest

from comic_spread_matching.features import extract_features
from comic_spread_matching.types import *
from PIL import Image


def result(statuses):
    return MatchResult((0, 1), tuple(MethodResult(method, status,
        {'distance' if method == MatchMethod.RGB else 'correlation': .95} if status == EvaluationStatus.MATCHED else {})
        for method, status in zip(METHOD_ORDER, statuses)))


class TypeTests(unittest.TestCase):
    def test_feature_roundtrip_and_deep_immutability(self):
        with Image.new('RGB', (20, 50), 'white') as image:
            feature = extract_features(image)
        restored = ImageFeatures.from_dict(json.loads(json.dumps(feature.to_dict())))
        self.assertEqual(restored, feature)
        with self.assertRaises(FrozenInstanceError):
            feature.width = 4
        with self.assertRaises(TypeError):
            feature.left_rgb[0][0] = 4
        for changes in ({'version': 2}, {'sampling': 'unknown'}, {'width': True}, {'height': 0},
                        {'left_strip': [0] * 49}, {'left_strip': [256] * 50},
                        {'left_rgb': [(0, 0)] * 50}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                replace(feature, **changes)
        invalid = feature.to_dict()
        del invalid['sampling']
        with self.assertRaises(KeyError):
            ImageFeatures.from_dict(invalid)

    def test_partial_positive_priority_and_negative_states(self):
        N, M, R, U = tuple(EvaluationStatus)
        partial = result((N, M, R, U))
        self.assertTrue(partial.matched)
        self.assertIsNone(partial.selected_method)
        self.assertFalse(partial.decision_complete)
        self.assertFalse(partial.exhaustive)
        complete = result((R, M, N, N))
        self.assertEqual(complete.selected_method, MatchMethod.STRIP)
        self.assertEqual(complete.score, .95)
        self.assertTrue(complete.decision_complete)
        self.assertIsNone(result((N, R, U, U)).matched)
        self.assertFalse(result((U, U, U, U)).matched)
        self.assertTrue(result((U, U, U, U)).exhaustive)
        self.assertEqual(MatchResult.from_dict(json.loads(json.dumps(complete.to_dict()))), complete)

    def test_invalid_metrics_and_method_coverage(self):
        for metric in (float('inf'), float('nan'), True):
            with self.assertRaises(ValueError):
                MethodResult('rgb', 'matched', {'distance': metric})
        with self.assertRaises(ValueError):
            MethodResult('rgb', 'not_evaluated', {'distance': 0})
        changed = MethodResult('rgb', 'rejected', {'distance': 30})
        changed.metrics['distance'] = float('nan')
        with self.assertRaises(ValueError):
            changed.to_dict()
        with self.assertRaises(ValueError):
            MatchResult((0, 1), ())
        with self.assertRaises(ValueError):
            result((EvaluationStatus.MATCHED,) * 4).__class__((1, 3), result((EvaluationStatus.MATCHED,) * 4).methods)

    def test_score_metrics_require_numbers_in_all_evidence_states(self):
        for method in MatchMethod:
            key = 'distance' if method == MatchMethod.RGB else 'correlation'
            for status in (EvaluationStatus.REJECTED, EvaluationStatus.UNDEFINED):
                with self.subTest(method=method, status=status):
                    with self.assertRaises(ValueError):
                        MethodResult(method, status, {key: 'bad'})
                    data = dict(method=method.value, status=status.value,
                                metrics={key: 'bad'}, reason=None)
                    with self.assertRaises(ValueError):
                        MethodResult.from_dict(data)
                    changed = MethodResult(method, status, {key: None, 'correlation_reason': 'zero_variance'})
                    self.assertIsNone(changed.score)
                    self.assertEqual(MethodResult.from_dict(changed.to_dict()), changed)
                    changed.metrics[key] = 'bad'
                    with self.assertRaises(ValueError):
                        changed.to_dict()

    def test_analysis_roundtrip_and_coverage_validation(self):
        R = EvaluationStatus.REJECTED
        analysis = ChapterAnalysis(2, 'rtl', ((20, 50), (20, 50)), (), (result((R,) * 4),), tuple(PairingMode))
        self.assertTrue(analysis.exhaustive)
        self.assertEqual(ChapterAnalysis.from_dict(json.loads(json.dumps(analysis.to_dict()))), analysis)
        partial = ChapterAnalysis(2, 'rtl', ((20, 50), (20, 50)), (), (), ())
        self.assertFalse(partial.exhaustive)
        self.assertEqual(partial.coverage, ((EvaluationStatus.NOT_EVALUATED,) * 4,))
        invalid = partial.to_dict()
        invalid['completed_modes'] = ['auto']
        with self.assertRaises(ValueError):
            ChapterAnalysis.from_dict(invalid)
        with self.assertRaises(ValueError):
            replace(analysis, wide_images=(0,))
        self.assertTrue(ChapterAnalysis(0, 'rtl', (), (), (), tuple(PairingMode)).exhaustive)

    def test_pairing_and_group_roundtrip(self):
        anchor = MatchAnchor((0, 1), 'rgb', 0)
        groups = (PageGroup((0, 1), 'paired', ('right', 'left')), PageGroup((2,), 'single', ('center',)))
        pairing = ChapterPairing('auto', anchor, None, None, 'opening', True, False, groups)
        self.assertEqual(ChapterPairing.from_dict(json.loads(json.dumps(pairing.to_dict()))), pairing)
        self.assertEqual(pairing.sides, ('right', 'left', 'center'))
        for args in [((0, 1), 'single', ('center', 'center')), ((0,), 'native', ('center',)),
                     ((0, 1), 'paired', ('left', 'left'))]:
            with self.assertRaises(ValueError):
                PageGroup(*args)
        with self.assertRaises(ValueError):
            replace(pairing, groups=(groups[1],))
        for changes in ({'mode': 'single', 'opening_anchor': None, 'reason': 'spreadshift'},
                        {'reason': 'empty'}, {'reason': 'wide_image', 'effective_spreadshift': None},
                        {'opening_anchor': MatchAnchor((1, 2), 'rgb', 0)},
                        {'effective_spreadshift': True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ChapterPairing.from_dict(dict(pairing.to_dict(), **{
                    key: value.to_dict() if isinstance(value, MatchAnchor) else value for key, value in changes.items()}))

    def test_matched_scores_reject_invalid_serialized_evidence(self):
        for method, values in [('rgb', (-1, 30, 999)), ('strip', (.929, 1.001)),
                               ('strip_fallback', (.819, 1.001)), ('edge_profile', (.949, 1.001))]:
            key = 'distance' if method == 'rgb' else 'correlation'
            for score in values:
                with self.subTest(method=method, score=score), self.assertRaises(ValueError):
                    MethodResult.from_dict(dict(method=method, status='matched', metrics={key: score}, reason=None))



if __name__ == '__main__':
    unittest.main()
