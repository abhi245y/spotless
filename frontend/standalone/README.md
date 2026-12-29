# Standalone frontend

This shim lets Spotify's existing frontend publish a valid Spotify session without
Sony account linking. Code sign-in, native session validation, logout and playback
behave as they do in the stock app.

`build_patch.py` accepts only the bundles pinned in `frontends.json`.
`standalone-shim.js` contains the scoped runtime wrappers, with placeholders for
class names that Spotify's minifier changes between releases. The builder finds
those names in each bundle, then writes `payload/ui_patch.h`, the insertions the
payload applies on the console, and a manifest recording the exact names, edits and
hashes. It also writes a local `spotifytv.standalone.js` per frontend for tests;
those files contain Spotify's code and are not committed.

Standalone sessions require a matching current bridge session, validated Spotify
profile and native token getter. Stale events and mismatched identities are rejected.
Original SDK errors and logout behavior remain intact. Sony linking calls are
guarded only in standalone mode; normal-mode methods retain receivers and arguments.

`test_builder.py`, `test_patch.js` and `browser_tests.py` verify deterministic edits,
identity checks, stale sessions, native errors, logout, normal mode, linking guards
and deeplinks. Run the complete suite using [development instructions](../../docs/DEVELOPMENT.md).
Users do not upload any of these files; the payload patches the console's cache.
