# NetExec packaging

`sv-netexec` 0.1.2 retains NetExec 1.5.1 at commit `306bf295dcc1` and the
existing Impacket revision. It repairs invalid Masky 0.2.1 string escapes in
the private build environment. It does not disable runtime warnings or change
credential parsing, authentication, network timeouts or protocol behavior.

The repair doubles invalid backslashes in the affected Masky source files,
compares syntax trees to ensure equivalent program semantics, and compiles
the repaired files with SyntaxWarning treated as an error. Changes that alter
raw string semantics fail the build instead of being applied silently.

The temporary warning filter is used only to parse the original defective
source for comparison. Runtime warnings remain enabled. The corrected files
are included in the rebuilt private environment under `/opt/sv-netexec`.

Build and test on Debian 13 with Python 3.13:

```bash
python3 -m unittest discover -s tests -v
dpkg-checkbuilddeps
dpkg-buildpackage -b -us -uc
```

Use `svent-bin/SVENT-MAINTENANCE.md` for package promotion. This update does not
require rebuilding the AD metapackage. Preserve tested artifacts and use a new
Debian version for subsequent changes. Do not upgrade the installed private
environment with pip as a distribution maintenance procedure.

The reported connection timeouts and historical malformed authentication
string are separate unresolved diagnostics. This version does not claim to fix
them. A domain-qualified login and the KeePass discovery module have already
worked in the reported installation, despite Masky's original warnings.
