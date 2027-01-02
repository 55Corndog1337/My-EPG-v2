#!/usr/bin/env python3
"""Build a standalone, full-season AHL XMLTV guide using V4's schedule CSV."""
import argparse
import csv
import gzip
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "v4-mappings" / "ahl-season-2026-27.csv"
OUTPUT = ROOT / "v4-output" / "ahl-2026-27.xml.gz"
EASTERN = ZoneInfo("America/New_York")

def stamp(dt):
    return dt.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S +0000")

def parse(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("Schedule timestamps must include a timezone")
    return dt.astimezone(timezone.utc)

def team_id(team):
    return re.sub(r"[^A-Za-z0-9]", "", team) + ".ahl1"

def add(root, cid, start, stop, title, desc=None):
    if stop <= start:
        return
    p = ET.SubElement(root, "programme", channel=cid, start=stamp(start), stop=stamp(stop))
    ET.SubElement(p, "title", lang="en").text = title
    if desc:
        ET.SubElement(p, "desc", lang="en").text = desc
        ET.SubElement(p, "category", lang="en").text = "Ice Hockey"

def build(source, output):
    games = {}
    with source.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            away, home = row["Away"].strip(), row["Home"].strip()
            start, end = parse(row["StartUTC"]), parse(row["EndUTC"])
            if not away or not home or away == home or end <= start:
                raise ValueError(f"Invalid game: {row}")
            key = (away, home, start)
            if key in games and games[key] != end:
                raise ValueError(f"Conflicting end times: {key}")
            games[key] = end
    by_team = defaultdict(list)
    for (away, home, start), end in games.items():
        for team in (away, home):
            by_team[team].append((start, end, away, home))
    if len(games) != 1152 or len(by_team) != 32 or any(len(g) != 72 for g in by_team.values()):
        raise ValueError("Incomplete regular season: expected 1,152 games, 32 teams, 72 games per team")
    ids = {team: team_id(team) for team in by_team}
    if len(set(ids.values())) != 32:
        raise ValueError("Duplicate channel IDs")
    root = ET.Element("tv", {"generator-info-name": "My-EPG-v2 AHL 2026-27 full season"})
    for team, cid in sorted(ids.items()):
        ch = ET.SubElement(root, "channel", id=cid)
        ET.SubElement(ch, "display-name").text = team

    season_start = datetime(2026, 10, 2, tzinfo=EASTERN).astimezone(timezone.utc)
    season_end = datetime(2027, 4, 13, tzinfo=EASTERN).astimezone(timezone.utc)
    for team, fixtures in sorted(by_team.items()):
        cid = ids[team]
        cursor = season_start
        for start, end, away, home in sorted(fixtures):
            if start < cursor:
                raise ValueError(f"Overlapping games for {team}: {start}")
            title = f"{away} @ {home}"
            local = start.astimezone(EASTERN)
            when = local.strftime("%A, %B %d, %I:%M %p %Z")
            add(root, cid, cursor, start, f"Next Game: {title} ({when})")
            add(root, cid, start, end, title, f"AHL 2026-27 regular season; {when}.")
            cursor = end
        add(root, cid, cursor, season_end, "Event concluded")

    output.parent.mkdir(parents=True, exist_ok=True)
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    output.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
    print(f"{output}: {len(games)} distinct games; {len(by_team)} team channels; "
          f"{len(root.findall('programme'))} programme entries")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    build(args.source, args.output)
