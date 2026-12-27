#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Refresh, compare and package PIME Bopomofo tables."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts/541"))

from apply_bpmf import validate_table_bytes
import generate_bpmf as weighted
from mcbopomofo import generate_bpmf as mcbopomofo
from prepare_sources import prepare_snapshot
from source_updates import update_sources
from table_diff import compare_tables, render_report
from table_sources import json_bytes

PROFILES = ("541", "mcbopomofo")
MANIFEST = ROOT / "data/sources.json"
CHECKSUMS = ROOT / "data/SHA256SUMS"
TABLES = {profile: ROOT / f"bpmf-{profile}.json" for profile in PROFILES}
RECORDS = {profile: ROOT / f"data/release-{profile}.json" for profile in PROFILES}
REPORT_DIR = ROOT / "build/diffs"
DEFAULT_APPLY_SOURCE = b'default=ROOT / "bpmf-541.json"'


def artifact_info(profile, payload):
    return {"path": TABLES[profile].name, "bytes": len(payload), "sha256": sha256(payload).hexdigest()}


def checksum_line(info):
    return f"{info['sha256']}  {info['path']}\n"


def traditional_first_page_summary(cases, table):
    slots = preserved = 0
    for key, _, segments in cases:
        first = segments[0][:18]
        slots += len(first)
        preserved += sum(before == after for before, after in zip(first, table[key]))
    return {
        "traditional_first18_slots": slots,
        "unchanged_traditional_first18_slots": preserved,
        "traditional_first18_preserved_percent": 100 * preserved / slots if slots else 0.0,
    }


def temporary_sibling(path):
    return path.with_name(f".{path.name}.{uuid4().hex}.tmp")


def existing_bytes(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def replace_release_files(originals, updates):
    staged = {}
    replaced = []
    try:
        for path, payload in updates.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = temporary_sibling(path)
            staged[path] = temporary
            with temporary.open("xb") as stream:
                stream.write(payload)
        if any(existing_bytes(path) != payload for path, payload in originals.items()):
            raise RuntimeError("A release file changed during generation. Review it and retry.")
        for path, temporary in staged.items():
            temporary.replace(path)
            replaced.append(path)
    except OSError:
        for path in reversed(replaced):
            if originals[path] is None:
                path.unlink()
                continue
            restore = staged[path]
            with restore.open("xb") as stream:
                stream.write(originals[path])
            restore.replace(path)
        raise
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)


def generate_release_files(cache, download, manifest, originals):
    manifest.update(prepare_snapshot(cache, manifest, download, refresh=True))
    inputs = weighted.load_inputs(cache, manifest)
    rates, projection = weighted.project_genres(inputs[2])
    expected = manifest["expected_table_sha256"]
    for variant in weighted.DEFAULT_VARIANTS:
        payload, report = weighted.generate_profile(variant, inputs, rates, projection)
        expected[variant] = sha256(payload).hexdigest()
        if variant == "541":
            weighted_payload, weighted_report = payload, report
    outputs = {
        "541": weighted_payload,
        "mcbopomofo": mcbopomofo.generate_table(cache, manifest, download),
    }

    updates = {}
    checksums = []
    for profile, payload in outputs.items():
        summary = validate_table_bytes(payload)
        name = summary.pop("name")
        info = artifact_info(profile, payload)
        expected[profile] = info["sha256"]
        checksums.append(checksum_line(info))
        release = json.loads(originals[RECORDS[profile]])
        release.update(name=name, table=info, summary=summary)
        if profile == "541":
            release["weights"] = weighted_report["weights"]
            release["policy"] = {key: value for key, value in weighted_report["policy"].items()
                                 if key != "mcbopomofo_usage"}
            release["projection_metadata"] = weighted_report["projection_metadata"]
            summary.update(weighted_report["summary"])
            summary.update(traditional_first_page_summary(inputs[0], json.loads(payload)["chardefs"]))
        updates[TABLES[profile]] = payload
        updates[RECORDS[profile]] = json_bytes(release, pretty=True)
        print(f"{profile}: {info['sha256']} ({summary['pairs']} pairs)")
    updates[CHECKSUMS] = "".join(checksums).encode("ascii")
    updates[MANIFEST] = json_bytes(manifest, pretty=True)
    return updates


def copy_cached_inputs(cache, staging, manifest):
    paths = [Path(entry["path"]) for entry in manifest["downloads"]]
    paths.append(Path("raw/mcbopomofo-web/WebData.ts"))
    for relative in paths:
        source, target = cache / relative, staging / relative
        if not source.resolve().is_relative_to(cache) or not target.resolve().is_relative_to(staging):
            raise ValueError(f"Invalid source cache path: {relative}")
        if source.is_file() and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)


