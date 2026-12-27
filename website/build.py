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
    "layout": None,  # the hero: a finished multi-panel figure
    "graph-panel": (0, 0, 2200, 1100),  # hero: table and fitted curve, no empty rows
    "categories": (0, 0, 1480, 560),  # the two-level header of a category table
    "analyze-fit": None,
    "results-panel": (1160, 170, 2200, 900),  # the Results panel alone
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
    "docs/user-guide/layouts.md": "layouts.md",
    "docs/user-guide/projects.md": "projects.md",
    "docs/user-guide/keyboard.md": "keyboard.md",
    "docs/models.md": "models.md",
    "docs/validation-report.md": "validation-report.md",
    "CHANGELOG.md": "changelog.md",
}
SITE = "https://curvis.org"

# The home page's hero shows "New in X.Y" for its featured section while X.Y is the
# current release. When a later release has its own star feature, point this at it
# (and change the section in static/index.html); until then the badge just goes away.
FEATURED = {"since": "1.7", "text": "Multi-panel figures with layouts", "href": "#layouts"}

# Search-result titles for the docs (the page's own heading stays as written in the
# guide). " · Curvis" is added; keep each under about 60 characters in total.
SEO_TITLES = {
    "index.md": "User guide",
    "getting-started.md": "Getting started: from a CSV to a dose-response graph",
    "tables.md": "Data tables, replicate groups and categories",
    "import.md": "Import CSV, Excel and GraphPad Prism files",
    "calculations.md": "Calculated columns, formulas and constants",
    "analyses.md": "t tests, ANOVA, curve fits and survival analysis",
    "graphs.md": "Graphs, comparison brackets and export",
    "layouts.md": "Multi-panel figures for journals, Word and PowerPoint",
    "projects.md": "Projects, autosave, settings and updates",
    "keyboard.md": "Keyboard shortcuts and accessibility",
    "models.md": "Curve-fit equations: 4PL, Michaelis-Menten and more",
    "validation-report.md": "Validation report: statistics compared with R",
    "changelog.md": "Changelog",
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
    m = re.search(
        r"^## (\d+\.\d+\.\d+) — (\d{4}-\d{2}-\d{2})", (repo / "CHANGELOG.md").read_text(), re.M
    )
    if not m:
        sys.exit("CHANGELOG.md has no released version")
    v, date = m.groups()
    tag = f"v{v}"
    names = [
        f"Curvis-{v}-setup.exe",
        f"Curvis-{v}-macos-arm64.dmg",
        f"curvis_{v}_amd64.deb",
        f"Curvis-{v}-x86_64.AppImage",
        "SHA256SUMS.txt",
    ]
    return {
        "version": v,
        "tag": tag,
        "date": date,
        "url": f"{GITHUB}/releases/tag/{tag}",
        "assets": [
            {"name": n, "url": f"{GITHUB}/releases/download/{tag}/{n}", "size": 0} for n in names
        ],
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

    def num(s: str) -> str:  # 1433 -> 1,433, as the report writes some numbers bare
        return f"{int(s.replace(',', '')):,}"

    return {
        "N_ANALYSES": num(m[1]),
        "N_FIXTURES": num(m[2]),
        "N_VALUES": num(m[3]),
        "N_TESTS": num(t[1]) if t else "All",
    }


# ---------------------------------------------------------------- analyses list

# The home page's list of analyses is built from docs/user-guide/analyses.md of the
# release, so a new analysis appears on the site with the release that adds it.
# These short texts replace the guide's longer ones on the home page. An analysis
# without one gets the first sentence of its text in the guide, and the build says so:
# add a short text here when that happens. None leaves an item out.
SHORT = {
    # Compare groups (rows of the guide's table)
    "Descriptive statistics": "n, mean, SD, SEM and CI, median, quartiles, range and CV",
    "Normality tests": "Shapiro-Wilk, D'Agostino-Pearson, Anderson-Darling, Kolmogorov-Smirnov",
    "Correlation": "Pearson or Spearman with confidence intervals, for a pair or a matrix",
    "t test": "Welch's (default), Student's or paired, with the mean difference and its CI",
    "One-way ANOVA": "Ordinary or repeated measures; Tukey, Dunnett or Holm",
    "Two-way ANOVA": "Ordinary or repeated measures; Tukey, Dunnett, Šídák or Bonferroni "
    "comparisons of the cells",
    "Mann-Whitney test": "Two groups, non-parametric",
    "Wilcoxon signed-rank test": "Two matched groups, with the Hodges-Lehmann estimate",
    "Kruskal-Wallis test": "Three or more groups, with Dunn's test",
    "Friedman test": "Three or more matched groups, with Dunn's test",
    # Fit a curve (sub-sections of the guide; the model table is used as written)
    "Confidence intervals of the parameters": "Profile-likelihood intervals, or symmetric "
    "ones from the standard error",
    "Binding, two phases and inhibition": None,  # the model table already lists these
    "Sharing parameters and comparing fits": "Share a parameter between series, and test "
    "whether an EC50 differs (F test or AICc)",
    "Weighting and checking a fit": "1/Y, 1/Y², 1/X, 1/X² or 1/SD² weights; runs and "
    "replicates tests, residual plots",
    "Interpolating unknowns from a standard curve": "Read unknowns off ELISA, BCA or qPCR "
    "standard curves",
    "Your own equation": "Type an equation in X when no built-in model fits",
    "Area under the curve": "Trapezoid rule, peaks, and the SE and CI of the net area",
    # Survival (bold names in the guide)
    "Kaplan-Meier survival": "Survival curves with 95% confidence bands",
    "Compare survival curves": "Log-rank (Mantel-Cox) and Gehan-Breslow-Wilcoxon tests",
    "Two curves": "Hazard ratios and the ratio of median survival, each with its CI",
    "Three or more curves": "Log-rank test for trend, and every pair compared, Holm-adjusted",
}
# Shorter names on the home page for the guide's sub-section headings.
LABELS = {
    "Confidence intervals of the parameters": "Confidence intervals",
    "Sharing parameters and comparing fits": "Shared parameters and comparing fits",
    "Weighting and checking a fit": "Weighting and diagnostics",
    "Interpolating unknowns from a standard curve": "Standard curves",
    "Kaplan-Meier survival": "Kaplan-Meier",
}


def plain(md: str) -> str:
    """Markdown to plain text: no links, emphasis or code marks."""
    md = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", md)
    return " ".join(re.sub(r"[*_`]", "", md).split())


def first_sentence(md: str, limit: int = 110) -> str:
    text = plain(md)
    m = re.match(r"(.+?[.:;])(\s|$)", text)
    text = m[1].rstrip(".:;") if m else text
    return text if len(text) <= limit else text[: text.rfind(" ", 0, limit)] + "…"


def short(name: str, fallback_md: str, missing: list[str]) -> str | None:
    if name in SHORT:
        return SHORT[name]
    missing.append(name)
    return first_sentence(fallback_md)


def md_sections(text: str, level: str) -> dict[str, str]:
    """Heading -> body for the headings of one level ("## " or "### ")."""
    parts = re.split(rf"^{level}(.+)$", text, flags=re.M)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts), 2)}


