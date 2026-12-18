# Third-Party Notices

This project is licensed under the MIT License (see `LICENSE`). It uses or
bundles the following third-party components. Each component remains under
its own license; the MIT license of this project does not override them.

## Bundled data (in this repository)

| Component | Files | License | Source |
|---|---|---|---|
| CSL styles — IEEE | `assets/csl/ieee.csl` | CC BY-SA 3.0 | <https://github.com/citation-style-language/styles> |
| CSL styles — GB/T 7714-2015 (numeric) | `assets/csl/gb-7714-2015-numeric.csl` | CC BY-SA 3.0 | <https://github.com/citation-style-language/styles> |

The two CSL files are unmodified copies of the upstream files (the GB/T 7714
file is renamed locally; `build.bat` downloads it from the upstream filename
`china-national-standard-gb-t-7714-2015-numeric.csl`). The CC BY-SA 3.0
attribution and share-alike terms apply to these files. See
<https://creativecommons.org/licenses/by-sa/3.0/>.

## Downloaded at build time (not stored in this repository)

`build.bat` / `_fetch_deps.ps1` download the following tools into `bin/`
(which is ignored by git) and the built `dist/` package embeds them:

| Component | License | Source |
|---|---|---|
| Typst | Apache License 2.0 | <https://github.com/typst/typst> |
| Pandoc | GPL-2.0-or-later | <https://github.com/jgm/pandoc> |

If you distribute the built executable, you are responsible for complying
with these licenses (for example, providing the Apache-2.0 NOTICE and the
corresponding source for GPL components).

## Python dependencies

Installed via `requirements.txt` (see each package for its full license text):

| Package | License |
|---|---|
| pywebview | BSD-3-Clause |
| PyYAML | MIT |
| pystray | LGPL-3.0 |
| Pillow | HPND (PIL Software License) |
| PyInstaller (build tool) | GPL-2.0-or-later with a special exception |

## Optional dependency (not installed or bundled by default)

| Package | License |
|---|---|
| PyMuPDF (`fitz`) | AGPL-3.0 (or commercial license from Artifex) |

PyMuPDF is intentionally kept in `requirements-optional.txt` and excluded
from the default build (`build.bat` / `_build_exe.ps1` add
`--exclude-module fitz` unless `WITH_PYMUPDF=1` is set). Installing or
bundling it triggers AGPL-3.0 obligations; review them before redistribution.
