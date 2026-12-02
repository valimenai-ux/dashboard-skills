# Vendored chart library

- Library: plotly.js, basic partial bundle (trace types: scatter, bar, pie), minified.
- Version: 4.3.1.
- Source: npm package `plotly.js-basic-dist-min@4.3.1`, file `plotly-basic.min.js`, copied byte for byte.
- Tarball integrity (npm registry, SHA-512): `sha512-rx5OERWtxiA9ugbSOzzwU6owPdTVQvFx9weAMFaFhg1JuxIJ5xDR/Hm6w3SCTUbi4J/deiM1mCV7ReZUct5zkw==`
- File SHA-256: `ca71d82704e1e7fbc7cd0b8813845b048bbb0f56e4dae66188d2be2dc3f1f9aa`
- Licence: MIT, see `PLOTLY_LICENSE`.

Why this bundle: it is the smallest official bundle that draws every house chart
(lines, bands, bars, stacked bars; the bridge is drawn from bars with a base).
It contains no `eval` and no `new Function`, so it runs under the page's strict
Content-Security-Policy. It contains a handful of inert address strings (logo
link, documentation links); none is ever requested, and `scripts/check.py`
verifies this block byte for byte before excluding it from the lint.

Only `assets/house.js` may call this library. The pie trace it contains is
banned by the lint (AP04).

To update: download the new `plotly.js-basic-dist-min` tarball, verify its
registry integrity, replace the file, update this notice, then run
`python scripts/install.py --seal` and the test suite.
