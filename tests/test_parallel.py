"""Spawn integration and bounded scheduling checks for chapter batches."""
from collections import UserList
from concurrent.futures import Future
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from comic_spread_matching import analyze_chapters, extract_features


class ImmediateExecutor:
    """Run submitted work locally while recording the scheduler contract."""
    instances = []
    failure_index = None

    def __init__(self, *, max_workers, mp_context):
        self.workers = max_workers
        self.context = mp_context
        self.submitted = []
        self.futures = []
        self.shutdown_calls = []
        self.observed = 0
        self.instances.append(self)

    def submit(self, function, *args, **kwargs):
        executor = self
        class ObservedFuture(Future):
            def result(self, timeout=None):
                executor.observed += 1
                return super().result(timeout)
        future = ObservedFuture()
        index = len(self.submitted)
        self.submitted.append((function, args, kwargs))
        self.futures.append(future)
        try:
            if index == self.failure_index:
                raise ValueError('synthetic worker failure')
            future.set_result(function(*args, **kwargs))
        except Exception as error:
            future.set_exception(error)
        return future

    def shutdown(self, *, wait=True, cancel_futures=False):
        self.shutdown_calls.append((wait, cancel_futures))


class ParallelTests(unittest.TestCase):
    def setUp(self):
        ImmediateExecutor.instances.clear()
        ImmediateExecutor.failure_index = None
        image = Image.new('RGB', (20, 50), 'white')
        self.features = extract_features(image)
        image.close()

    def test_spawn_full_and_pruned_equivalence_mixed_inputs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.png'
            image = Image.new('RGB', (20, 50), 'white')
            for y in range(50):
                for x in (2, 17):
                    value = 60 if y % 2 else 180
                    image.putpixel((x, y), (value,) * 3)
            image.save(path)
            stream = BytesIO()
            image.save(stream, format='PNG')
            features = extract_features(image)
            image.close()
            animated = BytesIO()
            with Image.new('RGB', (20, 50), 'black') as first, Image.new('RGB', (20, 50), 'white') as second:
                first.save(animated, format='GIF', save_all=True, append_images=[second])
            animated_path = Path(directory) / 'two-frame.gif'
            animated_path.write_bytes(animated.getvalue())
            chapters = [[], [path], (str(path), stream.getvalue(), features, path),
                        [animated_path, animated.getvalue()], [features] * 5]
            for exhaustive in (False, True):
                expected = analyze_chapters(chapters, direction='ltr', exhaustive=exhaustive)
                actual = analyze_chapters(iter(chapters), direction='ltr', exhaustive=exhaustive, workers=2)
                self.assertEqual(actual, expected)
                for full, parallel in zip(expected, actual):
                    for mode in full.completed_modes:
                        for shift in (False, True):
                            self.assertEqual(full.get_pairing(mode, shift), parallel.get_pairing(mode, shift))

    def test_bounded_lazy_enumeration_and_spawn_context(self):
        def chapters():
            for index in range(9):
                if ImmediateExecutor.instances:
                    executor = ImmediateExecutor.instances[-1]
                    self.assertLess(index, executor.observed + executor.workers)
                yield [self.features] * index
        with patch('comic_spread_matching.analysis.ProcessPoolExecutor', ImmediateExecutor):
            results = analyze_chapters(chapters(), workers=2)
        executor = ImmediateExecutor.instances[-1]
        self.assertEqual([result.page_count for result in results], list(range(9)))
        self.assertEqual(executor.context.get_start_method(), 'spawn')
        self.assertEqual(executor.shutdown_calls, [(True, True)])

    def test_out_of_order_completion_does_not_expand_window(self):
        class DeferredExecutor(ImmediateExecutor):
            def submit(self, function, *args, **kwargs):
                future = Future()
                self.submitted.append((function, args, kwargs))
                self.futures.append(future)
                return future
        steps = 0
        def complete(pending, **kwargs):
            nonlocal steps
            executor = ImmediateExecutor.instances[-1]
            if steps == 0:
                index = 1
            elif steps == 1:
                self.assertEqual(len(executor.submitted), 2, 'Buffered later result expanded the window')
                index = 0
            else:
                index = executor.futures.index(next(iter(pending)))
            steps += 1
            function, args, options = executor.submitted[index]
            future = executor.futures[index]
            future.set_result(function(*args, **options))
            return {future}, set(pending) - {future}
        with (patch('comic_spread_matching.analysis.ProcessPoolExecutor', DeferredExecutor),
              patch('comic_spread_matching.analysis.wait', side_effect=complete)):
            results = analyze_chapters(([self.features] * count for count in range(5)), workers=2)
        self.assertEqual([result.page_count for result in results], list(range(5)))

    def test_failure_cancels_work_that_has_not_started(self):
        class FailingExecutor(ImmediateExecutor):
            def submit(self, function, *args, **kwargs):
                future = Future()
                self.submitted.append((function, args, kwargs))
                self.futures.append(future)
                if len(self.futures) == 1:
                    future.set_exception(ValueError('first worker failed'))
                return future
        with patch('comic_spread_matching.analysis.ProcessPoolExecutor', FailingExecutor):
            with self.assertRaises(ValueError):
                analyze_chapters(([self.features] for _ in range(6)), workers=2)
        executor = ImmediateExecutor.instances[-1]
        self.assertEqual(len(executor.submitted), 2)
        self.assertTrue(executor.futures[1].cancelled())

    def test_failure_stops_submission_and_preserves_cause(self):
        ImmediateExecutor.failure_index = 1
        with patch('comic_spread_matching.analysis.ProcessPoolExecutor', ImmediateExecutor):
            with self.assertRaises(ValueError) as caught:
                analyze_chapters(([self.features] for _ in range(10)), workers=2)
        executor = ImmediateExecutor.instances[-1]
        self.assertEqual(len(executor.submitted), 2)
        self.assertIn('synthetic worker failure', str(caught.exception))
        self.assertTrue(any('Chapter index: 1' in note for note in caught.exception.__notes__))
        self.assertEqual(executor.shutdown_calls, [(True, True)])

    def test_real_spawn_decode_failure_retains_remote_traceback_and_indices(self):
        with self.assertRaises(Exception) as caught:
            analyze_chapters([[self.features], [b'invalid'], [self.features]], workers=2)
        self.assertIsNotNone(caught.exception.__cause__)
        self.assertTrue(any('Chapter index: 1' in note for note in caught.exception.__notes__))
        self.assertTrue(any('page index: 0' in note for note in caught.exception.__notes__))

    def test_parallel_rejects_images_lazy_chapters_and_invalid_pages(self):
        image = Image.new('RGB', (20, 50), 'white')
        try:
            for chapter in ([image], UserList([self.features]), (page for page in [self.features]), [123]):
                with self.subTest(chapter=type(chapter)):
                    with self.assertRaises(TypeError) as caught:
                        analyze_chapters([chapter], workers=2)
                    self.assertTrue(any('Chapter index: 0' in note for note in caught.exception.__notes__))
            self.assertEqual(analyze_chapters([UserList([image])])[0].page_count, 1)
        finally:
            image.close()

    def test_parallel_empty_and_argument_validation_do_not_consume_input(self):
        self.assertEqual(analyze_chapters([], workers=2), [])
        def never():
            self.fail('Invalid arguments consumed chapters')
            yield []
        for kwargs in ({'workers': True}, {'workers': 0}, {'workers': 1.5},
                       {'workers': 2, 'direction': 'bad'}, {'workers': 2, 'modes': []},
                       {'workers': 2, 'exhaustive': 1}):
            with self.assertRaises(ValueError):
                analyze_chapters(never(), **kwargs)


if __name__ == '__main__':
    unittest.main()
