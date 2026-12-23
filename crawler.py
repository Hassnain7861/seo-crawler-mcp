"""Small technical-SEO crawler. Standard library only (Python 3.9+)."""
import concurrent.futures as cf
import gzip
import hashlib
import io
import json
import re
import time
import urllib.error
import urllib.request
import urllib.robotparser
import xml.etree.ElementTree as ET
from collections import defaultdict
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

USER_AGENT = "SeoCrawlerMCP/1.0"
MAX_BYTES = 5_000_000
SKETCH_SIZE = 256
NEAR_DUPLICATE_LIMIT = 1000  # pairwise comparison gets slow past this
SKIPPED_EXTENSIONS = re.compile(
    r"\.(jpe?g|png|gif|webp|avif|svg|ico|css|js|pdf|zip|mp4|mp3|woff2?|ttf|xml|txt)$", re.I
)


def normalize(url):
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    if (scheme == "http" and netloc.endswith(":80")) or (scheme == "https" and netloc.endswith(":443")):
        netloc = netloc.rsplit(":", 1)[0]
    path = parts.path or "/"
    path = urllib.request.quote(path, safe="/%:@!$&'()*+,;=-._~")
    query = urllib.request.quote(parts.query, safe="/%:@!$&'()*+,;=-._~?")
    return urlunsplit((scheme, netloc, path, query, ""))


def site_key(url):
    netloc = urlsplit(url).netloc.lower()
    return netloc[4:] if netloc.startswith("www.") else netloc


def resolve(base, href):
    """Absolute http(s) URL for href, or None."""
    try:
        url = urljoin(base, href.strip())
        if urlsplit(url).scheme.lower() not in ("http", "https"):
            return None
        return normalize(url)
    except ValueError:
        return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def fetch(url, timeout=20):
    """One request, redirects not followed."""
    started = time.time()
    result = {"status": 0, "headers": {}, "body": b"", "ms": 0, "error": None}
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    try:
        try:
            response = _OPENER.open(request, timeout=timeout)
        except urllib.error.HTTPError as error:
            response = error
        result["status"] = response.getcode()
        headers = {}
        for name, value in response.headers.items():
            name = name.lower()
            headers[name] = headers[name] + ", " + value if name in headers else value
        result["headers"] = headers
        body = response.read(MAX_BYTES)
        if headers.get("content-encoding", "").lower() == "gzip":
            body = gzip.GzipFile(fileobj=io.BytesIO(body)).read(MAX_BYTES)
        result["body"] = body
    except Exception as error:  # network errors must not stop the crawl
        result["error"] = "%s: %s" % (type(error).__name__, error)
    result["ms"] = int((time.time() - started) * 1000)
    return result


