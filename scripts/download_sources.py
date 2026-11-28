#!/usr/bin/env python3
# Extracted from the original source preparation script.
# SPDX-License-Identifier: MIT
"""Download and verify pinned source files."""

import hashlib
import re
import time
from urllib.request import Request, urlopen


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked(path, entry):
    if not path.is_file() or sha(path) != entry["sha256"]:
        raise ValueError("Missing or changed source: {}".format(path))


def download(entry, destination):
    """Download an existing pin and verify its size and hash."""
    return _download(entry["url"], destination, entry["bytes"], entry["sha256"])


def download_snapshot(url, destination):
    """Download a new source and return the size and hash of the received bytes."""
    return _download(url, destination, None, None)


def _download(url, destination, expected_size, expected_hash):
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".download")
    offset = 0
    validator = None
    try:
        with temporary.open("wb") as output:
            while expected_size is None or offset < expected_size:
                end = offset + 1024 * 1024 - 1
                if expected_size is not None:
                    end = min(end, expected_size - 1)
                headers = {
                    "User-Agent": "PIME-Layered-Bopomofo/1.0 source-fetcher",
                    "Range": "bytes={}-{}".format(offset, end),
                    "Accept-Encoding": "identity",
                }
                if validator is not None and offset:
                    headers["If-Range"] = validator[1]
                request = Request(url, headers=headers)
                for attempt in range(3):
                    try:
                        with urlopen(request, timeout=30) as response:
                            if response.status == 200:
                                if offset:
                                    raise ValueError("The server ignored a continuation range.")
                                length = expected_size
                                if length is None and response.headers.get("Content-Length"):
                                    length = int(response.headers["Content-Length"])
                                data = response.read() if length is None else response.read(length + 1)
                                if not data or (length is not None and len(data) != length):
                                    raise ValueError("Unexpected full response length.")
                                reported_size = len(data)
                            elif response.status == 206:
                                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",
                                                     response.headers.get("Content-Range", ""))
                                if not match or int(match[1]) != offset:
                                    raise ValueError("Unexpected Content-Range.")
                                reported_size = int(match[3])
                                if expected_size is not None and reported_size != expected_size:
                                    raise ValueError("Unexpected Content-Range total.")
                                length = int(match[2]) - offset + 1
                                if length <= 0 or int(match[2]) > end or int(match[2]) >= reported_size:
                                    raise ValueError("The server returned a different byte range.")
                                data = response.read(length + 1)
                                if len(data) != length:
                                    raise ValueError("Incomplete ranged response.")
                                if validator is not None and response.headers.get(validator[0]) != validator[1]:
                                    raise ValueError("The source changed during a ranged download.")
                                if offset == 0 and expected_hash is None:
                                    etag = response.headers.get("ETag")
                                    modified = response.headers.get("Last-Modified")
                                    if etag and not etag.startswith("W/"):
                                        validator = ("ETag", etag)
                                    elif modified:
                                        validator = ("Last-Modified", modified)
                            else:
                                raise ValueError("Unexpected HTTP status: {}".format(response.status))
                        break
                    except (OSError, ValueError):
                        if attempt == 2:
                            raise
                        time.sleep(1)
                output.write(data)
                offset += len(data)
                expected_size = reported_size
        checksum = sha(temporary)
        if expected_hash is not None and checksum != expected_hash:
            raise ValueError("Missing or changed source: {}".format(temporary))
        temporary.replace(destination)
        return {"bytes": offset, "sha256": checksum}
    finally:
        if temporary.exists():
            temporary.unlink()


def ensure_source(entry, cache, download_missing):
    path = cache / entry["path"]
    try:
        checked(path, entry)
    except ValueError:
        if not download_missing:
            raise
        print("Downloading " + entry["id"], flush=True)
        download(entry, path)
    return path
