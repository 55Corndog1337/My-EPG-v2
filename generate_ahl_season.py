#!/usr/bin/env python3
"""Build a standalone, full-season AHL XMLTV guide using V4's schedule CSV."""
import argparse
import csv
import gzip
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "v4-mappings" / "ahl-season-2026-27.csv"
INVENTORY = ROOT / "channels.csv"
OUTPUT = ROOT / "v4-output" / "ahl-2026-27.xml.gz"
EASTERN = ZoneInfo("America/New_York")

# Official AHL directory images; San Jose from its official team website.
TEAM_LOGOS = {
    "Abbotsford Canucks": "https://theahl.com/wp-content/uploads/sites/3/2023/11/abb1200.png",
    "Bakersfield Condors": "https://theahl.com/wp-content/uploads/sites/3/2023/11/bak1200.png",
    "Belleville Senators": "https://theahl.com/wp-content/uploads/sites/3/2023/11/bel1200.png",
    "Calgary Wranglers": "https://theahl.com/wp-content/uploads/sites/3/2023/11/cgy1200.png",
    "Charlotte Checkers": "https://theahl.com/wp-content/uploads/sites/3/2023/11/clt1200.png",
    "Chicago Wolves": "https://theahl.com/wp-content/uploads/sites/3/2023/11/chi1200.png",
    "Cleveland Monsters": "https://theahl.com/wp-content/uploads/sites/3/2023/11/cle1200.png",
    "Coachella Valley Firebirds": "https://theahl.com/wp-content/uploads/sites/3/2023/11/cv1200.png",
    "Colorado Eagles": "https://theahl.com/wp-content/uploads/sites/3/2023/11/col1200.png",
    "Grand Rapids Griffins": "https://theahl.com/wp-content/uploads/sites/3/2023/11/gr1200.png",
    "Hamilton Hammers": "https://theahl.com/wp-content/uploads/sites/3/2026/06/ham1200.png",
    "Hartford Wolf Pack": "https://theahl.com/wp-content/uploads/sites/3/2023/11/hfd1200.png",
    "Henderson Silver Knights": "https://theahl.com/wp-content/uploads/sites/3/2023/11/hsk1200.png",
    "Hershey Bears": "https://theahl.com/wp-content/uploads/sites/3/2023/11/her1200.png",
    "Iowa Wild": "https://theahl.com/wp-content/uploads/sites/3/2023/11/ia1200.png",
    "Laval Rocket": "https://theahl.com/wp-content/uploads/sites/3/2023/11/lav1200.png",
    "Lehigh Valley Phantoms": "https://theahl.com/wp-content/uploads/sites/3/2023/11/lv1200.png",
    "Manitoba Moose": "https://theahl.com/wp-content/uploads/sites/3/2023/11/mb1200.png",
    "Milwaukee Admirals": "https://theahl.com/wp-content/uploads/sites/3/2023/11/mil1200.png",
    "Ontario Reign": "https://theahl.com/wp-content/uploads/sites/3/2026/06/ont1200_26.png",
    "Providence Bruins": "https://theahl.com/wp-content/uploads/sites/3/2023/11/pro1200.png",
    "Rochester Americans": "https://theahl.com/wp-content/uploads/sites/3/2023/11/roc1200.png",
    "Rockford IceHogs": "https://theahl.com/wp-content/uploads/sites/3/2023/11/rfd1200.png",
    "San Diego Gulls": "https://theahl.com/wp-content/uploads/sites/3/2023/11/sd1200.png",
    "San Jose Barracuda": "https://d7ejvexv8z1z7.cloudfront.net/assets/teams/_1200x630_fit_center-center_82_none/San-Jose-Barracuda.png?mtime=1748906955",
    "Springfield Thunderbirds": "https://theahl.com/wp-content/uploads/sites/3/2023/11/spr1200.png",
    "Syracuse Crunch": "https://theahl.com/wp-content/uploads/sites/3/2023/11/syr1200.png",
    "Texas Stars": "https://theahl.com/wp-content/uploads/sites/3/2023/11/tex1200.png",
    "Toronto Marlies": "https://theahl.com/wp-content/uploads/sites/3/2023/11/tor1200.png",
    "Tucson Roadrunners": "https://theahl.com/wp-content/uploads/sites/3/2026/06/tuc1200_26-1.png",
    "Utica Comets": "https://theahl.com/wp-content/uploads/sites/3/2023/11/utc1200.png",
    "Wilkes-Barre/Scranton Penguins": "https://theahl.com/wp-content/uploads/sites/3/2023/11/wbs1200.png"
}

