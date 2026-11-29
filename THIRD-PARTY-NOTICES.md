# Third-Party Notices

Seas Disk Track is distributed under the **GNU General Public License v2.0 or
later** (see `LICENSE`), matching the rest of the Seas tools family. The
application's only runtime dependency is PySide6, which is LGPL-3.0: linking
it dynamically is compatible with the GPL family, and distributing under
GPL-3.0-or-later (an allowed option of "or later") satisfies the LGPL terms.

The portable Windows release bundles the components below. Their licences are
reproduced or referenced here to satisfy their distribution terms.

## Linked into the application

| Component | Version | Licence | Project |
| --- | --- | --- | --- |
| PySide6 (Qt for Python) | 6.6+ | LGPL-3.0 | https://doc.qt.io/qtforpython/ |
| Python | 3.11+ | PSF-2.0 | https://www.python.org/ |

`PySide6` is imported into the same process as this application. Its licence
texts are shipped inside the release folder under `_internal/*.dist-info/`.

## Runtime dependencies on Qt

The graphical interface uses Qt via the PySide6 bindings. Qt is distributed
under the LGPL-3.0 (and, optionally, a commercial licence); the application
links it dynamically, so the LGPL's relinking provisions are satisfied.

## Licence texts

Full texts for the permissively licensed components are included in the
release's `_internal/` folder alongside each package's metadata. If any text is
missing from your copy, request it via
https://github.com/seas-tools/seas-disk-track/issues and it will be provided.
