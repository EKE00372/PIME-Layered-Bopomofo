# SPDX-License-Identifier: MIT
"""Resolve source versions and download new inputs into a staging cache."""

import json
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from download_sources import download_snapshot

GOVERNMENT_FILES = {
    "coct": ("https://coct.naer.edu.tw/file/files/通用詞頻表 - 定稿{}.xlsx",
             r"[0-9]{7,8}", r"通用詞頻表.*?(?<![0-9])([0-9]{7,8})\.xlsx"),
    "moe": ("https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/download/"
            "dict_concised_{}.zip", r"[0-9]{4}_[0-9]{8}", r"dict_concised_([0-9]{4}_[0-9]{8})\.zip"),
}
PIME_FILES = {
    "pime/bpmf.json": "python/cinbase/json/bpmf.json",
    "pime/thphonetic.json": "python/cinbase/json/thphonetic.json",
    "pime/CnsPhonetic.json": "python/cinbase/json/CnsPhonetic.json",
    "pime/cintojson.py": "python/cinbase/tools/cintojson.py",
}
GITHUB_REPOS = {"pime": "EasyIME/PIME", "mcbopomofo_web": "openvanilla/McBopomofoWeb"}


def get_text(url, accept):
    request = Request(url, headers={
        "User-Agent": "PIME-Layered-Bopomofo/1.0 source-fetcher", "Accept": accept,
    })
    with urlopen(request, timeout=30) as response:
        return response.read().decode(response.headers.get_content_charset() or "utf-8")


def government_download(source, selection):
    """Resolve exactly the requested version or direct URL without browsing a listing."""
    template, version_pattern, filename_pattern = GOVERNMENT_FILES[source]
    selection = selection.strip()
    url = template.format(selection) if re.fullmatch(version_pattern, selection) else selection
    parts = urlsplit(url)
    filename = PurePosixPath(unquote(parts.path)).name
    match = re.fullmatch(filename_pattern, filename, re.IGNORECASE)
    if parts.scheme != "https" or parts.netloc.lower() != urlsplit(template).netloc or not match:
        raise ValueError(f"--update-{source} 請指定版本號或含版本號的官方 HTTPS 檔案下載網址。")
    return match[1], urlunsplit((parts.scheme, parts.netloc, quote(parts.path, safe="/%"),
                                 quote(parts.query, safe="=&%+"), ""))


def resolve_commit(repo, ref):
    if not ref.strip():
        raise ValueError(f"{repo} 請指定分支、標籤或提交。")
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


def update_government_source(manifest, cache, source, selection):
    version, url = government_download(source, selection)
    entry = next(item for item in manifest["downloads"] if item.get("source") == source)
    if source == "coct":
        filename = f"coct-general-wordfreq-{version}.xlsx"
        label = "定稿" if "定稿" in unquote(urlsplit(url).path) else ""
        name = f"國家教育研究院《通用詞頻表》{label}{version}"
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
