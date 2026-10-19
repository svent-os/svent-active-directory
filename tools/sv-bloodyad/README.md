# BloodyAD packaging

`sv-bloodyad` 0.1.2 retains BloodyAD 2.5.5 and repairs invalid backslash escapes
in the private badldap dependency's `wintypes/winerror.py` message table. The
reported domain/user placeholders contain a literal backslash that must be
escaped in Python source. The repair preserves the resulting message strings.

The package does not hide runtime warnings, change authentication, alter AD
operations, modify system Python packages or adjust OpenSSL. The patch runs
after dependencies are installed into the private build environment and before
that environment is packaged under `/opt/sv-bloodyad`.

The build compares syntax trees before and after repair, rejects changes that
alter program semantics, and compiles the source in a fresh Python process with
SyntaxWarning treated as an error. The temporary warning filter applies only
to parsing the old source for comparison. Already corrected sources remain
unchanged. Other unexpected syntax warnings fail the check instead of being
silently suppressed.

## Build and verify

Build on Debian 13, amd64, using Python 3.13:

```bash
python3 -m unittest discover -s tests -v
dpkg-checkbuilddeps
dpkg-buildpackage -b -us -uc
```

Use `svent-bin/SVENT-MAINTENANCE.md` for full repository recovery, backup,
single-package import and publication. Rebuild only this changed package; the
AD metapackage dependencies are unchanged. Preserve the tested artifact and
never overwrite an already published package version with different bytes.

After installing the update, check the private dependency without connecting
to an AD server or making changes:

```bash
/opt/sv-bloodyad/bin/python -I -W error::SyntaxWarning - <<'PY'
from pathlib import Path
import sysconfig
path = Path(sysconfig.get_paths()['purelib']) / 'badldap/wintypes/winerror.py'
compile(path.read_text(encoding='utf-8'), str(path), 'exec')
print('badldap source: OK')
PY
bloodyAD --help
/opt/sv-bloodyad/bin/python -I -m pip check
```

Help and source validation do not prove that a particular AD operation
succeeded. Inspect the operation's own result separately. An escape warning
alone is not evidence that an operation failed.
