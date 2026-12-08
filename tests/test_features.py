from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from comic_spread_matching.features import extract_features, get_image_size, _sample_edges, _sample_strips
from comic_spread_matching.types import ImageFeatures


class FeatureTests(unittest.TestCase):
    def test_exact_coordinates_and_narrow_image(self):
        with Image.new('RGB', (7, 103)) as image:
            for y in range(103):
                image.putpixel((2, y), (y, 1, 2))
                image.putpixel((4, y), (y, 3, 4))
            features = extract_features(image)
            self.assertEqual(features.left_rgb, tuple((i * 103 // 50, 1, 2) for i in range(50)))
            self.assertEqual(features.right_rgb, tuple((i * 103 // 50, 3, 4) for i in range(50)))
        with Image.new('RGB', (1, 2), 'red') as image:
            self.assertEqual(extract_features(image).left_rgb, ((255, 0, 0),) * 50)

    def test_alpha_palette_and_16_bit(self):
        for mode, value, expected in [('RGBA', (0, 0, 0, 128), 127), ('I;16', 32768, 128)]:
            with Image.new(mode, (3, 50), value) as image:
                feature = extract_features(image)
                self.assertEqual(feature.left_rgb, ((expected,) * 3,) * 50)
                self.assertEqual(feature.left_strip, (expected,) * 50)
                self.assertEqual(feature.left_edge_profile, (expected,) * 50)
        with Image.new('P', (3, 50), 0) as image:
            image.info['transparency'] = 0
            self.assertEqual(extract_features(image).left_rgb, ((255,) * 3,) * 50)

    def test_strip_width_and_rounding(self):
        with Image.new('RGB', (20, 50), 'white') as image:
            for y in range(50):
                image.putpixel((0, y), (y,) * 3)
                image.putpixel((19, y), (255 - y,) * 3)
            f = extract_features(image)
            self.assertEqual(f.left_strip[0], round(7 * 255 / 8))
            self.assertEqual(f.right_strip[0], 255)
            self.assertEqual(f.left_edge_profile, tuple(range(50)))

    def test_inputs_and_caller_image_remains_usable(self):
        with tempfile.TemporaryDirectory() as directory, Image.new('RGBA', (20, 50), (60, 90, 30, 120)) as image:
            path = Path(directory) / 'synthetic.png'
            image.save(path)
            data = path.read_bytes()
            expected = extract_features(image)
            for source in (str(path), path, data):
                self.assertEqual(extract_features(source), expected)
                self.assertEqual(get_image_size(source), (20, 50))
            self.assertEqual(image.getpixel((0, 0)), (60, 90, 30, 120))
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(get_image_size(expected), (20, 50))

    def test_header_inspection_does_not_load_pixels_and_owned_image_closes(self):
        with Image.new('RGB', (20, 50)) as image:
            stream = BytesIO()
            image.save(stream, format='PNG')
        opened = Image.open(BytesIO(stream.getvalue()))
        with patch('comic_spread_matching.features.Image.open', return_value=opened), patch.object(opened, 'load', side_effect=AssertionError('pixel decode')):
            self.assertEqual(get_image_size(stream.getvalue()), (20, 50))
        self.assertIsNone(opened.fp)

    def test_multiframe_path_and_bytes_use_first_frame(self):
        with tempfile.TemporaryDirectory() as directory:
            for format_name, suffix in (('GIF', '.gif'), ('PNG', '.png'), ('WEBP', '.webp')):
                with self.subTest(format=format_name):
                    stream = BytesIO()
                    with Image.new('RGB', (24, 60), 'black') as first, Image.new('RGB', (24, 60), 'white') as second:
                        first.save(stream, format=format_name, save_all=True, append_images=[second])
                    data = stream.getvalue()
                    with Image.open(BytesIO(data)) as decoded:
                        self.assertEqual(decoded.n_frames, 2)
                        expected = extract_features(decoded)
                        decoded.seek(1)
                        self.assertNotEqual(expected, extract_features(decoded))
                    path = Path(directory) / ('two-frame' + suffix)
                    path.write_bytes(data)
                    for source in (str(path), path, data):
                        self.assertEqual(extract_features(source), expected)

    def test_caller_multiframe_image_uses_current_frame_and_stays_open(self):
        stream = BytesIO()
        with Image.new('RGB', (24, 60), 'black') as first, Image.new('RGB', (24, 60), 'white') as second:
            first.save(stream, format='GIF', save_all=True, append_images=[second])
        image = Image.open(BytesIO(stream.getvalue()))
        image.seek(1)
        with image.copy() as current:
            expected = extract_features(current)
        before = image.tobytes()
        self.assertEqual(get_image_size(image), (24, 60))
        self.assertEqual(image.tell(), 1)
        self.assertEqual(extract_features(image), expected)
        self.assertEqual(image.tell(), 1)
        self.assertEqual(image.tobytes(), before)
        image.seek(0)
        self.assertEqual(image.tell(), 0)
        image.close()

    def test_multiframe_header_inspection_does_not_load_pixels(self):
        stream = BytesIO()
        with Image.new('RGB', (24, 60), 'black') as first, Image.new('RGB', (24, 60), 'white') as second:
            first.save(stream, format='GIF', save_all=True, append_images=[second])
        opened = Image.open(BytesIO(stream.getvalue()))
        with patch('comic_spread_matching.features.Image.open', return_value=opened), patch.object(opened, 'load', side_effect=AssertionError('pixel decode')):
            self.assertEqual(get_image_size(stream.getvalue()), (24, 60))
        self.assertIsNone(opened.fp)

    def test_rejects_corrupt_image_and_invalid_type(self):
        with self.assertRaises(Exception):
            extract_features(b'broken')
        with self.assertRaises(TypeError):
            extract_features(123)


if __name__ == '__main__':
    unittest.main()
