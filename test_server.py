"""End-to-end test: a local fixture site, crawled through the MCP server over stdio."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BODY = " ".join("word%d" % i for i in range(400))


class Client:
    def __init__(self, data_dir):
        self.process = subprocess.Popen([sys.executable, os.path.join(HERE, "server.py")],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        env=dict(os.environ, SEO_CRAWLER_DATA=data_dir))
        self.next_id = 0

    def request(self, method, params=None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        self.process.stdin.write((json.dumps(message) + "\n").encode())
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def call(self, name, **arguments):
        result = self.request("tools/call", {"name": name, "arguments": arguments})["result"]
        text = result["content"][0]["text"]
        return text if result["isError"] else json.loads(text)

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)
        self.process.stdout.close()


def html(base, path, title, body, extra=""):
    return ('<html lang="en"><head><title>%s</title><meta content="%s" name="description">'
            '<meta name="viewport" content="width=device-width"><link href="%s%s" rel="canonical">%s</head>'
            '<body><nav><a href="/">Home</a></nav><h1>%s</h1><svg><title>icon</title></svg>%s</body></html>'
            % (title, "A description that is long enough to pass the minimum length check easily " + path,
               base, path, extra, title, body))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, status, body="", content_type="text/html; charset=utf-8", headers=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        base = "http://127.0.0.1:%d" % self.server.server_port
        links = "".join('<a href="%s">link %s</a> ' % (p, p)
                        for p in ("/a", "/b", "/old", "/moved", "/missing", "/hidden", "/private"))
        pages = {
            "/": html(base, "/", "Home page with a sensible title here", links + BODY),
            "/a": html(base, "/a", "Duplicate title used on two pages", BODY + ' <img src="/x.png">'),
            "/b": html(base, "/b", "Duplicate title used on two pages", BODY),
            "/orphan": html(base, "/orphan", "=Orphan page that only the sitemap knows", "short"),
            "/hidden": html(base, "/hidden", "Hidden page that asks not to be indexed", BODY,
                            '<meta name="robots" content="noindex">'),
        }
        if self.path in pages:
            self.send(200, pages[self.path])
        elif self.path == "/old":
            self.send(301, headers=[("Location", "/mid")])
        elif self.path == "/moved":
            self.send(301, headers=[("Location", "/target")])
        elif self.path == "/target":
            self.send(200, html(base, "/target", "Reached only through a redirect link", BODY + " extra"))
        elif self.path == "/mid":
            self.send(301, headers=[("Location", "/a")])
        elif self.path == "/robots.txt":
            self.send(200, "User-agent: *\nDisallow: /private\nSitemap: %s/sitemap.xml\n" % base, "text/plain")
        elif self.path == "/sitemap.xml":
            urls = "".join("<url><loc>%s%s</loc></url>" % (base, p) for p in ("/", "/a", "/b", "/orphan"))
            self.send(200, '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>' % urls,
                      "application/xml")
        else:
            self.send(404, "not found")


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.site.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.site.server_port
        cls.temp = tempfile.TemporaryDirectory()
        cls.client = Client(cls.temp.name)
        cls.summary = cls.client.call("seo_crawl", url=cls.base + "/")
        cls.id = cls.summary["crawl_id"]

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.site.shutdown()
        cls.site.server_close()
        cls.temp.cleanup()

    def urls(self, issue_type):
        rows = self.client.call("seo_list_issues", crawl_id=self.id, issue_type=issue_type, limit=500)["rows"]
        return sorted(r["url"][len(self.base):] for r in rows)

    def test_protocol(self):
        init = self.client.request("initialize", {"protocolVersion": "2025-06-18"})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(self.client.request("tools/list")["result"]["tools"]), 8)
        self.assertEqual(self.client.request("nope")["error"]["code"], -32601)

    def test_issues(self):
        self.assertEqual(self.urls("broken_url"), ["/missing"])
        self.assertEqual(self.urls("redirect_chain"), ["/old"])
        self.assertEqual(self.urls("duplicate_title"), ["/a", "/b"])
        self.assertEqual(self.urls("duplicate_content"), ["/a", "/b"])  # same text; an image adds none
        self.assertEqual(self.urls("noindex"), ["/hidden"])
        self.assertEqual(self.urls("blocked_by_robots"), ["/private"])
        self.assertEqual(self.urls("orphan_page"), ["/orphan"])
        self.assertEqual(self.urls("thin_content"), ["/orphan"])
        self.assertEqual(self.urls("images_missing_alt"), ["/a"])
        self.assertEqual(self.urls("multiple_titles"), [])  # <svg><title> is not a page title
        self.assertEqual(self.urls("missing_meta_description"), [])
        self.assertEqual(self.urls("canonicalised_to_other_url"), [])

    def test_similar(self):
        rows = self.client.call("seo_find_similar", crawl_id=self.id, threshold=0.95)["rows"]
        self.assertIn((self.base + "/a", self.base + "/b"), [(r["a"], r["b"]) for r in rows])

    def test_page_and_gsc_join(self):
        page = self.client.call("seo_get_page", crawl_id=self.id, url=self.base + "/a")
        self.assertEqual(page["inlinks_total"], 1)
        joined = self.client.call("seo_prioritize_with_gsc", crawl_id=self.id, rows=[
            {"page": self.base + "/a", "impressions": 50},
            {"page": self.base + "/gone", "impressions": 5}])
        self.assertEqual(joined["rows"][0]["url"], self.base + "/a")
        self.assertIn(self.base + "/b", joined["indexable_pages_without_impressions"])
        self.assertEqual(joined["gsc_pages_not_in_crawl"], [self.base + "/gone"])

    def test_export_and_errors(self):
        paths = self.client.call("seo_export_csv", crawl_id=self.id)
        with open(paths["pages_csv"], encoding="utf-8") as handle:
            self.assertIn("'=Orphan page", handle.read())
        self.assertIn("Invalid crawl_id", self.client.call("seo_list_issues", crawl_id="../../etc/passwd"))
        self.assertIn("Missing", self.client.call("seo_crawl"))


if __name__ == "__main__":
    unittest.main()