def publish_with_reports(originals, updates):
    # Use the pre-refresh snapshots, including when the selected sources changed.
    reports = {}
    for table in TABLES.values():
        diff = compare_tables(originals[table], updates[table])
        path = REPORT_DIR / table.with_suffix(".html").name
        reports[path] = diff["summary"]
        originals[path] = existing_bytes(path)
        updates[path] = render_report(diff)
    replace_release_files(originals, updates)
    for path, summary in reports.items():
        print(f"{path} ({summary['moved']} moved, {summary['cross_page']} across pages)")


def refresh_releases(cache, download, selections=None):
    paths = [MANIFEST, CHECKSUMS, *TABLES.values(), *RECORDS.values()]
    originals = {path: path.read_bytes() for path in paths}
    manifest = json.loads(originals[MANIFEST])
    if not selections:
        updates = generate_release_files(cache, download, manifest, originals)
        publish_with_reports(originals, updates)
        return

    cache.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="source-update-", dir=cache) as directory:
        staging = Path(directory).resolve()
        update_sources(manifest, staging, selections)
        copy_cached_inputs(cache, staging, manifest)
        updates = generate_release_files(staging, download, manifest, originals)
        for source in staging.rglob("*"):
            relative = source.relative_to(staging)
            if source.is_file() and "__pycache__" not in relative.parts:
                target = cache / relative
                if not target.resolve().is_relative_to(cache):
                    raise ValueError(f"Invalid source cache path: {relative}")
                payload = source.read_bytes()
                previous = existing_bytes(target)
                if previous != payload:
                    originals[target] = previous
                    updates[target] = payload
        publish_with_reports(originals, updates)


def bundle_readme(release, manifest):
    profile = release["profile"]
    filename = release["table"]["path"]
    if profile == "541":
        sorting_source = (
            "書面、口語、新聞的權重分別為 50%、40%、10%。"
            "[國教院通用詞頻表](https://coct.naer.edu.tw/page.jsp?ID=41) · "
            "[教育部讀音資料](https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/"
            "respub/dict_concised_download.html)"
        )
    else:
        revision = manifest["sources"]["mcbopomofo_web"]["revision"]
        sorting_source = (
            "候選依小麥注音的同音單字分數排序。"
            f"[McBopomofoWeb 語言模型](https://github.com/openvanilla/McBopomofoWeb/blob/"
            f"{revision}/src/McBopomofo/WebData.ts)"
        )
    pinned_pime = f"https://github.com/EasyIME/PIME/tree/{manifest['pime_revision']}/python/cinbase/json"
    return f"""# {release['name']}

適用於 PIME `1.3.0` 及 `2.0.0-beta4` 至 `2.0.0-beta6` 的 ㄅ半注音。`apply-bpmf.cmd` 會優先使用 PIME 內附的 Python。

1. 安裝 PIME 時勾選「注音」組件。升級 PIME 後，請重新套用碼表。
2. 關閉 ㄅ半注音設定視窗，把 ZIP 解壓到可寫入的資料夾，雙擊 `apply-bpmf.cmd` 套用 `{filename}`。
3. 腳本會自動選用「傳統注音」，關閉「優先以聯想字詞排序候選清單」及「中文模式下輸出字串後顯示聯想字詞」，保留其他設定。待 PIME 重啟並顯示「ㄅ半注音後台已就緒」即完成。

套用前會將原碼表 `bpmf.before.json`、既有的個人設定 `config.before.json` 和操作紀錄 `apply-record.json` 存到 `backups/` 的同一個子資料夾。首次建立個人設定時沒有舊設定檔可備份。

`SHA256SUMS` 可核對碼表，`data/release-{profile}.json` 記錄發布資訊。

## 資料來源與授權

候選字取自 PIME 的傳統、泰瑞與中標注音。中標注音取材自數位發展部的 CNS11643 中文標準交換碼全字庫。[PIME 原始碼表]({pinned_pime}) · [全字庫](https://www.cns11643.gov.tw/)

{sorting_source}

備份、套用與重啟工具採 MIT。碼表資料依各來源的授權。[MIT 授權全文](LICENSE)
""".encode("utf-8")


