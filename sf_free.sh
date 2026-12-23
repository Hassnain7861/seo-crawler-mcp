#!/bin/sh
# Run Screaming Frog headless in its FREE mode (500 URL limit, no --save-crawl, no --config),
# using a throwaway home folder so an invalid licence file in your real home is not read.
# Your own Screaming Frog files are not changed.
# Usage: sh sf_free.sh https://example.com/ output-folder
set -eu
[ $# -eq 2 ] || { echo "usage: $0 <url> <output-folder>" >&2; exit 2; }
app="/Applications/Screaming Frog SEO Spider.app/Contents/MacOS/ScreamingFrogSEOSpiderLauncher"
home=$(mktemp -d)
trap 'rm -rf "$home"' EXIT
mkdir -p "$home/.ScreamingFrogSEOSpider" "$2"
# carries over the EULA acceptance you already gave in the app
cp "$HOME/.ScreamingFrogSEOSpider/spider.config" "$home/.ScreamingFrogSEOSpider/"
out=$(cd "$2" && pwd)
JAVA_TOOL_OPTIONS="-Duser.home=$home" "$app" --headless --crawl "$1" --output-folder "$out" --overwrite \
  --export-tabs "Internal:All,Response Codes:Redirection (3xx),Response Codes:Client Error (4xx),Page Titles:Over X Characters,Page Titles:Duplicate,Meta Description:Over X Characters,Meta Description:Missing,H1:Missing,H1:Duplicate,Canonicals:Missing" \
  --bulk-export "Links:All Inlinks"
