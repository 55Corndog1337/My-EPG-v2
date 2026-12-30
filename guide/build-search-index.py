#!/usr/bin/env python3
"""Index two XMLTV guides for the searchable website without changing the IPTV feed."""
import datetime as dt
import gzip
import json
import os
import shutil
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "v4-output" / "epg.xml.gz"
DST = ROOT / "guide" / "programmes.json"
NOW = dt.datetime.now(dt.timezone.utc)
CUTOFF = NOW + dt.timedelta(days=2)

def parse_time(value):
    if not value:
        return None
    value = value.strip()
    try:
        return dt.datetime.strptime(value, "%Y%m%d%H%M%S %z")
    except ValueError:
        if len(value) == 14 and value.isdigit():
            try:
                return dt.datetime.strptime(value, "%Y%m%d%H%M%S").replace(tzinfo=dt.timezone.utc)
            except ValueError:
                pass
        return None

def read_guide(path, source):
    names, rows = {}, []
    with open(path, "rb") as raw:
        magic = raw.read(2)
        raw.seek(0)
        stream = gzip.GzipFile(fileobj=raw) if magic == b"\x1f\x8b" else raw
        parser = ET.iterparse(stream, events=("start", "end"))
        _, root = next(parser)
        if root.tag != "tv":
            raise ValueError("Expected an XMLTV <tv> document")
        for event, elem in parser:
            if event != "end":
                continue
            if elem.tag == "channel":
                cid = elem.get("id")
                if cid:
                    names[cid] = next((n.text.strip() for n in elem.findall("display-name") if n.text and n.text.strip()), cid)
                root.remove(elem)
            elif elem.tag == "programme":
                start, stop = parse_time(elem.get("start")), parse_time(elem.get("stop"))
                title = (elem.findtext("title") or "").strip()
                cid = elem.get("channel")
                if cid and title and start and stop and start < stop and stop > NOW and start < CUTOFF:
                    rows.append([cid, title, int(start.timestamp()), int(stop.timestamp()), source])
                root.remove(elem)
        if stream is not raw:
            stream.close()
    if not names:
        raise ValueError("Guide contains no channels")
    return [[names.get(cid,cid),title,start,stop,source] for cid,title,start,stop,source in rows]

def read_extra(url):
    if not url.lower().startswith(("http://","https://")):
        raise ValueError("Extra guide source must use HTTP or HTTPS")
    # Keep the opaque source URL out of both committed files and public output.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "guide.xml"
        request = urllib.request.Request(url, headers={"User-Agent": "My-EPG-search/1.0"})
        with urllib.request.urlopen(request, timeout=180) as response, path.open("wb") as out:
            shutil.copyfileobj(response, out)
        return read_guide(path, "new")

def main():
    base = read_guide(SRC, "original")
    extra = []
    url = os.environ.get("EXTRA_EPG_URL", "").strip()
    status = "not_configured"
    if url:
        try:
            extra = read_extra(url)
            status = "ready"
        except Exception as exc:
            # Do not print exceptions that might include the private source URL.
            raise SystemExit(f"New EPG download or XML validation failed ({type(exc).__name__}); previous website remains deployed.") from None
    rows = base + extra
    DST.parent.mkdir(parents=True, exist_ok=True)
    DST.write_text(json.dumps({"generated": NOW.isoformat(), "programmes": rows, "sources": {"original": len(base), "new": len(extra), "new_status": status}}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Indexed {len(base)} original and {len(extra)} new current/upcoming programmes")

if __name__ == "__main__":
    main()
