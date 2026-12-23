#!/usr/bin/env python3
"""Run the Screaming Frog SEO Spider headless in its FREE mode (macOS, Windows, Linux).

Free mode limits apply (500 URLs, no --save-crawl, no --config). A temporary home folder is used,
so an invalid licence file in your real home is not read and your own files are not changed.

Usage: python3 sf_free.py <url> <output-folder>        (Windows: python sf_free.py ...)
Set SF_CLI to the Spider's command line program if it is not installed in the usual place.
"""
import os
import shutil
import subprocess
import sys
import tempfile

TABS = ("Internal:All,Response Codes:Redirection (3xx),Response Codes:Client Error (4xx),"
        "Page Titles:Over X Characters,Page Titles:Duplicate,Meta Description:Over X Characters,"
        "Meta Description:Missing,H1:Missing,H1:Duplicate,Canonicals:Missing")


def find_app():
    if os.environ.get("SF_CLI"):
        return os.environ["SF_CLI"]
    if sys.platform == "darwin":
        candidates = ["/Applications/Screaming Frog SEO Spider.app/Contents/MacOS/ScreamingFrogSEOSpiderLauncher"]
    elif os.name == "nt":
        roots = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")]
        candidates = [os.path.join(root, "Screaming Frog SEO Spider", "ScreamingFrogSEOSpiderCli.exe")
                      for root in roots if root]
    else:
        candidates = [shutil.which("screamingfrogseospider")]
    for candidate in candidates:
        if candidate and os.path.isfile(candidate):
            return candidate
    raise SystemExit("Screaming Frog SEO Spider not found. Install it, or set SF_CLI to its command line program.")


def main(arguments):
    if len(arguments) != 2:
        print("usage: sf_free.py <url> <output-folder>", file=sys.stderr)
        return 2
    url, output = arguments[0], os.path.abspath(arguments[1])
    app = find_app()
    # carries over the licence agreement you already accepted in the app
    config = os.path.join(os.path.expanduser("~"), ".ScreamingFrogSEOSpider", "spider.config")
    if not os.path.isfile(config):
        raise SystemExit("Open Screaming Frog once and accept its licence agreement, then run this again.")
    os.makedirs(output, exist_ok=True)
    home = tempfile.mkdtemp()
    try:
        settings = os.path.join(home, ".ScreamingFrogSEOSpider")
        os.makedirs(settings)
        shutil.copy(config, settings)
        environment = dict(os.environ, JAVA_TOOL_OPTIONS='-Duser.home="%s"' % home)
        return subprocess.call([app, "--headless", "--crawl", url, "--output-folder", output, "--overwrite",
                                "--export-tabs", TABS, "--bulk-export", "Links:All Inlinks"], env=environment)
    finally:
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
