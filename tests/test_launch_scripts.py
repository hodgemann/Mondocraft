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
import sys
import textwrap
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STAMP = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')

FAKE_SERVER = textwrap.dedent('''
    import sys, time
    from http.server import BaseHTTPRequestHandler, HTTPServer
    mode = open(__file__).read().split("#MODE:")[-1]
    if "--fail" in mode:
        print("fake failure"); sys.exit(3)
    if "--slow" in mode:   # a long history load before the port opens
        time.sleep(12)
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

    def port_free(self):
        """The port can be bound again, as the real server binds it (SO_REUSEADDR: curl's closed connections linger)."""
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(('127.0.0.1', self.port))
                return True
            except OSError:
                return False

    def orphan(self):
        """A server started without the scripts, as one an earlier start gave up on: no pid file."""
        p = subprocess.Popen([sys.executable, 'server.py', '--port', str(self.port)], cwd=self.dir,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.wait()))
        for _ in range(100):
            if not self.port_free():
                return p
            time.sleep(0.1)
        self.fail('the orphan server did not open its port')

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
        self.assertTrue(self.port_free(), 'stop.sh returned before the server freed its port')

    @unittest.skipUnless(shutil.which('lsof') or shutil.which('fuser'), 'needs lsof or fuser')
    def test_start_adopts_a_running_server_without_pid_file(self):
        self.server('ok')
        p = self.orphan()
        r = self.run_script('start.sh')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f'already running (pid {p.pid})', r.stdout)
        self.assertEqual((self.dir / 'mondocraft.pid').read_text().strip(), str(p.pid))
        self.assertIsNone(p.poll(), 'start.sh stopped the running server')

    @unittest.skipUnless(shutil.which('lsof') or shutil.which('fuser'), 'needs lsof or fuser')
    def test_stop_finds_a_server_without_pid_file(self):
        self.server('ok')
        p = self.orphan()
        r = self.run_script('stop.sh')
        self.assertIn('mondocraft stopped.', r.stdout)
        self.assertIsNotNone(p.poll())
        self.assertTrue(self.port_free())

    def test_slow_start_is_waited_for(self):
        self.server('--slow')
        r = self.run_script('start.sh')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('loading its history', r.stdout)
        self.assertIn('mondocraft is running', r.stdout)
        self.assertNotIn('failed to start', r.stderr)

    def test_start_failure(self):
        self.server('--fail')
        r = self.run_script('start.sh')
        self.assertEqual(r.returncode, 1)
        self.assertIn('failed to start', r.stderr)


if __name__ == '__main__':
    unittest.main()