class PageParser(HTMLParser):
    HIDDEN = ("script", "style", "noscript", "template", "svg")
    BOILERPLATE = ("nav", "header", "footer", "aside")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.titles, self.h1, self.links, self.images, self.canonicals = [], [], [], [], []
        self.jsonld, self.resources = [], []
        self.description = self.robots = self.lang = self.base = None
        self.viewport = False
        self.og = 0
        self.h2 = 0
        self.text, self.main_text = [], []
        self._depth = defaultdict(int)
        self._title = self._h1 = self._link = self._jsonld = None

    def handle_starttag(self, tag, attributes):
        a = {k: (v or "") for k, v in attributes}
        hidden = any(self._depth[t] for t in ("noscript", "template", "svg"))
        if tag == "html":
            self.lang = a.get("lang") or None
        elif tag == "base" and a.get("href"):
            self.base = a["href"]
        elif tag == "title" and not hidden:
            self._title = []
        elif tag == "meta":
            name = a.get("name", "").lower()
            if name == "description":
                self.description = a.get("content", "").strip()
            elif name in ("robots", "googlebot"):
                self.robots = ((self.robots + ", ") if self.robots else "") + a.get("content", "").lower()
            elif name == "viewport":
                self.viewport = True
            if a.get("property", "").lower().startswith("og:"):
                self.og += 1
        elif tag == "link":
            rel = a.get("rel", "").lower().split()
            if "canonical" in rel and a.get("href"):
                self.canonicals.append(a["href"])
            if "stylesheet" in rel:
                self.resources.append(a.get("href", ""))
        elif tag == "h1":
            self._h1 = []
        elif tag == "h2":
            self.h2 += 1
        elif tag == "a" and a.get("href"):
            self._link = {"href": a["href"], "text": [], "rel": a.get("rel", "").lower()}
            self.links.append(self._link)
        elif tag == "img":
            src = a.get("src") or a.get("data-src") or ""
            self.images.append({"src": src, "alt": a.get("alt") if "alt" in a else None})
            self.resources.append(src)
            if self._link is not None and a.get("alt"):
                self._link["text"].append(a["alt"])
        elif tag in ("script", "iframe"):
            if a.get("src"):
                self.resources.append(a["src"])
            if tag == "script" and a.get("type", "").lower() == "application/ld+json":
                self._jsonld = []
        if tag in self.HIDDEN or tag in self.BOILERPLATE:
            self._depth[tag] += 1

    def handle_endtag(self, tag):
        if tag == "title" and self._title is not None:
            self.titles.append(" ".join("".join(self._title).split()))
            self._title = None
        elif tag == "h1" and self._h1 is not None:
            self.h1.append(" ".join("".join(self._h1).split()))
            self._h1 = None
        elif tag == "a":
            self._link = None
        elif tag == "script" and self._jsonld is not None:
            self.jsonld.append("".join(self._jsonld))
            self._jsonld = None
        if self._depth.get(tag):
            self._depth[tag] -= 1

    def handle_data(self, data):
        if self._jsonld is not None:
            self._jsonld.append(data)
            return
        if self._title is not None:
            self._title.append(data)
            return
        if any(self._depth[t] for t in self.HIDDEN):
            return
        if self._h1 is not None:
            self._h1.append(data)
        if self._link is not None:
            self._link["text"].append(data)
        self.text.append(data)
        if not any(self._depth[t] for t in self.BOILERPLATE):
            self.main_text.append(data)


def schema_types(blocks):
    types, invalid = set(), 0

    def walk(node):
        if isinstance(node, dict):
            kind = node.get("@type")
            for value in kind if isinstance(kind, list) else [kind]:
                if isinstance(value, str):
                    types.add(value)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for block in blocks:
        try:
            walk(json.loads(block))
        except (ValueError, RecursionError):
            invalid += 1
    return sorted(types), invalid


def sketch(words):
    """Bottom-k sketch of 5-word shingles, used to estimate Jaccard similarity."""
    hashes = set()
    for i in range(len(words) - 4):
        shingle = " ".join(words[i:i + 5]).encode("utf-8")
        hashes.add(int.from_bytes(hashlib.blake2b(shingle, digest_size=8).digest(), "big"))
    return sorted(hashes)[:SKETCH_SIZE]


def similarity(a, b):
    if not a or not b:
        return 0.0
    set_a, set_b = set(a), set(b)
    union = sorted(set_a | set_b)[:SKETCH_SIZE]
    return sum(1 for h in union if h in set_a and h in set_b) / len(union)


