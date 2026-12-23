# seo-crawler-mcp

A technical SEO crawler that runs as a local [MCP](https://modelcontextprotocol.io) server,
so an AI assistant can crawl a site and work through the issues with you.

**No Screaming Frog licence, no paid API, no `pip install`.** Python 3.9+ standard library only.

## What it finds

Broken URLs, redirect chains, internal links to redirects, orphan pages, near-duplicate pages,
and title, meta description, H1, canonical and schema problems.

## Tools

| Tool | What it does |
|---|---|
| `seo_crawl` | Crawl links and the XML sitemap; returns a `crawl_id` and issue counts |
| `seo_list_issues` | Issues filtered by type, severity or URL |
| `seo_list_pages` | URLs with status, depth, inlinks and word count |
| `seo_get_page` | One URL in full, with inlinks and anchors |
| `seo_find_similar` | Near-duplicate page pairs |
| `seo_prioritize_with_gsc` | Join issues with Search Console page rows |
| `seo_export_csv` | Write `pages.csv` and `issues.csv` |
| `seo_list_crawls` | List saved crawls |

`seo_prioritize_with_gsc` does not call Google. Give it the rows yourself, for example from a
Search Console connector.

## Install (macOS and Windows)

You need Python 3.9 or newer. On Windows, get it from [python.org](https://www.python.org/downloads/)
and tick "Add python.exe to PATH" during setup.

    git clone https://github.com/Hassnain7861/seo-crawler-mcp.git

**Claude Code**

macOS / Linux:

    claude mcp add --scope user seo-crawler -- python3 /full/path/to/seo-crawler-mcp/server.py

Windows:

    claude mcp add --scope user seo-crawler -- python C:\full\path\to\seo-crawler-mcp\server.py

**Claude Desktop** — add this to `claude_desktop_config.json`, then restart the app.

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

macOS:

```json
{
  "mcpServers": {
    "seo-crawler": {
      "command": "python3",
      "args": ["/full/path/to/seo-crawler-mcp/server.py"]
    }
  }
}
```

Windows (backslashes are doubled in JSON):

```json
{
  "mcpServers": {
    "seo-crawler": {
      "command": "python",
      "args": ["C:\\full\\path\\to\\seo-crawler-mcp\\server.py"]
    }
  }
}
```

Then ask, for example: *"Crawl https://example.com/ and show me the high severity issues."*

Crawls are saved in `data/` next to the server, or in the folder set by `SEO_CRAWLER_DATA`.

## Test

    python3 test_server.py     # Windows: python test_server.py

Starts a small local site and crawls it through the server. `.github/workflows/test.yml` runs the
same tests on macOS and Windows when you start it from the Actions tab.

## Limits

- No JavaScript rendering: links or text added by scripts are not seen.
- `robots.txt` wildcard rules are not interpreted.
- No Core Web Vitals, backlinks or external link checks.
- Near-duplicate comparison covers the first 1000 indexable pages.

Crawl only sites you own or have permission to crawl.

## Optional: Screaming Frog free mode

The MCP server does not need Screaming Frog. If you also want a Screaming Frog export and have
no licence, `sf_free.py` runs the SEO Spider headless in its free mode:

    python3 sf_free.py https://example.com/ sf-output     # macOS / Linux
    python sf_free.py https://example.com/ sf-output      # Windows

- Install the app first, open it once and accept its licence agreement.
- The free version's limits apply, including the 500 URL cap. Crawls cannot be saved and custom
  configs cannot be loaded.
- It uses a temporary home folder, so your own Screaming Frog files are not changed.
- If the app is not in the usual place, set `SF_CLI` to its command line program.
- This script has been run on macOS only. The Windows and Linux paths are not tested yet.

It does not add, generate or bypass a licence. This project is not affiliated with or endorsed by
Screaming Frog.

## Licence

MIT