def md_table(body: str) -> list[list[str]]:
    rows = [line for line in body.splitlines() if line.startswith("|")]
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    return [c for c in cells[2:] if c and c[0]]  # without the header and --- rows


def analyses_html(repo: Path) -> str:
    """The three columns of the home page's analyses section."""
    guide = (repo / "docs/user-guide/analyses.md").read_text(encoding="utf-8")
    sec = md_sections(guide, "## ")
    for name in ("Compare groups", "Fit a curve", "Survival"):
        if name not in sec:
            sys.exit(f"analyses.md has no '## {name}' section; update analyses_html()")
    missing: list[str] = []
    cols: list[tuple[str, list[tuple[str, str]]]] = []

    groups = [
        (plain(r[0]), short(plain(r[0]), r[1], missing)) for r in md_table(sec["Compare groups"])
    ]
    cols.append(("Compare groups", groups))

    fit_text = sec["Fit a curve"].split("\n### ", 1)[0]
    # The model table: the section (Linear, Dose-response …) and its fits, without asides.
    fits = [(plain(r[0]), re.sub(r"\s*\([^)]*\)", "", plain(r[1]))) for r in md_table(fit_text)]
    for head, body in md_sections(sec["Fit a curve"], "### ").items():
        text = short(head, body, missing)
        if text is not None:
            fits.append((LABELS.get(head, head), text))
    cols.append(("Fit a curve", fits))

    surv = []
    for m in re.finditer(
        r"^(?:- )?\*\*([^*]+?):?\*\*:?\s*(.*?)(?=\n\s*\n|\n- |\Z)", sec["Survival"], re.M | re.S
    ):
        name = m[1].strip()
        if name[0].isupper() and len(name) < 40:
            surv.append((LABELS.get(name, name), short(name, m[2], missing)))
    cols.append(("Survival", surv))

    for title, items in cols:
        if not items:
            sys.exit(f"found no analyses under '{title}' in analyses.md")
    if missing:
        print("note: no short text in SHORT (build.py) for: " + "; ".join(missing))

    out = ['<div class="cols">']
    for title, items in cols:
        lis = "".join(f"<li>{html.escape(n)}<small>{html.escape(t)}</small></li>" for n, t in items)
        out.append(f'<div class="col"><h3><i></i>{html.escape(title)}</h3><ul>{lis}</ul></div>')
    out.append("</div>")
    return "\n    ".join(out)


