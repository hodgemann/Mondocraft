"""Windows launcher helpers, also exercised with mocks in tests/test_windows_package.py."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser


def port_number(value):
    port = int(value)
    if not 1 <= port <= 65535:
        raise ValueError('The port must be between 1 and 65535.')
    return port


def configured_port(root, override=None):
    if override is not None:
        return port_number(override)
    if os.environ.get('PORT'):
        return port_number(os.environ['PORT'])
    try:
        cfg = json.loads((root / 'config.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        cfg = {}
    return port_number(cfg.get('listen_port', 8765))


def ready(port):
    """Identify Mondocraft without loading private prompts or following a proxy/redirect."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        with opener.open(f'http://127.0.0.1:{port}/api/batches', timeout=1) as response:
            return (response.status == 200 and
                    response.headers.get('Server', '').startswith('mondocraft ')
                    and isinstance(json.loads(response.read(1024 * 1024)), list))
    except (OSError, ValueError, urllib.error.URLError):
        return False


def occupied(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=.5):
            return True
    except OSError:
        return False


class InstanceLock:
    """A per-installation named mutex; handle ownership ends when the console closes."""
    def __init__(self, root):
        import ctypes
        from ctypes import wintypes
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        self.api.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.api.CreateMutexW.restype = wintypes.HANDLE
        self.api.CloseHandle.argtypes = [wintypes.HANDLE]
        self.name = 'Local\\Mondocraft-' + hashlib.sha256(str(root).lower().encode()).hexdigest()[:24]
        self.handle = self.api.CreateMutexW(None, False, self.name)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.existing = ctypes.get_last_error() == 183
        self.running_handle = self.api.CreateMutexW(None, False, 'MondocraftRunning')
        if not self.running_handle:
            self.api.CloseHandle(self.handle)
            raise ctypes.WinError(ctypes.get_last_error())

    def close(self):
        self.api.CloseHandle(self.running_handle)
        self.api.CloseHandle(self.handle)


def wait_and_open(port, stop, timeout=60):
    deadline = time.monotonic() + timeout
    while not stop.is_set() and time.monotonic() < deadline:
        if ready(port):
            webbrowser.open(f'http://127.0.0.1:{port}')
            return True
        stop.wait(.25)
    return False


def launch(root, port, run_server, lock_factory=InstanceLock):
    lock = lock_factory(root)
    try:
        if ready(port):
            webbrowser.open(f'http://127.0.0.1:{port}')
            return 0
        if lock.existing:
            if wait_and_open(port, threading.Event()):
                return 0
            raise RuntimeError('Mondocraft is already starting. Check its console window.')
        if occupied(port):
            raise RuntimeError(f'Port {port} is in use by another program. Start Mondocraft with --port NUMBER.')
        stop = threading.Event()
        browser = threading.Thread(target=wait_and_open, args=(port, stop), daemon=True)
        browser.start()
        try:
            print('Close this console window to quit Mondocraft.', flush=True)
            run_server(port)
        finally:
            stop.set()
            browser.join(timeout=2)
        return 0
    finally:
        lock.close()


def self_check(root):
    """Offline package inspection: no server, user files, provider calls or generations."""
    import concurrent.futures
    import subprocess
    import prompt_nlp
    import prompt_remix
    import server
    from cryptography.fernet import Fernet
    assert server.RESOURCES == root
    if getattr(sys, 'frozen', False):
        assert server.APP == Path(sys.executable).resolve().parent
        assert server.CONFIG == server.APP / 'config.json'
        assert server.PROMPTS == server.APP / 'prompts.json'
        assert server.APP != root
    cipher = Fernet(Fernet.generate_key())
    assert cipher.decrypt(cipher.encrypt(b'package check')) == b'package check'
    assert len(server.PROVIDERS) == 4
    assert len(prompt_nlp.styles()) == 11
    assert prompt_nlp.nlp()('A carpenter repairs a wooden gate.').has_annotation('DEP')
    # Exercise an actual frozen spawn worker using a harmless built-in function.
    with concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=__import__('multiprocessing').get_context('spawn')) as pool:
        assert pool.submit(pow, 2, 3).result(timeout=60) == 8
    for name in ('ffmpeg', 'ffprobe'):
        subprocess.run([str(root / 'bin' / (name + '.exe')), '-version'], check=True, capture_output=True)
    for name in ('index.html', 'ui_core.js', 'themes.js', 'themes.css', 'tooltips.js',
                 'viewer3d.html', 'favicon.ico', 'VERSION', 'providers/video_catalog.json',
                 'providers/meshy_catalog.json', 'providers/wavespeed_3d_catalog.json',
                 'providers/venice_catalog.json', 'locales/de.json', 'docs/setup.md'):
        assert (root / name).is_file(), name
    print(json.dumps({'version': server.app_version(), 'providers': sorted(server.PROVIDERS),
                      'remix_styles': prompt_nlp.styles(), 'spawn': True, 'video_frame_tools': True}))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='Mondocraft')
    parser.add_argument('--port', type=port_number)
    parser.add_argument('--mcp', action='store_true', help='Run the existing MCP stdio service')
    parser.add_argument('--self-check', action='store_true', help='Inspect packaged runtime without starting the app')
    args = parser.parse_args(argv)
    root = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
    os.environ['PATH'] = str(Path(getattr(sys, '_MEIPASS', root)) / 'bin') + os.pathsep + os.environ.get('PATH', '')
    os.chdir(root)
    try:
        if args.self_check:
            return self_check(Path(getattr(sys, '_MEIPASS', root)))
        if args.mcp:
            import mcp_server
            lock = InstanceLock(root)
            try:
                mcp_server.main()
            finally:
                lock.close()
            return 0
        port = configured_port(root, args.port)
        def run_server(selected_port):
            import server
            sys.argv = [sys.argv[0], '--port', str(selected_port)]
            server.main()
        return launch(root, port, run_server)
    except (OSError, ValueError, RuntimeError) as error:
        print(f'Mondocraft could not start: {error}', file=sys.stderr, flush=True)
        return 1
