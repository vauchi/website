#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mattia Egloff <mattia.egloff@pm.me>
# SPDX-License-Identifier: GPL-3.0-or-later

"""
Build localized landing pages from a single Jinja2 template + i18n JSON files.

Usage:
    python scripts/build-pages.py                  # build all locales
    python scripts/build-pages.py --validate-only   # check translations only
    python scripts/build-pages.py --locale fr       # build one locale

Reads:
    templates/index.html     — Jinja2 template
    i18n/en.json             — canonical English strings (all keys must exist here)
    i18n/{lang}.json         — translations

Writes:
    public/index.html        — English (default)
    public/{lang}/index.html — each additional locale
    public/[{lang}/]support/index.html — donation page, addresses from funding.json
    public/[{lang}/]links/index.html — projects that share Vauchi's values
"""

import json
import os
import re
import sys

try:
    from jinja2 import Environment, FileSystemLoader, StrictUndefined
except ImportError:
    print("ERROR: jinja2 not installed. Run: pip install jinja2", file=sys.stderr)
    sys.exit(1)

from pathlib import Path

from donation_addresses import InvalidAddress, load_donation_addresses, write_qr_codes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
I18N_DIR = os.path.join(ROOT, "i18n")
TEMPLATE_DIR = os.path.join(ROOT, "templates")
PUBLIC_DIR = os.path.join(ROOT, "public")

DEFAULT_LOCALE = "en"
VARIANT_IDS = ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j", "k"]
WHY_TOPICS = ["no-directory", "change-your-number", "beyond-social-network", "one-exchange"]

LINKS_CHECKED = "2026-11-24"
LINK_CATEGORIES = [
    ("rights", [
        ("eff", "Electronic Frontier Foundation (EFF)", "https://www.eff.org/"),
        ("noyb", "noyb – European Center for Digital Rights", "https://noyb.eu/"),
        ("edri", "European Digital Rights (EDRi)", "https://edri.org/"),
        ("fsf", "Free Software Foundation (FSF)", "https://www.fsf.org/"),
        ("digiges", "Digitale Gesellschaft (Switzerland)", "https://www.digitale-gesellschaft.ch/"),
        ("ccc", "Chaos Computer Club (CCC)", "https://www.ccc.de/en/"),
    ]),
    ("messaging", [
        ("signal", "Signal", "https://signal.org/"),
        ("threema", "Threema", "https://threema.com/"),
        ("briar", "Briar", "https://briarproject.org/"),
        ("deltachat", "Delta Chat", "https://delta.chat/"),
        ("matrix", "Matrix", "https://matrix.org/"),
    ]),
    ("browsing", [
        ("firefox", "Firefox", "https://www.mozilla.org/firefox/"),
        ("ublockorigin", "uBlock Origin", "https://github.com/gorhill/uBlock"),
        ("torproject", "The Tor Project", "https://www.torproject.org/"),
    ]),
    ("email", [
        ("thunderbird", "Thunderbird", "https://www.thunderbird.net/"),
        ("posteo", "Posteo", "https://posteo.de/en"),
        ("mailboxorg", "mailbox.org", "https://mailbox.org/en/"),
    ]),
    ("contacts", [
        ("nextcloud", "Nextcloud", "https://nextcloud.com/"),
        ("davx5", "DAVx⁵", "https://www.davx5.com/"),
    ]),
    ("tools", [
        ("privacyguides", "Privacy Guides", "https://www.privacyguides.org/"),
        ("fdroid", "F-Droid", "https://f-droid.org/"),
        ("grapheneos", "GrapheneOS", "https://grapheneos.org/"),
        ("keepassxc", "KeePassXC", "https://keepassxc.org/"),
    ]),
    ("together", [
        ("cryptpad", "CryptPad", "https://cryptpad.org/"),
        ("jitsi", "Jitsi Meet", "https://jitsi.org/jitsi-meet/"),
    ]),
    ("openweb", [
        ("wikipedia", "Wikipedia", "https://www.wikipedia.org/"),
        ("openstreetmap", "OpenStreetMap", "https://www.openstreetmap.org/"),
        ("nextgraph", "NextGraph", "https://nextgraph.org/"),
        ("mastodon", "Mastodon", "https://joinmastodon.org/"),
        ("indieweb", "IndieWeb", "https://indieweb.org/"),
        ("readerfunded", "ReaderFunded", "https://readerfunded.com/"),
    ]),
    ("funding", [
        ("nlnet", "NLnet Foundation", "https://nlnet.nl/"),
        ("sovereigntech", "Sovereign Tech Agency", "https://www.sovereign.tech/"),
        ("prototypefund", "Prototype Fund", "https://prototypefund.de/en/"),
    ]),
    ("spaces", [
        ("typeups", "TypeUps", "https://www.typeups.com/"),
    ]),
]


