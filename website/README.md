# curvis.org

The Curvis website: a home page, a download page and the documentation. It is a static
site, built by `build.py` and hosted free on GitHub Pages at curvis.org.

| Page | Comes from |
| --- | --- |
| `/` home | `static/index.html` |
| `/download/` | `static/download/index.html`; the files and sizes from the latest GitHub release |
| `/docs/` | The repo's `docs/getting-started.md`, `docs/user-guide/`, `docs/models.md`, `docs/validation-report.md` (+ PDF) and `CHANGELOG.md`, built with MkDocs Material |
| Screenshots, logo | `docs/user-guide/images/` and `src/curvis/ui/icons/` in the repo |
| Headline numbers (48 analyses, 905 fixtures …) | The summary line of `docs/validation-report.md` |
| The list of analyses on the home page | `docs/user-guide/analyses.md`: the tables of *Compare groups* and *Fit a curve*, the sub-sections of *Fit a curve*, and the bold names under *Survival* |

Nothing about features is typed twice: edit the user guide in the repo, cut a release,
and the site follows. The download page also asks GitHub for the latest release when
it loads, so it is right even before the site is rebuilt.

## Search engines

The build adds, on every release:

- `sitemap.xml` (every page and the validation-report PDF) and `robots.txt` pointing to it.
- A canonical link, a unique title and description, and link-preview tags on every page.
  Docs titles and the descriptions that a page's first paragraph doesn't cover are in
  `SEO_TITLES` and `DESCRIPTIONS` in `build.py`; add one when you add a docs page.
- schema.org data (`SoftwareApplication`, `Organization`, `WebSite`) on the home and
  download pages, with the current version. Google shows the software rich result only
  for apps with real ratings or reviews, so none is added; never add made-up ones.
- `noindex` on the 404 page.

Once: add curvis.org to Google Search Console (Domain property) and Bing Webmaster
Tools, and submit `https://curvis.org/sitemap.xml`. Check the structured data with
Google's Rich Results Test or validator.schema.org.

## Set up (once)

1. Put this folder in the Curvis repo as `website/`, and copy `workflow/website.yml`
   to `.github/workflows/website.yml`.
2. In the repo on GitHub: **Settings › Pages › Build and deployment › Source:
   GitHub Actions**.
3. Run the **Website** workflow once (Actions › Website › Run workflow).
4. **Settings › Pages › Custom domain:** `curvis.org`, then tick **Enforce HTTPS** once
   the certificate is ready (a few minutes to an hour).
5. At your domain registrar, add these DNS records for `curvis.org`:

   | Type | Name | Value |
   | --- | --- | --- |
   | A | @ | 185.199.108.153 |
   | A | @ | 185.199.109.153 |
   | A | @ | 185.199.110.153 |
   | A | @ | 185.199.111.153 |
   | AAAA | @ | 2606:50c0:8000::153 |
   | AAAA | @ | 2606:50c0:8001::153 |
   | AAAA | @ | 2606:50c0:8002::153 |
   | AAAA | @ | 2606:50c0:8003::153 |
   | CNAME | www | curvis-labs.github.io |

6. Recommended: verify the domain for the organization (**curvis-labs › Settings ›
   Pages › Add a domain**), so no other GitHub account can point curvis.org at its site.

After that the site rebuilds by itself when the Release workflow finishes (whether or not
all its steps passed) and when `website/` changes on main. A new docs page is left out until the
release that has it.

## Build locally

```bash
pip install -r requirements.txt
python build.py --repo ..            # from website/ inside the repo
python -m http.server -d dist 8000   # open http://localhost:8000
```

`--offline` takes the version from `CHANGELOG.md` instead of the GitHub API.

## When something changes

- **A release with a star feature:** the home page's hero shows the newest feature's
  screenshot (`layout` in `SHOTS`), a "New in 1.7" badge and a section about it
  (`id="layouts"` in `static/index.html`). The badge shows only while 1.7.x is the latest
  release; for the next star feature, change `FEATURED` in `build.py` and the section.
- **A release adds an analysis:** it appears on the home page by itself, with the first
  sentence of its text in the guide. The build log says "no short text in SHORT" for it;
  add a shorter text to `SHORT` in `build.py` if that sentence reads badly.
- **New screenshots:** `build.py` crops some of them (`SHOTS`). Check the crops still
  frame the right part after `scripts/user_guide_screenshots.py` runs.
- **Signed installers** (roadmap step 7.2): remove the "not code-signed" note and the
  SmartScreen / Open Anyway steps from `static/download/index.html`.
- **New installer** (an Intel Mac build, ARM Linux): add it to `PLATFORMS` in
  `static/assets/site.js` and `CARDS` in `build.py`, and update the requirements table.
- **Arch Linux (AUR) available:** set `HIDE_ARCH_LINUX = False` in `build.py` and add
  the `yay -S curvis-bin` line back to `static/download/index.html`, next to "Older
  versions …", and "or AUR" to the Linux row of the requirements table.
- **MkDocs 2.0** will break Material for MkDocs; `requirements.txt` pins 1.6.1.
