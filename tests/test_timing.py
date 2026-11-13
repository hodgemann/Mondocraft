"""Generation timing on history lines: started (Generate click), submitted, completed, and the settings that drive
the time. No network.

Run: .venv/bin/python -m unittest tests.test_timing
"""
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

import server
from providers import wavespeed as ws


class TimingTests(unittest.TestCase):
    def run_one(self, key, params, job_extra=None, outputs=('https://cdn/a.png',), history=()):
        """Run one job of a batch created at t=100 against a mocked provider; the clock ticks 10 s per now() call."""
        recorded = []
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            p = {'model': key, 'prompt': 'A chair', 'count': 1, 'refs': [], 'options': {}, **params}
            batch = dict(id='batch', params=p, ref_urls=['https://cdn/ref.png'], model=key, prompt=p['prompt'],
                         jobs=['job'], created=100.0)
            job = dict(dict(id='job', batch='batch', index=0, files=[], request_id=None), **(job_extra or {}))
            for name, value in dict(BATCHES={'batch': batch}, JOBS={'job': job}, ALLOWED_FILES=set(), PROMPT_SUCCESSES={},
                                    IMAGE_PROMPT_USES={}, RECORDED_JOBS=set()).items():
                stack.enter_context(patch.object(server, name, value))
            clock = iter(range(200, 10000, 10))
            stack.enter_context(patch.object(server, 'now', side_effect=lambda: float(next(clock))))
            stack.enter_context(patch.object(server, 'provider_access', return_value=('base', 'key')))
            stack.enter_context(patch.object(server, 'load_config', return_value={'download_dir': td}))
            stack.enter_context(patch.object(server, 'http', return_value=(200, b'bytes')))
            stack.enter_context(patch.object(server, 'strip_c2pa', side_effect=lambda b: b))
            stack.enter_context(patch.object(server, 'remember_url'))
            stack.enter_context(patch.object(server, 'draft_of', return_value={}))
            stack.enter_context(patch.object(server.time, 'sleep'))
            stack.enter_context(patch.object(server, '_record_history',
                                             side_effect=lambda entry, path=None: recorded.append(entry)))
            stack.enter_context(patch.object(server, 'read_history_lines',  # never the real history.jsonl
                                             return_value=[json.dumps(e) for e in history]))
            stack.enter_context(patch.object(ws, 'poll', return_value=('completed', list(outputs))))
            submit = stack.enter_context(patch.object(ws, 'submit', return_value='rid'))
            server.run_job(job)
            self.assertEqual(job['status'], 'done', job.get('error'))
            self.job = job
        return recorded, submit

    def test_image_line_has_started_submitted_completed_and_settings(self):
        key = next(k for k, m in ws.MODELS.items() if not server.is_video(m) and m.get('kind') != '3d'
                   and not m.get('needs_image') and m.get('max_refs'))
        recorded, submit = self.run_one(key, dict(resolution='2k', aspect='16:9', options={'quality': 'high'}),
                                        outputs=('https://cdn/a.png', 'https://cdn/b.png'))
        submit.assert_called_once()
        self.assertEqual(len(recorded), 2)
        e = recorded[0]
        self.assertEqual(e['started'], 100.0)
        self.assertLess(e['started'], e['submitted'])
        self.assertLess(e['submitted'], e['completed'])
        self.assertLess(e['completed'], e['created'])  # completed is before the download is saved
        self.assertEqual(e['settings'], dict(resolution='2k', aspect='16:9', options={'quality': 'high'}, refs=1, outputs=2))
        self.assertEqual(e['model'], key)
        self.assertEqual({k: recorded[1][k] for k in ('started', 'submitted', 'completed')},
                         {k: e[k] for k in ('started', 'submitted', 'completed')})
        json.dumps(e)  # the line stays plain JSON

    def test_video_line_records_duration(self):
        key = next(k for k, m in ws.MODELS.items() if server.is_video(m) and not m.get('needs_image'))
        recorded, _ = self.run_one(key, dict(duration=8, resolution='720p'), outputs=('https://cdn/v.mp4',))
        self.assertEqual(recorded[0]['settings']['duration'], 8)
        self.assertEqual(recorded[0]['settings']['outputs'], 1)

    def test_resumed_request_keeps_its_submit_time(self):
        key = next(k for k, m in ws.MODELS.items() if not server.is_video(m) and m.get('kind') != '3d'
                   and not m.get('needs_image'))
        recorded, submit = self.run_one(key, {}, job_extra=dict(request_id='paid', resumable=True, submitted=150.0))
        submit.assert_not_called()
        self.assertEqual(recorded[0]['submitted'], 150.0)
        self.assertGreater(recorded[0]['completed'], 150.0)

    def test_restart_keeps_the_generate_click_and_skips_nothing_for_old_lines(self):
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            new, old = Path(td, 'new.png'), Path(td, 'old.png')
            new.write_bytes(b'x'); old.write_bytes(b'y')
            lines = [dict(path=str(new), batch='b1', job='b1-1', model='m', prompt='', created=500.0, started=420.0,
                          submitted=425.0, completed=490.0, settings={'outputs': 1}),
                     dict(path=str(old), batch='b0', job='b0-1', model='m', prompt='', created=300.0)]
            for name, value in dict(BATCHES={}, JOBS={}, ALLOWED_FILES=set(), PROMPT_SUCCESSES={},
                                    IMAGE_PROMPT_USES={}, RECORDED_JOBS=set(), REF_CACHE=Path(td, 'refs')).items():
                stack.enter_context(patch.object(server, name, value))
            stack.enter_context(patch.object(server, 'read_history_lines',
                                             return_value=[json.dumps(e) for e in lines]))
            server.load_history()
            self.assertEqual(server.BATCHES['b1']['created'], 420.0)
            self.assertEqual(server.BATCHES['b0']['created'], 300.0)


