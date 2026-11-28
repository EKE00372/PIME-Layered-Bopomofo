# SPDX-License-Identifier: MIT
"""Resolve source versions and download new inputs into a staging cache."""

from html.parser import HTMLParser
import json
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from download_sources import download_snapshot

COCT_PAGE = "https://coct.naer.edu.tw/page.jsp?ID=41"
MOE_PAGE = (
    "https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/"
    "respub/dict_concised_download.html"
)
GOVERNMENT_FILES = {
    "coct": (COCT_PAGE, re.compile(r"通用詞頻表.*?(\d{7,8})\.xlsx", re.IGNORECASE)),
    "moe": (MOE_PAGE, re.compile(r"dict_concised_(\d{4}_\d{8})\.zip", re.IGNORECASE)),
}
PIME_FILES = {
    "pime/bpmf.json": "python/cinbase/json/bpmf.json",
    "pime/thphonetic.json": "python/cinbase/json/thphonetic.json",
    "pime/CnsPhonetic.json": "python/cinbase/json/CnsPhonetic.json",
    "pime/cintojson.py": "python/cinbase/tools/cintojson.py",
}
GITHUB_REPOS = {"pime": "EasyIME/PIME", "mcbopomofo_web": "openvanilla/McBopomofoWeb"}


class DownloadLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attributes):
        if tag == "a":
            href = dict(attributes).get("href")
            if href:
                self.links.append(href)


def get_text(url, accept):
    request = Request(url, headers={
        "User-Agent": "PIME-Layered-Bopomofo/1.0 source-fetcher", "Accept": accept,
    })
    with urlopen(request, timeout=30) as response:
        return response.read().decode(response.headers.get_content_charset() or "utf-8")


def version_date(version):
    if len(version) == 7:
        return int(version) + 19110000
    return int(version.split("_")[-1])


def government_download(source, supplied_url=""):
    page, pattern = GOVERNMENT_FILES[source]
    if supplied_url:
        links = [supplied_url]
    else:
        parser = DownloadLinks()
        parser.feed(get_text(page, "text/html"))
        links = parser.links
    candidates = set()
    for link in links:
        parts = urlsplit(urljoin(page, link))
        if parts.scheme != "https" or parts.netloc.lower() != urlsplit(page).netloc:
            continue
        filename = PurePosixPath(unquote(parts.path)).name
        match = pattern.fullmatch(filename)
        if match:
            url = urlunsplit((parts.scheme, parts.netloc, quote(parts.path, safe="/%"),
                              quote(parts.query, safe="=&%+"), ""))
            candidates.add((match[1], url))
    if not candidates:
        raise ValueError(f"Could not identify the {source} download on {supplied_url or page}.")
    latest_date = max(version_date(version) for version, _ in candidates)
    latest = [item for item in candidates if version_date(item[0]) == latest_date]
    if len(latest) != 1:
        raise ValueError(f"Several {source} downloads have the same version. Specify the download URL.")
    return latest[0]


def resolve_commit(repo, ref):
    if re.fullmatch(r"[0-9a-fA-F]{40}", ref):
        return ref.lower()
    url = f"https://api.github.com/repos/{repo}/commits/{quote(ref, safe='')}"
    revision = json.loads(get_text(url, "application/vnd.github+json")).get("sha", "")
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError(f"GitHub did not return a commit for {repo} {ref}.")
    return revision


def capture_entry(entry, cache, url):
    destination = (cache / entry["path"]).resolve()
    if not destination.is_relative_to(cache):
        raise ValueError(f"Invalid source cache path: {entry['path']}")
    print(f"Downloading {entry['id']}", flush=True)
    entry.update(url=url, **download_snapshot(url, destination))


def update_government_source(manifest, cache, source, supplied_url):
    version, url = government_download(source, supplied_url)
    entry = next(item for item in manifest["downloads"] if item.get("source") == source)
    if source == "coct":
        filename = f"coct-general-wordfreq-{version}.xlsx"
        name = f"國家教育研究院《通用詞頻表》{version}"
    else:
        filename = f"dict_concised_{version}.zip"
        name = f"教育部《國語辭典簡編本》{version}"
    entry.update(id=filename, path=f"raw/{filename}")
    capture_entry(entry, cache, url)
    manifest["sources"][source].update(name=name, version=version)


def update_github_source(manifest, cache, source, ref):
    repo = GITHUB_REPOS[source]
    revision = resolve_commit(repo, ref)
    source_record = manifest["sources"][source]
    prefix = f"https://raw.githubusercontent.com/{repo}/{revision}/"
    if source == "pime":
        if revision == manifest["pime_revision"]:
            return
        entries = {entry["path"]: entry for entry in manifest["downloads"]}
        for path, upstream_path in PIME_FILES.items():
            capture_entry(entries[path], cache, prefix + upstream_path)
        manifest["pime_revision"] = revision
    else:
        if revision == source_record["revision"]:
            return
        entry = next(item for item in manifest["downloads"] if item.get("source") == source)
        capture_entry(entry, cache, prefix + "src/McBopomofo/WebData.ts")
    source_record.update(revision=revision, url=f"https://github.com/{repo}/tree/{revision}")


def update_sources(manifest, cache, selections):
    for source, selection in selections.items():
        if source in GOVERNMENT_FILES:
            update_government_source(manifest, cache, source, selection)
        else:
            update_github_source(manifest, cache, source, selection)