def load_translations(locale: str) -> dict:
    """Load a locale JSON file."""
    path = os.path.join(I18N_DIR, f"{locale}.json")
    if not os.path.exists(path):
        print(f"ERROR: {path} not found", file=sys.stderr)
        sys.exit(1)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def discover_locales() -> list[str]:
    """Find all locale JSON files."""
    locales = []
    for f in sorted(os.listdir(I18N_DIR)):
        if f.endswith(".json"):
            locales.append(f[:-5])
    return locales


def validate_translations(en: dict, locales: dict[str, dict]) -> list[str]:
    """Check that every EN key exists in every locale. Returns list of errors."""
    errors = []
    en_keys = set(en.keys())

    for lang, trans in locales.items():
        if lang == DEFAULT_LOCALE:
            continue
        trans_keys = set(trans.keys())
        missing = en_keys - trans_keys
        extra = trans_keys - en_keys
        if missing:
            errors.append(f"{lang}.json: missing {len(missing)} keys: {sorted(missing)[:10]}{'...' if len(missing) > 10 else ''}")
        if extra:
            # Extra keys are warnings, not errors
            print(f"  WARN: {lang}.json has {len(extra)} extra keys: {sorted(extra)[:5]}", file=sys.stderr)

    return errors


def build_key_prefix_i18n(translations: dict, prefix: str) -> str:
    """Build a JSON block from translation keys starting with the given prefix."""
    data = {}
    prefix_len = len(prefix)
    for k, v in translations.items():
        if k.startswith(prefix):
            data[k[prefix_len:]] = v
    return json.dumps(data, indent=6, ensure_ascii=False)


def slugify(text: str) -> str:
    """Create a URL-safe slug from a headline."""
    s = text.lower()
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"&[^;]+;", "", s)
    s = re.sub(r"[^a-z0-9\s-]+", "", s)
    s = re.sub(r"[\s-]+", "-", s).strip("-")
    return s or "variant"


def get_variant_strings(translations: dict, variant_id: str) -> dict:
    """Extract label/headline/sub/cta for a single variant."""
    prefix = f"hero.variant.{variant_id}."
    return {
        k[len(prefix):]: v
        for k, v in translations.items()
        if k.startswith(prefix)
    }


def build_variants_manifest(all_translations: dict[str, dict]) -> dict:
    """Build a machine-readable manifest of all landing-page variants per locale."""
    manifest = {
        "default_locale": DEFAULT_LOCALE,
        "variants": {},
        "locales": {},
    }
    en = all_translations[DEFAULT_LOCALE]
    for variant_id in VARIANT_IDS:
        manifest["variants"][variant_id] = {
            "slug": slugify(get_variant_strings(en, variant_id).get("headline", "")),
            "default": get_variant_strings(en, variant_id),
        }
    for locale, trans in all_translations.items():
        variants = {}
        for variant_id in VARIANT_IDS:
            variants[variant_id] = get_variant_strings(trans, variant_id)
        manifest["locales"][locale] = variants
    return manifest


