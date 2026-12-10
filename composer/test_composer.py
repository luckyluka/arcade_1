#!/usr/bin/env python3
"""Composer regression test: every archetype previews as soon as it is selected.

The bug this guards (composer/composer.py): picking an archetype with
`size` or `params` controls left an *empty* container in the page's state
(`archetype.size = {}`, created by the structural UI pass and only removed
by a slider's change handler), so `/api/render` answered

    E_SCHEMA  /archetype/size  expected at least 1 key, got 0

and no preview appeared until a slider moved.  The fix is a `clean()`
helper that strips empty containers on the way out; the state itself is
untouched.

What is asserted, and why each part exists:

1. **The render sweep** -- start the server, take the registry, and for
   *every* archetype build the asset the page produces right after the
   archetype is selected, apply the page's cleaning rule, and POST it to
   `/api/render`.  Each must return PASS, or diagnostics that contain no
   E_SCHEMA about an empty object.
2. **The cleaning rule** -- for every archetype, cleaning the page's
   post-selection state must reproduce the pristine default exactly: the
   containers `build()` adds are the only thing `clean()` may remove.
3. **The page wiring** -- this test cannot execute JavaScript (standard
   library only, no node), so it checks the embedded page source for the
   five places that must serialise `clean()` instead of the raw state:
   `/api/render`, the JSON pane, Copy, Download and Save.  `S` is
   serialised exactly once in the whole page, inside `clean()` itself
   (the deep copy).  Without this, (1) would only be testing this file's
   own copy of the rule and would never notice the page regressing.
4. **Anchors on the preview** (CARD COMPOSER-A) --
   a. every archetype's default render returns an `atlas` whose `anchors`
      is a non-empty dict, each entry carrying `part` and a 2-integer `at`;
   b. **data consistency, reported and never fixed here**: for every
      recipe and every archetype in its `applies_to`, each
      `requires_anchors` name must exist in that archetype's anchors.
      Violations are listed as findings for the owner, not asserted;
   c. page structure: the Anchors toggle (default ON), the overlay layer,
      the chips list, the anchor panel and the feature-hover highlight are
      present, and the overlay reads `res.atlas` / `ATLAS.anchors` from
      the render response rather than a table baked into the page.

Standard library only.  Needs `arcforge/build/arcforge` (run `make check`
at the repo root, or `make -C arcforge`).

    python3 composer/test_composer.py
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ARC = os.path.join(REPO, "arcforge")
BIN = os.path.join(ARC, "build", "arcforge")
sys.path.insert(0, HERE)
import composer                                            # noqa: E402  (reads PAGE only)

SLOTS = ("idle", "walk", "attack", "hurt", "death")
EMPTY_SCHEMA = re.compile(r"at least 1 key|minProperties", re.I)

# The five outbound serialisations that must use clean().  Mirrors the
# bug report one for one: render, JSON pane, Copy, Download, Save.
WIRING = (
    "body:JSON.stringify({asset:clean()})",                # /api/render
    "j.value=JSON.stringify(clean(),null,1)",              # JSON pane
    "clipboard.writeText(JSON.stringify(clean(),null,1))",  # Copy
    "new Blob([JSON.stringify(clean(),null,1)]",            # Download
    "body:JSON.stringify({asset:clean(),name:",             # Save
)


def default_asset(reg, name, style=None):
    """The asset `newAsset(name, style)` returns -- the page's starting state.

    Mirrors composer.py's `newAsset` verbatim, including `stylesFor()`
    (only packs that define every ramp the archetype can ask for, falling
    back to every pack) and the animation-slot collapse.
    """
    a = next(x for x in reg["archetypes"] if x["name"] == name)
    sized = bool(a["size"])
    anims = {}
    for k in a["animations"]:
        slot = next((s for s in SLOTS if k == s or k.startswith(s + "_")), None)
        if slot and slot not in anims:
            anims[slot] = {"template": k}
    need = {r for p in a["params"].values()
            if isinstance(p, dict) and p.get("type") == "ramp"
            for r in (p.get("allow") or [])}
    ok = [n for n, ramps in reg["styles"].items() if need <= set(ramps)]
    ok = ok or list(reg["styles"])
    pack = style if style in ok else ok[0]
    canvas = ({"mode": "auto", "margin": 2, "multiple_of": 8,
               "align": "pivot_bottom_center"}
              if sized or not a["canvas"] else a["canvas"])
    return {"arcforge": "2.0",
            "asset": {"id": "composer.preview", "type": "character",
                      "version": "1.0.0",
                      "description": "composed in ArcForge Composer"},
            "target": {"profile": "arcade1-draft", "canvas": canvas},
            "style_pack": pack,
            "archetype": {"name": name},
            "features": [],
            "animations": anims}


def page_state(reg, name):
    """What `build()` leaves in `S` right after that archetype is selected.

    The structural UI pass creates `archetype.size` / `archetype.params`
    up front and only a change handler ever deletes them -- which is the
    bug.  `palette_swap` and per-feature `params` are cleaned up by
    `build()` itself, so they are not seeded here.
    """
    doc = default_asset(reg, name)
    a = next(x for x in reg["archetypes"] if x["name"] == name)
    if a["size"]:
        doc["archetype"]["size"] = {}
    if a["params"]:
        doc["archetype"]["params"] = {}
    return doc


def clean(doc):
    """Python mirror of the page's `clean()`: deep copy, drop empties."""
    out = json.loads(json.dumps(doc))
    arch = out.get("archetype")
    if isinstance(arch, dict):
        for k in ("size", "params"):
            if isinstance(arch.get(k), dict) and not arch[k]:
                del arch[k]
    if isinstance(out.get("palette_swap"), dict) and not out["palette_swap"]:
        del out["palette_swap"]
    for f in out.get("features") or []:
        if isinstance(f, dict) and isinstance(f.get("params"), dict) \
                and not f["params"]:
            del f["params"]
    return out


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def start_server(port, log):
    proc = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "composer.py"),
         "--root", ARC, "--port", str(port)],
        cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
    url = "http://127.0.0.1:%d/api/registry" % port
    deadline = time.time() + 60
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError("composer exited early (rc=%d)" % proc.returncode)
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                return proc, json.load(r)
        except Exception:
            time.sleep(0.25)
    raise RuntimeError("composer did not answer /api/registry within 60s")


