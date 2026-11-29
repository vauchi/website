#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mattia Egloff <mattia.egloff@pm.me>
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""The discovery build reads a sitemap's locations and expands no entity.

The sitemap is the site's own build output today; the parser must not be
what makes that an assumption anyone can break (vauchi/private#1438).
"""

import tempfile
import unittest
from pathlib import Path

from scriptloader import load

discovery = load("build-discovery.py")

SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://vauchi.app/</loc></url>
  <url><loc>https://vauchi.app/de/</loc></url>
</urlset>
"""
SITEMAP_WITH_AN_ENTITY = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE urlset [<!ENTITY home "https://vauchi.app/">]>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>&home;</loc></url>
</urlset>
"""


class SitemapLocations(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sitemap = Path(self.tmp.name) / "sitemap-pages.xml"

    def tearDown(self):
        self.tmp.cleanup()

    def test_locations_are_read_in_order(self):
        self.sitemap.write_text(SITEMAP)

        self.assertEqual(
            discovery.sitemap_locations(self.sitemap),
            ["https://vauchi.app/", "https://vauchi.app/de/"],
        )

    def test_a_sitemap_that_declares_an_entity_is_refused(self):
        self.sitemap.write_text(SITEMAP_WITH_AN_ENTITY)

        with self.assertRaises(ValueError):
            discovery.sitemap_locations(self.sitemap)


if __name__ == "__main__":
    unittest.main()