def write_variants_manifest(manifest: dict):
    """Write the variants manifest to public/variants.json."""
    path = os.path.join(PUBLIC_DIR, "variants.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"  variants: {path}")


def write_short_links(manifest: dict):
    """Write /l/<variant> redirect pages to the variant landing pages.

    Generated from the same slug source as the landing pages, so the
    short links follow automatically when a headline (and thus its
    slug) changes.
    """
    for variant_id, info in manifest["variants"].items():
        target = f"/landing/{info['slug']}/"
        dir_path = os.path.join(PUBLIC_DIR, "l", variant_id)
        os.makedirs(dir_path, exist_ok=True)
        html = (
            "<!DOCTYPE html>\n"
            '<html lang="en">\n'
            "<head>\n"
            '<meta charset="utf-8">\n'
            '<meta name="robots" content="noindex">\n'
            f'<meta http-equiv="refresh" content="0; url={target}">\n'
            f'<link rel="canonical" href="https://vauchi.app{target}">\n'
            "<title>Vauchi</title>\n"
            "</head>\n"
            f'<body><a href="{target}">Continue to Vauchi</a></body>\n'
            "</html>\n"
        )
        with open(os.path.join(dir_path, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)
    ids = "|".join(manifest["variants"])
    print(f"  short links: /l/<{ids}>")


SITE_URL = "https://vauchi.app"
PUBLISHER_URL = SITE_URL + "/authors/vauchi/"


def write_pages_sitemap(locales: list[str]):
    """Write public/sitemap-pages.xml — the marketing-page child sitemap.

    Referenced by the static sitemap.xml index alongside the Zola blog
    and docs sitemaps. Generated from the discovered locales so it never
    drifts when a locale is added or removed. Blog posts and docs pages
    are NOT listed here — each is carried by its own child sitemap.
    """
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"',
        '        xmlns:xhtml="http://www.w3.org/1999/xhtml">',
    ]
    non_default = [loc for loc in locales if loc != DEFAULT_LOCALE]

    # Default-locale home carries hreflang alternates for every locale.
    lines.append("  <url>")
    lines.append(f"    <loc>{SITE_URL}/</loc>")
    lines.append(
        f'    <xhtml:link rel="alternate" hreflang="{DEFAULT_LOCALE}" '
        f'href="{SITE_URL}/" />'
    )
    for loc in non_default:
        lines.append(
            f'    <xhtml:link rel="alternate" hreflang="{loc}" '
            f'href="{SITE_URL}/{loc}/" />'
        )
    lines.append(
        f'    <xhtml:link rel="alternate" hreflang="x-default" '
        f'href="{SITE_URL}/" />'
    )
    lines.append("    <changefreq>monthly</changefreq>")
    lines.append("    <priority>1.0</priority>")
    lines.append("  </url>")

    for loc in non_default:
        lines.append("  <url>")
        lines.append(f"    <loc>{SITE_URL}/{loc}/</loc>")
        lines.append("    <changefreq>monthly</changefreq>")
        lines.append("    <priority>0.8</priority>")
        lines.append("  </url>")

    for url in why_page_urls(locales):
        lines.append("  <url>")
        lines.append(f"    <loc>{url}</loc>")
        lines.append("    <changefreq>monthly</changefreq>")
        lines.append("    <priority>0.6</priority>")
        lines.append("  </url>")

    for url in [SITE_URL + locale_prefix(loc) + "links/" for loc in locales]:
        lines.append("  <url>")
        lines.append(f"    <loc>{url}</loc>")
        lines.append("    <changefreq>monthly</changefreq>")
        lines.append("    <priority>0.4</priority>")
        lines.append("  </url>")

    for url in [SITE_URL + locale_prefix(loc) + "support/" for loc in locales] + [PUBLISHER_URL]:
        lines.append("  <url>")
        lines.append(f"    <loc>{url}</loc>")
        lines.append("    <changefreq>monthly</changefreq>")
        lines.append("    <priority>0.4</priority>")
        lines.append("  </url>")

    lines.append("</urlset>")
    path = os.path.join(PUBLIC_DIR, "sitemap-pages.xml")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"  sitemap: {path} ({len(locales)} locale page(s))")


def why_path(locale: str, topic: str | None) -> str:
    prefix = "/" if locale == DEFAULT_LOCALE else f"/{locale}/"
    return f"{prefix}why/" + (f"{topic}/" if topic else "")


