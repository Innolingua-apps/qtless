# Third-party notices

`web/vendor/codemirror/cm.js` is built with `--legal-comments=none`, so the licence comments of
the packages bundled into it are not in the file. This notice carries them.

## Bundled into `codemirror/cm.js`

- @codemirror/autocomplete 6.20.3 (MIT)
- @codemirror/commands 6.11.1 (MIT)
- @codemirror/language 6.12.4 (MIT)
- @codemirror/lint 6.9.7 (MIT)
- @codemirror/search 6.7.2 (MIT)
- @codemirror/state 6.7.6 (MIT)
- @codemirror/view 6.43.13 (MIT)
- @lezer/common 1.5.3 (MIT)
- @lezer/highlight 1.2.5 (MIT)
- @lezer/lr 1.4.11 (MIT)
- @marijn/find-cluster-break 1.0.4 (MIT)
- codemirror 6.0.2 (MIT)
- crelt 1.0.7 (MIT)
- style-mod 4.1.4 (MIT)
- w3c-keyname 2.2.8 (MIT)

All of these are MIT licensed. The copyright lines, copied from each package's installed
`LICENSE` (the lock-file versions above):

| Package | Copyright |
| --- | --- |
| `codemirror`, `@codemirror/*` | Copyright (C) 2018-2021 by Marijn Haverbeke and others |
| `@lezer/common`, `@lezer/highlight`, `@lezer/lr` | Copyright (C) 2018 by Marijn Haverbeke and others |
| `style-mod` | Copyright (C) 2018 by Marijn Haverbeke and others |
| `w3c-keyname` | Copyright (C) 2016 by Marijn Haverbeke and others |
| `crelt` | Copyright (C) 2020 by Marijn Haverbeke |
| `@marijn/find-cluster-break` | Copyright (C) 2024 by Marijn Haverbeke |

CodeMirror's own LICENSE sits beside the bundle (`codemirror/LICENSE`).

## Build tools (not shipped)

These appear in `scripts/codemirror/package-lock.json` and run only at build time; nothing
from them is in `cm.js`.

- @esbuild/aix-ppc64 0.28.2 (MIT)
- @esbuild/android-arm 0.28.2 (MIT)
- @esbuild/android-arm64 0.28.2 (MIT)
- @esbuild/android-x64 0.28.2 (MIT)
- @esbuild/darwin-arm64 0.28.2 (MIT)
- @esbuild/darwin-x64 0.28.2 (MIT)
- @esbuild/freebsd-arm64 0.28.2 (MIT)
- @esbuild/freebsd-x64 0.28.2 (MIT)
- @esbuild/linux-arm 0.28.2 (MIT)
- @esbuild/linux-arm64 0.28.2 (MIT)
- @esbuild/linux-ia32 0.28.2 (MIT)
- @esbuild/linux-loong64 0.28.2 (MIT)
- @esbuild/linux-mips64el 0.28.2 (MIT)
- @esbuild/linux-ppc64 0.28.2 (MIT)
- @esbuild/linux-riscv64 0.28.2 (MIT)
- @esbuild/linux-s390x 0.28.2 (MIT)
- @esbuild/linux-x64 0.28.2 (MIT)
- @esbuild/netbsd-arm64 0.28.2 (MIT)
- @esbuild/netbsd-x64 0.28.2 (MIT)
- @esbuild/openbsd-arm64 0.28.2 (MIT)
- @esbuild/openbsd-x64 0.28.2 (MIT)
- @esbuild/openharmony-arm64 0.28.2 (MIT)
- @esbuild/sunos-x64 0.28.2 (MIT)
- @esbuild/win32-arm64 0.28.2 (MIT)
- @esbuild/win32-ia32 0.28.2 (MIT)
- @esbuild/win32-x64 0.28.2 (MIT)
- esbuild 0.28.2 (MIT)

## MIT licence text

Permission is hereby granted, free of charge, to any person obtaining a copy of this software
and associated documentation files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use, copy, modify, merge, publish,
distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or
substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING
BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## KaTeX and its fonts

`katex/` (KaTeX 0.18.9, MIT, Copyright (c) 2013-2020 Khan Academy and other contributors) ships
its fonts (`katex/fonts/*.woff2`) under the same licence; see `katex/LICENSE`.

## highlight.js

`highlight/` (11.12.0, BSD-3-Clause) keeps its licence in `highlight/LICENSE`.

## Regenerating

The package list is generated from `scripts/codemirror/package-lock.json`. After
`scripts/build_codemirror.sh` (which runs npm and may change the lock file), update the lists
above to match the lock; `tests/test_vendor_notices.py` fails when they differ.
