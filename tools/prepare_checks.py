#!/usr/bin/env python3
"""Prepare isolated checks without copying personal catalogs, history or API keys.

Usage: python3 tools/prepare_checks.py prepare /tmp/mondocraft-checks
       python3 tools/prepare_checks.py verify /tmp/mondocraft-checks
Run checks inside the copy. Backups and a private-file manifest stay beside it.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ('prompts.json', 'remix_rejections.json', 'prompt_rejections.json',
           'history.jsonl', 'config.json')
PRIVATE_FOLDERS = ('secrets', 'workspaces', 'downloads', 'dev', '.venv')


def stamp(path):
    return [path.stat().st_mtime_ns, path.stat().st_size] if path.is_file() else None


def manifest_path(dest):
    return dest.with_name(dest.name + '-private-manifest.json')


def neutral_catalog():
    """Small, deterministic examples for fresh clones; these never call a provider."""
    subjects = (
        'A red fox sleeps under an oak tree beside a frozen river',
        'A grey owl watches fishing boats from a broken mast',
        'Two roofers replace a cracked tile beside a television aerial',
        'A school caretaker sorts lost gloves on a folding table',
        'An elderly sailor paints a striped lighthouse beside the sea',
        'Three swimmers wait beside the lane ropes at an indoor pool',
        'A groundskeeper pulls a roller across a muddy cricket pitch',
        'A librarian finds a hidden door behind the returned books',
        'A baker carries a tray of bread through an empty market',
        'A violinist repairs a wooden chair in a railway station',
        'A gardener arranges clay pots along a stone wall',
        'A cyclist fixes a loose wheel outside a village shop',
    )
    return [dict(id=f'example-{i:02d}', text=subject + ', in a soft watercolor style '
                 'with warm practical lighting, no text, no words.',
                 model='openai/gpt-image-2', kind='image', t2i=True,
                 created=1700000000 + i, last_used=1700000000 + i)
            for i, subject in enumerate(subjects)]


def prepare(dest, root=ROOT):
    root, dest = root.resolve(), dest.resolve()
    backup = dest.with_name(dest.name + '-backup')
    manifest = manifest_path(dest)
    if dest == root or root in dest.parents or dest in root.parents:
        raise ValueError('Choose a new destination outside the source folder.')
    if any(p.exists() for p in (dest, backup, manifest)):
        raise ValueError('Destination, backup and manifest must not already exist.')
    names = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode().split('\0')
    # Back up private bytes without parsing or displaying their contents.
    backup.mkdir(parents=True, mode=0o700)
    spaces = root / 'workspaces'
    folders = [root, *(p for p in spaces.iterdir() if p.is_dir())] if spaces.is_dir() else [root]
    stats = {}
    for folder in folders:
        for name in PRIVATE:
            source = folder / name
            stats[str(source)] = stamp(source)
            if source.is_file():
                target = backup / source.relative_to(root)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                if stamp(source) != stats[str(source)]:
                    raise ValueError('A private file changed while being backed up; prepare again.')
    manifest.write_text(json.dumps(stats, indent=2), encoding='utf-8')
    manifest.chmod(0o600)
    dest.mkdir()
    for name in filter(None, names):
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Unsafe tracked path.')
        source = root / relative
        link = source.readlink() if source.is_symlink() else None
        if link is not None and (link.is_absolute() or not source.resolve().is_relative_to(root)):
            raise ValueError(f'Tracked symlink leaves the source folder: {name}')
        if relative.name in PRIVATE or relative.parts[0] in PRIVATE_FOLDERS:
            raise ValueError(f'Private data must not be tracked: {name}')
        if link is not None:   # recreated as a link, so it points at the copy's own files
            private = source.resolve().relative_to(root)
            if private.name in PRIVATE or private.parts[:1] and private.parts[0] in PRIVATE_FOLDERS:
                raise ValueError(f'Private data must not be tracked: {name}')
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.symlink_to(link)
        elif source.is_file():
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    if (root / '.venv').exists():
        (dest / '.venv').symlink_to(root / '.venv', target_is_directory=True)
    neutral = root / 'workspaces/test/prompts.json'
    test_catalog = dest / 'workspaces/test/prompts.json'
    test_catalog.parent.mkdir(parents=True)
    if neutral.is_file():
        shutil.copy2(neutral, test_catalog)
    else:
        test_catalog.write_text(json.dumps(neutral_catalog(), indent=1) + '\n', encoding='utf-8')
    shutil.copy2(test_catalog, dest / 'prompts.json')
    (dest / 'model_updates.json').write_text('{"known": [], "pending": []}\n', encoding='utf-8')
    print(f'Isolated source ready: {dest}; private backup: {backup}')


def verify(dest):
    stats = json.loads(manifest_path(dest.resolve()).read_text(encoding='utf-8'))
    changed = [name for name, before in stats.items() if stamp(Path(name)) != before]
    if changed:
        raise ValueError('Private file modification times or sizes changed: ' + ', '.join(changed))
    print(f'Private file modification times and sizes unchanged ({len(stats)} checked).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'verify'))
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        (prepare if args.action == 'prepare' else verify)(args.destination)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