def build_page(url, response):
    headers = response["headers"]
    page = {
        "url": url,
        "status": response["status"],
        "ms": response["ms"],
        "bytes": len(response["body"]),
        "content_type": headers.get("content-type", "").split(";")[0].strip().lower(),
        "x_robots": headers.get("x-robots-tag", "").lower() or None,
        "error": response["error"],
        "redirect_to": None,
        "is_html": False,
        "links": [],
    }
    if 300 <= page["status"] < 400 and headers.get("location"):
        page["redirect_to"] = resolve(url, headers["location"])
    if page["status"] != 200 or "html" not in page["content_type"]:
        return page

    match = re.search(r"charset=([\w-]+)", headers.get("content-type", ""), re.I)
    charset = match.group(1) if match else "utf-8"
    try:
        html = response["body"].decode(charset, "replace")
    except LookupError:
        html = response["body"].decode("utf-8", "replace")
    parser = PageParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception as error:  # badly broken markup
        page["error"] = "parse: %s" % error

    base = resolve(url, parser.base) if parser.base else url
    base = base or url
    words = re.findall(r"\w+", " ".join(parser.text).lower())
    main_words = re.findall(r"\w+", " ".join(parser.main_text).lower())
    types, invalid = schema_types(parser.jsonld)
    for link in parser.links:
        target = resolve(base, link["href"])
        if target:
            page["links"].append({
                "url": target,
                "anchor": " ".join("".join(link["text"]).split())[:120],
                "nofollow": "nofollow" in link["rel"],
            })
    page.update({
        "is_html": True,
        "titles": parser.titles,
        "title": parser.titles[0] if parser.titles else "",
        "description": parser.description or "",
        "robots": parser.robots,
        "canonicals": [c for c in (resolve(base, c) for c in parser.canonicals) if c],
        "h1": parser.h1,
        "h2_count": parser.h2,
        "words": len(words),
        "main_words": len(main_words),
        "content_hash": hashlib.sha1(" ".join(main_words).encode("utf-8")).hexdigest() if main_words else None,
        "sketch": sketch(main_words),
        "images": len(parser.images),
        "images_missing_alt": [i["src"][:200] for i in parser.images if i["alt"] is None][:50],
        "schema_types": types,
        "invalid_jsonld": invalid,
        "viewport": parser.viewport,
        "lang": parser.lang,
        "og_tags": parser.og,
        "mixed_content": [r[:200] for r in parser.resources if r.lower().startswith("http://")][:20]
        if url.startswith("https://") else [],
    })
    return page


def read_sitemaps(urls, limit):
    found, seen, errors, queue = [], set(), [], list(urls)
    while queue and len(seen) < 50 and len(found) < limit:
        sitemap_url = queue.pop(0)
        if sitemap_url in seen:
            continue
        seen.add(sitemap_url)
        response = fetch(sitemap_url)
        if 300 <= response["status"] < 400 and response["headers"].get("location"):
            target = resolve(sitemap_url, response["headers"]["location"])
            if target:
                queue.append(target)
            continue
        if response["status"] != 200:
            errors.append("%s returned %s" % (sitemap_url, response["status"] or response["error"]))
            continue
        body = response["body"]
        try:
            if body[:2] == b"\x1f\x8b":
                body = gzip.GzipFile(fileobj=io.BytesIO(body)).read(MAX_BYTES)
            if b"<!DOCTYPE" in body[:2000].upper():
                raise ValueError("DOCTYPE not allowed")
            root = ET.fromstring(body)
        except Exception as error:
            errors.append("%s could not be parsed: %s" % (sitemap_url, error))
            continue
        locations = [(e.text or "").strip() for e in root.iter() if e.tag.split("}")[-1] == "loc"]
        if root.tag.endswith("sitemapindex"):
            queue.extend(locations)
        else:
            for location in locations:
                target = resolve(sitemap_url, location)
                if target:
                    found.append(target)
    return list(dict.fromkeys(found))[:limit], errors


