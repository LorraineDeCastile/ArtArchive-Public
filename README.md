# ArtArchive

ArtArchive is a Windows and web application for organizing artwork references and version history. This repository contains the general-purpose application, database schema, synthetic tests and unsigned Windows test builds. It uses a separate local profile named `ArtArchive-Public`.

## Development

Use Python 3.12 with `pip install -r requirements-dev.txt` and run `python -m pytest -q tests`. With Node.js installed, run `npm --prefix tests install --package-lock=false` and `npm --prefix tests test` to check the database schema against PGlite. Windows builds are available under **Actions** for testing with synthetic materials. Open the latest successful run and download the `ArtArchive-Public-Windows-x64-test` artifact to try the standalone client.

The web service reads deployment settings listed in `.env.example`. The desktop test application starts with no service credentials. To connect a separate test deployment, supply `ARTARCHIVE_DESKTOP_API`, `ARTARCHIVE_DESKTOP_SUPABASE` and `ARTARCHIVE_DESKTOP_PUBLISHABLE_KEY` in the desktop process environment. Keep server credentials in the deployment's secret store.

This repository is a generated source snapshot. Report issues here; changes are reviewed in the primary source before the next sync. Existing production installations continue to receive their approved, signed releases through their configured distribution channel.

Third-party Lucide icons retain their license in `desktop/sidebar_icons/LICENSE.txt`.
