import io
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from benchmarks.profile_analysis import profile_chapter
from comic_spread_matching.features import extract_features


class PhaseProfileTests(unittest.TestCase):
    def test_precomputed_phases_match_public_analysis_and_count_work(self):
        pages = []
        for seed in range(4):
            image = Image.new('RGB', (32, 64))
            for y in range(image.height):
                for x in range(image.width):
                    image.putpixel((x, y), ((x * 7 + seed * 31) % 256,
                                            (y * 5 + seed * 47) % 256,
                                            (x * y + seed * 19) % 256))
            data = io.BytesIO()
            image.save(data, format='PNG')
            image.close()
            pages.append(data.getvalue())

        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for index, page in enumerate(pages):
                path = Path(directory) / f'page-{index}.png'
                path.write_bytes(page)
                paths.append(path)
            report = profile_chapter(paths)
        phases = report['phases']
        self.assertEqual(report['page_count'], 4)
        self.assertEqual(phases['source_read']['pages_read'], 4)
        self.assertEqual(phases['headers']['pages'], 4)
        self.assertEqual(phases['pixel_decode']['pages_loaded'], 4)
        self.assertEqual(phases['feature_extraction']['pages_featured'], 4)
        stats = phases['method_statistics']
        self.assertEqual(stats['candidate_method_evaluations'], 3 * 4)
        self.assertEqual(stats['statistics_computations'], {
            '_rgb_statistics': 3,
            '_strip_statistics': 3,
            '_profile_statistics': 3,
        })
        for mode in ('false', 'true'):
            stage = phases['candidate_search_and_evidence_assembly'][mode]
            self.assertTrue(stage['equivalent_to_public_analysis'])
        full_counts = report['end_to_end']['true']['counts']
        self.assertEqual(full_counts['feature_extraction_calls'], 4)
        self.assertEqual(full_counts['method_evaluations'], 12)
        self.assertEqual(report['end_to_end']['false']['counts']['feature_extraction_calls'], 4)
        self.assertEqual(phases['pairing']['false']['modes'], 3)
        self.assertEqual(phases['pairing']['true']['modes'], 3)

    def test_reused_features_skip_decode_and_feature_extraction(self):
        image = Image.new('RGB', (32, 64), 'gray')
        feature = extract_features(image)
        image.close()

        report = profile_chapter([feature, feature, feature])
        self.assertEqual(report['phases']['source_read']['pages_read'], 0)
        self.assertEqual(report['phases']['pixel_decode']['pages_loaded'], 0)
        self.assertEqual(report['phases']['feature_extraction']['pages_featured'], 0)
        stats = report['phases']['method_statistics']
        self.assertEqual(stats['candidate_method_evaluations'], 8)
        self.assertEqual(stats['statistics_computations'], {
            '_rgb_statistics': 2,
            '_strip_statistics': 2,
            '_profile_statistics': 2,
        })
        self.assertEqual(report['end_to_end']['true']['counts']['feature_extraction_calls'], 0)
        self.assertTrue(report['phases']['candidate_search_and_evidence_assembly']['true']['equivalent_to_public_analysis'])


if __name__ == '__main__':
    unittest.main()
