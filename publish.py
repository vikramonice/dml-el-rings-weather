"""
publish.py
==========
One update of the DML/EL RINGS Meteograms site (GitHub Pages, branch gh-pages).

The site folder (a checkout of gh-pages) holds the published page and the state the next run
needs: viewer_manifest.json (the last 8 runs, each with its CSV and guidance) and verify.json
(AMPS against the Syowa / Molodezhnaya reports). Charts live in runs/<cycle>_<site>.png.

    python publish.py SITE_DIR              add the newest AMPS run if it is not there yet
    python publish.py SITE_DIR --rebuild    rebuild the page from the stored state only
                                            (after a template change)

Work files go to $NIVL_PROJECT_ROOT/outputs/field/amps (default: a temp folder).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
AMPS_DIR = HERE / "amps"


def run(script, *args, check=True):
    p = subprocess.run([sys.executable, str(AMPS_DIR / script), *args], capture_output=True, text=True, env=ENV)
    print(p.stdout[-3000:], p.stderr[-3000:], sep="\n")
    if check and p.returncode != 0:
        raise SystemExit("%s failed (exit %d)" % (script, p.returncode))
    return p


SEASON_END = "2027-03-01"          # updates stop after February 2027 (or earlier, on request)


def check_notes(out, cycle):
    """Problems that must stop a publish: every site of the run needs its chart and CSV, and its
    notes (when written) must name that same site and run. Returns a list of problems."""
    bad = []
    for s in json.loads((out / ("%s_sites.json" % cycle)).read_text()):
        slug = s["slug"]
        for f in ("%s_%s.png" % (cycle, slug), "%s_%s.csv" % (cycle, slug)):
            if not (out / f).exists():
                bad.append("missing " + f)
        sj = out / ("%s_%s_summary.json" % (cycle, slug))
        if sj.exists():
            g = json.loads(sj.read_text(encoding="utf-8"))
            if g.get("site") != slug or g.get("cycle") != cycle:
                bad.append("%s notes say site=%s run=%s" % (slug, g.get("site"), g.get("cycle")))
    return bad


def main():
    global ENV
    import datetime as _dt
    if _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d") >= SEASON_END:
        print("season over (SEASON_END %s): no update" % SEASON_END)
        return
    site = Path(sys.argv[1]).resolve()
    rebuild = "--rebuild" in sys.argv
    root = Path(os.environ.get("NIVL_PROJECT_ROOT") or tempfile.mkdtemp(prefix="amps_"))
    out = root / "outputs" / "field" / "amps"
    out.mkdir(parents=True, exist_ok=True)
    # the map link carries a fingerprint of the image, so browsers fetch a changed map at once
    import hashlib
    mapv = hashlib.md5((HERE / "static" / "map.jpg").read_bytes()).hexdigest()[:8]
    ENV = dict(os.environ, NIVL_PROJECT_ROOT=str(root), AMPS_MAP_SRC="map.jpg?v=" + mapv, AMPS_WEB="1")
    site.mkdir(parents=True, exist_ok=True)
    (site / "runs").mkdir(exist_ok=True)

    # state from the published site
    for f in ("viewer_manifest.json", "verify.json", "verify_fc.json"):
        if (site / f).exists():
            shutil.copy2(site / f, out / f)
    manifest = json.loads((out / "viewer_manifest.json").read_text()) if (out / "viewer_manifest.json").exists() else []
    have = {r["cycle"] for r in manifest}
    print("site has runs:", sorted(have, reverse=True))

    if rebuild:
        run("amps_viewer_build.py", "build")
    else:
        # ask for the newest complete run first: a check with nothing new then costs a few small
        # requests to UCAR, not a full download and seven charts
        m = re.search(r"latest cycle (\d{10})", run("amps_meteogram.py", "--latest").stdout)
        if not m:
            raise SystemExit("no cycle found in amps_meteogram.py --latest output")
        cycle = m.group(1)
        if cycle in have:
            print("already up to date:", cycle)
            return
        p = run("amps_meteogram.py", "--cycle", cycle)
        if "cycle %s" % cycle not in p.stdout:
            raise SystemExit("amps_meteogram.py did not report cycle %s" % cycle)
        # check-only points (Syowa): keep their CSV for the station check, last 8 runs
        vf = out / "verify_fc.json"
        vfc = json.loads(vf.read_text()) if vf.exists() else {}
        vfc[cycle] = {c.stem.split("_", 1)[1]: c.read_text() for c in out.glob("%s_syowa.csv" % cycle)}
        vf.write_text(json.dumps(dict(sorted(vfc.items())[-8:]), indent=0))
        if run("amps_summary.py", "--cycle", cycle, check=False).returncode:
            print("WARNING: guidance text failed; the page works without it")
        bad = check_notes(out, cycle)
        if bad:
            raise SystemExit("not published, charts or notes do not match their site: " + "; ".join(bad))
        if run("amps_verify.py", check=False).returncode:
            print("WARNING: station check failed; earlier records kept")
        urls = {}
        for png in sorted(out.glob("%s_*.png" % cycle)):
            shutil.copy2(png, site / "runs" / png.name)
            urls[png.name] = "runs/" + png.name
        (out / "urls.json").write_text(json.dumps(urls, indent=1))
        run("amps_viewer_build.py", "add", cycle, str(out / "urls.json"))

    # publish page + state; drop charts no longer listed
    shutil.copy2(out / "viewer" / "index.html", site / "index.html")
    for f in ("viewer_manifest.json", "verify.json", "verify_fc.json"):
        if (out / f).exists():
            shutil.copy2(out / f, site / f)
    keep = {s["png"].split("/")[-1] for r in json.loads((site / "viewer_manifest.json").read_text())
            for s in r["sites"] if s.get("png")}
    for png in (site / "runs").glob("*.png"):
        if png.name not in keep:
            png.unlink()
    shutil.copy2(HERE / "static" / "map.jpg", site / "map.jpg")
    (site / ".nojekyll").write_text("")
    print("site written:", site, "charts:", len(keep))
    flag = os.environ.get("AMPS_CHANGED_FLAG")          # tells the workflow there is something to publish
    if flag:
        Path(flag).write_text("changed")


if __name__ == "__main__":
    main()