# Preserve the previous Hamilton XMLTV ID for existing player assignments.
def display_team(team):
    return "Hamilton Hammers" if team == "Hamilton" else team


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

def add_gap(root, cid, start, stop, title):
    # Daily boundaries ensure players filtering past programme starts still see
    # a current listing, even when the next game is several days away.
    while start < stop:
        local = start.astimezone(EASTERN)
        midnight = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = min(stop, midnight.astimezone(timezone.utc))
        add(root, cid, start, end, title)
        start = end

def build(source, output, inventory=INVENTORY):
    games = {}
    team_streams = defaultdict(set)
    inventory_names = {}
    with inventory.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            name = (row.get("ChannelName") or "").strip()
            sid = (row.get("StreamID") or "").strip()
            if sid and "AHL TEAMS" in name.upper() and "AHL" in (row.get("Group") or "").upper():
                inventory_names[sid] = name

    with source.open(newline="", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            away, home = row["Away"].strip(), row["Home"].strip()
            team, sid = row["Team"].strip(), row["StreamID"].strip()
            if team and sid and sid in inventory_names and team in (away, home):
                team_streams[team].add(sid)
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
    channel_ids = {}
    for team, cid in sorted(ids.items()):
        aliases = [("xtream." + sid, inventory_names[sid]) for sid in sorted(team_streams[team])]
        channel_ids[team] = [cid] + [aid for aid, _ in aliases]
        ch = ET.SubElement(root, "channel", id=cid)
        ET.SubElement(ch, "display-name").text = display_team(team)
        for _, name in aliases:
            ET.SubElement(ch, "display-name").text = name
        ET.SubElement(ch, "icon", src=TEAM_LOGOS[display_team(team)])
        for aid, name in aliases:
            alias = ET.SubElement(root, "channel", id=aid)
            ET.SubElement(alias, "display-name").text = name
            ET.SubElement(alias, "display-name").text = display_team(team)
            ET.SubElement(alias, "icon", src=TEAM_LOGOS[display_team(team)])

    season_start = datetime(2026, 10, 2, tzinfo=EASTERN).astimezone(timezone.utc)
    season_end = datetime(2027, 4, 13, tzinfo=EASTERN).astimezone(timezone.utc)
    for team, fixtures in sorted(by_team.items()):
        cursor = season_start
        for start, end, away, home in sorted(fixtures):
            if start < cursor:
                raise ValueError(f"Overlapping games for {team}: {start}")
            title = f"{display_team(away)} @ {display_team(home)}"
            local = start.astimezone(EASTERN)
            when = local.strftime("%A, %B %d, %I:%M %p %Z")
            for cid in channel_ids[team]:
                add_gap(root, cid, cursor, start, f"Next Game: {title} ({when})")
                add(root, cid, start, end, title, f"AHL 2026-27 regular season; {when}.")
            cursor = end
        for cid in channel_ids[team]:
            add_gap(root, cid, cursor, season_end, "Event concluded")

    output.parent.mkdir(parents=True, exist_ok=True)
    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    output.write_bytes(gzip.compress(raw, compresslevel=9, mtime=0))
    print(f"{output}: {len(games)} distinct games; {len(by_team)} team channels; "
          f"{len(root.findall('programme'))} programme entries")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--inventory", type=Path, default=INVENTORY)
    args = parser.parse_args()
    build(args.source, args.output, args.inventory)
