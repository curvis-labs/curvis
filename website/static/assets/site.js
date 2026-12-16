// curvis.org — download buttons.
// build.py writes the latest release into window.CURVIS_RELEASE when the site is built.
// On load the page also asks GitHub for the latest release, so a release published after
// the last site build still shows up. If GitHub can't be reached, the built-in data stays.
{
  const REPO = 'curvis-labs/curvis';

  const PLATFORMS = {
    windows: { label: 'Windows', test: n => /setup\.exe$/i.test(n), note: 'Windows 10 or 11, 64-bit' },
    mac: { label: 'macOS', test: n => /macos.*\.dmg$/i.test(n), note: 'Apple silicon (M1 or later), macOS 12 or later' },
    deb: { label: 'Debian / Ubuntu', test: n => /\.deb$/i.test(n), note: '64-bit (amd64)' },
    appimage: { label: 'Linux AppImage', test: n => /\.AppImage$/i.test(n), note: 'Any 64-bit Linux distribution' },
  };

  const detectOS = () => {
    const p = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || '';
    const ua = navigator.userAgent || '';
    if (/iPhone|iPad|Android/i.test(ua)) return null;
    if (/win/i.test(p) || /Windows/i.test(ua)) return 'windows';
    if (/mac/i.test(p) || /Mac OS X/i.test(ua)) return 'mac';
    if (/linux/i.test(p) || /Linux/i.test(ua)) {
      return /Ubuntu|Debian/i.test(ua) ? 'deb' : 'appimage';
    }
    return null;
  };

  const fmtSize = b => (b ? (b / 1048576).toFixed(0) + ' MB' : '');
  const fmtDate = s => {
    if (!s) return '';
    const [y, m, d] = s.slice(0, 10).split('-').map(Number);
    return new Date(y, m - 1, d).toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' });
  };

  const assetFor = (rel, key) => rel.assets.find(a => PLATFORMS[key].test(a.name));

  const setText = (sel, text) => document.querySelectorAll(sel).forEach(el => { el.textContent = text; });

  function render(rel) {
    if (!rel || !rel.version) return;
    setText('[data-version]', rel.version);
    setText('[data-date]', fmtDate(rel.date));
    document.querySelectorAll('[data-notes]').forEach(a => { a.href = rel.url; });

    const os = detectOS();
    document.querySelectorAll('[data-download-main]').forEach(btn => {
      const a = os && assetFor(rel, os);
      const label = btn.querySelector('[data-label]');
      if (a) {
        btn.href = a.url;
        if (label) label.textContent = 'Download for ' + PLATFORMS[os].label;
      } else {
        btn.href = btn.dataset.fallback || 'download/';
        if (label) label.textContent = 'Download Curvis';
      }
    });

    // Download page: one card per platform, the visitor's own first.
    const list = document.getElementById('dl-list');
    if (list) {
      const keys = Object.keys(PLATFORMS);
      if (os) keys.sort((a, b) => (b === os) - (a === os));
      list.textContent = '';
      for (const key of keys) {
        const a = assetFor(rel, key);
        if (!a) continue;
        const card = document.createElement('a');
        card.className = 'dl-card' + (key === os ? ' mine' : '');
        card.href = a.url;
        const h = document.createElement('strong');
        h.textContent = PLATFORMS[key].label;
        const n = document.createElement('span');
        n.className = 'note';
        n.textContent = PLATFORMS[key].note;
        const f = document.createElement('code');
        f.textContent = a.name;
        const s = document.createElement('span');
        s.className = 'size';
        s.textContent = [key === os ? 'Your computer' : '', fmtSize(a.size)].filter(Boolean).join(' · ');
        card.append(h, n, f, s);
        list.append(card);
      }
      const sums = rel.assets.find(a => a.name === 'SHA256SUMS.txt');
      document.querySelectorAll('[data-sums]').forEach(el => { if (sums) el.href = sums.url; });
    }
  }

  const fromGitHub = r => ({
    version: r.tag_name.replace(/^v/, ''),
    tag: r.tag_name,
    date: r.published_at,
    url: r.html_url,
    assets: r.assets.map(a => ({ name: a.name, url: a.browser_download_url, size: a.size })),
  });

  const newer = (a, b) => {
    const pa = a.split('.').map(Number), pb = b.split('.').map(Number);
    for (let i = 0; i < 3; i++) if ((pa[i] || 0) !== (pb[i] || 0)) return (pa[i] || 0) > (pb[i] || 0);
    return false;
  };

  const built = window.CURVIS_RELEASE;
  render(built);

  if (document.querySelector('[data-download-main], #dl-list')) {
    fetch(`https://api.github.com/repos/${REPO}/releases/latest`, { headers: { Accept: 'application/vnd.github+json' } })
      .then(r => (r.ok ? r.json() : null))
      .then(r => {
        if (!r || !r.tag_name) return;
        const live = fromGitHub(r);
        // Take GitHub's data when it is newer, or when it adds file sizes the build lacked.
        if (!built || newer(live.version, built.version) || live.version === built.version) render(live);
      })
      .catch(() => {});
  }
}
