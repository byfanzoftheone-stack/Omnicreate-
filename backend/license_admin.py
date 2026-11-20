#!/usr/bin/env python3
"""Owner CLI for human-approved key delivery. Sends nothing, calls nothing.

  python backend/license_admin.py pending            # prints PLAINTEXT keys: protect the output
  python backend/license_admin.py delivered HASH --approver "Your Name"
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import licensing  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending", help="list keys awaiting delivery")
    d = sub.add_parser("delivered", help="mark a key delivered (drops plaintext)")
    d.add_argument("hash")
    d.add_argument("--approver", required=True)
    a = ap.parse_args(argv)
    lw = licensing.get_lw()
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
