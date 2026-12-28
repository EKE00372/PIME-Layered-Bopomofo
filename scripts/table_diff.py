# SPDX-License-Identifier: MIT
"""Compare candidate ranks per pronunciation and render a standalone offline report."""
from hashlib import sha256
from html import escape
from itertools import zip_longest
import json
from pathlib import Path

PAGE_SIZE = 9
TEMPLATE = Path(__file__).with_suffix(".html")


def _index(payload):
    table = json.loads(payload)
    readings = {}
    characters = set()
    for key, chars in table["chardefs"].items():
        reading = "".join(table["keynames"][k] for k in key)
        if reading in readings or len(set(chars)) != len(chars):
            raise ValueError(f"重複的讀音或候選字，無法比較順位：{reading}")
        readings[reading] = (key, chars)
        characters.update(chars)
    return {"name": table["cname"], "sha256": sha256(payload).hexdigest()}, readings, characters


def _page(rank):
    return (rank - 1) // PAGE_SIZE + 1 if rank is not None else None


def compare_tables(before, after):
    """Count changed slots separately from individual candidate movements."""
    old_info, old, old_chars = _index(before)
    new_info, new, new_chars = _index(after)
    summary = {
        "added_characters": len(new_chars - old_chars),
        "removed_characters": len(old_chars - new_chars),
        "added_pairs": 0, "removed_pairs": 0, "changed_readings": 0,
        "first9_slots": 0, "first18_slots": 0, "moved": 0,
        "cross_page": 0, "large_moves": 0,
    }
    rows = []
    for reading in sorted(old.keys() | new.keys()):
        old_key, left = old.get(reading, (None, []))
        new_key, right = new.get(reading, (None, []))
        if left == right:
            continue
        summary["changed_readings"] += 1
        for limit in (9, 18):
            slots = zip_longest(left[:limit], right[:limit])
            summary[f"first{limit}_slots"] += sum(a != b for a, b in slots)

        old_ranks = {char: n for n, char in enumerate(left, 1)}
        new_ranks = {char: n for n, char in enumerate(right, 1)}
        for char in old_ranks.keys() | new_ranks.keys():
            a, b = old_ranks.get(char), new_ranks.get(char)
            if a == b:
                continue
            old_page, new_page = _page(a), _page(b)
            delta = None
            if a is None:
                summary["added_pairs"] += 1
            elif b is None:
                summary["removed_pairs"] += 1
            else:
                delta = a - b
                summary["moved"] += 1
                summary["cross_page"] += old_page != new_page
                summary["large_moves"] += abs(delta) >= PAGE_SIZE
            rows.append({
                "reading": reading, "key": new_key if b is not None else old_key, "char": char,
                "old": a, "new": b, "old_page": old_page, "new_page": new_page, "delta": delta,
                "unique": char not in old_chars or char not in new_chars,
            })

    rows.sort(key=lambda row: (-abs(row["delta"] or 0), row["reading"],
                               row["new"] or row["old"], row["char"]))
    return {
        "old": old_info, "new": new_info, "page_size": PAGE_SIZE, "summary": summary,
        "added_readings": sorted(new.keys() - old.keys()),
        "removed_readings": sorted(old.keys() - new.keys()), "rows": rows,
    }


def render_no_baseline(payload):
    name = escape(json.loads(payload)["cname"])
    digest = sha256(payload).hexdigest()
    return f"""<!doctype html>
<html lang="zh-Hant"><meta charset="utf-8">
<title>{name}｜碼表差異報告</title>
<h1>{name}</h1>
<p>無舊版可比較。本次已生成新碼表。</p>
<p>新版 SHA-256 <code>{digest}</code></p>
</html>
""".encode("utf-8")


def render_report(diff):
    template = TEMPLATE.read_text(encoding="utf-8")
    marker = "__TABLE_DIFF_JSON__"
    if template.count(marker) != 1:
        raise ValueError("碼表差異報告範本缺少唯一的資料插入位置。")
    # Even a table name containing a closing script tag must remain plain data.
    data = json.dumps(diff, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    return template.replace(marker, data).encode("utf-8")
