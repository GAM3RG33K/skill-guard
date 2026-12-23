"""The public page must offer the same setup prompt and sample as the repository."""

import html
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/skill-guard/scripts"))
from guardcore import policy
PAGE = (ROOT / "docs/index.html").read_text(encoding="utf-8")
SCRIPT = (ROOT / "docs/main.js").read_text(encoding="utf-8")


class Site(unittest.TestCase):
    def test_prompt_matches_readme(self):
        readme = re.search(r"```text\n(.*?)\n```", (ROOT / "README.md").read_text(encoding="utf-8"), re.S)[1]
        page = re.search(r'<pre id="prompt"[^>]*>(.*?)</pre>', PAGE, re.S)[1]
        self.assertEqual(html.unescape(page), readme)

    def test_no_third_party_requests(self):
        css = (ROOT / "docs/style.css").read_text(encoding="utf-8")
        loads = re.findall(r'(?:src|<link[^>]*href)="([^"]+)"', PAGE) + re.findall(r"url\(([^)]+)\)", css)
        self.assertTrue(loads)
        for item in loads:
            self.assertFalse(item.startswith(("http", "//")), item)
            if not item.startswith("data:"):
                self.assertTrue((ROOT / "docs" / item).is_file(), item)
        self.assertNotRegex(SCRIPT, r"\bfetch\(|XMLHttpRequest|sendBeacon")

    def test_local_links_name_a_file(self):
        """Folder links work on a web server but not when a page is opened from disk."""
        for name in ("index.html", "releases.html"):
            page = (ROOT / "docs" / name).read_text(encoding="utf-8")
            for link in re.findall(r'href="([^"#]+)', page):
                if not link.startswith(("https://", "data:")):
                    with self.subTest(page=name, link=link):
                        self.assertTrue((ROOT / "docs" / link).is_file())

    def test_sample_matches_demo(self):
        demo = (ROOT / "demo.py").read_text(encoding="utf-8")
        for line in re.search(r"const SAMPLE = \[(.*?)\];", SCRIPT, re.S)[1].strip().splitlines():
            self.assertIn(line.strip().rstrip(",")[1:-1], demo)

    def test_detection_results_come_from_the_engine(self):
        rules = {code: (level, check, detail) for code, level, check, detail in policy.CHECKS}
        shown = re.findall(r'data-rule="([^"]+)".*?<code>(.*?)</code>.*?<span>(.*?)</span>', PAGE, re.S)
        self.assertEqual(len(shown), 6)
        for code, line, message in shown:
            level, check, detail = rules[code]
            with self.subTest(rule=code):
                self.assertEqual(level, "block")
                self.assertTrue(check.search(html.unescape(line)))
                self.assertEqual(html.unescape(message), detail)
        report = re.search(r'class="report">(.*?)</ul>', PAGE, re.S)[1]
        lines = [re.sub(r"<[^>]+>", "", li) for li in re.findall(r"<li>(.*?)</li>", report)]
        self.assertEqual(lines, [rules["private-data"][2], rules["network"][2]])