# ---------------------------------------------------------------- pages and assets


def fill(text: str, values: dict) -> str:
    for k, v in values.items():
        text = text.replace("{{" + k + "}}", v)
    if left := re.findall(r"\{\{[A-Z_]+\}\}", text):
        sys.exit(f"unfilled placeholders: {sorted(set(left))}")
    return text


def pretty_date(iso: str) -> str:
    y, m, d = map(int, iso.split("-"))
    months = [
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    ]
    return f"{months[m - 1]} {d}, {y}"


def new_badge(rel: dict) -> str:
    """'New in 1.7' above the hero's title, while the featured release is current."""
    if not rel["version"].startswith(FEATURED["since"] + "."):
        return ""
    return (
        f'<a class="badge" href="{FEATURED["href"]}"><b>New in {FEATURED["since"]}</b>'
        f"{html.escape(FEATURED['text'])} →</a>"
    )


def json_ld(rel: dict) -> str:
    """schema.org data for the home and download pages. Google shows its software
    rich result only with real ratings or reviews; never add made-up ones."""
    org = {
        "@type": "Organization",
        "@id": f"{SITE}/#org",
        "name": "Curvis",
        "url": f"{SITE}/",
        "logo": f"{SITE}/assets/logo.svg",
        "sameAs": [GITHUB],
    }
    app = {
        "@type": "SoftwareApplication",
        "@id": f"{SITE}/#app",
        "name": "Curvis",
        "description": "Free, open-source desktop app for analyzing and plotting scientific data: "
        "t tests, ANOVA, dose-response and other curve fits, survival analysis, "
        "publication-ready graphs and multi-panel figures, with every analysis validated "
        "against R.",
        "url": f"{SITE}/",
        "applicationCategory": "UtilitiesApplication",
        "operatingSystem": "Windows 10, Windows 11, macOS 12 or later (Apple silicon), Linux",
        "softwareVersion": rel["version"],
        "dateModified": rel["date"],
        "downloadUrl": f"{SITE}/download/",
        "releaseNotes": rel["url"],
        "screenshot": f"{SITE}/assets/shots/layout.webp",
        "image": f"{SITE}/assets/og.png",
        "license": "https://www.gnu.org/licenses/gpl-3.0.html",
        "isAccessibleForFree": True,
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        "publisher": {"@id": f"{SITE}/#org"},
        "sameAs": [GITHUB],
    }
    site = {
        "@type": "WebSite",
        "@id": f"{SITE}/#site",
        "name": "Curvis",
        "url": f"{SITE}/",
        "publisher": {"@id": f"{SITE}/#org"},
    }
    return json.dumps(
        {"@context": "https://schema.org", "@graph": [site, org, app]}, ensure_ascii=False
    ).replace("</", "<\\/")


