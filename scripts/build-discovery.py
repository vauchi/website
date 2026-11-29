#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mattia Egloff <mattia.egloff@pm.me>
# SPDX-License-Identifier: GPL-3.0-or-later

"""Export agent-readable versions of the already-published site content."""

import re
import hashlib
import html
import json
import os
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path


SITEMAP_LOCATION = re.compile(r"<loc>\s*([^<]*?)\s*</loc>")


class ReadablePage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.body = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "main":
            self.body = True
        if not self.body:
            return
        if tag in ("h1", "h2", "h3"):
            self.parts.append("\n\n" + "#" * int(tag[1]) + " ")
        elif tag in ("p", "li", "section"):
            self.parts.append("\n\n" + ("- " if tag == "li" else ""))

    def handle_data(self, data):
        if self.body and data.strip():
            self.parts.append(data.strip() + " ")

    def handle_endtag(self, tag):
        if tag == "main":
            self.body = False

    def markdown(self):
        return re.sub(r"[ \t]+\n", "\n", "".join(self.parts)).strip() + "\n"


def sitemap_locations(sitemap):
    """Every `<loc>` of a sitemap file, in order.

    Read without an XML parser, so no entity is ever expanded; a file that
    declares a DOCTYPE or an entity is refused (vauchi/private#1438).
    """
    text = Path(sitemap).read_text(encoding="utf-8")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise ValueError(f"{sitemap} declares a DOCTYPE or an entity")
    return [html.unescape(location) for location in SITEMAP_LOCATION.findall(text)]


def generate(root):
    public = root / "public"
    for source in [public / "text/index.html", *public.glob("*/text/index.html")]:
        if not source.is_file():
            continue
        parser = ReadablePage()
        parser.feed(source.read_text())
        source.parent.parent.joinpath("index.md").write_text(parser.markdown())
    blog = public / "blog"
    if not (blog / "index.html").is_file():
        raise ValueError("build the blog before generating discovery")
    config = tomllib.loads((root / "blog/config.toml").read_text())
    base = config["base_url"].rstrip("/")
    entries = []
    for source in sorted((root / "blog/content").glob("*.md")):
        if source.name.startswith("_"):
            continue
        pieces = source.read_text().split("+++", 2)
        metadata = tomllib.loads(pieces[1])
        slug = metadata.get("slug", source.stem)
        if "/" in slug or slug in (".", ".."):
            raise ValueError("invalid public blog slug")
        destination = blog / slug / "index.md"
        if not destination.with_name("index.html").is_file():
            raise ValueError(f"blog page not built: {slug}")
        title = metadata["title"]
        destination.write_text(f"# {title}\n\n" + pieces[2].lstrip())
        entries.append((title, f"{base}/{slug}/index.md"))
    index = f"# {config['title']}\n\n> {config['description']}\n\n## Articles\n\n"
    index += "".join(f"- [{title}]({url})\n" for title, url in entries)
    (blog / "index.md").write_text(index)
    (blog / "llms.txt").write_text(index)
    overview = public / "llms.txt"
    text = re.sub(r"(https://vauchi\.app/(?:docs|spec)/[^\s)]+)\.html", r"\1.md", overview.read_text())
    if "## Section overviews" not in text:
        text += "\n## Section overviews\n\n" + "".join(
            f"- [{name}](https://vauchi.app/{name.lower()}/llms.txt)\n"
            for name in ("Blog", "Docs", "Spec")
        )
    overview.write_text(text)
    canonical_pages = {}
    homes = {"https://vauchi.app/" + suffix for suffix in ("", "de/", "es/", "fr/", "it/")}
    why_page = re.compile(r"https://vauchi\.app/(?:(?:de|es|fr|it)/)?why/(?:[a-z0-9]+(?:-[a-z0-9]+)*/)?")
    support_or_links_page = re.compile(r"https://vauchi\.app/(?:(?:de|es|fr|it)/)?(?:support|links)/")
    publisher_page = "https://vauchi.app/authors/vauchi/"
    for url in sitemap_locations(public / "sitemap-pages.xml"):
        known = url in homes or url == publisher_page
        if not known and not why_page.fullmatch(url or "") and not support_or_links_page.fullmatch(url or ""):
            raise ValueError(f"unexpected sitemap URL: {url}")
        canonical_pages[url] = public / url.removeprefix("https://vauchi.app/") / "index.html"
    if not homes <= set(canonical_pages):
        raise ValueError("incomplete landing inventory")
    canonical_pages[base + "/"] = blog / "index.html"
    for _, url in entries:
        canonical = url.removesuffix("index.md")
        canonical_pages[canonical] = blog / canonical.removeprefix(base + "/") / "index.html"
    build_info = public / "build-info.json"
    source_sha = (
        json.loads(build_info.read_text())["sha"] if build_info.is_file()
        else os.environ.get("CI_COMMIT_SHA", "development")
    )
    if source_sha != "development" and not re.fullmatch(r"[0-9a-f]{40}", source_sha):
        raise ValueError("invalid source SHA")
    manifest = {
        "version": 1, "source_sha": source_sha,
        "page_count": len(canonical_pages),
        "pages": {url: hashlib.sha256(page.read_bytes()).hexdigest()
                  for url, page in canonical_pages.items()},
    }
    (public / "indexnow-manifest.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
    print(f"Discovery: landing Markdown and {len(entries)} blog articles")


if __name__ == "__main__":
    generate(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd())
