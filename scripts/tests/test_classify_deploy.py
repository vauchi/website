#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Mattia Egloff <mattia.egloff@pm.me>
#
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the landing deploy classifier (vauchi/private#1249).

A merge whose every change since the deployed commit is blog content may
deploy landing without the manual step; anything else, and anything the
classifier cannot establish, keeps the manual step. Real git repositories
in a temp directory stand in for the checkout; nothing is stubbed.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path

from scriptloader import load

classifier = load("classify-deploy.py")


class Repo:
    def __init__(self, root: Path):
        self.root = root
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@example.invalid")
        self.git("config", "user.name", "t")
        self.commit({"index.html": "<p>landing</p>\n"}, "landing")

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, files: dict, message: str) -> str:
        for name, content in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
            self.git("add", name)
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")


class ClassifyDeployTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Repo(Path(self.tmp.name))
        self.deployed = self.repo.git("rev-parse", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def classify(self, head: str, deployed=None) -> str:
        return classifier.classify(
            self.repo.root, self.deployed if deployed is None else deployed, head
        )

    def test_a_post_edit_deploys_without_the_manual_step(self):
        head = self.repo.commit({"blog/content/a-post.md": "+++\n+++\nText\n"}, "post")
        self.assertEqual(self.classify(head), "blog-content")

    def test_a_blog_image_deploys_without_the_manual_step(self):
        head = self.repo.commit({"blog/static/images/a.webp": "img"}, "image")
        self.assertEqual(self.classify(head), "blog-content")

    def test_active_assets_under_blog_images_keep_the_manual_step(self):
        for unsafe in (
            "blog/static/images/icon.svg",
            "blog/static/images/evil.js",
            "blog/static/images/page.html",
            "blog/content/_index.md",
        ):
            with self.subTest(path=unsafe):
                repo_dir = Path(self.tmp.name) / unsafe.replace("/", "_")
                repo_dir.mkdir(parents=True, exist_ok=True)
                repo = Repo(repo_dir)
                deployed = repo.git("rev-parse", "HEAD")
                head = repo.commit({unsafe: "payload"}, "unsafe")
                self.assertEqual(classifier.classify(repo.root, deployed, head), "")

    def test_a_symlink_under_blog_images_keeps_the_manual_step(self):
        link = self.repo.root / "blog/static/images/link.png"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to("../../../index.html")
        self.repo.git("add", "blog/static/images/link.png")
        self.repo.git("commit", "-q", "-m", "symlink")
        head = self.repo.git("rev-parse", "HEAD")
        self.assertEqual(self.classify(head), "")

    def test_a_non_sha_head_keeps_the_manual_step(self):
        self.assertEqual(self.classify("--stat"), "")

    def test_several_post_commits_since_the_deploy_still_count(self):
        self.repo.commit({"blog/content/one.md": "1"}, "one")
        head = self.repo.commit({"blog/content/two.md": "2"}, "two")
        self.assertEqual(self.classify(head), "blog-content")

    def test_a_blog_template_change_keeps_the_manual_step(self):
        head = self.repo.commit({"blog/templates/page.html": "<html>"}, "template")
        self.assertEqual(self.classify(head), "")

    def test_a_post_alongside_landing_copy_keeps_the_manual_step(self):
        self.repo.commit({"blog/content/a-post.md": "post"}, "post")
        head = self.repo.commit({"i18n/en.json": "{}"}, "copy")
        self.assertEqual(self.classify(head), "")

    def test_nothing_new_since_the_deploy_keeps_the_manual_step(self):
        self.assertEqual(self.classify(self.deployed), "")

    def test_a_deployed_commit_the_checkout_lacks_keeps_the_manual_step(self):
        head = self.repo.commit({"blog/content/a-post.md": "post"}, "post")
        self.assertEqual(self.classify(head, deployed="0" * 40), "")

    def test_an_unknown_deployed_commit_keeps_the_manual_step(self):
        head = self.repo.commit({"blog/content/a-post.md": "post"}, "post")
        self.assertEqual(self.classify(head, deployed=""), "")

    def test_an_unreadable_build_info_writes_an_empty_decision(self):
        head = self.repo.commit({"blog/content/a-post.md": "post"}, "post")
        dotenv = Path(self.tmp.name) / "deploy.env"

        classifier.main(
            [
                "--repo", str(self.repo.root),
                "--head", head,
                "--build-info-url", (Path(self.tmp.name) / "missing.json").as_uri(),
                "--dotenv", str(dotenv),
            ]
        )

        self.assertEqual(dotenv.read_text(), "DEPLOY_AUTO=\n")


class TheBuildInfoAddress(unittest.TestCase):
    """Only production's own address is ever fetched (vauchi/private#1438)."""

    def setUp(self):
        self.requested = []
        self.real_urlopen = classifier.urllib.request.urlopen

        def record(url, *args, **kwargs):
            self.requested.append(url)
            raise OSError("no network in this test")

        classifier.urllib.request.urlopen = record

    def tearDown(self):
        classifier.urllib.request.urlopen = self.real_urlopen

    def test_production_over_https_is_fetched(self):
        classifier.deployed_sha("https://vauchi.app/build-info.json")

        self.assertEqual(self.requested, ["https://vauchi.app/build-info.json"])

    def test_any_other_address_is_refused_without_a_request(self):
        for address in (
            "http://vauchi.app/build-info.json",
            "https://example.org/build-info.json",
            "https://vauchi.app.example.org/build-info.json",
            "https://vauchi.app/any-other-page.json",
            "https://vauchi.app/build-info.json?next=https://example.org/",
            "https://user@vauchi.app:8443/build-info.json",
            "file:///etc/passwd",
            "http://169.254.169.254/latest/meta-data/",
            "",
        ):
            with self.subTest(address=address):
                self.assertEqual(classifier.deployed_sha(address), "")
        self.assertEqual(self.requested, [])


if __name__ == "__main__":
    unittest.main()
