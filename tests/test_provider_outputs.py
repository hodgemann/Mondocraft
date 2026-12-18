"""Results a provider delivers itself (fetch_output) instead of as download URLs. No network.

Run: .venv/bin/python -m unittest discover -s tests -p test_provider_outputs.py
"""
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import server
from providers import wavespeed as ws


class ProviderOutputTests(unittest.TestCase):
    def run_job(self, outputs, **provider):
        """Run one image job against a mocked WaveSpeed whose poll returns `outputs`; returns the job."""
        key = next(k for k, m in ws.MODELS.items() if not server.is_video(m) and m.get('kind') != '3d'
                   and not m.get('needs_image'))
        with tempfile.TemporaryDirectory() as td, ExitStack() as stack:
            p = {'model': key, 'prompt': 'A chair', 'count': 1, 'refs': [], 'options': {}, 'format': 'png'}
            batch = dict(id='batch', params=p, ref_urls=[], model=key, prompt=p['prompt'], jobs=['job'], created=100.0)
            job = dict(id='job', batch='batch', index=0, files=[], request_id=None)
            for name, value in dict(BATCHES={'batch': batch}, JOBS={'job': job}, ALLOWED_FILES=set(), PROMPT_SUCCESSES={},
                                    IMAGE_PROMPT_USES={}, RECORDED_JOBS=set()).items():
                stack.enter_context(patch.object(server, name, value))
            stack.enter_context(patch.object(server, 'provider_access', return_value=('base', 'key')))
            stack.enter_context(patch.object(server, 'load_config', return_value={'download_dir': td}))
            self.http = stack.enter_context(patch.object(server, 'http', return_value=(200, b'downloaded')))
            stack.enter_context(patch.object(server, 'strip_c2pa', side_effect=lambda b: b))
            stack.enter_context(patch.object(server, 'remember_url'))
            stack.enter_context(patch.object(server, 'draft_of', return_value={}))
            stack.enter_context(patch.object(server, 'job_expectation', return_value=None))
            stack.enter_context(patch.object(server.time, 'sleep'))
            stack.enter_context(patch.object(server, '_record_history'))
            stack.enter_context(patch.object(ws, 'poll', return_value=('completed', list(outputs))))
            stack.enter_context(patch.object(ws, 'submit', return_value='rid'))
            for name, value in provider.items():
                stack.enter_context(patch.object(ws, name, value, create=True))
            server.run_job(job)
            job['bytes'] = [Path(f).read_bytes() for f in job['files']]
            job['names'] = [Path(f).name for f in job['files']]
        return job

    def test_download_urls_are_fetched_with_a_plain_get(self):
        job = self.run_job(['https://cdn.example/a.png'])
        self.assertEqual(job['status'], 'done', job.get('error'))
        self.assertEqual(job['bytes'], [b'downloaded'])
        self.http.assert_called_once_with('GET', 'https://cdn.example/a.png', timeout=300)

    def test_provider_fetch_output_delivers_each_result(self):
        fetch = Mock(side_effect=lambda http, base, url, key, timeout: (200, url.encode()))
        job = self.run_job(['inline:rid/0.webp', 'inline:rid/1.webp'], fetch_output=fetch)
        self.assertEqual(job['status'], 'done', job.get('error'))
        self.assertEqual(job['bytes'], [b'inline:rid/0.webp', b'inline:rid/1.webp'])
        self.assertTrue(all(name.endswith('.webp') for name in job['names']))   # the extension comes from the reference
        self.assertEqual([c.args[1:4] for c in fetch.call_args_list],
                         [('base', 'inline:rid/0.webp', 'key'), ('base', 'inline:rid/1.webp', 'key')])
        self.http.assert_not_called()
        self.assertEqual(job['downloaded'][0]['url'], 'inline:rid/0.webp')   # a retry finds the saved file

    def test_provider_fetch_output_failure_fails_the_job(self):
        job = self.run_job(['inline:rid/0.png'], fetch_output=Mock(return_value=(404, b'gone')))
        self.assertEqual(job['status'], 'failed')
        self.assertIn('download failed (HTTP 404)', job['error'])

    def test_a_result_the_provider_no_longer_holds_makes_retry_submit_again(self):
        from providers import ProviderError
        lost = Mock(side_effect=ProviderError('no longer held', resubmit=True))
        job = self.run_job(['inline:rid/0.png'], fetch_output=lost)
        self.assertEqual(job['status'], 'failed')
        self.assertFalse(job['resumable'])   # a retry submits a new request instead of waiting on the lost one
        job = self.run_job([], poll=Mock(side_effect=ProviderError('no longer held', resubmit=True)))
        self.assertEqual((job['status'], job['resumable']), ('failed', False))
        self.assertEqual(job['error'], 'no longer held')


if __name__ == '__main__':
    unittest.main()
