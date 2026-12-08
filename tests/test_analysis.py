from io import BytesIO
from pathlib import Path
import itertools
import json
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from comic_spread_matching.analysis import analyze_chapter, analyze_chapters
from comic_spread_matching.features import extract_features
from comic_spread_matching.types import (
    ChapterAnalysis, ChapterPairing, EvaluationStatus, IncompleteAnalysisError,
    METHOD_ORDER, MethodResult, PairingMode,
)


class AnalysisTests(unittest.TestCase):
    def controlled(self, matrix, modes=None, exhaustive=False, count=None):
        count = len(matrix) + 1 if count is None else count
        calls = []
        def evaluate(earlier, later, method, **kwargs):
            self.assertEqual(later, earlier + 1)
            calls.append((earlier, method))
            matched = method == matrix[earlier]
            key = 'distance' if method == METHOD_ORDER[0] else 'correlation'
            return MethodResult(method, EvaluationStatus.MATCHED if matched else EvaluationStatus.REJECTED,
                                {key: earlier + .25 if key == 'distance' else .95})
        with (patch('comic_spread_matching.analysis.get_image_size', return_value=(20, 50)) as header,
              patch('comic_spread_matching.analysis.extract_features', side_effect=lambda image: image) as decode,
              patch('comic_spread_matching.analysis._evaluate_method', side_effect=evaluate)):
            result = analyze_chapter(list(range(count)), modes=modes, exhaustive=exhaustive)
        self.assertEqual(header.call_count, count)
        self.assertEqual(len(calls), len(set(calls)))
        decoded = [call.args[0] for call in decode.call_args_list]
        self.assertEqual(len(decoded), len(set(decoded)))
        return result, calls, decoded

    def test_bounded_candidate_matrices_full_and_pruned_projection(self):
        modesets = [subset for size in (1, 2, 3)
                    for subset in itertools.combinations(PairingMode, size)]
        for matrix in itertools.product((None, *METHOD_ORDER), repeat=3):
            full, calls, decoded = self.controlled(matrix, exhaustive=True)
            self.assertEqual(len(calls), 12)
            self.assertEqual(len(decoded), 4)
            for modes in modesets:
                partial, _, _ = self.controlled(matrix, modes=modes)
                for mode in modes:
                    for shift in (False, True):
                        self.assertEqual(partial.get_pairing(mode=mode, spreadshift=shift),
                                         full.get_pairing(mode=mode, spreadshift=shift), (matrix, modes))
                for mode in PairingMode:
                    if mode not in partial.completed_modes:
                        with self.assertRaises(IncompleteAnalysisError):
                            partial.get_pairing(mode=mode)

    def test_pruning_retains_unassessed_and_avoids_later_decodes(self):
        result, calls, decoded = self.controlled([METHOD_ORDER[0]] * 5, modes=['auto'])
        self.assertEqual(decoded, [0, 1, 2, 3])
        self.assertEqual(calls, [(0, METHOD_ORDER[0]), (2, METHOD_ORDER[0])])
        self.assertEqual(result.matches[0].methods[1].status, EvaluationStatus.NOT_EVALUATED)
        self.assertNotIn(PairingMode.SINGLE, result.completed_modes)

    def test_higher_method_beats_earlier_lower_and_same_method_uses_first(self):
        result, _, _ = self.controlled([None, METHOD_ORDER[1], METHOD_ORDER[0], METHOD_ORDER[0]])
        anchor = result.get_pairing(mode='single').body_anchor
        self.assertEqual(anchor.pages, (2, 3))
        self.assertEqual(anchor.method, METHOD_ORDER[0])
        self.assertEqual(anchor.score, 2.25)

    def test_headers_all_precede_pixels_and_wide_skips_pixels(self):
        events = []
        def header(index):
            events.append(('header', index))
            return (50, 50) if index == 3 else (20, 50)
        with (patch('comic_spread_matching.analysis.get_image_size', side_effect=header),
              patch('comic_spread_matching.analysis.extract_features') as decode):
            result = analyze_chapter(range(5), modes=['auto'])
        decode.assert_not_called()
        self.assertEqual(events, [('header', i) for i in range(5)])
        self.assertEqual(result.wide_images, (3,))
        self.assertEqual(result.completed_modes, tuple(PairingMode))
        images = [Image.new('RGB', (20, 50), 'white'), Image.new('RGB', (50, 50), 'white')]
        full = analyze_chapter(images, exhaustive=True)
        self.assertTrue(full.matches[0].exhaustive)
        self.assertEqual(full.get_pairing().reason, 'wide_image')
        for image in images:
            image.close()

    def test_actual_pixels_readonly_directions_and_serialization(self):
        for direction in ('rtl', 'ltr'):
            images = [Image.new('RGB', (20, 50), 'white') for _ in range(5)]
            x1, x2 = (2, 17) if direction == 'rtl' else (17, 2)
            for image, x in zip(images[:2], (x1, x2)):
                for y in range(50):
                    image.putpixel((x, y), (60, 60, 60) if y % 2 else (180, 180, 180))
            before = [image.tobytes() for image in images]
            result = analyze_chapter(images, direction=direction)
            self.assertEqual(result.get_pairing().opening_anchor.pages, (0, 1))
            self.assertEqual(result.get_pairing().opening_anchor.score, 0)
            restored = ChapterAnalysis.from_dict(json.loads(json.dumps(result.to_dict())))
            self.assertEqual(restored, result)
            for mode in result.completed_modes:
                pairing = result.get_pairing(mode=mode)
                self.assertEqual(ChapterPairing.from_dict(json.loads(json.dumps(pairing.to_dict()))), pairing)
            self.assertEqual([image.tobytes() for image in images], before)
            for image in images:
                image.close()

    def test_multiframe_portrait_and_wide_match_static_first_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            for index, size in enumerate(((20, 50), (50, 20))):
                with self.subTest(size=size), Image.new('RGB', size, 'black') as first, Image.new('RGB', size, 'white') as second:
                    stream = BytesIO()
                    first.save(stream, format='GIF', save_all=True, append_images=[second])
                    data = stream.getvalue()
                    with Image.open(BytesIO(data)) as decoded:
                        self.assertEqual(decoded.n_frames, 2)
                    path = Path(directory) / f'{index}.gif'
                    path.write_bytes(data)
                    for pages in ([path], [path, data]):
                        for exhaustive in (False, True):
                            result = analyze_chapter(pages, exhaustive=exhaustive)
                            self.assertEqual(result, analyze_chapter([first] * len(pages), exhaustive=exhaustive))
                            if size[0] >= size[1]:
                                self.assertEqual(result.wide_images, tuple(range(len(pages))))
                                self.assertEqual(result.get_pairing().reason, 'wide_image')
                                self.assertTrue(all(group.mode.value == 'native' for group in result.get_pairing().groups))

    def test_header_preflight_precedes_all_decodes_and_features_are_reused(self):
        events = []
        def header(index):
            events.append(('header', index))
            return 20, 50
        def decode(index):
            events.append(('decode', index))
            return index
        def evaluate(a, b, method, **kwargs):
            return MethodResult(method, EvaluationStatus.REJECTED, {})
        with (patch('comic_spread_matching.analysis.get_image_size', side_effect=header),
              patch('comic_spread_matching.analysis.extract_features', side_effect=decode),
              patch('comic_spread_matching.analysis._evaluate_method', side_effect=evaluate)):
            analyze_chapter(range(4))
        self.assertEqual(events[:4], [('header', i) for i in range(4)])
        self.assertEqual(events[4:], [('decode', i) for i in range(4)])
        image = Image.new('RGB', (20, 50), 'white')
        features = extract_features(image)
        with patch('comic_spread_matching.analysis.extract_features') as decode:
            result = analyze_chapter([features, features, features], exhaustive=True)
        decode.assert_not_called()
        self.assertTrue(result.exhaustive)
        image.close()

    def test_undefined_evidence_is_finished_and_input_modes_are_deduplicated(self):
        def evaluate(a, b, method, **kwargs):
            return MethodResult(method, EvaluationStatus.UNDEFINED, {}, 'zero_variance')
        with (patch('comic_spread_matching.analysis.get_image_size', return_value=(20, 50)),
              patch('comic_spread_matching.analysis.extract_features', side_effect=lambda image: image),
              patch('comic_spread_matching.analysis._evaluate_method', side_effect=evaluate)):
            result = analyze_chapter(range(3), modes=['auto', PairingMode.AUTO])
        self.assertTrue(result.exhaustive)
        self.assertEqual(result.completed_modes, tuple(PairingMode))
        self.assertTrue(all(match.matched is False for match in result.matches))
        self.assertEqual(result.get_pairing().reason, 'spreadshift')

    def test_batch_order_boundaries_validation_and_error_context(self):
        image = Image.new('RGB', (20, 50), 'white')
        results = analyze_chapters((chapter for chapter in ([], [image], [image, image])))
        self.assertEqual([result.page_count for result in results], [0, 1, 2])
        for workers in (True, 0, -1, 1.5):
            with self.assertRaises(ValueError):
                analyze_chapters([], workers=workers)
        self.assertEqual(analyze_chapters([], workers=2), [])
        for kwargs in ({'modes': []}, {'modes': ['bad']}, {'direction': 'bad'}, {'exhaustive': 1}):
            with self.assertRaises(ValueError):
                analyze_chapter([], **kwargs)
        self.assertEqual(analyze_chapter([], modes=['auto', PairingMode.AUTO]).completed_modes, tuple(PairingMode))
        with self.assertRaises(Exception) as caught:
            analyze_chapters([[b'invalid']])
        self.assertTrue(any('page index: 0' in note for note in caught.exception.__notes__))
        self.assertTrue(any('Chapter index: 0' in note for note in caught.exception.__notes__))
        image.close()


if __name__ == '__main__':
    unittest.main()
