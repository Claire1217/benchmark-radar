#!/usr/bin/env python3
"""Smoke-test the exact dependency-free GitHub Pages artifact."""

from __future__ import annotations

from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "_site"


class Document(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.scripts: list[str] = []
        self.styles: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if values.get("id"):
            self.ids.append(str(values["id"]))
        if tag == "script" and values.get("src"):
            self.scripts.append(str(values["src"]))
        if tag == "link" and values.get("rel") == "stylesheet" and values.get("href"):
            self.styles.append(str(values["href"]))


def main() -> None:
    index = OUTPUT / "index.html"
    if not index.exists():
        raise SystemExit("missing _site/index.html; run the Pages build first")
    document = Document()
    html = index.read_text(encoding="utf-8")
    document.feed(html)
    if len(document.ids) != len(set(document.ids)):
        raise SystemExit("duplicate HTML id")
    for asset in [*document.scripts, *document.styles]:
        target = OUTPUT / urlsplit(asset).path.removeprefix("./")
        if not target.exists():
            raise SystemExit(f"missing referenced asset: {asset}")
    expected_ids = {"radar-view", "library-view", "saved-count", "benchmark-list", "library-list", "library-domain-list"}
    if missing := expected_ids - set(document.ids):
        raise SystemExit(f"missing interactive regions: {sorted(missing)}")
    app = (OUTPUT / "app.js").read_text(encoding="utf-8")
    styles = (OUTPUT / "styles.css").read_text(encoding="utf-8")
    if 'sort:"attention"' not in app:
        raise SystemExit("Attention must remain the default sort")
    if "description-toggle" in app or "details-panel" in app:
        raise SystemExit("descriptions must display directly without secondary disclosure controls")
    if 'button.textContent=previous?"Show the previous day with results":""' not in app:
        raise SystemExit("Latest must offer a date-free previous-day control")
    if "state.latestFrom=latestAvailableDate()" not in app:
        raise SystemExit("Latest must automatically fall back to the newest non-empty day")
    if "dayDivider" in app or ".day-divider" in styles:
        raise SystemExit("Latest must rely on card dates without redundant day dividers")
    if "new IntersectionObserver" in app:
        raise SystemExit("previous days must load only after an explicit button click")
    if 'evaluationMode!=="viewpoint_probe"' not in app:
        raise SystemExit("viewpoint probes must remain outside public views")
    if any(f'href="#{route}"' not in html for route in ("library", "saved")):
        raise SystemExit("Library, Saved, or Trends navigation missing")
    if 'href="./trends/"' not in html:
        raise SystemExit("Trends page navigation missing")
    trends = (OUTPUT / "trends/index.html").read_text(encoding="utf-8")
    trends_document = Document()
    trends_document.feed(trends)
    if len(trends_document.ids) != len(set(trends_document.ids)):
        raise SystemExit("duplicate Trends HTML id")
    if 'href="../model-evals/"' not in trends or 'href="./model-evals/"' in trends:
        raise SystemExit("Trends must link to the top-level Model Evals page")
    script_ref = re.search(r'src="./(trends\.js\?v=[a-f0-9]{12})"', trends)
    if not script_ref:
        raise SystemExit("Versioned Trends script missing")
    trends_script = (OUTPUT / "trends" / urlsplit(script_ref[1]).path).read_text()
    data_ref = re.search(r"../data/(trends_topics\.json\?v=[a-f0-9]{12})", trends_script)
    if not data_ref:
        raise SystemExit("Versioned Trends data connection missing")
    topic_data = json.loads((OUTPUT / "data" / urlsplit(data_ref[1]).path).read_text())
    if not topic_data.get("topics"):
        raise SystemExit("Trends topics empty")
    if not topic_data.get("coverage", {}).get("completeHistories"):
        raise SystemExit("Trends star-history coverage empty")
    summary = json_script(trends, 'trends-summary')
    if [t['id'] for t in summary['topics']] != [t['id'] for t in topic_data['topics']]:
        raise SystemExit('Trends first view does not match the published topics')
    for topic in summary['topics']:
        if any('repos' in window or 'releases' in window for window in topic['windows'].values()):
            raise SystemExit('Trends records unexpectedly embedded in first view')
        require_local_asset(OUTPUT / 'trends', topic['detailUrl'])
    if not all(rule in styles for rule in (".library-domains{position:sticky", "overflow-y:auto", "overscroll-behavior:contain")):
        raise SystemExit("desktop Library sidebar must scroll independently")
    for name in ("benchmarks_index.json", "library_index.json"):
        json.loads((OUTPUT / "data" / name).read_text(encoding="utf-8"))
    for name in ("robots.txt", "sitemap.xml", "feed.xml", "llms.txt", "social-preview.png", "about/index.html", "model-evals/index.html", "3bf256ad2bac3dbab62facad3a131fdd.txt"):
        if not (OUTPUT / name).exists():
            raise SystemExit(f"missing discovery asset: {name}")
    if '<link rel="canonical" href="https://benchmark-radar.com/">' not in html:
        raise SystemExit("canonical production URL missing")
    if '<link rel="icon" href="/benchmark-radar-mark.png"' not in html:
        raise SystemExit("stable site-wide favicon URL missing")
    structured = re.search(r'<script type="application/ld\+json">\s*(.*?)\s*</script>', html, re.DOTALL)
    if not structured:
        raise SystemExit("structured data missing")
    schema = json.loads(structured.group(1))
    website = next(item for item in schema["@graph"] if item.get("@type") == "WebSite")
    if website.get("name") != "Benchmark Radar" or "benchmark-radar" not in website.get("alternateName", []):
        raise SystemExit("Benchmark Radar site-name signals missing")
    if "Benchmark Radar" not in document_title(html):
        raise SystemExit("Benchmark Radar missing from page title")
    if not any(item.get("@type") == "Dataset" for item in schema["@graph"]):
        raise SystemExit("public benchmark Dataset schema missing")
    repository = next(
        (item for item in schema["@graph"] if item.get("@type") == "SoftwareSourceCode"),
        None,
    )
    if not repository or repository.get("codeRepository") != "https://github.com/Claire1217/benchmark-radar":
        raise SystemExit("official GitHub repository schema missing")
    sitemap = ET.parse(OUTPUT / "sitemap.xml")
    urls = sitemap.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url")
    if len(urls) != 3 or (OUTPUT / "benchmarks").exists():
        raise SystemExit("unexpected generated detail pages or sitemap entries")
    model_evals = (OUTPUT / "model-evals" / "index.html").read_text(encoding="utf-8")
    if '<link rel="canonical" href="https://benchmark-radar.com/model-evals/">' not in model_evals:
        raise SystemExit("Model Evals canonical production URL missing")
    if "Model Evals" not in document_title(model_evals):
        raise SystemExit("Model Evals page title missing")
    matrix = json_script(model_evals, 'preview-data')
    if not matrix.get('observations') or 'report_comparisons' in matrix:
        raise SystemExit('Invalid Model Evals first view')
    views = [matrix]
    model_dir = OUTPUT / 'model-evals'
    for url in matrix['companyUrls'].values():
        views.append(json.loads(require_local_asset(model_dir, url).read_text()))
    for view in views:
        for benchmark in view['benchmarks'].values():
            require_local_asset(model_dir, benchmark['detailUrl'])
    print(f"validated_static_site assets={len(document.scripts) + len(document.styles)} ids={len(document.ids)}")


def json_script(html: str, element_id: str) -> dict:
    match = re.search(r'<script id="' + element_id + r'" type="application/json">(.*?)</script>', html, re.S)
    if not match:
        raise SystemExit(f'Missing embedded {element_id}')
    return json.loads(match[1])


def require_local_asset(directory: Path, url: str) -> Path:
    target = directory / urlsplit(url).path
    if not target.is_file():
        raise SystemExit(f'Missing detail asset: {target}')
    return target


def document_title(html: str) -> str:
    match = re.search(r"<title>(.*?)</title>", html, re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else ""


if __name__ == "__main__":
    main()
