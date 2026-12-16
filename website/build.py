"""Build curvis.org into dist/.

    python build.py --repo ../curvis          # repo = a checkout of curvis-labs/curvis

What it does:
1. Copies the hand-written pages in static/ and fills in the latest release (from the
   GitHub API, or from CHANGELOG.md when the API can't be reached) and the headline
   numbers of docs/validation-report.md.
2. Copies the app icon and the user-guide screenshots (as WebP) from the repo.
3. Stages the repo's getting-started guide, user guide, curve-fit models, validation
   report and changelog for MkDocs, rewrites their links, and builds them into dist/docs/.

Everything the site says about features comes from the repo, so rebuilding after a
release updates the site. Needs: mkdocs-material, Pillow.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
REPO_SLUG = "curvis-labs/curvis"
GITHUB = f"https://github.com/{REPO_SLUG}"
# Screenshot -> crop box (left, top, right, bottom) in the PNG's own pixels, or None.
# Crops keep the app's text readable at web size. Check them when the screenshots change.
SHOTS = {
    "graph-panel": (0, 0, 2200, 1100),         # hero: table and fitted curve, no empty rows
    "categories": (0, 0, 1480, 560),           # the two-level header of a category table
    "analyze-fit": None,
    "results-panel": (1160, 170, 2200, 900),   # the Results panel alone
    "graph-comparisons": (1160, 400, 2200, 1100),  # the bar graph with its brackets
}

# Repo file -> page in the docs, in navigation order (the nav itself is in mkdocs.yml).
DOC_PAGES = {
    "docs/user-guide/README.md": "index.md",
    "docs/getting-started.md": "getting-started.md",
    "docs/user-guide/tables.md": "tables.md",
    "docs/user-guide/import.md": "import.md",
    "docs/user-guide/calculations.md": "calculations.md",
    "docs/user-guide/analyses.md": "analyses.md",
    "docs/user-guide/graphs.md": "graphs.md",
    "docs/user-guide/projects.md": "projects.md",
    "docs/user-guide/keyboard.md": "keyboard.md",
    "docs/models.md": "models.md",
    "docs/validation-report.md": "validation-report.md",
    "CHANGELOG.md": "changelog.md",
}
# Links in the docs that point at the site rather than another page.
SITE_LINKS = {"README.md#check-your-download": "../download/index.html#verify"}
# The AUR package isn't available yet, so the site leaves out the changelog's bullet
# about it. Set to False when curvis-bin is on the AUR (and add it back to the
# download page: static/download/index.html).
HIDE_ARCH_LINUX = True


# ---------------------------------------------------------------- release data

def release_from_github() -> dict | None:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO_SLUG}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "curvis.org-build"},
    )
    if token := os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
    except Exception as e:  # offline, rate-limited, no release yet
        print(f"note: GitHub API not used ({e})")
        return None
    return {
        "version": data["tag_name"].lstrip("v"),
        "tag": data["tag_name"],
        "date": data["published_at"][:10],
        "url": data["html_url"],
        "assets": [
            {"name": a["name"], "url": a["browser_download_url"], "size": a["size"]}
            for a in data["assets"]
        ],
    }


def release_from_changelog(repo: Path) -> dict:
    """Latest released version in CHANGELOG.md, with the file names release.yml makes."""
    m = re.search(r"^## (\d+\.\d+\.\d+) — (\d{4}-\d{2}-\d{2})", (repo / "CHANGELOG.md").read_text(), re.M)
    if not m:
        sys.exit("CHANGELOG.md has no released version")
    v, date = m.groups()
    tag = f"v{v}"
    names = [f"Curvis-{v}-setup.exe", f"Curvis-{v}-macos-arm64.dmg", f"curvis_{v}_amd64.deb",
             f"Curvis-{v}-x86_64.AppImage", "SHA256SUMS.txt"]
    return {
        "version": v, "tag": tag, "date": date, "url": f"{GITHUB}/releases/tag/{tag}",
        "assets": [{"name": n, "url": f"{GITHUB}/releases/download/{tag}/{n}", "size": 0} for n in names],
    }


CARDS = [  # same order and wording as PLATFORMS in static/assets/site.js
    ("Windows", r"setup\.exe$", "Windows 10 or 11, 64-bit"),
    ("macOS", r"macos.*\.dmg$", "Apple silicon (M1 or later), macOS 12 or later"),
    ("Debian / Ubuntu", r"\.deb$", "64-bit (amd64)"),
    ("Linux AppImage", r"\.AppImage$", "Any 64-bit Linux distribution"),
]


def asset_cards(rel: dict) -> str:
    """The download cards as plain HTML, for visitors without JavaScript."""
    out = []
    for label, pattern, note in CARDS:
        a = next((a for a in rel["assets"] if re.search(pattern, a["name"], re.I)), None)
        if not a:
            continue
        size = f"{a['size'] / 1048576:.0f} MB" if a["size"] else ""
        out.append(
            f'<a class="dl-card" href="{html.escape(a["url"])}"><strong>{label}</strong>'
            f'<span class="note">{note}</span><code>{html.escape(a["name"])}</code>'
            f'<span class="size">{size}</span></a>'
        )
    return "".join(out)


# ---------------------------------------------------------------- validation numbers

def validation_numbers(repo: Path) -> dict:
    text = (repo / "docs/validation-report.md").read_text()
    m = re.search(r"(\d[\d,]*) analyses, (\d[\d,]*) fixtures, (\d[\d,]*) values compared", text)
    t = re.search(r"`pytest tests/validation`: (\d[\d,]*) passed", text)
    if not m:
        sys.exit("could not read the summary line of docs/validation-report.md")
    return {"N_ANALYSES": m[1], "N_FIXTURES": m[2], "N_VALUES": m[3], "N_TESTS": f"{int(t[1].replace(',', '')):,}" if t else "All"}


# ---------------------------------------------------------------- pages and assets

def fill(text: str, values: dict) -> str:
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    if left := re.findall(r"\{\{[A-Z_]+\}\}", text):
        sys.exit(f"unfilled placeholders: {sorted(set(left))}")
    return text


def pretty_date(iso: str) -> str:
    y, m, d = map(int, iso.split("-"))
    months = "January February March April May June July August September October November December".split()
    return f"{months[m - 1]} {d}, {y}"


def build_static(repo: Path, dist: Path, rel: dict) -> None:
    values = {
        "VERSION": rel["version"],
        "DATE": pretty_date(rel["date"]),
        "RELEASE_URL": rel["url"],
        "SUMS_URL": next((a["url"] for a in rel["assets"] if a["name"] == "SHA256SUMS.txt"), rel["url"]),
        "RELEASE_JSON": json.dumps(rel).replace("</", "<\\/"),
        "ASSET_CARDS": asset_cards(rel),
        **validation_numbers(repo),
    }
    for src in (HERE / "static").rglob("*"):
        if src.is_dir():
            continue
        dst = dist / src.relative_to(HERE / "static")
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.suffix == ".html":
            dst.write_text(fill(src.read_text(), values))
        else:
            shutil.copy2(src, dst)

    assets = dist / "assets"
    icons = repo / "src/curvis/ui/icons"
    shutil.copy2(icons / "curvis_dark.svg", assets / "logo.svg")  # navy tile: shows on the navy header
    shutil.copy2(icons / "curvis_dark.svg", assets / "favicon.svg")

    (assets / "shots").mkdir(exist_ok=True)
    for name, box in SHOTS.items():
        im = Image.open(repo / f"docs/user-guide/images/{name}.png").convert("RGB")
        if box:
            im = im.crop(box)
        if im.width > 1800:
            im = im.resize((1800, round(im.height * 1800 / im.width)), Image.LANCZOS)
        im.save(assets / "shots" / f"{name}.webp", quality=88, method=6)

    og_image(repo, assets / "og.png", rel["version"])
    (dist / "CNAME").write_text("curvis.org\n")
    (dist / ".nojekyll").write_text("")


def og_image(repo: Path, out: Path, version: str) -> None:
    """1200 x 630 link preview: the main window on the brand navy, with the name."""
    W, H = 1200, 630
    img = Image.new("RGB", (W, H), "#1d3557")
    shot = Image.open(repo / "docs/user-guide/images/graph-panel.png").convert("RGB")
    shot = shot.resize((760, round(shot.height * 760 / shot.width)), Image.LANCZOS)
    img.paste(shot, (W - 760 + 40, H - shot.height + 60))
    d = ImageDraw.Draw(img)
    try:
        big = ImageFont.truetype("DejaVuSans-Bold.ttf", 76)
        small = ImageFont.truetype("DejaVuSans.ttf", 30)
    except OSError:
        big = ImageFont.load_default(76)
        small = ImageFont.load_default(30)
    d.text((56, 70), "Curvis", font=big, fill="#ffffff")
    for i, line in enumerate(["Statistics and graphs", "for lab data,", "checked against R"]):
        d.text((60, 190 + i * 44), line, font=small, fill="#20c997" if i == 2 else "#d9e2ec")
    d.text((60, 520), f"curvis.org · v{version}", font=small, fill="#9aa8bc")
    img.save(out)


# ---------------------------------------------------------------- docs

LINK = re.compile(r"(!?\[[^\]]*\]\()([^)\s]+)(\))")


def rewrite_links(text: str, src: str, staged: set[str]) -> str:
    """Point each relative link at its staged page, the site, or the file on GitHub."""
    src_dir = Path(src).parent

    def fix(m: re.Match) -> str:
        target = m[2]
        if re.match(r"[a-z]+:|#", target):
            return m[0]
        path, _, anchor = target.partition("#")
        resolved = os.path.normpath(src_dir / path).replace(os.sep, "/")
        key = resolved + (f"#{anchor}" if anchor else "")
        if key in SITE_LINKS:
            return m[1] + SITE_LINKS[key] + m[3]
        if resolved in DOC_PAGES:
            new = DOC_PAGES[resolved] + (f"#{anchor}" if anchor else "")
        elif resolved.startswith("docs/user-guide/images/"):
            new = "images/" + resolved.rsplit("/", 1)[1]
        elif resolved in staged:
            new = resolved.rsplit("/", 1)[1] + (f"#{anchor}" if anchor else "")
        else:
            new = f"{GITHUB}/blob/main/{resolved}" + (f"#{anchor}" if anchor else "")
        return m[1] + new + m[3]

    return LINK.sub(fix, text)


def build_docs(repo: Path, dist: Path) -> None:
    stage = HERE / "build/docs_src"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copytree(repo / "docs/user-guide/images", stage / "images")
    shutil.copy2(repo / "docs/validation-report.pdf", stage / "validation-report.pdf")
    shutil.copytree(HERE / "docs-theme/stylesheets", stage / "stylesheets")  # overrides/ is custom_dir
    (stage / "assets").mkdir()
    icons = repo / "src/curvis/ui/icons"
    shutil.copy2(icons / "curvis_dark.svg", stage / "assets/logo.svg")
    shutil.copy2(icons / "curvis_dark.svg", stage / "assets/favicon.svg")
    staged = {"docs/validation-report.pdf"}

    for src, dst in DOC_PAGES.items():
        text = (repo / src).read_text()
        text = rewrite_links(text, src, staged)
        if dst == "index.md":
            # A note for developers, not readers of the site.
            text = re.sub(r"\n+The screenshots come from the app itself.*\Z", "\n", text, flags=re.S)
        if dst == "changelog.md" and HIDE_ARCH_LINUX:
            text, n = re.subn(r"^- \*\*Arch Linux\*\*:.*?\n(?=- |\n|#)", "", text, flags=re.M | re.S)
            if not n:
                print("note: no Arch Linux bullet found in CHANGELOG.md")
        if dst == "validation-report.md":
            text = text.replace("; do not edit it by hand", "")
            text = text.replace("# Curvis validation report\n",
                                "# Curvis validation report\n\n[Download as PDF](validation-report.pdf)\n", 1)
        (stage / dst).write_text(text)

    subprocess.run(
        [sys.executable, "-m", "mkdocs", "build", "--clean", "-f", str(HERE / "mkdocs.yml"),
         "-d", str(dist / "docs")],
        check=True,
    )
    (dist / "docs/404.html").unlink(missing_ok=True)  # the site-wide 404.html covers /docs/


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", type=Path, required=True, help="checkout of curvis-labs/curvis")
    ap.add_argument("--out", type=Path, default=HERE / "dist")
    ap.add_argument("--offline", action="store_true", help="take the release from CHANGELOG.md")
    args = ap.parse_args()

    repo, dist = args.repo.resolve(), args.out.resolve()
    shutil.rmtree(dist, ignore_errors=True)
    dist.mkdir(parents=True)

    rel = None if args.offline else release_from_github()
    rel = rel or release_from_changelog(repo)
    print(f"release: {rel['version']} ({len(rel['assets'])} files)")

    build_static(repo, dist, rel)
    build_docs(repo, dist)
    print(f"built {dist}")


if __name__ == "__main__":
    main()
