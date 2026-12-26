"""Build the offline collection from local Git objects, or check a published kit."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / 'docs'
DIST = SITE / 'downloads'
VERSION = 'v1.0.0'
ARCHIVE = f'local-tools-{VERSION}.zip'
TOOLS = json.loads((ROOT / 'sources.json').read_text(encoding='utf-8'))
FILES = (
    'docs/app.js', 'docs/core.js', 'docs/language.js', 'docs/style.css',
    'docs/icon.svg', 'docs/index.html', 'scripts/standalone.js', 'LICENSE',
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sums(files):
    return ''.join(
        f'{hashlib.sha256(data).hexdigest()}  {name}\n'
        for name, data in sorted(files.items())
    ).encode()


def build_tool(repo, revision):
    """Run the reviewed builder on the exact pinned objects, ignoring dirty files."""
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for name in FILES:
            src = subprocess.check_output(
                ['git', '-C', str(repo), 'show', f'{revision}:{name}']
            )
            dst = folder / name
            dst.parent.mkdir(exist_ok=True)
            dst.write_bytes(src)
        return subprocess.check_output(['node', 'scripts/standalone.js'], cwd=folder)


def front_page():
    """Inline the catalog so file URLs don't need any same-origin exceptions."""
    page = (SITE / 'index.html').read_text(encoding='utf-8')
    page = page.replace('<html lang="en">', '<html lang="en" data-offline>')
    page = re.sub(r'    <!-- social-preview -->.*?<!-- /social-preview -->\n', '', page, flags=re.S)
    page = re.sub(r'          <div id="downloads">.*?</div>\n', '', page, flags=re.S)
    page = page.replace('Try a built-in example or unzip the collection and open index.html offline.',
                        'Choose a tool or open its HTML file in the tools folder.')
    css = (SITE / 'index.css').read_text(encoding='utf-8')
    page = page.replace('<link rel="stylesheet" href="index.css" />', f'<style>{css}</style>')
    icon = base64.b64encode((SITE / 'mark.svg').read_bytes()).decode()
    page = page.replace('src="mark.svg"', f'src="data:image/svg+xml;base64,{icon}"')
    page = page.replace('href="mark.svg"', f'href="data:image/svg+xml;base64,{icon}"')
    hashes = []
    for name in ('projects.js', 'index.js'):
        js = (SITE / name).read_text(encoding='utf-8')
        require(not re.search(r'</script|<!--', js, re.I), f'Unexpected markup in {name}')
        digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
        hashes.append(f"'sha256-{digest}'")
        page = page.replace(f'<script src="{name}"></script>', f'<script>{js}</script>')
    page = page.replace("script-src 'self'", "script-src " + ' '.join(hashes))
    require('data-offline>' in page and 'id="downloads"' not in page, 'Review the offline header')
    require('href="index.css"' not in page and '="mark.svg"' not in page, 'Linked asset')
    return page.encode()


def verify_html(name, data):
    page = data.decode('utf-8')
    require('<script src=' not in page, f'{name} has linked scripts')
    require('<style>' in page and 'data:image/svg+xml;base64,' in page, name)
    require(not re.search(r'(?i)<(?:script|link|img)[^>]*\b(?:src|href)="(?!data:)', page),
            f'{name} has an external runtime dependency')
    scripts = re.findall(r'<script>(.*?)</script>', page, re.S)
    require(len(scripts) == (2 if name == 'index.html' else 3), name)
    for js in scripts:
        digest = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
        require(f"'sha256-{digest}'" in page, f'Incorrect script hash in {name}')


def contents(tools):
    entries = {
        'index.html': front_page(),
        'LICENSE': (ROOT / 'LICENSE').read_bytes(),
        'SOURCES.md': (
            '# Offline tools · 离线工具\n\n'
            'Open index.html or any HTML in tools/ with a desktop browser.\n\n'
            '用桌面浏览器打开 index.html 或 tools/ 中任意一个 HTML 文件。\n\n'
            '## Source revisions · 源码版本\n\n' + ''.join(
                f'- [{slug}](https://github.com/anlan666/{slug}/tree/{sha})\n'
                for slug, sha in sorted(TOOLS.items())
            )
        ).encode(),
    }
    for slug, data in tools.items():
        require(b'MIT License' in data, f'Missing license in {slug}')
        entries[f'tools/{slug}.html'] = data
    for file, data in entries.items():
        if file.endswith('.html'):
            verify_html(file, data)
    entries['SHA256SUMS'] = sums(entries)
    return entries


def packed(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for path, data in sorted(entries.items()):
            entry = zipfile.ZipInfo('local-tools/' + path, date_time=(2026, 12, 26, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('clones', type=Path, nargs='?', help='Directory of reviewed tool repositories')
    parser.add_argument('--check', action='store_true', help='Verify the kit without rebuilding it')
    args = parser.parse_args()
    if args.check == (args.clones is not None):
        parser.error('Specify a directory of clones or --check.')
    require(len(TOOLS) == 10, 'Expected ten revisions')
    tools = {}
    for slug, sha in TOOLS.items():
        require(re.fullmatch('[a-z][a-z0-9-]+', slug) and re.fullmatch('[0-9a-f]{40}', sha),
                'Invalid source entry')
        if args.check:
            tools[slug] = (DIST / VERSION / f'{slug}.html').read_bytes()
        else:
            tools[slug] = build_tool(args.clones / slug, sha)
    entries = contents(tools)
    files = {f'{VERSION}/{slug}.html': data for slug, data in tools.items()}
    if args.check:
        files[ARCHIVE] = (DIST / ARCHIVE).read_bytes()
        require(sums(files) == (DIST / 'SHA256SUMS').read_bytes(), 'Bad download digest')
        with zipfile.ZipFile(io.BytesIO(files[ARCHIVE])) as z:
            expected = {'local-tools/' + path: data for path, data in entries.items()}
            require(sorted(z.namelist()) == sorted(expected), 'Unexpected archive entries')
            for path, data in expected.items():
                info = z.getinfo(path)
                require(info.file_size == len(data) and z.read(path) == data, f'Mismatch in {path}')
    else:
        files[ARCHIVE] = packed(entries)
        files['SHA256SUMS'] = sums(files)
        (DIST / VERSION).mkdir(parents=True, exist_ok=True)
        for file, data in files.items():
            (DIST / file).write_bytes(data)
    print(f'{ARCHIVE}  {len(files[ARCHIVE]):,} bytes  {len(tools)} tools')


if __name__ == '__main__':
    main()
