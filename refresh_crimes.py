#!/usr/bin/env python
"""Incrementally pull new Chicago crimes into the graph.

load_hybrid_data.py is a one-shot seeder: it calls clear_all() and rebuilds
everything, which re-rolls every synthetic person, gang and MO and changes
every node id. Running that on a schedule would make the graph less
trustworthy, not more - the README, the eval harness and the demo video all
cite specific entities.

So this script is strictly additive. It:
  * finds the newest crime already in the graph
  * asks Chicago only for crimes after that date
  * MERGEs on Chicago's own crime id, so re-runs cannot duplicate
  * creates Locations it has not seen (MERGE on block name)
  * assigns an investigator, so new cases are not orphaned in the dashboard

It never deletes, never clears, and never touches the synthetic intelligence
layer (people, organizations, weapons, vehicles, evidence, modus operandi).

    python refresh_crimes.py            # apply
    python refresh_crimes.py --dry-run  # report only, write nothing
    python refresh_crimes.py --limit 50
"""

import argparse
import sys

import requests
from dotenv import load_dotenv

load_dotenv()

from database import Database  # noqa: E402
# Reuse the seeder's mappings so refreshed rows are indistinguishable in
# shape from the originals rather than a second, drifting convention.
from crime_mapping import get_realistic_time, get_severity, get_status  # noqa: E402

API = "https://data.cityofchicago.org/resource/ijzp-q8t2.json"

# Ceiling on total crimes. Chicago publishes roughly 600 incidents a day, so
# an unbounded scheduled refresh would add ~220k crimes a year: past Aura
# Free's 200k node limit, and long before that it would bury the synthetic
# intelligence layer this project exists to demonstrate. 80 suspects against
# 58,000 crimes is no longer an association graph. Raise this deliberately,
# with the node budget in mind, rather than by accident.
MAX_TOTAL_CRIMES = 3000
CHICAGO = {"lat_min": 41.6, "lat_max": 42.1, "lon_min": -87.95, "lon_max": -87.5}


def newest_in_graph(db) -> str:
    row = db.query("MATCH (c:Crime) RETURN max(c.date) AS d")[0]
    return row["d"] or "2024-01-01"


def fetch_since(date_str: str, limit: int):
    """Chicago's SoDA endpoint, asking only for what we do not already have."""
    params = {
        "$where": f"date > '{date_str}T23:59:59.000'",
        "$limit": limit,
        "$order": "date ASC",
    }
    r = requests.get(API, params=params, timeout=90)
    r.raise_for_status()
    return r.json()


def in_chicago(lat, lon) -> bool:
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return (CHICAGO["lat_min"] <= lat <= CHICAGO["lat_max"]
            and CHICAGO["lon_min"] <= lon <= CHICAGO["lon_max"])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    ap.add_argument("--limit", type=int, default=400, help="max crimes fetched per run")
    ap.add_argument("--max-total", type=int, default=MAX_TOTAL_CRIMES,
                    help=f"stop adding once the graph holds this many crimes (default {MAX_TOTAL_CRIMES})")
    args = ap.parse_args()

    db = Database()
    before = db.query("MATCH (c:Crime) RETURN count(c) AS n")[0]["n"]
    since = newest_in_graph(db)
    print(f"graph holds {before} crimes, newest {since}")

    crimes = fetch_since(since, args.limit)
    print(f"Chicago returned {len(crimes)} crimes after {since}")
    if not crimes:
        print("already current - nothing to do")
        return 0

    usable = [c for c in crimes
              if c.get("id") and in_chicago(c.get("latitude"), c.get("longitude"))]
    print(f"{len(usable)} have usable coordinates inside Chicago")

    room = args.max_total - before
    if room <= 0:
        print(f"graph already holds {before} crimes, at the {args.max_total} ceiling - "
              f"nothing added. Raise --max-total if that is intended.")
        return 0
    if len(usable) > room:
        print(f"capping at {room} to stay under the {args.max_total} ceiling")
        usable = usable[:room]

    if args.dry_run:
        print("\n--dry-run: nothing written. would add, oldest first:")
        for c in usable[:8]:
            print(f"  {c['date'][:10]}  {c.get('primary_type','?'):<22} {c.get('block','?')[:34]}")
        if len(usable) > 8:
            print(f"  ... and {len(usable)-8} more")
        return 0

    investigators = [r["id"] for r in db.query("MATCH (i:Investigator) RETURN i.id AS id")]
    added = relinked = 0

    for c in usable:
        crime_type = c.get("primary_type", "Unknown")
        severity = get_severity(crime_type)
        arrest = str(c.get("arrest", "false")).lower() == "true"

        # MERGE on Chicago's id: a re-run updates in place instead of
        # inserting a second copy of the same incident.
        res = db.query(
            """
            MERGE (c:Crime {id: $id})
            ON CREATE SET c.created_by_refresh = true
            SET c.type = $type, c.date = $date, c.time = $time,
                c.case_number = $case_number, c.description = $description,
                c.arrest_made = $arrest, c.severity = $severity,
                c.status = $status, c.source = 'real_chicago_api'
            RETURN c.created_by_refresh AS fresh
            """,
            {
                "id": c["id"],
                "type": crime_type,
                "date": c.get("date", "")[:10],
                "time": get_realistic_time(crime_type),
                "case_number": c.get("case_number", "UNKNOWN"),
                "description": (c.get("description") or "")[:200],
                "arrest": arrest,
                "severity": severity,
                "status": get_status(arrest, severity),
            },
        )
        if res and res[0].get("fresh"):
            added += 1

        block = (c.get("block") or "").strip()
        if block:
            db.query(
                """
                MERGE (l:Location {name: $name})
                ON CREATE SET l.latitude = $lat, l.longitude = $lon,
                              l.district = $district, l.beat = $beat,
                              l.type = 'street_block', l.source = 'real_chicago_api'
                WITH l
                MATCH (c:Crime {id: $cid})
                MERGE (c)-[:OCCURRED_AT]->(l)
                """,
                {
                    "name": block, "lat": float(c["latitude"]), "lon": float(c["longitude"]),
                    "district": c.get("district"), "beat": c.get("beat"), "cid": c["id"],
                },
            )
            relinked += 1

        # Assign a case officer so new crimes are not flagged as orphans by
        # the dashboard's data-quality panel.
        if investigators:
            db.query(
                """
                MATCH (c:Crime {id: $cid})
                WHERE NOT (c)-[:INVESTIGATED_BY]->()
                MATCH (i:Investigator {id: $iid})
                MERGE (c)-[:INVESTIGATED_BY]->(i)
                """,
                {"cid": c["id"], "iid": investigators[hash(c["id"]) % len(investigators)]},
            )

    db.query("MATCH (c:Crime) WHERE c.created_by_refresh IS NOT NULL REMOVE c.created_by_refresh")

    after = db.query("MATCH (c:Crime) RETURN count(c) AS n")[0]["n"]
    newest = newest_in_graph(db)
    print(f"\nadded {added} new crimes ({relinked} located) — {before} -> {after}")
    print(f"newest crime now {newest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
