# Vendored files for the Field Console (specs/005 US9, FR-058)

The Field Console must work in the field without internet, so nothing is loaded from a CDN or
Google Fonts at run time. These files are copied unchanged from the npm registry tarballs below.
Each tarball's sha512 `integrity` (from the registry) was checked on download (2026-11-24).
`MANIFEST.sha256` lists every file here; `ha/tests/test_console.py` fails if one changes.

| Item | Version (exact) | Tarball | Licence | Files here |
|---|---|---|---|---|
| Leaflet | 1.9.4 | `leaflet-1.9.4.tgz` | BSD-2-Clause (`leaflet-1.9.4/LICENSE`) | `dist/leaflet.js`, `dist/leaflet.css`, `dist/images/*` |
| IBM Plex Sans | 5.3.0 | `@fontsource/ibm-plex-sans-5.3.0.tgz` | OFL-1.1 (`fonts/OFL-ibm-plex-sans.txt`) | latin 400, 500, 600 woff2 |
| IBM Plex Sans Condensed | 5.3.0 | `@fontsource/ibm-plex-sans-condensed-5.3.0.tgz` | OFL-1.1 (`fonts/OFL-ibm-plex-sans-condensed.txt`) | latin 500, 600 woff2 |
| IBM Plex Mono | 5.3.0 | `@fontsource/ibm-plex-mono-5.3.0.tgz` | OFL-1.1 (`fonts/OFL-ibm-plex-mono.txt`) | latin 400, 500 woff2 |
| IBM Plex Sans Hebrew | 5.3.0 | `@fontsource/ibm-plex-sans-hebrew-5.3.0.tgz` | OFL-1.1 (`fonts/OFL-ibm-plex-sans-hebrew.txt`) | hebrew 400, 500, 600 woff2 |

Only the weights the design simulator (`docs/design/mesh-field-console.html`) uses are kept, plus
Hebrew for the Hebrew labels.

To update an item: download the new tarball from `https://registry.npmjs.org/`, check its
`integrity`, replace the files, update this table, regenerate the manifest from this folder

```sh
find . -type f ! -name MANIFEST.sha256 ! -name README.md | sed 's|^\./||' | sort | xargs sha256sum | sed 's/ \*/  /' > MANIFEST.sha256
```

and change the version in the file paths used by `../field-console.js`.
