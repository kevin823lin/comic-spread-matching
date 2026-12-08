import unittest

from PIL import Image
from comic_spread_matching.analysis import analyze_chapter
from comic_spread_matching.types import ChapterAnalysis, PairingMode


class PairingTests(unittest.TestCase):
    def test_short_chapter_truth_table_no_match(self):
        cases = {
            0: ([], [], [], []),
            1: ([(0,)], [(0,)], [(0,)], [(0,)]),
            2: ([(0, 1)], [(0,), (1,)], [(0,), (1,)], [(0,), (1,)]),
            3: ([(0, 1), (2,)], [(0,), (1, 2)], [(0,), (1,), (2,)], [(0,), (1, 2)]),
            4: ([(0, 1), (2, 3)], [(0,), (1, 2), (3,)], [(0,), (1,), (2, 3)], [(0,), (1, 2), (3,)])}
        image = Image.new('RGB', (20, 50), 'white')
        for count, expectations in cases.items():
            analysis = analyze_chapter([image] * count)
            for mode in PairingMode:
                for shift in (False, True):
                    pairing = analysis.get_pairing(mode=mode, spreadshift=shift)
                    expected = expectations[(2 if mode == PairingMode.SINGLE else 0) + int(shift)]
                    self.assertEqual([group.pages for group in pairing.groups], expected, (count, mode, shift))
                    self.assertEqual([page for group in pairing.groups for page in group.pages], list(range(count)))
                    self.assertEqual(pairing.effective_spreadshift, shift if count else None)
        image.close()

    def test_wide_native_sides_and_invalid_fallback(self):
        image = Image.new('RGB', (50, 50))
        result = analyze_chapter([image] * 3)
        for mode in PairingMode:
            pairing = result.get_pairing(mode=mode)
            self.assertEqual(pairing.effective_spreadshift, None)
            self.assertEqual([group.pages for group in pairing.groups], [(0,), (1,), (2,)])
            self.assertTrue(all(group.sides == (None,) for group in pairing.groups))
        for shift in (0, 1, None, 'true'):
            with self.assertRaises(ValueError):
                result.get_pairing(spreadshift=shift)
        image.close()

    def test_serialized_analysis_rejects_false_completeness(self):
        image = Image.new('RGB', (20, 50), 'white')
        result = analyze_chapter([image] * 4, exhaustive=True)
        data = result.to_dict()
        data['matches'] = []
        with self.assertRaises(ValueError):
            ChapterAnalysis.from_dict(data)
        image.close()


if __name__ == '__main__':
    unittest.main()