def write_sitemap(dist: Path, rel: dict) -> None:
    """One sitemap for the whole site, plus robots.txt pointing to it."""
    urls = [f"{SITE}/", f"{SITE}/download/", f"{SITE}/docs/"]
    for page in sorted((dist / "docs").glob("*.html")):
        if page.name != "index.html":
            urls.append(f"{SITE}/docs/{page.name}")
    if (dist / "docs/validation-report.pdf").exists():
        urls.append(f"{SITE}/docs/validation-report.pdf")
    # Everything on the site changes with a release, so the release date is honest.
    items = "".join(f"<url><loc>{u}</loc><lastmod>{rel['date']}</lastmod></url>\n" for u in urls)
    (dist / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + items + "</urlset>\n"
    )
    (dist / "robots.txt").write_text(f"User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n")


def build_static(repo: Path, dist: Path, rel: dict) -> None:
    values = {
        "VERSION": rel["version"],
        "DATE": pretty_date(rel["date"]),
        "RELEASE_URL": rel["url"],
        "SUMS_URL": next(
            (a["url"] for a in rel["assets"] if a["name"] == "SHA256SUMS.txt"), rel["url"]
        ),
        "RELEASE_JSON": json.dumps(rel).replace("</", "<\\/"),
        "ASSET_CARDS": asset_cards(rel),
        "JSON_LD": json_ld(rel),
        "NEW_BADGE": new_badge(rel),
        "ANALYSES_HTML": analyses_html(repo),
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
    shutil.copy2(
        icons / "curvis_dark.svg", assets / "logo.svg"
    )  # navy tile: shows on the navy header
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
    """1200 x 630 link preview: a layout in the main window on the brand navy, with the name."""
    width, height = 1200, 630
    img = Image.new("RGB", (width, height), "#1d3557")
    shot = Image.open(repo / "docs/user-guide/images/layout.png").convert("RGB")
    shot = shot.resize((760, round(shot.height * 760 / shot.width)), Image.LANCZOS)
    img.paste(shot, (width - 760 + 40, height - shot.height + 60))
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


def first_paragraph(text: str, limit: int = 160) -> str:
    """The page's first paragraph of prose as plain text, cut at a sentence, for
    its meta description."""
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block or block[0] in "#!|<>-*`[" or re.match(r"\d+\.", block):
            continue
        plain = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", block)  # links, images
        plain = re.sub(r"[*_`]", "", plain)
        plain = " ".join(plain.split())
        if len(plain) <= limit:
            return plain
        cut = plain[:limit]
        end = max(cut.rfind(". "), cut.rfind("; "))
        return cut[: end + 1] if end > 60 else cut[: cut.rfind(" ")].rstrip(",;:") + "…"
    return ""


def front_matter(dst: str, text: str) -> str:
    desc = DESCRIPTIONS.get(dst) or first_paragraph(text)
    meta = {"seo_title": SEO_TITLES.get(dst, ""), "description": desc}
    lines = [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items() if v]
    return "---\n" + "\n".join(lines) + "\n---\n\n" + text


# Pages whose first paragraph doesn't describe them well.
DESCRIPTIONS = {
    "getting-started.md": "Install Curvis, import a CSV file, fit a dose-response curve and read "
    "its EC50, then export a graph for your paper, in a few minutes.",
    "analyses.md": "Run t tests, ANOVA, non-parametric and normality tests, correlation, "
    "dose-response and other curve fits, and Kaplan-Meier survival in Curvis.",
    "calculations.md": "Calculated columns in Curvis: baseline subtraction, normalize to 0–100%, "
    "fold change and custom formulas, with built-in physical constants.",
    "import.md": "Import CSV, TSV and Excel files into Curvis with a live preview, and open "
    "GraphPad Prism .pzfx and .prism data tables.",
    "index.md": "The Curvis user guide: data tables, importing, formulas, statistical analyses, "
    "curve fits, graphs, projects and keyboard shortcuts.",
    "validation-report.md": "How Curvis results compare with R and the NIST reference datasets, "
    "analysis by analysis, for the current release.",
    "changelog.md": "What changed in each Curvis release: new analyses, graph options, "
    "fixes and file-format changes.",
    "keyboard.md": "Keyboard shortcuts in Curvis, the command palette (Ctrl+K), and "
    "accessibility for screen readers and keyboard-only use.",
}


def build_docs(repo: Path, dist: Path) -> None:
    stage = HERE / "build/docs_src"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    shutil.copytree(repo / "docs/user-guide/images", stage / "images")
    shutil.copy2(repo / "docs/validation-report.pdf", stage / "validation-report.pdf")
    shutil.copytree(
        HERE / "docs-theme/stylesheets", stage / "stylesheets"
    )  # overrides/ is custom_dir
    (stage / "assets").mkdir()
    icons = repo / "src/curvis/ui/icons"
    shutil.copy2(icons / "curvis_dark.svg", stage / "assets/logo.svg")
    shutil.copy2(icons / "curvis_dark.svg", stage / "assets/favicon.svg")
    staged = {"docs/validation-report.pdf"}

    for src, dst in DOC_PAGES.items():
        if not (repo / src).exists():  # new on main, not in the latest release yet
            print(f"note: {src} is not in this release; left out")
            continue
        text = (repo / src).read_text()
        text = rewrite_links(text, src, staged)
        if dst == "index.md":
            # A note for developers, not readers of the site.
            text = re.sub(
                r"\n+The screenshots come from the app itself.*\Z", "\n", text, flags=re.S
            )
        if dst == "changelog.md" and HIDE_ARCH_LINUX:
            text, n = re.subn(
                r"^- \*\*Arch Linux\*\*:.*?\n(?=- |\n|#)", "", text, flags=re.M | re.S
            )
            if not n:
                print("note: no Arch Linux bullet found in CHANGELOG.md")
        if dst == "validation-report.md":
            text = text.replace("; do not edit it by hand", "")
            text = text.replace(
                "# Curvis validation report\n",
                "# Curvis validation report\n\n[Download as PDF](validation-report.pdf)\n",
                1,
            )
        (stage / dst).write_text(front_matter(dst, text))

    subprocess.run(
        [
            sys.executable,
            "-m",
            "mkdocs",
            "build",
            "--clean",
            "-f",
            str(HERE / "mkdocs.yml"),
            "-d",
            str(dist / "docs"),
        ],
        check=True,
    )
    (dist / "docs/404.html").unlink(missing_ok=True)  # the site-wide 404.html covers /docs/
    for f in ("sitemap.xml", "sitemap.xml.gz"):  # the site-wide sitemap covers /docs/
        (dist / "docs" / f).unlink(missing_ok=True)
    home = dist / "docs/index.html"  # links say /docs/, so that is its address
    home.write_text(home.read_text().replace(f"{SITE}/docs/index.html", f"{SITE}/docs/"))


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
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
    write_sitemap(dist, rel)
    print(f"built {dist}")


if __name__ == "__main__":
    main()
