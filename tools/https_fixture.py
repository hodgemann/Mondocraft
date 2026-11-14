#!/usr/bin/env python3
"""Synthetic HTTPS browser fixture, only inside tools/prepare_checks.py copies.

Called by `node tools/ui_check.js --https`; never edits host trust or firewall.
prepare PORT writes synthetic identity/config; serve PORT runs the real app, with
stdin `renew` forcing a due leaf and normal reconciliation. Output is JSON.
"""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import lan_tls
import server
from cryptography.hazmat.primitives import serialization


def main():
    if not ROOT.with_name(ROOT.name + '-private-manifest.json').is_file() or not str(ROOT).startswith('/tmp/'):
        raise SystemExit('HTTPS fixtures require a prepared isolated /tmp copy.')
    mode, port = sys.argv[1], int(sys.argv[2])
    server.lan_address = lambda: '192.0.2.10'
    server.windows_setup_state = lambda *a, **k: None
    if mode == 'prepare':
        aged = lan_tls.create({'127.0.0.1', '192.0.2.10'}, datetime.now(timezone.utc) - timedelta(days=70))
        server._write_private(server._secrets_dir() / lan_tls.IDENTITY, aged.encode())
        identity = lan_tls.prepare(server._secrets_dir(), {'127.0.0.1', '192.0.2.10'})
        config = server.load_config()
        config.update(lan_access=True, lan_https_port=port, lan_devices=[], lan_https_migrated=True)
        server.save_config(config)
        spki = identity.ca.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        print(json.dumps({'spki': base64.b64encode(hashlib.sha256(spki).digest()).decode()}))
    elif mode == 'serve':
        def commands():
            for line in sys.stdin:
                if line.strip() == 'renew':
                    with server._tls_lock:
                        old = lan_tls.read(server._secrets_dir())
                        due = old.renew({'127.0.0.1', '192.0.2.10'}, datetime.now(timezone.utc) - timedelta(days=70))
                        server._write_private(server._secrets_dir() / lan_tls.IDENTITY, due.encode())
                        server.refresh_lan(force=True)
                        print(json.dumps({'renewed': server.LISTENER['identity'].leaf.serial_number != old.leaf.serial_number,
                                          'error': server.LISTENER['error']}), flush=True)
        threading.Thread(target=commands, daemon=True).start()
        sys.argv = ['server.py', '--port', str(port)]
        server.main()
    else:
        raise SystemExit('Unknown fixture command.')


if __name__ == '__main__':
    main()
