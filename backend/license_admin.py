#!/usr/bin/env python3
"""Owner CLI for human-approved key delivery. Sends nothing, calls nothing.

  python backend/license_admin.py pending            # prints PLAINTEXT keys: protect the output
  python backend/license_admin.py delivered HASH --approver "Your Name"
  python backend/license_admin.py migrate-json OLD_licenses.json   # one-off import of the old JSON store (idempotent)

Needs LICENSE_DB (sqlite path) or LICENSE_DATABASE_URL (Postgres), same as the server.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import licensing  # noqa: E402
from license_store import migrate_from_legacy_json  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending", help="list keys awaiting delivery")
    d = sub.add_parser("delivered", help="mark a key delivered (drops plaintext)")
    d.add_argument("hash")
    d.add_argument("--approver", required=True)
    m = sub.add_parser("migrate-json", help="import a legacy JSON license DB into the configured store")
    m.add_argument("file")
    a = ap.parse_args(argv)
    try:
        lw = licensing.get_lw()
    except licensing.LicenseNotConfigured as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.cmd == "migrate-json":
        if not os.path.isfile(a.file):
            print(f"error: no such file: {a.file}", file=sys.stderr)
            return 1
        try:
            counts = migrate_from_legacy_json(a.file, lw.store)
        except (ValueError, OSError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        print(f"migrated licenses={counts['licenses']} outbox={counts['outbox']} events={counts['events']}")
        return 0
    if a.cmd == "pending":
        rows = lw.pending_deliveries()
        for r in rows:
            print(f"{r['hash']}\t{r['tier']}\t{r['email']}\t{r['key']}")
        print(f"{len(rows)} pending", file=sys.stderr)
        return 0
    try:
        lw.mark_delivered(a.hash, a.approver.strip())
    except (KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print("marked delivered")
    return 0


if __name__ == "__main__":
    sys.exit(main())