def package_releases(output):
    manifest = json.loads(MANIFEST.read_bytes())
    expected_checksums = CHECKSUMS.read_text(encoding="utf-8").splitlines(keepends=True)
    launcher = (ROOT / "apply-bpmf.cmd").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    apply = (ROOT / "apply_bpmf.py").read_bytes()
    if apply.count(DEFAULT_APPLY_SOURCE) != 1:
        raise ValueError("The default source in apply_bpmf.py has changed. Update the packager.")
    common_files = {
        "apply-bpmf.cmd": launcher,
        "scripts/restart_pime.py": (ROOT / "scripts/restart_pime.py").read_bytes(),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
    }
    files_by_profile = {}
    actual_checksums = []
    for profile in PROFILES:
        payload = TABLES[profile].read_bytes()
        record = RECORDS[profile].read_bytes()
        release = json.loads(record)
        info = artifact_info(profile, payload)
        summary = validate_table_bytes(payload)
        if (release["profile"] != profile or release["name"] != summary["name"]
                or release["table"] != info or manifest["expected_table_sha256"][profile] != info["sha256"]):
            raise ValueError(f"The {profile} table and release manifests disagree.")
        line = checksum_line(info)
        actual_checksums.append(line)
        files_by_profile[profile] = {
            **common_files,
            "apply_bpmf.py": apply.replace(
                DEFAULT_APPLY_SOURCE, f'default=ROOT / "{info["path"]}"'.encode("ascii"), 1
            ),
            info["path"]: payload,
            "README.md": bundle_readme(release, manifest),
            "SHA256SUMS": line.encode("ascii"),
            f"data/release-{profile}.json": record,
        }
    if actual_checksums != expected_checksums:
        raise ValueError("SHA256SUMS differs from the published tables.")

    output.mkdir(parents=True, exist_ok=True)
    bundles = {}
    try:
        for profile, files in files_by_profile.items():
            destination = output / f"PIME-Layered-Bopomofo-{profile}.zip"
            path = temporary_sibling(destination)
            bundles[destination] = path
            with ZipFile(path, "x") as archive:
                for name, content in sorted(files.items()):
                    archive.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED, compresslevel=9)
            with ZipFile(path) as archive:
                if archive.testzip() is not None:
                    raise ValueError(f"Invalid ZIP for {profile}.")
        for destination, bundle in bundles.items():
            print(bundle.replace(destination))
    finally:
        for bundle in bundles.values():
            bundle.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    refresh = commands.add_parser("refresh", help="Regenerate tables and release records from pinned sources.")
    refresh.add_argument("--cache-dir", type=Path, default=ROOT / "data/cache")
    refresh.add_argument("--download", action="store_true", help="Fetch missing or mismatched pinned inputs.")
    refresh.add_argument("--update-coct", metavar="VERSION_OR_URL",
                         help="Download a specific COCT workbook by version (e.g. 1141208) or official XLSX URL.")
    refresh.add_argument("--update-moe", metavar="VERSION_OR_URL",
                         help="Download a specific MOE dictionary by version (e.g. 2014_20260929) or official ZIP URL.")
    refresh.add_argument("--pime-ref", metavar="REF", help="Update PIME sources from a branch, tag or commit.")
    refresh.add_argument("--mcbopomofo-ref", metavar="REF",
                         help="Update the McBopomofoWeb language model from a branch, tag or commit.")
    diff = commands.add_parser("diff", help="Compare two local PIME tables without refreshing sources.")
    diff.add_argument("old", type=Path, help="Previous table JSON.")
    diff.add_argument("new", type=Path, help="New table JSON.")
    diff.add_argument("--output-dir", type=Path, default=REPORT_DIR,
                      help="Directory for the standalone comparison.html report.")
    package = commands.add_parser("package", help="Verify published tables and create both ZIPs.")
    package.add_argument("--output-dir", type=Path, default=ROOT / "build/releases")
    args = parser.parse_args(argv)
    if args.command == "refresh":
        selected = {"coct": args.update_coct, "moe": args.update_moe,
                    "pime": args.pime_ref, "mcbopomofo_web": args.mcbopomofo_ref}
        refresh_releases(args.cache_dir.resolve(), args.download,
                         {source: ref for source, ref in selected.items() if ref is not None})
    elif args.command == "diff":
        output = args.output_dir.resolve() / "comparison.html"
        if output.resolve() in (args.old.resolve(), args.new.resolve()):
            parser.error("The report must not overwrite an input table.")
        old, new = args.old.read_bytes(), args.new.read_bytes()
        validate_table_bytes(old)
        validate_table_bytes(new)
        report = render_report(compare_tables(old, new))
        replace_release_files({output: existing_bytes(output)}, {output: report})
        print(output)
    else:
        package_releases(args.output_dir.resolve())


if __name__ == "__main__":
    main()
