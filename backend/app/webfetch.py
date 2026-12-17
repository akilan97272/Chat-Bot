"""Fetching and text extraction. Every address is checked and pinned before connecting."""
import asyncio, ipaddress, os, socket
from html.parser import HTMLParser
from urllib.parse import urljoin
import httpx

TIMEOUT = float(os.getenv("WEB_TIMEOUT", "10"))
MAX_BYTES = int(os.getenv("WEB_MAX_BYTES", "2000000"))
TRANSPORT = None  # tests inject a mock here
VERIFY = True     # TLS verification; tests supply a context trusting a local certificate
PORTS = (None, 80, 443)
BLOCKED = [ipaddress.ip_network(n) for n in ("::/96", "64:ff9b::/96", "2002::/16", "2001::/32")]  # can tunnel to IPv4

class FetchError(Exception):
    pass

async def resolve(host):
    found = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [f[4][0] for f in found]

def public(ip):
    a = ipaddress.ip_address(ip.split("%")[0])
    a = getattr(a, "ipv4_mapped", None) or a
    return a.is_global and not a.is_multicast and not any(a.version == n.version and a in n for n in BLOCKED)

async def pinned(url):
    u = httpx.URL(url)
    if u.scheme not in ("http", "https") or not u.host or u.userinfo or u.port not in PORTS:
        raise FetchError("Only plain http(s) addresses on ports 80 or 443 are allowed")
    try:
        ips = await resolve(u.host)
    except OSError:
        raise FetchError("The host name could not be resolved")
    if not ips or not all(public(ip) for ip in ips):
        raise FetchError("That address is private or internal")
    return u, ips[0]

class Reader(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "aside", "form", "noscript", "svg", "iframe", "template"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip, self.in_title = [], 0, False
        self.title = self.canonical = self.published = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href") or ""
        elif tag == "meta" and a.get("property") == "article:published_time":
            self.published = (a.get("content") or "")[:10]
        elif tag in ("h1", "h2", "h3"):
            self.parts.append("\n## ")
        elif tag in ("p", "li", "br", "div", "tr", "pre"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)

def extract(body, url, html=True):
    if not html:
        return {"url": url, "title": url, "published": "", "text": body}
    r = Reader()
    r.feed(body)
    lines = (" ".join(line.split()) for line in "".join(r.parts).split("\n"))
    canonical = urljoin(url, r.canonical) if r.canonical else url
    # A page may not relabel itself as another site.
    if httpx.URL(canonical).host != httpx.URL(url).host:
        canonical = url
    return {"url": canonical, "title": r.title.strip()[:200] or url, "published": r.published,
            "text": "\n".join(x for x in lines if x and x != "##")}

async def _get(url):
    async with httpx.AsyncClient(timeout=TIMEOUT, trust_env=False, transport=TRANSPORT, verify=VERIFY) as client:
        for _ in range(4):
            u, ip = await pinned(url)  # re-checked on every redirect
            request = client.build_request("GET", u.copy_with(host=ip), extensions={"sni_hostname": u.host},
                headers={"Host": u.netloc.decode(), "Accept-Encoding": "identity", "User-Agent": "JARVIS/3.4"})
            r = await client.send(request, stream=True)
            try:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                if r.status_code != 200:
                    raise FetchError(f"The site returned HTTP {r.status_code}")
                kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
                if kind not in ("text/html", "application/xhtml+xml", "text/plain", "text/markdown"):
                    raise FetchError("Unsupported content type")
                if r.headers.get("content-encoding", "identity") != "identity":
                    raise FetchError("The site sent compressed content, which is not accepted")
                data = bytearray()
                async for chunk in r.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        raise FetchError("The page is too large")
                page = extract(data.decode(r.encoding or "utf-8", "replace"), url, "html" in kind)
                if not page["text"]:
                    raise FetchError("No readable text on the page")
                return page
            finally:
                await r.aclose()
    raise FetchError("Too many redirects")

async def fetch(url):
    try:
        return await asyncio.wait_for(_get(url), TIMEOUT * 1.5)
    except (httpx.HTTPError, httpx.InvalidURL, asyncio.TimeoutError, LookupError):
        raise FetchError("The page could not be retrieved in time")