def run(model='m', took=60.0, refs=0, at=0, job=None, **settings):
    """A history line of one finished generation that took `took` seconds at the provider."""
    return dict(model=model, batch='b', job=job or f'j{at}-{took}-{refs}', submitted=1000.0 + at, completed=1000.0 + at + took,
                settings=dict(dict(refs=refs, outputs=1), **settings))


class ArrivalTests(unittest.TestCase):
    """The arrival countdown: the median provider time of the latest matching generations."""

    def test_no_history_for_the_model_gives_no_countdown(self):
        self.assertIsNone(server.expected_seconds('m', {'refs': 0}, [run(model='other')]))
        old = dict(model='m', batch='b', job='j', created=5.0)  # a line from before timings were recorded
        self.assertIsNone(server.expected_seconds('m', {'refs': 0}, [old]))

    def test_matching_settings_come_first(self):
        lines = [run(took=300, resolution='4k'), run(took=40, resolution='1k'), run(took=50, resolution='1k'),
                 run(took=60, resolution='1k', refs=3)]
        self.assertEqual(server.expected_seconds('m', {'resolution': '1k', 'refs': 0}, lines), 45)
        self.assertEqual(server.expected_seconds('m', {'resolution': '1k', 'refs': 3}, lines), 60)
        self.assertEqual(server.expected_seconds('m', {'resolution': '4k', 'refs': 0}, lines), 300)

    def test_quality_and_duration_match_too(self):
        lines = [run(took=20, options={'quality': 'low'}), run(took=90, options={'quality': 'high'}),
                 run(took=200, duration=10), run(took=100, duration=5)]
        self.assertEqual(server.expected_seconds('m', {'options': {'quality': 'high'}, 'refs': 0}, lines), 90)
        self.assertEqual(server.expected_seconds('m', {'duration': 10, 'refs': 0}, lines), 200)

    def test_nearest_reference_count_before_the_model_alone(self):
        lines = [run(took=30, refs=1), run(took=80, refs=4), run(took=500, refs=3, resolution='4k')]
        self.assertEqual(server.expected_seconds('m', {'refs': 2}, lines), 30)   # 1 and 3 are equally near: 1 only has same settings
        self.assertEqual(server.expected_seconds('m', {'refs': 5}, lines), 80)
        self.assertEqual(server.expected_seconds('m', {'refs': 5, 'resolution': '2k'}, lines), 80)  # model alone: 30, 80, 500

    def test_every_models_resolutions_have_independent_timings(self):
        for model, spec in server.MODELS.items():
            resolutions = spec.get('resolutions') or []
            lines = [run(model=model, took=30 + i * 20, resolution=res) for i, res in enumerate(resolutions)]
            for i, res in enumerate(resolutions):
                with self.subTest(model=model, resolution=res):
                    self.assertEqual(server.expected_seconds(model, {'resolution': res}, lines), 30 + i * 20)

    def test_seedream_15k_fallback_then_independent_2k_history(self):
        lines = [run(model='seedream5-pro', took=40, resolution='1.5k')]
        settings = {'resolution': '2k'}
        self.assertEqual(server.expected_seconds('seedream5-pro', settings, lines), 40)
        lines += [run(model='seedream5-pro', took=90, resolution='2k'),
                  run(model='seedream5-pro', took=110, resolution='2k')]
        self.assertEqual(server.expected_seconds('seedream5-pro', settings, lines), 100)
        self.assertEqual(server.expected_seconds('seedream5-pro', {'resolution': '1.5k'}, lines), 40)

    def test_all_provider_options_separate_timings(self):
        # Includes GPT variants/quality/complexity and Seedream prompt optimization;
        # this also covers newly added provider options without an allowlist.
        for key, values in [('variant', ['Flare', 'Sunburst']), ('quality', ['low', 'high']),
                            ('complexity', ['low', 'high']), ('prompt_optimization_mode', ['fast', 'standard']),
                            ('num_inference_steps', [10, 40]), ('generate_audio', [False, True])]:
            lines = [run(took=30 + i * 60, options={key: v}) for i, v in enumerate(values)]
            for i, value in enumerate(values):
                with self.subTest(option=key, value=value):
                    self.assertEqual(server.expected_seconds('m', {'options': {key: value}}, lines), 30 + i * 60)
        lines = [run(took=25, options={'variant': 'Flare', 'quality': 'high'}),
                 run(took=95, options={'variant': 'Sunburst', 'quality': 'high'})]
        self.assertEqual(server.expected_seconds('m', {'options': {'quality': 'high', 'variant': 'Sunburst'}}, lines), 95)

    def test_aspect_prefers_matching_size_within_resolution(self):
        lines = [run(took=35, resolution='2k', aspect='1:1'), run(took=65, resolution='2k', aspect='16:9'),
                 run(took=999, resolution='4k', aspect='3:2')]
        self.assertEqual(server.expected_seconds('m', {'resolution': '2k', 'aspect': '1:1'}, lines), 35)
        self.assertEqual(server.expected_seconds('m', {'resolution': '2k', 'aspect': '3:2'}, lines), 50)

    def test_video_mode_and_sequential_count_separate_timings(self):
        for key, values in [('ref_mode', ['frames', 'extend']), ('requested_outputs', [1, 8])]:
            lines = [run(took=30 + i * 60, **{key: v}) for i, v in enumerate(values)]
            for i, value in enumerate(values):
                with self.subTest(setting=key, value=value):
                    self.assertEqual(server.expected_seconds('m', {key: value}, lines), 30 + i * 60)

    def test_legacy_timings_keep_matching_resolution_before_model_fallback(self):
        lines = [run(took=30, resolution='720p', duration=5), run(took=90, resolution='1080p', duration=5)]
        self.assertEqual(server.expected_seconds('m', {'resolution': '1080p', 'duration': 5, 'ref_mode': 'frames'}, lines), 90)
        lines.append(run(took=150, resolution='1080p', duration=5, ref_mode='frames'))
        self.assertEqual(server.expected_seconds('m', {'resolution': '1080p', 'duration': 5, 'ref_mode': 'frames'}, lines), 150)

    def test_recording_and_lookup_use_identical_settings(self):
        for model in ('seedream5-pro', 'gpt26', 'seedream45-seq', 'seedance25'):
            with self.subTest(model=model):
                batch = dict(created=100, params=dict(model=model, count=8, resolution='2k', aspect='3:2',
                             duration=10, ref_mode='extend', options={'quality': 'high', 'variant': 'Sunburst'}),
                             ref_urls=['ref'])
                timing = server.timing_fields(batch, dict(submitted=200, completed=300), 1)
                lookup = server.timing_settings(batch)
                self.assertEqual(timing['settings'], dict(lookup, outputs=1))
                with patch.object(server, 'read_history_lines', return_value=[json.dumps(dict(timing, model=model))]):
                    self.assertEqual(server.job_expectation(batch), 100)
                if model == 'seedream45-seq':
                    self.assertEqual(lookup['requested_outputs'], 8)  # requested, not returned count
                elif not server.is_video(server.MODELS[model]):
                    self.assertNotIn('requested_outputs', lookup)  # separate jobs do not multiply request time

    def test_median_of_the_latest_twenty_and_one_vote_per_job(self):
        lines = [run(took=500, at=i) for i in range(30)] + [run(took=40, at=100 + i) for i in range(20)]
        self.assertEqual(server.expected_seconds('m', {'refs': 0}, lines), 40)   # the old slow runs no longer count
        stuck = lines + [run(took=5000, at=200)]
        self.assertEqual(server.expected_seconds('m', {'refs': 0}, stuck), 40)   # one stuck job does not skew it
        sequential = [run(took=10, job='a'), run(took=10, job='a'), run(took=10, job='a'), run(took=70, job='b'), run(took=80, job='c')]
        self.assertEqual(server.expected_seconds('m', {'refs': 0}, sequential), 70)

    def test_running_job_carries_its_due_time(self):
        key = next(k for k, m in ws.MODELS.items() if not server.is_video(m) and m.get('kind') != '3d'
                   and not m.get('needs_image') and m.get('max_refs'))
        history = [run(model=key, took=40, refs=1, resolution='2k'), run(model=key, took=999, refs=1, resolution='1k')]
        TimingTests.run_one(self, key, dict(resolution='2k'), history=history)
        self.assertEqual(self.job['expect'], 40)
        job = dict(status='running', submitted=200.0, expect=40.0)
        self.assertEqual(server.job_due(job), 240.0)
        self.assertIsNone(server.job_due(dict(job, status='downloading')))
        self.assertIsNone(server.job_due(dict(job, expect=None)))

    def test_no_history_file_or_a_damaged_line_runs_the_job_without_a_countdown(self):
        batch = dict(params={'model': 'm', 'options': {}}, ref_urls=[])
        with patch.object(server, 'read_history_lines', return_value=['{not json']):
            self.assertIsNone(server.job_expectation(batch))
        with patch.object(server, 'read_history_lines', return_value=[]):
            self.assertIsNone(server.job_expectation(batch))


if __name__ == '__main__':
    unittest.main()
