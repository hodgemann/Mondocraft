"""Run with python -m unittest discover -s tests -p test_windows_launcher.py.
Runtime PowerShell cases live in tools/test_windows_launcher.ps1 for Windows 5.1.
"""
import json
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class WindowsLauncherTests(unittest.TestCase):
    def test_interpreter_selection_with_mock_processes(self):
        result = subprocess.run(['node', '-e', r'''
const assert = require('assert');
const { findPython } = require('./tools/python_runtime');
const calls = [];
const probe = (file, args, opts) => {
  calls.push([file, args]);
  assert.equal(opts.timeout, 5000);
  return {status: 0, stdout: file === 'python3' ? 'MONDOCRAFT_PYTHON_OK\n' : 'Store alias'};
};
assert.equal(findPython('C:/folder with spaces', 'win32', probe).file, 'python3');
assert(calls[0][0].includes('folder with spaces'));
assert.deepEqual(calls[1][1].slice(0,1), ['-3']);
const venv = findPython('/space path', 'win32', () => ({status:0, stdout:'MONDOCRAFT_PYTHON_OK'}));
assert(venv.file.includes('.venv'));
const py = findPython('/x', 'win32', file => ({status:0, stdout:file === 'py' ? 'MONDOCRAFT_PYTHON_OK' : 'OLD'}));
assert.deepEqual(py, {file:'py', args:['-3']});
assert.throws(() => findPython('/x', 'win32', () => ({status:0, stdout:'OLD'})));
'''], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_powershell_contracts(self):
        start = (ROOT / 'start.ps1').read_text()
        shared = (ROOT / 'tools/windows_launcher.ps1').read_text()
        stop = (ROOT / 'stop.ps1').read_text()
        for name in ('PYTHONUTF8', 'PYTHONIOENCODING', 'mondocraft.err.log', 'mondocraft.log', '-WorkingDirectory $PSScriptRoot'):
            self.assertIn(name, start)
        self.assertIn('Test-MondocraftOwner $record $PSScriptRoot', stop)
        self.assertIn('$process.Handle', shared)
        self.assertIn('$process.StartTime', shared)
        self.assertIn('/api/upcoming', shared)
        self.assertNotIn('Invoke-WebRequest', shared)
        self.assertNotIn('Stop-Process', shared)


if __name__ == '__main__':
    unittest.main()