def render(port, asset):
    """The whole /api/render response: report, frames and atlas."""
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/render" % port,
        data=json.dumps({"asset": asset}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def empty_schema_diags(report):
    return [d for d in report.get("diagnostics", [])
            if d.get("code") == "E_SCHEMA"
            and EMPTY_SCHEMA.search(str(d.get("message", "")))]


def check_wiring(page):
    """The page must serialise clean(), never the raw state (see docstring)."""
    for needle in WIRING:
        if needle not in page:
            return "page wiring: missing %r" % needle
    # The only direct serialisation of S is the deep copy inside clean().
    if page.count("JSON.stringify(S)") != 1:
        return ("page wiring: JSON.stringify(S) appears %d times, expected 1 "
                "(inside clean())" % page.count("JSON.stringify(S)"))
    if "function clean(){" not in page:
        return "page wiring: no clean() helper"
    body = page.split("function clean(){", 1)[1].split("\nfunction ", 1)[0]
    for container in ("c.archetype.size", "c.archetype.params",
                      "c.palette_swap", "f.params"):
        if container not in body:
            return "page wiring: clean() does not drop %s" % container
    return None


# What the anchors feature must look like in the embedded page.  The test
# cannot run JavaScript, so this is structure: the pieces exist, and the
# positions come from the atlas of the render response rather than from a
# table baked into the page.
PAGE_MARKERS = (
    ("Anchors toggle defaults to ON", "ANCH=true"),
    ("Anchors toggle control next to Zoom", "checked:ANCH"),
    ("the overlay layer", "id:'ovl'"),
    ("the overlay sits on the image's own box", "id:'frame'"),
    ("the chips list under the preview", 'id="chips"'),
    ("the anchor panel", 'id="apanel"'),
    ("marker painter", "function paintAnchors()"),
    ("chips painter", "function paintChips()"),
    ("anchor panel painter", "function paintPanel()"),
    ("feature highlight painter", "function paintFeatures()"),
    ("hover on a feature", "mouseenter"),
    ("hover state carried to the overlay", "HOVA"),
    ("click a socket", "function selectAnchor("),
    ("add a block from the socket panel", "S.features.push({recipe:r.name})"),
    ("overlay reads the render response", "res.atlas"),
    ("overlay consumes the response's anchors", "ATLAS.anchors"),
    ("a failed render clears the overlay", "ATLAS=null"),
)
# `at:[` would be an anchor coordinate baked into the page; the overlay
# must only ever read ATLAS.anchors.
NO_HARD_CODED_TABLE = "at:["


def check_page(page):
    """Structure checks for the anchors feature.  Returns a list of problems."""
    bad = ["page: missing %r (%s)" % (needle, what)
           for what, needle in PAGE_MARKERS if needle not in page]
    if NO_HARD_CODED_TABLE in page:
        bad.append("page: anchor coordinates look hard-coded (%r present)"
                   % NO_HARD_CODED_TABLE)
    return bad


def main():
    if not os.path.isfile(BIN):
        sys.exit("missing %s -- build it first (make check at the repo root)"
                 % BIN)

    port = free_port()
    fd, log_path = tempfile.mkstemp(prefix="composer_test_", suffix=".log")
    os.close(fd)
    failures = []
    with open(log_path, "w") as log:
        proc = None
        try:
            proc, reg = start_server(port, log)
            print("composer on 127.0.0.1:%d, %d archetypes"
                  % (port, len(reg["archetypes"])))

            why = check_wiring(composer.PAGE)
            if why:
                failures.append(why)
            else:
                print("  ok  page serialises clean() at all five call sites")

            page_problems = check_page(composer.PAGE)
            if page_problems:
                failures.extend(page_problems)
            else:
                print("  ok  anchors overlay: %d page-structure markers, "
                      "positions read from the render response"
                      % len(PAGE_MARKERS))

            no_ra = [r["name"] for r in reg["recipes"]
                     if "requires_anchors" not in r]
            if no_ra:
                failures.append("/api/registry: recipes without "
                                "requires_anchors: %s" % no_ra)
            else:
                print("  ok  /api/registry exposes requires_anchors for all "
                      "%d recipes" % len(reg["recipes"]))

            anchors = {}
            for a in reg["archetypes"]:
                name = a["name"]
                raw = page_state(reg, name)
                sent = clean(raw)

                # (2) cleaning removes exactly what the UI pass added
                if sent != default_asset(reg, name):
                    failures.append(
                        "%s: clean() changed more than the empty containers "
                        "(%s vs %s)" % (name, sorted(sent), sorted(raw)))
                    continue

                # (1) the sweep
                res = render(port, sent)
                report = res.get("report") or {}
                bad = empty_schema_diags(report)
                status = report.get("status")
                note = "" if status == "PASS" else "  [%s: %s]" % (
                    status,
                    "; ".join("%s %s" % (d.get("code"), d.get("message"))
                              for d in report.get("diagnostics", []))[:200])

                # the atlas the overlay is built from
                anch = "  no atlas"
                at = res.get("atlas")
                if not isinstance(at, dict):
                    failures.append("%s: render response carries no atlas "
                                    "object" % name)
                else:
                    an = at.get("anchors")
                    if not isinstance(an, dict) or not an:
                        failures.append(
                            "%s: atlas.anchors = %r, expected a non-empty "
                            "dict" % (name, an))
                    else:
                        broken = sorted(
                            k for k, v in an.items()
                            if not (isinstance(v, dict)
                                    and isinstance(v.get("part"), str)
                                    and v.get("part")
                                    and isinstance(v.get("at"), list)
                                    and len(v["at"]) == 2
                                    and all(isinstance(q, int)
                                           and not isinstance(q, bool)
                                           for q in v["at"])))
                        if broken:
                            failures.append(
                                "%s: anchors missing part or a 2-integer "
                                "at: %s" % (name, broken))
                        else:
                            anchors[name] = an
                            anch = "  %d anchors" % len(an)
                print("  %-28s %s%s%s" % (name, status, anch, note))
                if bad:
                    failures.append(
                        "%s: E_SCHEMA about an empty object: %s"
                        % (name, bad[0].get("message")))

            # Data consistency: reported, never fixed here -- a recipe that
            # names a socket an archetype does not have is a registry
            # question for the owner.
            findings = []
            for r in reg["recipes"]:
                need = r.get("requires_anchors") or []
                for arch in r.get("applies_to") or []:
                    have = anchors.get(arch)
                    if have is None:
                        findings.append(
                            "%s -> %s: no anchors available for %s"
                            % (r["name"], arch, need))
                        continue
                    missing = [n for n in need if n not in have]
                    if missing:
                        findings.append(
                            "%s -> %s: needs %s, archetype has %s"
                            % (r["name"], arch, missing, sorted(have)))
            if findings:
                print("\nFINDING -- recipe/archetype anchor mismatches "
                      "(%d), reported not fixed:" % len(findings))
                for f in findings:
                    print("   - %s" % f)
            else:
                print("\n  ok  data consistency: every requires_anchors "
                      "name exists on every archetype it applies to")
        finally:
            if proc is not None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()

    if failures:
        print("\nFAILED (%d):" % len(failures))
        for f in failures:
            print("  - %s" % f)
        print("server log: %s" % log_path)
        return 1
    print("\ncomposer: every archetype's default asset renders clean, "
          "with %d anchored sockets in the overlay"
          % sum(len(v) for v in anchors.values()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
