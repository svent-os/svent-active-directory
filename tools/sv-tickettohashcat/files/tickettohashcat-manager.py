import argparse
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import urllib.request


ROOT = pathlib.Path('/opt/sv-tickettohashcat')
MANIFEST = pathlib.Path('/usr/share/svent/armory/tickettohashcat.json')
STATE = pathlib.Path('/var/lib/svent/sv-tickettohashcat/managed.json')


def safe_path(filename):
    if ROOT.is_symlink() or ROOT.parent.is_symlink():
        raise RuntimeError('Tool directory cannot be a symbolic link')
    path = pathlib.PurePosixPath(filename)
    if path.is_absolute() or '..' in path.parts or '\\' in filename or len(path.parts) != 1:
        raise RuntimeError('Invalid tool path: ' + filename)
    target = ROOT / path.name
    if not target.resolve().is_relative_to(ROOT.resolve()):
        raise RuntimeError('Tool path escapes its directory')
    return target


def valid(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_size > 0


def fetch(entry):
    if not entry['url'].startswith('https://'):
        raise RuntimeError('Downloads require HTTPS')
    request = urllib.request.Request(entry['url'], headers={'User-Agent': 'Svent-armory'})
    last_error = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                if not response.url.startswith('https://'):
                    raise RuntimeError('Insecure download redirect')
                payload = response.read()
            if not payload:
                raise RuntimeError('Empty download: ' + entry['filename'])
            return payload
        except (OSError, RuntimeError) as error:
            last_error = error
    raise RuntimeError('Download failed: ' + entry['filename'] + ': ' + str(last_error)) from last_error


def configure(entries):
    if os.geteuid() != 0:
        raise RuntimeError('Tool installation requires root')
    ROOT.mkdir(parents=True, exist_ok=True)
    for entry in entries:
        target = safe_path(entry['filename'])
        if valid(target):
            continue
        print('[+] Downloading ' + entry['category'] + '/' + entry['filename'], flush=True)
        payload = fetch(entry)
        with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as handle:
            temporary = pathlib.Path(handle.name)
            handle.write(payload)
        temporary.chmod(0o644)
        os.replace(temporary, target)
    check(entries)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    records = [{'path': str(safe_path(entry['filename'])),
                'sha256': hashlib.sha256(safe_path(entry['filename']).read_bytes()).hexdigest()} for entry in entries]
    temporary = STATE.with_suffix('.new')
    temporary.write_text(json.dumps(records, indent=2) + '\n')
    temporary.chmod(0o644)
    os.replace(temporary, STATE)
    print('[+] tickettohashcat installation completed successfully.')


def check(entries):
    failed = [entry['filename'] for entry in entries if not valid(safe_path(entry['filename']))]
    if failed:
        raise RuntimeError('Missing or invalid tool files: ' + ', '.join(failed))
    print('[+] tickettohashcat files are present and have valid basic formats.')


def main():
    parser = argparse.ArgumentParser(description='Manage the Svent tickettohashcat tool.')
    parser.add_argument('--configure', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--path', action='store_true')
    parser.add_argument('--list', action='store_true')
    args = parser.parse_args()
    entries = json.loads(MANIFEST.read_text())['resources']
    if args.configure:
        configure(entries)
    elif args.check:
        check(entries)
    elif args.path:
        print(ROOT)
    else:
        for entry in entries:
            print(str(safe_path(entry['filename'])))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print('[-] ' + str(error), file=sys.stderr)
        raise SystemExit(1)
