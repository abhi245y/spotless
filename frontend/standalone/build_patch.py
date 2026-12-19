#!/usr/bin/env python3
"""Deterministic, digest-pinned offline Spotify frontend patches. No network I/O.

frontends.json lists every supported frontend, newest first. Minified names differ
between frontends, so they are read from each bundle instead of being hardcoded.
"""
import hashlib
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
BUNDLES = HERE.parent / "bundles"
BASE_URL = "https://tv.scdn.co/ps5/v2/"
NAME = r"([\w$]+)"
NEEDS_ORIGINAL = "void 0!==n.isLinked&&(l.needsLinking=!n.isLinked&&!n.isGuest)"
NEEDS_PATCHED = "void 0!==n.isLinked&&(l.needsLinking=!n.isLinked&&!n.isGuest&&!(window.__spotifyStandaloneAuth===true&&n.isStandaloneAuth===true&&n.bridgeSession))"
SCOPE_ORIGINAL = 'e.ps5GlobalObject.msdk.connectAccount.setAdditionalScope("psn:app.spotify").then(function(e){}).catch(function(e){})'
SCOPE_PATCHED = "window.__spotifyStandaloneAuth===true||" + SCOPE_ORIGINAL
DEEPLINK_START = "a.getSignedInLinkedUserPromise=function(){"
DEEPLINK_END = ",a.handleLaunchArgs="
DEEPLINK_REPLACEMENT = """a.getSignedInLinkedUserPromise=function(){
var platform=this;
return new Promise(function(resolve,reject){
platform.sessionsHandler.sessionObservable.subscribe(function(session,subscription,previous){
try{
var standalone=window.__spotifyStandaloneAuth===true&&session&&session.isStandaloneAuth===true&&session.bridgeSession&&session.bridgeSession===platform.sessionsHandler._bridgeSessionsHandler.sessionObservable.getState();
if(session&&session.isLinked===true||standalone){subscription.unsubscribe();resolve();return;}
if(previous&&!session){subscription.unsubscribe();reject();}
}catch(error){try{subscription.unsubscribe();}catch(ignore){}reject(error);}
});
});
}"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def c_string(data):
    out = []
    for byte in data:
        if byte == 10:
            out.append('\\n"\n    "')
        elif 32 <= byte < 127 and byte not in b'\\"?':
            out.append(chr(byte))
        else:
            out.append('\\%03o' % byte)
    return '"' + ''.join(out) + '"'


def load_frontends():
    return json.loads((HERE / "frontends.json").read_text())


def only_match(name, pattern, text):
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        raise ValueError(f"Expected one exact anchor: {name} (found {len(matches)})")
    return matches[0]


def find_names(text):
    """Locate the minified session classes by the unminified code around them."""
    ps5, linker = only_match(
        "session classes", r"new " + NAME + r"\(this\.bridge,this\.authenticationBlob,new " + NAME + r"\(", text).groups()
    session = only_match(
        "session constructor", r"\.set\(new " + NAME + r"\(e,a,r,n\._authGen\.get,n\._logout,n\.userProfileFetcher\)\)", text).group(1)
    done = only_match(
        "session completion", r"this\.isValidatingStoredCredentials\?this\.sessionObservable\.set\(null\)\.then\(" + NAME + r"\):", text).group(1)
    retry = only_match("linked login retry", r"\._retryLoginLinkedUserLoop=function", text).end()
    base = re.compile(r",t\.promise\}," + NAME + r"\(n\)\}\(" + NAME + r"\)").search(text, retry)
    if not base:
        raise ValueError("Expected one exact anchor: base sessions class")
    names = {"base": base.group(2), "ps5": ps5, "linker": linker, "session": session, "done": done}
    # The base class must own the methods the shim wraps.
    start = only_match("base sessions definition", r"(?<![\w$.])" + re.escape(names["base"]) + r"=function\(\)\{function ", text).start()
    stop = only_match("PS5 sessions definition", r"(?<![\w$.])" + re.escape(ps5) + r"=function\(e\)\{function ", text).start()
    for method in ("_tryLoginLinkedUser", "onBridgeSession"):
        if not start < text.index("n." + method + "=") < stop:
            raise ValueError(f"Base sessions class does not own {method}")
    return names


def render_shim(shim, names):
    for key, value in names.items():
        shim = shim.replace("__SPOTLESS_" + key.upper() + "__", value)
    if "__SPOTLESS_" in shim:
        raise ValueError("Unresolved name in standalone shim")
    return shim


def edit_list(source, ordered):
    """Edits as minimal deletions/insertions, so the payload carries no Spotify code."""
    lines = []
    for start, stop, new, name in ordered:
        old = source[start:stop]
        prefix = 0
        while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
            prefix += 1
        suffix = 0
        while suffix < min(len(old), len(new)) - prefix and old[-1 - suffix] == new[-1 - suffix]:
            suffix += 1
        insert = new[prefix:len(new) - suffix]
        lines.append("    /* %s */" % name)
        lines.append("    {%d, %d, %d,\n     %s}," % (start + prefix, len(old) - prefix - suffix,
                                                      len(insert), c_string(insert)))
    return "\n".join(lines)


def make_patch(source, shim, frontend):
    if digest(source) != frontend["source_sha256"]:
        raise ValueError("Source digest mismatch; refusing an unknown frontend version")
    text = source.decode("utf-8")
    names = find_names(text)
    shim = render_shim(shim.decode(), names)
    edits = []

    def edit(name, old, new):
        old, new = old.encode(), new.encode()
        if source.count(old) != 1:
            raise ValueError(f"Expected one exact anchor: {name}")
        start = source.index(old)
        edits.append((start, start + len(old), new, name))

    edit("explicit-standalone-mode", "!function(){var e,n,t,i,r,a=", "window.__spotifyStandaloneAuth=true;\n!function(){var e,n,t,i,r,a=")
    if "shim_before" in frontend:
        anchor = ";" + frontend["shim_before"]
        edit("install-authenticated-session-shim", anchor, ";\n" + shim + "\n" + frontend["shim_before"])
    else:
        # End the var statement after the Sony linker class, install the shim, resume it.
        linker = text.index(names["linker"] + "=function(){function ")
        end = re.compile(r'i&&' + NAME + r'\(n,i\),Object\.defineProperty\(n,"prototype",\{writable:!1\}\),n\}\(\),' + NAME + "=").search(text, linker)
        if not end or end.start() - linker > 10000:
            raise ValueError("Expected one exact anchor: Sony linker class end")
        old = end.group(0)
        split = old.rindex(",")
        edit("install-authenticated-session-shim", old, old[:split] + ";\n" + shim + "\nvar " + old[split + 1:])
    edit("standalone-needs-linking", NEEDS_ORIGINAL, NEEDS_PATCHED)
    edit("skip-sony-additional-scope", SCOPE_ORIGINAL, SCOPE_PATCHED)
    start = source.index(DEEPLINK_START.encode())
    stop = source.index(DEEPLINK_END.encode(), start)
    edit("authenticated-deeplinks", source[start:stop].decode(), DEEPLINK_REPLACEMENT)
    # The controller assignment ends in a comma or a semicolon depending on the bundle.
    export = only_match("diagnostic-controller-export",
                        NAME + "=" + NAME + r'([,;])(?:ji\("js_parse"\)|Promise\.resolve\(\1\))', text)
    head = export.group(0)[:export.start(3) + 1 - export.start()]
    edit("diagnostic-controller-export", export.group(0),
         head + "window.__spotifyStandaloneController=" + export.group(2) + export.group(3) + export.group(0)[len(head):])

    ordered = sorted(edits)
    for left, right in zip(ordered, ordered[1:]):
        if left[1] > right[0]:
            raise ValueError("Overlapping source edits")
    result = source
    for start, stop, replacement, _ in reversed(ordered):
        result = result[:start] + replacement + result[stop:]
    manifest = {
        "id": frontend["id"], "names": names,
        "source_sha256": digest(source), "source_size": len(source),
        "patched_sha256": digest(result), "patched_size": len(result),
        "edits": [{"name": name, "source_byte_offset": start,
                   "source_length": stop - start, "replacement_length": len(new)}
                  for start, stop, new, name in ordered]}
    return result, manifest, edit_list(source, ordered)


def payload_header(built):
    """built: (frontend, manifest, edit list) for each frontend, newest first."""
    lines = ["/* Generated by frontend/standalone/build_patch.py. Do not edit. */"]
    for frontend, _, edits in built:
        lines += ["static const sp_edit sp_edits_%s[] = {" % frontend["id"], edits, "};"]
    lines += ["/* Newest first. */", "static const sp_frontend sp_frontends[] = {"]
    for frontend, manifest, _ in built:
        base = BASE_URL + frontend["id"]
        lines += ['    {"%s",' % frontend["id"],
                  '     "%s/js/spotifytv.js",' % base,
                  '     "%s/js/%s",' % (base, frontend["vendor"]),
                  '     "%s/css/spotifytv.css",' % base,
                  '     "%s",' % manifest["source_sha256"],
                  '     "%s",' % manifest["patched_sha256"],
                  "     %du, sizeof(sp_edits_%s) / sizeof(sp_edit), sp_edits_%s}," % (
                      manifest["patched_size"], frontend["id"], frontend["id"])]
    return "\n".join(lines) + "\n};\n"


def build_all(frontends=None):
    shim = (HERE / "standalone-shim.js").read_bytes().replace(b"\r\n", b"\n")
    built, outputs = [], {}
    for frontend in frontends or load_frontends():
        path = BUNDLES / frontend["id"] / "spotifytv.js"
        if not path.exists():
            raise SystemExit(f"Missing {path}. Run: python3 tools/update_frontend.py --fetch")
        result, manifest, edits = make_patch(path.read_bytes(), shim, frontend)
        outputs[frontend["id"]] = result
        built.append((frontend, manifest, edits))
    manifest = {"shim_sha256": digest(shim), "standalone_mode": True,
                "frontends": [entry[1] for entry in built]}
    return outputs, manifest, payload_header(built)


def write_text(path, text):
    path.write_bytes(text.encode())


def main():
    outputs, manifest, header = build_all()
    for name, result in outputs.items():
        (BUNDLES / name / "spotifytv.standalone.js").write_bytes(result)
    write_text(HERE / "spotifytv.standalone.manifest.json", json.dumps(manifest, indent=2) + "\n")
    write_text(HERE.parents[1] / "payload/ui_patch.h", header)
    for entry in manifest["frontends"]:
        print(entry["id"], entry["patched_sha256"], entry["names"])


if __name__ == "__main__":
    main()
