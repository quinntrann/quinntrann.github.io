"""Acceptance checks for the final CIS 300 static website."""

from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_PAGES = {
    "index.html", "local-essentials.html", "transportation.html",
    "getting-started.html", "everyday-life.html", "contact.html",
}
VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
}
MEDIA_ATTRIBUTES = {
    "img": ("src",), "source": ("src",), "track": ("src",),
    "video": ("src", "poster"), "script": ("src",), "link": ("href",),
}


@dataclass
class Element:
    tag: str
    attributes: dict = field(default_factory=dict)
    children: list = field(default_factory=list)

    def matching(self, tag=None):
        for child in self.children:
            if isinstance(child, Element):
                if tag is None or tag == child.tag:
                    yield child
                yield from child.matching(tag)

    def text(self):
        parts = (part.text() if isinstance(part, Element) else part for part in self.children)
        return " ".join(" ".join(parts).split())


class Page(HTMLParser):
    def __init__(self, filename):
        super().__init__(convert_charrefs=True)
        self.document = Element("#document")
        self.stack = [self.document]
        self.doctypes = []
        self.feed((ROOT / filename).read_text(encoding="utf-8"))
        self.close()

    def handle_decl(self, declaration):
        if declaration.lower().startswith("doctype"):
            self.doctypes.append(declaration.lower())

    def handle_starttag(self, tag, attrs):
        element = Element(tag, dict(attrs))
        self.stack[-1].children.append(element)
        if tag not in VOID_TAGS:
            self.stack.append(element)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)

    def elements(self, tag=None):
        return list(self.document.matching(tag))


class FinalSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages = {path.name: Page(path.name) for path in sorted(ROOT.glob("*.html"))}

    def test_home_and_required_guide_pages_are_separate_documents(self):
        self.assertTrue(EXPECTED_PAGES <= self.pages.keys(), EXPECTED_PAGES - self.pages.keys())
        self.assertIn(len(self.pages) - 1, range(4, 8))

    def test_every_page_has_an_html5_doctype_and_structural_landmarks(self):
        for name, page in self.pages.items():
            with self.subTest(page=name):
                self.assertEqual(page.doctypes, ["doctype html"])
                self.assertEqual(len(page.elements("main")), 1)
                for tag in ("header", "nav", "footer"):
                    self.assertTrue(page.elements(tag), f"Missing <{tag}> landmark")
                self.assertEqual(page.elements("html")[0].attributes.get("lang"), "en")

    def test_primary_navigation_reaches_every_page_and_identifies_current_page(self):
        for name, page in self.pages.items():
            with self.subTest(page=name):
                navigation = [node for node in page.elements() if node.attributes.get("id") == "site-navigation"]
                self.assertEqual(len(navigation), 1)
                links = list(navigation[0].matching("a"))
                destinations = {
                    self.local_path(name, link.attributes["href"]).relative_to(ROOT).as_posix()
                    for link in links
                    if not urlsplit(link.attributes["href"]).fragment
                }
                self.assertTrue(EXPECTED_PAGES <= destinations, EXPECTED_PAGES - destinations)
                self.assertTrue(self.pages.keys() <= destinations, self.pages.keys() - destinations)
                active = [link for link in links if link.attributes.get("aria-current") == "page"]
                self.assertEqual(len(active), 1)
                self.assertEqual(self.local_path(name, active[0].attributes["href"]), ROOT / name)

    def test_titles_and_metadata_are_complete_and_distinct(self):
        titles = set()
        descriptions = set()
        for name, page in self.pages.items():
            with self.subTest(page=name):
                head, = page.elements("head")
                title, = head.matching("title")
                self.assertTrue(title.text())
                self.assertNotIn(title.text(), titles)
                titles.add(title.text())
                declarations = [node.attributes for node in head.matching("meta")]
                self.assertTrue(any(
                    meta.get("charset", "").lower() == "utf-8"
                    or (meta.get("http-equiv", "").lower() == "content-type"
                        and "charset=utf-8" in meta.get("content", "").lower())
                    for meta in declarations
                ))
                metadata = {meta.get("name"): meta.get("content", "") for meta in declarations}
                self.assertIn("width=device-width", metadata.get("viewport", ""))
                description = metadata.get("description", "").strip()
                self.assertTrue(description)
                self.assertNotIn(description, descriptions)
                descriptions.add(description)

    def test_shared_stylesheet_contains_six_or_more_style_rules(self):
        for name, page in self.pages.items():
            with self.subTest(page=name):
                stylesheet_hrefs = [link.attributes.get("href") for link in page.elements("link")
                                    if link.attributes.get("rel") == "stylesheet"]
                self.assertEqual(stylesheet_hrefs, ["styles.css"])
        css = (ROOT / "styles.css").read_text(encoding="utf-8")
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
        rules = re.findall(r"([^{}]+)\{[^{}]*:[^{}]*\}", css)
        self.assertGreaterEqual(len(rules), 6)

    def test_pages_supply_readable_content_and_useful_image_alternatives(self):
        for name, page in self.pages.items():
            with self.subTest(page=name):
                main, = (page.elements("main") or [node for node in page.elements()
                                                  if node.attributes.get("id") == "main-content"])
                self.assertEqual(len(list(main.matching("h1"))), 1)
                self.assertGreaterEqual(len(main.text().split()), 30)
                images = list(main.matching("img"))
                for image in images:
                    self.assertIn("alt", image.attributes)
                    self.assertTrue(image.attributes.get("src"))
                if name != "contact.html":
                    has_image = any(image.attributes.get("alt", "").strip() for image in images)
                    has_poster = name == "transportation.html" and self.has_described_poster(name, page, main)
                    self.assertTrue(has_image or has_poster,
                                    "Include an informative image with alt text or a described video poster")

    def has_described_poster(self, name, page, main):
        for video in main.matching("video"):
            poster = video.attributes.get("poster")
            if not poster or not self.local_path(name, poster).is_file():
                continue
            description_ids = video.attributes.get("aria-describedby", "").split()
            if any(node.attributes.get("id") in description_ids and "hidden" not in node.attributes
                   and node.text() for node in page.elements()):
                return True
            for figure in main.matching("figure"):
                if any(child is video for child in figure.matching("video")) and any(
                    caption.text() and "hidden" not in caption.attributes for caption in figure.matching("figcaption")
                ):
                    return True
        return False

    def test_data_table_has_three_columns_one_header_row_and_three_data_rows(self):
        tables = [table for page in self.pages.values() for table in page.elements("table")]
        self.assertTrue(tables, "Expected a cross-reference table")
        for table in tables:
            headers = list(table.matching("thead"))
            bodies = list(table.matching("tbody"))
            self.assertEqual(len(headers), 1)
            self.assertEqual(len(bodies), 1)
            self.assertTrue(any(caption.text() for caption in table.matching("caption")))
            header_rows = list(headers[0].matching("tr"))
            self.assertEqual(len(header_rows), 1)
            columns = list(header_rows[0].matching("th"))
            self.assertGreaterEqual(len(columns), 3)
            self.assertTrue(all(column.text() and column.attributes.get("scope") == "col"
                                for column in columns))
            data_rows = list(bodies[0].matching("tr"))
            self.assertGreaterEqual(len(data_rows), 3)
            for row in data_rows:
                cells = [cell for cell in row.matching() if cell.tag in {"td", "th"}]
                self.assertEqual(len(cells), len(columns))
                self.assertTrue(all(cell.text() for cell in cells))

    def test_video_has_native_controls_and_a_local_playable_asset(self):
        videos = [(name, video) for name, page in self.pages.items() for video in page.elements("video")]
        self.assertTrue(videos, "Expected a native <video> element")
        for name, video in videos:
            with self.subTest(page=name):
                self.assertIn("controls", video.attributes)
                self.assertNotIn("autoplay", video.attributes)
                sources = [video.attributes.get("src")]
                sources.extend(source.attributes.get("src") for source in video.matching("source"))
                assets = [self.local_path(name, source) for source in sources if source]
                self.assertTrue(assets)
                self.assertTrue(any(asset.suffix.lower() in {".mp4", ".webm", ".ogg"}
                                    and asset.is_file() and asset.stat().st_size > 0 for asset in assets))

    def test_contact_form_has_four_distinct_labeled_fields(self):
        forms = [form for page in self.pages.values() for form in page.elements("form")]
        self.assertTrue(forms, "Expected a form on the site")
        for form in forms:
            self.assertEqual(form.attributes.get("action"), "#")
            controls = [node for node in form.matching()
                        if node.tag in {"input", "select", "textarea"}
                        and node.attributes.get("type") not in {"hidden", "submit", "reset", "button"}]
            self.assertGreaterEqual(len(controls), 4)
            labels = [label for label in form.matching("label") if label.text()]
            for control in controls:
                control_id = control.attributes.get("id")
                self.assertTrue(any((control_id and label.attributes.get("for") == control_id)
                                    or any(child is control for child in label.matching()) for label in labels),
                                f"Unlabeled form field: {control.attributes}")

    def test_site_has_a_correctly_formed_email_link_and_external_website_link(self):
        links = [link for page in self.pages.values() for link in page.elements("a")]
        urls = [urlsplit(link.attributes.get("href", "")) for link in links if link.text()]
        self.assertTrue(any(url.scheme == "mailto" and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", url.path)
                            for url in urls), "Expected a labeled mailto link")
        self.assertTrue(any(url.scheme == "https" and url.netloc for url in urls), "Expected an external link")

    def test_relative_links_fragments_and_embedded_assets_exist(self):
        page_ids = {}
        for name, page in self.pages.items():
            ids = [node.attributes["id"] for node in page.elements() if "id" in node.attributes]
            self.assertEqual(len(ids), len(set(ids)), f"Duplicate IDs in {name}")
            page_ids[name] = set(ids)
        for name, page in self.pages.items():
            for link in page.elements("a"):
                href = link.attributes.get("href", "")
                with self.subTest(page=name, href=href):
                    self.assertNotIn(href, {"", "#"})
                    target = urlsplit(href)
                    if target.scheme:
                        self.assertIn(target.scheme, {"https", "mailto", "tel"})
                        continue
                    asset = self.local_path(name, href)
                    self.assertTrue(asset.is_file(), f"Broken local link: {href}")
                    if target.fragment and asset.suffix == ".html":
                        ids = page_ids[asset.relative_to(ROOT).as_posix()]
                        self.assertIn(unquote(target.fragment), ids)
            for element in page.elements():
                for attribute in MEDIA_ATTRIBUTES.get(element.tag, ()):
                    href = element.attributes.get(attribute)
                    if href:
                        with self.subTest(page=name, asset=href):
                            asset = self.local_path(name, href)
                            self.assertTrue(asset.is_file() and asset.stat().st_size > 0, f"Missing asset: {href}")

    def test_site_does_not_use_prohibited_markup(self):
        for name, page in self.pages.items():
            with self.subTest(page=name):
                for tag in ("frame", "frameset", "iframe", "font", "style", "center"):
                    self.assertFalse(page.elements(tag), f"Prohibited <{tag}>")
                for node in page.elements():
                    self.assertNotIn("style", node.attributes)
                    self.assertFalse(any(attribute.startswith("spry:") for attribute in node.attributes))

    def local_path(self, page, href):
        target = urlsplit(href)
        path = unquote(target.path)
        self.assertFalse(target.scheme or target.netloc or path.startswith("/"),
                         f"Use a repository-relative URL: {href}")
        asset = ((ROOT / page).parent / path).resolve() if path else ROOT / page
        self.assertTrue(asset.is_relative_to(ROOT), f"URL leaves the project: {href}")
        if asset.is_dir():
            return asset / "index.html"
        return asset
