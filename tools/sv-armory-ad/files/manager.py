import argparse
import hashlib
import io
import json
import os
import pathlib
import shutil
import sys
import tempfile
import urllib.request
import zipfile


ROOT = pathlib.Path('/usr/share/tools')
MANIFEST = pathlib.Path('/usr/share/svent/armory/ad.json')
LEGACY = pathlib.Path('/usr/share/armory/ad')
STATE = pathlib.Path('/var/lib/svent/armory-ad/managed.json')
OPT = pathlib.Path('/opt')
OPT_STATE = pathlib.Path('/var/lib/svent/armory-ad/opt-tools.json')


def safe_path(relative):
    if ROOT.is_symlink() or ROOT.parent.is_symlink():
        raise RuntimeError('Collection directories cannot be symbolic links')
    path = pathlib.PurePosixPath(relative)
    if path.is_absolute() or '..' in path.parts or '\\' in relative or not path.parts:
        raise RuntimeError('Invalid collection path: ' + relative)
    target = ROOT.joinpath(*path.parts)
    if not target.resolve().is_relative_to(ROOT.resolve()):
        raise RuntimeError('Collection path escapes its directory')
    return target


def expected_files(entry):
    if entry['type'] == 'zip':
        return [(entry['category'] + '/' + item['path'], item) for item in entry['members']]
    return [(entry['category'] + '/' + entry['filename'], entry)]


def valid(path, expected):
    if not path.is_file() or path.is_symlink():
        return False
    with path.open('rb') as stream:
        prefix = stream.read(2)
    if not prefix:
        return False
    return path.suffix.lower() not in ('.exe', '.dll', '.sys') or prefix == b'MZ'


def migrate():
    if LEGACY.is_symlink() or not LEGACY.is_dir() or LEGACY.parent.is_symlink():
        return
    if ROOT.is_symlink() or ROOT.parent.is_symlink():
        raise RuntimeError('Collection directories cannot be symbolic links')
    ROOT.mkdir(parents=True, exist_ok=True)
    for source in sorted(LEGACY.rglob('*')):
        if source.is_symlink() or not source.is_file():
            continue
        target = ROOT.joinpath(*source.relative_to(LEGACY).parts)
        if target.exists() or target.is_symlink():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
    for directory in sorted(LEGACY.rglob('*'), key=lambda value: len(value.parts), reverse=True):
        if directory.is_dir() and not directory.is_symlink():
            try:
                directory.rmdir()
            except OSError:
                pass
    try:
        LEGACY.rmdir()
    except OSError:
        return
    LEGACY.symlink_to(ROOT)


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
        raise RuntimeError('Collection installation requires root')
    ROOT.mkdir(parents=True, exist_ok=True)
    replacements = []
    with tempfile.TemporaryDirectory(prefix='.svent-armory-', dir=ROOT.parent) as directory:
        staging = pathlib.Path(directory)
        for entry in entries:
            files = expected_files(entry)
            if all(valid(safe_path(relative), metadata) for relative, metadata in files):
                continue
            if entry['type'] == 'bundled':
                raise RuntimeError('Bundled file is missing or corrupt; reinstall sv-armory-ad')
            print('[+] Downloading ' + entry['category'] + '/' + entry['filename'], flush=True)
            payload = fetch(entry)
            if entry['type'] == 'zip':
                with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                    for relative, metadata in files:
                        data = archive.read(metadata['path'])
                        save(staging, relative, data, metadata, replacements)
            else:
                save(staging, files[0][0], payload, files[0][1], replacements)
        for temporary, target in replacements:
            target.parent.mkdir(parents=True, exist_ok=True)
            safe_path(target.relative_to(ROOT).as_posix())
            os.replace(temporary, target)
    check(entries)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_suffix('.new')
    temporary.write_text(json.dumps([{'path': relative,
                                      'sha256': hashlib.sha256(safe_path(relative).read_bytes()).hexdigest()} for entry in entries
                                    if entry['type'] != 'bundled'
                                    for relative, metadata in expected_files(entry)], indent=2) + '\n')
    temporary.chmod(0o644)
    os.replace(temporary, STATE)
    print('[+] Armory installation completed successfully.')


def save(staging, relative, data, metadata, replacements):
    target = safe_path(relative)
    if not data:
        raise RuntimeError('Empty collection file: ' + relative)
    if target.suffix.lower() in ('.exe', '.dll', '.sys') and not data.startswith(b'MZ'):
        raise RuntimeError('Unexpected Windows binary format: ' + relative)
    temporary = staging / relative
    temporary.parent.mkdir(parents=True, exist_ok=True)
    temporary.write_bytes(data)
    temporary.chmod(0o644)
    replacements.append((temporary, target))


def check(entries):
    failed = [relative for entry in entries for relative, metadata in expected_files(entry)
              if not valid(safe_path(relative), metadata)]
    if failed:
        raise RuntimeError('Missing or invalid collection files: ' + ', '.join(failed))
    print('[+] Collection files are present and have valid basic formats.')


def opt_path(tool):
    if OPT.is_symlink():
        raise RuntimeError('Opt directory cannot be a symbolic link')
    name = pathlib.PurePosixPath(tool['name'])
    filename = pathlib.PurePosixPath(tool['filename'])
    if len(name.parts) != 1 or len(filename.parts) != 1:
        raise RuntimeError('Invalid opt tool path: ' + tool['name'] + '/' + tool['filename'])
    return OPT / tool['name'] / tool['filename']


def valid_opt_tool(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_size > 0


def configure_opt_tools(opt_tools):
    if os.geteuid() != 0:
        raise RuntimeError('Collection installation requires root')
    records = []
    for tool in opt_tools:
        target = opt_path(tool)
        if not valid_opt_tool(target):
            print('[+] Downloading ' + tool['name'] + '/' + tool['filename'], flush=True)
            payload = fetch(tool)
            if not payload:
                raise RuntimeError('Empty download: ' + tool['filename'])
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + '.new')
            temporary.write_bytes(payload)
            temporary.chmod(0o644)
            os.replace(temporary, target)
        records.append({'path': str(target), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()})
    OPT_STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = OPT_STATE.with_suffix('.new')
    temporary.write_text(json.dumps(records, indent=2) + '\n')
    temporary.chmod(0o644)
    os.replace(temporary, OPT_STATE)
    print('[+] Opt tools are present and have valid basic formats.')


def check_opt_tools(opt_tools):
    failed = [tool['filename'] for tool in opt_tools if not valid_opt_tool(opt_path(tool))]
    if failed:
        raise RuntimeError('Missing or invalid opt tool files: ' + ', '.join(failed))
    print('[+] Opt tools are present and have valid basic formats.')


def main():
    parser = argparse.ArgumentParser(description='Manage the Svent Windows and Linux assessment collection.')
    parser.add_argument('--configure', action='store_true')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--path', action='store_true')
    parser.add_argument('--list', action='store_true')
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text())
    entries = manifest['resources']
    opt_tools = manifest.get('opt_tools', [])
    if args.configure:
        if os.geteuid() == 0:
            migrate()
        configure(entries)
        configure_opt_tools(opt_tools)
    elif args.check:
        check(entries)
        check_opt_tools(opt_tools)
    elif args.path:
        print(ROOT)
    else:
        for entry in entries:
            for relative, metadata in expected_files(entry):
                print(str(safe_path(relative)))
        for tool in opt_tools:
            print(str(opt_path(tool)))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError, zipfile.BadZipFile) as error:
        print('[-] ' + str(error), file=sys.stderr)
        raise SystemExit(1)
