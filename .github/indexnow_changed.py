"""Submit to IndexNow only the pages whose real content changed in this push.

Real content = visible text of the page, title, description, robots, canonical,
image alt text and structured data. CSS, scripts, header, footer and other
design-only changes are ignored.
Usage: python3 indexnow_changed.py <before> <after> [--submit]
       python3 indexnow_changed.py --all [--submit]   (whole sitemap, manual run)
Without --submit it only prints the list.
"""
import json, re, subprocess, sys, time, urllib.error, urllib.request
from html.parser import HTMLParser

HOST = "www.darijamesko.com"
KEY = "38c99b8ba7ce477b9d149c619b1b8bf9"
BASE = f"https://{HOST}/"
ENDPOINT = "https://www.bing.com/indexnow"
SKIP = {"script", "style", "svg", "noscript", "header", "footer", "nav"}
# Related-post cards on blog posts: they change whenever another post is added.
SKIP_SECTION_CLASS = "posts"
VOID = {"img", "br", "meta", "link", "input", "hr", "source", "wbr", "area",
        "base", "col", "embed", "param", "track"}


class Content(HTMLParser):
    def __init__(self, is_post):
        super().__init__(convert_charrefs=True)
        self.out, self.stack, self.skip, self.ld = [], [], 0, None
        self.is_post = is_post

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "meta" and a.get("name") in ("description", "robots"):
            self.out.append(f"{a['name']}={a.get('content', '')}")
        if tag == "meta" and a.get("http-equiv", "").lower() == "refresh":
            self.out.append("refresh=" + a.get("content", ""))
        if tag == "link" and a.get("rel") == "canonical":
            self.out.append("canonical=" + a.get("href", ""))
        if tag == "img" and a.get("alt") and not self.skip:
            self.out.append("alt=" + a["alt"])
        if tag == "script" and a.get("type") == "application/ld+json":
            self.ld = ""
        if tag in VOID:
            return
        s = tag in SKIP or (self.is_post and tag == "section"
                            and SKIP_SECTION_CLASS in a.get("class", "").split())
        self.stack.append((tag, s))
        self.skip += s

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            try:
                self.out.append("ld=" + json.dumps(json.loads(self.ld), sort_keys=True))
            except ValueError:
                self.out.append("ld=" + self.ld)
            self.ld = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                self.skip -= sum(s for _, s in self.stack[i:])
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self.ld is not None:
            self.ld += data
        elif not self.skip:
            self.out.append(data)


def content(html, path):
    p = Content(bool(re.match(r"(sl/)?blog/[^/]+/index\.html$", path)))
    p.feed(html)
    p.close()
    return re.sub(r"\s+", " ", " ".join(p.out)).strip()


def git(*args, ok=False):
    r = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8")
    if r.returncode and not ok:
        sys.exit(f"git {' '.join(args)} failed: {r.stderr}")
    return r.stdout if not r.returncode else None


def url(path):
    return BASE + path[: -len("index.html")]


def noindex(html):
    return bool(html) and bool(re.search(r'<meta[^>]*\bnoindex\b', html, re.I))


def changed(before, after):
    urls = []
    out = git("diff", "--name-only", "--no-renames", "-z", before, after)
    for path in sorted(p for p in out.split("\0") if p):
        if path != "index.html" and not path.endswith("/index.html"):
            continue
        old = git("show", f"{before}:{path}", ok=True)
        new = git("show", f"{after}:{path}", ok=True)
        if noindex(new) and (old is None or noindex(old)):
            continue  # hidden pages stay unannounced
        if old is None or new is None or content(old, path) != content(new, path):
            urls.append(url(path))
    return urls


def wait_until_live(tries=20):
    """Wait for GitHub Pages: the key file must answer before we submit."""
    for _ in range(tries):
        try:
            with urllib.request.urlopen(f"{BASE}{KEY}.txt", timeout=15) as r:
                if r.read().decode().strip() == KEY:
                    return
        except OSError as e:
            print("key file not ready:", e)
        time.sleep(15)
    sys.exit("Key file is not reachable, nothing submitted.")


def submit(urls):
    body = json.dumps({"host": HOST, "key": KEY,
                       "keyLocation": f"{BASE}{KEY}.txt", "urlList": urls}).encode()
    req = urllib.request.Request(ENDPOINT, body,
                                 {"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            code, text = r.status, r.read().decode(errors="replace")
    except urllib.error.HTTPError as e:
        code, text = e.code, e.read().decode(errors="replace")
    print(f"IndexNow answered {code} {text}")
    if code not in (200, 202):
        sys.exit("IndexNow refused the submission. See the code above.")


def sitemap_urls():
    with open("sitemap.xml", encoding="utf-8") as f:
        return re.findall(r"<loc>([^<]+)</loc>", f.read())


def main():
    if "--all" in sys.argv:  # manual run from the Actions tab
        urls = sitemap_urls()
        print(f"Manual run: all {len(urls)} pages of the sitemap")
        if "--submit" in sys.argv:
            wait_until_live()
            submit(urls)
        return
    before, after = sys.argv[1], sys.argv[2]
    if set(before) == {"0"} or git("cat-file", "-e", before + "^{commit}", ok=True) is None:
        before = after + "~1"
    urls = changed(before, after)
    print(f"{len(urls)} page(s) with changed content")
    print("\n".join(urls))
    if urls and "--submit" in sys.argv:
        time.sleep(90)  # GitHub Pages needs about 1 minute to publish
        wait_until_live()
        submit(urls)


if __name__ == "__main__":
    main()
