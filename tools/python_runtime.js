// Validated Python selection for ui_check.js. Windows Store aliases must pass the probe.
const path = require('path');
const { spawnSync } = require('child_process');
function findPython(root, platform = process.platform, probe = spawnSync) {
  const candidates = platform === 'win32'
    ? [[path.join(root, '.venv', 'Scripts', 'python.exe')], ['py', '-3'], ['python'], ['python3']]
    : [[path.join(root, '.venv', 'bin', 'python3')], ['python3']];
  for (const [file, ...args] of candidates) {
    const result = probe(file, [...args, '-c', 'import sys; print("MONDOCRAFT_PYTHON_OK" if sys.version_info >= (3,10) else "OLD")'],
      { encoding: 'utf8', timeout: 5000, windowsHide: true });
    if (!result.error && result.status === 0 && result.stdout.trim() === 'MONDOCRAFT_PYTHON_OK') return { file, args };
  }
  throw new Error('Python 3.10 or newer was not found. Install the README dependencies.');
}
module.exports = { findPython };
