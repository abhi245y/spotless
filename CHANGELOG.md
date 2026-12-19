# Changelog

## Unreleased

### Fixed

- Support Spotify's current PS5 frontend `85582b5` (December 18, 2026) and the
  previous `ad3ec52`, alongside `f1b1b7e`. Version 0.2.0-beta only knew `f1b1b7e`
  and timed out on anything newer. The `ad3ec52` edits come from the community
  work in [#5](https://github.com/abhi245y/spotless/issues/5) and
  [#7](https://github.com/abhi245y/spotless/issues/7).
- Patching no longer fails when `/data/spotless/` holds backups from an earlier
  frontend or an earlier Spotify install. They are moved to `old-backup-N/`.

### Added

- The log and a notification say when Spotify uses a frontend this build does not
  support, instead of only timing out.
- `tools/update_frontend.py` checks for, and pins, new Spotify frontends.

### Tested

- Firmware 13.60 with Spotify 01.020.000 and frontend `85582b5`.

## 0.2.0-beta

First public release.

### Added

- `Spotless.elf`: patches the console's own cached Spotify frontend with a small
  edit table. No Spotify code is shipped. Uses Spotify's normal code sign-in and
  Spotify Connect.
- Waits for verified frontend assets and backend readiness before patching.
- On-screen progress notifications and protection against duplicate runs.
- Verified backups and `Spotless-Restore.elf` to restore the original frontend.
- `tools/merge_pkg.py` for merging and verifying split Spotify packages.
- `tools/cleanup_console.py` for an opt-in clean reinstall, with a preview and
  confirmation prompt.
- Installation, package, troubleshooting and development guides.

### Tested

- Firmware 13.00 with Spotify 01.017.000 (PPSA05688).

### Known issues

- **Music > Music sources > Spotify** still shows *Link* and opens Sony's
  account-linking flow.
- Other firmware and Spotify versions are untested.