def why_page_urls(locales: list[str]) -> list[str]:
    return [SITE_URL + why_path(loc, topic) for loc in locales for topic in [None, *WHY_TOPICS]]


def why_structured_data(translations: dict, locale: str, topic: str | None) -> list[str]:
    key = f"whypage.{topic or 'index'}."
    url = SITE_URL + why_path(locale, topic)
    blocks = [{
        "@context": "https://schema.org",
        "@type": "WebPage",
        "name": translations[key + "title"],
        "description": translations[key + "description"],
        "url": url,
        "headline": translations[key + "heading"],
        "mainEntityOfPage": url,
        "author": {"@type": "Person", "name": "Mattia Egloff", "url": SITE_URL + "/#organization"},
        "publisher": {"@id": SITE_URL + "/#organization"},
        "inLanguage": locale,
        "isPartOf": {"@type": "WebSite", "name": "Vauchi", "url": SITE_URL + "/"},
    }]
    if topic:
        blocks.append({
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "url": url,
            "inLanguage": locale,
            "mainEntity": [
                {
                    "@type": "Question",
                    "name": translations[f"{key}q{n}"],
                    "acceptedAnswer": {"@type": "Answer", "text": translations[f"{key}a{n}"]},
                }
                for n in (1, 2, 3)
            ],
        })
    # "</" inside a script element would end it early.
    return [json.dumps(block, ensure_ascii=False).replace("</", "<\\/") for block in blocks]


