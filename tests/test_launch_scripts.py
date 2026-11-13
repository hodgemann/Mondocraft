"""start.sh and stop.sh end every path with a date and time stamp.

Run with python -m unittest discover -s tests -p test_launch_scripts.py.
Each case copies the scripts into a scratch folder with a fake server.py, so the
real program and its files are never started or touched.
"""
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
STAMP = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')

FAKE_SERVER = textwrap.dedent('''
    import sys
    from http.server import BaseHTTPRequestHandler, HTTPServer
    if "--fail" in open(__file__).read().split("#MODE:")[-1]:
        print("fake failure"); sys.exit(3)
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'{"done": true, "notes": []}' if self.path == "/api/upcoming" else b"[]"
            self.send_response(200); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    HTTPServer(("127.0.0.1", int(sys.argv[sys.argv.index("--port") + 1])), H).serve_forever()
''')


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class LaunchScriptTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for name in ('start.sh', 'stop.sh'):
            shutil.copy(ROOT / name, self.dir / name)
        self.port = free_port()
        self.env = {**os.environ, 'PORT': str(self.port)}

    def tearDown(self):
        pid = self.dir / 'mondocraft.pid'
        if pid.exists():
            try:
                os.kill(int(pid.read_text()), 15)
            except (OSError, ValueError):
                pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def server(self, mode):
        (self.dir / 'server.py').write_text(FAKE_SERVER + f'#MODE:{mode}\n')

    def run_script(self, name):
        r = subprocess.run(['bash', str(self.dir / name)], env=self.env,
                           capture_output=True, text=True, timeout=60)
        last = r.stdout.rstrip('\n').split('\n')[-1]
        self.assertRegex(last, STAMP, r.stdout + r.stderr)
        return r

    def test_stop_not_running(self):
        r = self.run_script('stop.sh')
        self.assertIn('is not running', r.stdout)

    def test_start_then_already_running_then_stop(self):
        self.server('ok')
        r = self.run_script('start.sh')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('mondocraft is running', r.stdout)
        r = self.run_script('start.sh')
        self.assertIn('already running', r.stdout)
        r = self.run_script('stop.sh')
        self.assertIn('mondocraft stopped.', r.stdout)

    def test_start_failure(self):
        self.server('--fail')
        r = self.run_script('start.sh')
        self.assertEqual(r.returncode, 1)
        self.assertIn('failed to start', r.stderr)


if __name__ == '__main__':
    unittest.main()