def crawl(start_url, max_urls=500, use_sitemap=True, respect_robots=True, concurrency=5, delay_ms=0):
    start = normalize(start_url if "://" in start_url else "https://" + start_url)
    if urlsplit(start).scheme not in ("http", "https") or not urlsplit(start).netloc:
        raise ValueError("url must be an http(s) address, e.g. https://example.com/")
    key = site_key(start)
    origin = "%s://%s" % (urlsplit(start).scheme, urlsplit(start).netloc)

    robots = urllib.robotparser.RobotFileParser()
    response = fetch(origin + "/robots.txt")
    robots_text = response["body"].decode("utf-8", "replace") if response["status"] == 200 else ""
    robots.parse(robots_text.splitlines())

    sitemap_urls, sitemap_errors = [], []
    if use_sitemap:
        declared = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots_text)
        sitemap_urls, sitemap_errors = read_sitemaps(declared or [origin + "/sitemap.xml"], max_urls)

    pages, seen, blocked = {}, {start}, []
    frontier, depth, sitemap_added, truncated = [start], 0, False, False

    def one(url):
        if delay_ms:
            time.sleep(delay_ms / 1000.0)
        return build_page(url, fetch(url))

    with cf.ThreadPoolExecutor(max_workers=max(1, min(concurrency, 10))) as pool:
        while True:
            if not frontier:
                if sitemap_added:
                    break
                sitemap_added, depth = True, None
                frontier = [u for u in sitemap_urls if u not in seen and site_key(u) == key]
                seen.update(frontier)
                continue
            allowed = []
            for url in frontier:
                if respect_robots and not robots.can_fetch(USER_AGENT, url):
                    blocked.append(url)
                else:
                    allowed.append(url)
            room = max_urls - len(pages)
            if len(allowed) > room:
                allowed, truncated = allowed[:room], True
            following = []
            for page in pool.map(one, allowed):
                page["depth"] = depth
                pages[page["url"]] = page
                targets = [page["redirect_to"]] if page["redirect_to"] else []
                targets += [link["url"] for link in page["links"]]
                for target in targets:
                    if (target not in seen and site_key(target) == key
                            and not SKIPPED_EXTENSIONS.search(urlsplit(target).path)):
                        seen.add(target)
                        following.append(target)
            if len(pages) >= max_urls:
                truncated = truncated or bool(following)
                break
            frontier = following
            if depth is not None:
                depth += 1

    data = {
        "start_url": start,
        "site": key,
        "crawled_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "max_urls": max_urls,
        "truncated": truncated,
        "robots_found": bool(robots_text),
        "blocked": blocked,
        "sitemap_urls": sitemap_urls,
        "sitemap_errors": sitemap_errors,
        "pages": pages,
    }
    data["issues"] = find_issues(data)
    return data


def inlinks(data):
    result = defaultdict(list)
    for source, page in data["pages"].items():
        for link in page["links"]:
            if link["url"] != source:
                result[link["url"]].append({"from": source, "anchor": link["anchor"], "nofollow": link["nofollow"]})
    return result


def noindex(page):
    return "noindex" in (page.get("robots") or "") or "noindex" in (page.get("x_robots") or "")


def indexable(page):
    return (page["is_html"] and not noindex(page)
            and (not page["canonicals"] or page["url"] in page["canonicals"]))


def similar_pairs(data, threshold, url_contains=None):
    pages = [p for p in data["pages"].values()
             if indexable(p) and p["sketch"] and (not url_contains or url_contains in p["url"])]
    pages = pages[:NEAR_DUPLICATE_LIMIT]
    pairs = []
    for i, a in enumerate(pages):
        for b in pages[i + 1:]:
            score = similarity(a["sketch"], b["sketch"])
            if score >= threshold:
                pairs.append((round(score, 3), a["url"], b["url"]))
    pairs.sort(reverse=True)
    return pairs