def write_why_pages(env: Environment, locale: str, translations: dict, locales: list[str]):
    for topic in [None, *WHY_TOPICS]:
        dir_path = os.path.join(PUBLIC_DIR, why_path(locale, topic).strip("/"))
        os.makedirs(dir_path, exist_ok=True)
        html = env.get_template("why.html").render(
            t=translations,
            lang=locale,
            locales=locales,
            topic=topic,
            topics=WHY_TOPICS,
            page_url=SITE_URL + why_path(locale, topic),
            structured_data=why_structured_data(translations, locale, topic),
        )
        with open(os.path.join(dir_path, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)

def locale_prefix(locale: str) -> str:
    return "/" if locale == DEFAULT_LOCALE else f"/{locale}/"


def write_links_page(env: Environment, locale: str, translations: dict, locales: list[str]):
    dir_path = os.path.join(PUBLIC_DIR, locale_prefix(locale).strip("/"), "links")
    os.makedirs(dir_path, exist_ok=True)
    html = env.get_template("links.html").render(
        t=translations,
        lang=locale,
        locales=locales,
        categories=LINK_CATEGORIES,
        checked=LINKS_CHECKED,
    )
    with open(os.path.join(dir_path, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


def write_support_page(env: Environment, locale: str, translations: dict, locales: list[str], addresses: dict[str, str], qr_files: dict[str, str]):
    dir_path = os.path.join(PUBLIC_DIR, locale_prefix(locale).strip("/"), "support")
    os.makedirs(dir_path, exist_ok=True)
    html = env.get_template("support.html").render(
        t=translations,
        lang=locale,
        locales=locales,
        donation_addresses=addresses,
        qr_files=qr_files,
    )
    with open(os.path.join(dir_path, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)


def build_page(
    env: Environment,
    locale: str,
    translations: dict,
    variant_id: str | None = None,
    variant_strings: dict | None = None,
    variant_slug: str | None = None,
) -> str:
    """Render the template for a given locale, optionally pinned to a variant."""
    template = env.get_template("index.html")
    return template.render(
        t=translations,
        lang=locale,
        is_default=(locale == DEFAULT_LOCALE),
        player_i18n=build_key_prefix_i18n(translations, "player."),
        variant_i18n=build_key_prefix_i18n(translations, "hero.variant."),
        variant_id=variant_id,
        variant_strings=variant_strings,
        variant_slug=variant_slug,
    )


def write_page(locale: str, html: str, variant_slug: str | None = None):
    """Write generated HTML to the correct public path."""
    if variant_slug:
        dir_path = os.path.join(PUBLIC_DIR, "landing", variant_slug)
        if locale != DEFAULT_LOCALE:
            dir_path = os.path.join(dir_path, locale)
    elif locale == DEFAULT_LOCALE:
        path = os.path.join(PUBLIC_DIR, "index.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"  {locale}: {path} ({len(html):,} bytes)")
        return
    else:
        dir_path = os.path.join(PUBLIC_DIR, locale)

    os.makedirs(dir_path, exist_ok=True)
    path = os.path.join(dir_path, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"  {locale}: {path} ({len(html):,} bytes)")


def main():
    validate_only = "--validate-only" in sys.argv
    single_locale = None
    if "--locale" in sys.argv:
        idx = sys.argv.index("--locale")
        if idx + 1 < len(sys.argv):
            single_locale = sys.argv[idx + 1]

    # Load all translations
    locales = discover_locales()
    if not locales:
        print("ERROR: No locale files found in i18n/", file=sys.stderr)
        sys.exit(1)

    if DEFAULT_LOCALE not in locales:
        print(f"ERROR: Default locale {DEFAULT_LOCALE}.json not found", file=sys.stderr)
        sys.exit(1)

    all_translations = {}
    for locale in locales:
        all_translations[locale] = load_translations(locale)

    en = all_translations[DEFAULT_LOCALE]

    # Validate
    print(f"Validating {len(locales)} locales ({', '.join(locales)})...")
    errors = validate_translations(en, all_translations)
    if errors:
        print("\nERROR: Translation validation failed:", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        sys.exit(1)
    print(f"  All locales have {len(en)} keys. Validation passed.")

    if validate_only:
        print("Validation-only mode. Skipping page generation.")
        return

    # Build pages
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        undefined=StrictUndefined,  # fail on missing keys in template
        autoescape=False,  # HTML template, not user input
        keep_trailing_newline=True,
    )

    try:
        donation_addresses = load_donation_addresses()
    except InvalidAddress as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
    qr_files = write_qr_codes(donation_addresses, Path(PUBLIC_DIR) / "support")

    targets = [single_locale] if single_locale else locales
    print(f"\nBuilding {len(targets)} page(s)...")
    for locale in targets:
        html = build_page(env, locale, all_translations[locale])
        write_page(locale, html)
        text_dir = os.path.join(PUBLIC_DIR, "text" if locale == DEFAULT_LOCALE else f"{locale}/text")
        os.makedirs(text_dir, exist_ok=True)
        with open(os.path.join(text_dir, "index.html"), "w", encoding="utf-8") as output:
            output.write(env.get_template("text.html").render(t=all_translations[locale], lang=locale))
        write_why_pages(env, locale, all_translations[locale], locales)
        write_support_page(env, locale, all_translations[locale], locales, donation_addresses, qr_files)
        write_links_page(env, locale, all_translations[locale], locales)

    # Build per-variant landing pages for accurate SEO/social previews.
    # Each page is pre-rendered with the variant headline/sub in the meta,
    # Open Graph, and JSON-LD tags so crawlers see the exact slogan.
    print("\nBuilding variant landing pages...")
    for locale in targets:
        trans = all_translations[locale]
        for variant_id in VARIANT_IDS:
            strings = get_variant_strings(trans, variant_id)
            slug = slugify(get_variant_strings(en, variant_id).get("headline", ""))
            html = build_page(
                env,
                locale,
                trans,
                variant_id=variant_id,
                variant_strings=strings,
                variant_slug=slug,
            )
            write_page(locale, html, variant_slug=slug)

    # Always write the full variants manifest (not locale-scoped) so crawlers
    # can discover every slogan without executing JavaScript.
    manifest = build_variants_manifest(all_translations)
    write_variants_manifest(manifest)
    write_short_links(manifest)

    # Child sitemap for the sitemap.xml index (built from all locales,
    # not the possibly-single-locale build target).
    write_pages_sitemap(locales)

    total_pages = len(targets) + (len(targets) * len(VARIANT_IDS))
    print(f"\nDone. {total_pages} page(s) generated.")


if __name__ == "__main__":
    main()
