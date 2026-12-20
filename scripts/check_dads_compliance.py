#!/usr/bin/env python3
"""
DADS / WCAG 2.1 AA Compliance & Link Integrity Checker for lightyield.co.jp.

Usage:
    python3 scripts/check_dads_compliance.py
"""

from __future__ import annotations

import glob
import os
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlparse


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def hex_to_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rel_luminance(rgb: tuple[int, int, int]) -> float:
    def ch(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = ch(rgb[0]), ch(rgb[1]), ch(rgb[2])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = rel_luminance(hex_to_rgb(fg_hex))
    l2 = rel_luminance(hex_to_rgb(bg_hex))
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


class PageAuditor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.lang: str | None = None
        self.has_skip_link = False
        self.main_id: str | None = None
        self.logo_svgs: list[dict[str, str | None]] = []
        self.has_bc_nav = False
        self.has_bc_ol = False
        self.has_bc_current = False
        self.toc_nav_aria: str | None = None
        self.has_toc = False
        self.pager_aria: str | None = None
        self.has_pager = False
        self.headings: list[int] = []
        self.inline_style_count = 0
        self.imgs: list[dict[str, str | None]] = []
        self.links: list[dict[str, str | None]] = []
        self.tables: list[dict[str, int | bool]] = []
        self._cur_table: dict[str, int | bool] | None = None
        self.css_hrefs: list[str] = []
        self.js_srcs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = dict(attrs)
        cls = (d.get("class") or "").split()

        if tag == "html":
            self.lang = d.get("lang")
        elif tag == "a":
            if "skip_link" in cls and d.get("href") == "#main-content":
                self.has_skip_link = True
            self.links.append(
                {
                    "href": d.get("href"),
                    "target": d.get("target"),
                    "rel": d.get("rel"),
                }
            )
        elif tag == "main":
            self.main_id = d.get("id")
        elif tag == "svg" and "main_svg_logo" in cls:
            self.logo_svgs.append(
                {
                    "aria-hidden": d.get("aria-hidden"),
                    "focusable": d.get("focusable"),
                }
            )
        elif tag == "nav" and "breadcrumb_container" in cls:
            if d.get("aria-label"):
                self.has_bc_nav = True
        elif tag == "ol" and "breadcrumb_list" in cls:
            self.has_bc_ol = True
        elif tag == "li" and "breadcrumb_item" in cls and d.get("aria-current") == "page":
            self.has_bc_current = True
        elif tag == "nav" and "article_toc" in cls:
            self.has_toc = True
            self.toc_nav_aria = d.get("aria-label")
        elif tag == "nav" and "article_pager" in cls:
            self.has_pager = True
            self.pager_aria = d.get("aria-label")
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.headings.append(int(tag[1]))
        elif tag == "img":
            self.imgs.append({"src": d.get("src"), "alt": d.get("alt")})
        elif tag == "table":
            self._cur_table = {"caption": False, "th": 0, "th_scope": 0}
        elif tag == "caption" and self._cur_table is not None:
            self._cur_table["caption"] = True
        elif tag == "th" and self._cur_table is not None:
            self._cur_table["th"] = int(self._cur_table["th"]) + 1
            if d.get("scope") in ("col", "row", "colgroup", "rowgroup"):
                self._cur_table["th_scope"] = int(self._cur_table["th_scope"]) + 1
        elif tag == "link" and d.get("rel") == "stylesheet" and d.get("href"):
            self.css_hrefs.append(d["href"])
        elif tag == "script" and d.get("src"):
            self.js_srcs.append(d["src"])

        if "style" in d:
            self.inline_style_count += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "table" and self._cur_table is not None:
            self.tables.append(self._cur_table)
            self._cur_table = None


def check_html_files() -> list[str]:
    errors: list[str] = []
    html_files = [os.path.join(REPO_ROOT, "index.html")] + sorted(
        glob.glob(os.path.join(REPO_ROOT, "blog", "**", "*.html"), recursive=True)
    )

    for path in html_files:
        rel = os.path.relpath(path, REPO_ROOT)
        page_dir = os.path.dirname(path)
        with open(path, encoding="utf-8") as f:
            text = f.read()

        p = PageAuditor()
        p.feed(text)

        is_article = bool(re.match(r"^blog/[^/]+/[^/]+/index\.html$", rel))
        is_series = rel in (
            "blog/knowledge-column/index.html",
            "blog/peek-into-wbs/index.html",
            "blog/proposals/index.html",
        )

        if p.lang != "ja":
            errors.append(f"{rel}: <html lang> is {p.lang!r}, expected 'ja'")
        if not p.has_skip_link:
            errors.append(f"{rel}: missing .skip_link to #main-content")
        if p.main_id != "main-content":
            errors.append(f"{rel}: <main> missing id='main-content'")
        if p.headings.count(1) != 1:
            errors.append(f"{rel}: expected exactly one <h1>, found {p.headings.count(1)}")
        for i in range(1, len(p.headings)):
            if p.headings[i] > p.headings[i - 1] + 1:
                errors.append(f"{rel}: heading level jump h{p.headings[i-1]} -> h{p.headings[i]}")
        for svg in p.logo_svgs:
            if svg["aria-hidden"] != "true" or svg["focusable"] != "false":
                errors.append(f"{rel}: logo SVG missing aria-hidden='true' focusable='false'")
        if "outline: none" in text or "outline:none" in text:
            errors.append(f"{rel}: contains forbidden 'outline: none'")
        if p.inline_style_count > 0:
            errors.append(f"{rel}: contains {p.inline_style_count} inline style attribute(s)")

        # Check images exist and have alt
        for img in p.imgs:
            src = img["src"] or ""
            alt = (img["alt"] or "").strip()
            if not alt:
                errors.append(f"{rel}: image {src!r} missing non-empty alt")
            if src and not src.startswith(("http://", "https://", "data:")):
                target = os.path.normpath(os.path.join(page_dir, src.split("?")[0]))
                if not os.path.exists(target):
                    errors.append(f"{rel}: broken image path {src!r}")

        # Check internal links and target=_blank hints
        for link in p.links:
            href = link["href"] or ""
            if link["target"] == "_blank":
                rel_attr = link["rel"] or ""
                if "noopener" not in rel_attr:
                    errors.append(f"{rel}: target='_blank' missing rel='noopener' on {href}")
            if href and not href.startswith(("http://", "https://", "mailto:", "tel:", "#")):
                clean_href = href.split("#")[0].split("?")[0]
                if clean_href:
                    target = os.path.normpath(os.path.join(page_dir, clean_href))
                    if not (os.path.exists(target) or os.path.exists(os.path.join(target, "index.html"))):
                        errors.append(f"{rel}: broken internal link {href!r}")

        for m in re.finditer(r'<a\b[^>]*target="_blank"[^>]*>.*?</a>', text, re.S):
            if "sr_only" not in m.group(0):
                errors.append(f"{rel}: target='_blank' missing sr_only new-tab announcement")

        # Check tables
        for idx, tbl in enumerate(p.tables, 1):
            if not tbl["caption"]:
                errors.append(f"{rel}: table #{idx} missing <caption>")
            if tbl["th"] == 0 or tbl["th"] != tbl["th_scope"]:
                errors.append(f"{rel}: table #{idx} has <th> without scope attribute")

        if is_article or is_series:
            if not (p.has_bc_nav and p.has_bc_ol and p.has_bc_current):
                errors.append(f"{rel}: incomplete DADS breadcrumb markup")

        if is_article:
            if not p.has_toc or not p.toc_nav_aria:
                errors.append(f"{rel}: missing <nav class='article_toc' aria-label='目次'>")
            if not p.has_pager or not p.pager_aria:
                errors.append(f"{rel}: missing <nav class='article_pager' aria-label=...>")

    return errors


def check_css_files() -> list[str]:
    errors: list[str] = []
    base_css = open(os.path.join(REPO_ROOT, "css/base.css"), encoding="utf-8").read()
    top_css = open(os.path.join(REPO_ROOT, "css/top.css"), encoding="utf-8").read()
    blog_css = open(os.path.join(REPO_ROOT, "css/blog.css"), encoding="utf-8").read()

    if "prefers-reduced-motion" not in base_css:
        errors.append("css/base.css: missing prefers-reduced-motion media query")
    if ":focus-visible" not in base_css:
        errors.append("css/base.css: missing :focus-visible rule")
    if ".site_header :focus-visible" not in base_css:
        errors.append("css/base.css: missing dark-background :focus-visible rule")
    if "aria-hidden:" in blog_css:
        errors.append("css/blog.css: contains invalid CSS property 'aria-hidden'")
    if "var(--font-main)" in blog_css:
        errors.append("css/blog.css: references undefined variable '--font-main'")

    for name, content in (("css/base.css", base_css), ("css/top.css", top_css), ("css/blog.css", blog_css)):
        if "outline: none" in content or "outline:none" in content:
            errors.append(f"{name}: contains forbidden 'outline: none'")

    # Extract key tokens & verify contrast ratios
    def find_hex(css: str, var_name: str) -> str | None:
        m = re.search(rf"{re.escape(var_name)}\s*:\s*(#[0-9a-fA-F]{{3,6}})", css)
        return m.group(1) if m else None

    token_checks = [
        ("base --color-accent on #ffffff", find_hex(base_css, "--color-accent"), "#ffffff", 4.5),
        ("base --color-text-secondary on #ffffff", find_hex(base_css, "--color-text-secondary"), "#ffffff", 4.5),
        ("base --color-focus on #ffffff", find_hex(base_css, "--color-focus"), "#ffffff", 3.0),
        ("base --color-focus-outline on #2c3e50", find_hex(base_css, "--color-focus-outline"), "#2c3e50", 3.0),
        ("top --top-ink-muted on #ffffff", find_hex(top_css, "--top-ink-muted"), "#ffffff", 4.5),
        ("top --col-knowledge on #eaf0f8", find_hex(top_css, "--col-knowledge"), "#eaf0f8", 4.5),
        ("top --col-peek on #e6f3f5", find_hex(top_css, "--col-peek"), "#e6f3f5", 4.5),
        ("top --col-proposals on #e8f4ee", find_hex(top_css, "--col-proposals"), "#e8f4ee", 4.5),
    ]
    for label, fg, bg, minimum in token_checks:
        if not fg:
            errors.append(f"CSS token missing for check: {label}")
            continue
        cr = contrast_ratio(fg, bg)
        if cr < minimum:
            errors.append(f"Contrast FAIL ({cr:.2f}:1 < {minimum}:1) for {label} ({fg} on {bg})")

    return errors


def check_svg_files() -> list[str]:
    errors: list[str] = []
    svg_files = sorted(glob.glob(os.path.join(REPO_ROOT, "blog", "**", "*.svg"), recursive=True))
    for path in svg_files:
        rel = os.path.relpath(path, REPO_ROOT)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            errors.append(f"{rel}: invalid XML ({exc})")
            continue
        if root.attrib.get("role") != "img":
            errors.append(f"{rel}: missing role='img'")
        if "<title" not in text:
            errors.append(f"{rel}: missing <title>")
        if "<desc" not in text:
            errors.append(f"{rel}: missing <desc>")
        if "<feDropShadow" in text or "<filter" in text:
            errors.append(f"{rel}: contains decorative <filter>/<feDropShadow>")
        if "<linearGradient" in text or "<radialGradient" in text:
            errors.append(f"{rel}: contains decorative gradient")
    return errors


def main() -> int:
    all_errors = check_html_files() + check_css_files() + check_svg_files()
    if all_errors:
        print(f"FAIL: {len(all_errors)} issue(s) found:")
        for e in all_errors:
            print(f"  - {e}")
        return 1
    html_count = 1 + len(glob.glob(os.path.join(REPO_ROOT, "blog", "**", "*.html"), recursive=True))
    svg_count = len(glob.glob(os.path.join(REPO_ROOT, "blog", "**", "*.svg"), recursive=True))
    print(f"PASS: Checked {html_count} HTML pages, 3 CSS files, and {svg_count} blog SVGs — 0 issues found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