def find_issues(data):
    issues = []
    pages = data["pages"]
    links_in = inlinks(data)

    def add(kind, severity, url, detail=""):
        issues.append({"type": kind, "severity": severity, "url": url, "detail": detail})

    def sources(url):
        found = sorted({link["from"] for link in links_in.get(url, [])})
        return "linked from %d page(s): %s" % (len(found), ", ".join(found[:5])) if found else "no internal links to it"

    duplicates = {"title": defaultdict(list), "description": defaultdict(list),
                  "h1": defaultdict(list), "content": defaultdict(list)}
    sitemap = set(data["sitemap_urls"])
    # linked directly, or the destination of a redirect that is linked
    reached = set()
    for url in links_in:
        while url and url not in reached:
            reached.add(url)
            url = pages.get(url, {}).get("redirect_to")

    for url, page in pages.items():
        status = page["status"]
        if status == 0:
            add("fetch_error", "high", url, page["error"] or "")
        elif status >= 400:
            add("broken_url", "high", url, "HTTP %s, %s" % (status, sources(url)))
        elif 300 <= status < 400:
            chain, target = [url], page["redirect_to"]
            while target and target not in chain and len(chain) < 10:
                chain.append(target)
                target = pages.get(target, {}).get("redirect_to")
            if target in chain:
                add("redirect_loop", "high", url, " -> ".join(chain + [target]))
            elif len(chain) > 2:
                add("redirect_chain", "medium", url, " -> ".join(chain))
            if links_in.get(url):
                add("internal_link_to_redirect", "medium", url,
                    "%s -> %s, %s" % (status, page["redirect_to"], sources(url)))
        if url in sitemap and (status != 200 or (page["is_html"] and not indexable(page))):
            add("non_indexable_url_in_sitemap", "medium", url, "HTTP %s" % status)
        if not page["is_html"]:
            continue

        if noindex(page):
            add("noindex", "medium", url, page.get("robots") or page.get("x_robots"))
        canonicals = page["canonicals"]
        if not canonicals:
            add("missing_canonical", "medium", url)
        elif len(set(canonicals)) > 1:
            add("multiple_canonicals", "medium", url, ", ".join(canonicals))
        elif canonicals[0] != url:
            add("canonicalised_to_other_url", "medium", url, canonicals[0])
        if page["ms"] > 1500:
            add("slow_response", "low", url, "%d ms" % page["ms"])
        if not indexable(page):
            continue

        title, description = page["title"], page["description"]
        if not title:
            add("missing_title", "high", url)
        else:
            duplicates["title"][title.lower()].append(url)
            if len(title) > 60:
                add("title_too_long", "low", url, "%d chars: %s" % (len(title), title))
            elif len(title) < 30:
                add("title_too_short", "low", url, "%d chars: %s" % (len(title), title))
        if len(page["titles"]) > 1:
            add("multiple_titles", "medium", url, " | ".join(page["titles"]))
        if not description:
            add("missing_meta_description", "medium", url)
        else:
            duplicates["description"][description.lower()].append(url)
            if len(description) > 160:
                add("meta_description_too_long", "low", url, "%d chars" % len(description))
            elif len(description) < 70:
                add("meta_description_too_short", "low", url, "%d chars" % len(description))
        h1 = [h for h in page["h1"] if h]
        if not h1:
            add("missing_h1", "medium", url)
        else:
            duplicates["h1"][h1[0].lower()].append(url)
            if len(h1) > 1:
                add("multiple_h1", "low", url, " | ".join(h1))
        if page["content_hash"]:
            duplicates["content"][page["content_hash"]].append(url)
        if page["words"] < 300:
            add("thin_content", "low", url, "%d words" % page["words"])
        if page["images_missing_alt"]:
            add("images_missing_alt", "low", url, "%d image(s)" % len(page["images_missing_alt"]))
        if not page["images"]:
            add("no_img_tags", "low", url)
        if not page["schema_types"]:
            add("no_structured_data", "low", url)
        if page["invalid_jsonld"]:
            add("invalid_jsonld", "medium", url, "%d block(s) do not parse" % page["invalid_jsonld"])
        if not page["viewport"]:
            add("missing_viewport", "medium", url)
        if not page["lang"]:
            add("missing_html_lang", "low", url)
        if not page["og_tags"]:
            add("missing_open_graph", "low", url)
        if page["mixed_content"]:
            add("mixed_content", "medium", url, ", ".join(page["mixed_content"][:3]))
        if url != data["start_url"] and url not in reached:
            add("orphan_page", "medium", url, "no internal links to it")
        if sitemap and url not in sitemap:
            add("not_in_sitemap", "low", url)
        if page["depth"] is not None and page["depth"] > 3:
            add("deep_page", "low", url, "%d clicks from start" % page["depth"])

    for field, groups in duplicates.items():
        for urls in groups.values():
            if len(urls) > 1:
                for url in urls:
                    others = [u for u in urls if u != url]
                    add("duplicate_" + field, "high" if field == "content" else "medium", url,
                        "same as %d other(s): %s" % (len(others), ", ".join(others[:3])))

    near = {}
    for score, a, b in similar_pairs(data, 0.8):
        if pages[a]["content_hash"] != pages[b]["content_hash"]:
            near.setdefault(a, (score, b))
            near.setdefault(b, (score, a))
    for url, (score, other) in near.items():
        add("near_duplicate_content", "medium", url, "%d%% similar to %s" % (round(score * 100), other))

    for url in data["blocked"]:
        add("blocked_by_robots", "medium", url, sources(url))
    for error in data["sitemap_errors"]:
        add("sitemap_error", "medium", data["start_url"], error)

    order = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda i: (order[i["severity"]], i["type"], i["url"]))
    return issues
