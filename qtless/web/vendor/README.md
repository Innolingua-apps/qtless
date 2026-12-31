# Vendored libraries

Served by the stdlib server so the chat renders math and code offline. Copied unmodified
from the npm packages below; each directory keeps its licence.

| Directory | Package | Version | Licence | Files |
|---|---|---|---|---|
| `katex/` | `katex` | 0.18.9 | MIT | `dist/katex.min.js`, `dist/katex.min.css`, `dist/fonts/*.woff2` |
| `highlight/` | `@highlightjs/cdn-assets` | 11.12.0 | BSD-3-Clause | `highlight.min.js` (the common languages) |
| `codemirror/` | `codemirror` 6.0.2 with `@codemirror/view` 6.43.13, `state` 6.7.6, `language` 6.12.4, `commands` 6.11.1, `search` 6.7.2, `lint` 6.9.7, `autocomplete` 6.20.3 | see `scripts/codemirror/package-lock.json` | MIT | `cm.js`: one minified ES module built by `scripts/build_codemirror.sh` (esbuild); exports in `scripts/codemirror/entry.js` |
| `lucide/` | `lucide-static` | 0.469.0 | ISC | `LICENSE` only; the icons are path data in `web/ide/icons.js`, written by `scripts/vendor_icons.py` (add a name to `NAMES` and rerun) |

Licence texts for the bundled CodeMirror packages and KaTeX's fonts: `THIRD_PARTY_NOTICES.md`.

To update: `npm pack <package>@<version>`, copy the same files, and change the versions here.

CodeMirror is the exception: it is bundled, not copied. Change the versions in
`scripts/codemirror/package.json`, delete its `package-lock.json`, run `scripts/build_codemirror.sh`,
and rerun `bench/codemirror_check.js`. Keep `cm.js` under 400 kB (it is 399.6 kB, 129 kB gzipped; adding a package means removing one).
