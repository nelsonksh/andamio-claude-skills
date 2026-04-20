"""
Poll an Andamio tx's Gateway status until it reaches a terminal state.

Usage:
    python track_tx.py <tx_hash>              # poll until updated/failed/expired
    python track_tx.py <tx_hash> --once       # single status check, then exit
    python track_tx.py <tx_hash> --timeout 1800

Output streams to stderr AND writes to logs/track-<short_hash>.log, so you can
either watch it live or `tail -f` the log from another terminal.
"""
import argparse
import json
import sys

from andamio_tx import Config, Logger, get_tx_status, track_tx


def main():
    ap = argparse.ArgumentParser(description="Track an Andamio transaction to completion.")
    ap.add_argument("tx_hash", help="64-char hex transaction hash.")
    ap.add_argument("--once", action="store_true",
                    help="Just fetch the current status once and exit.")
    ap.add_argument("--timeout", type=int, default=900,
                    help="Max seconds to poll (default 900 = 15min).")
    ap.add_argument("--interval", type=int, default=12,
                    help="Seconds between polls (default 12).")
    args = ap.parse_args()

    cfg = Config.load()

    if args.once:
        status = get_tx_status(cfg, args.tx_hash)
        print(json.dumps(status, indent=2, default=str))
        return

    log = Logger(label=f"track-{args.tx_hash[:12]}")
    log(f"log file: {log.path}")
    log(f"tx_hash:  {args.tx_hash}")
    log(f"polling every {args.interval}s, timeout {args.timeout}s")

    def on_poll(n, s):
        if s is None:
            log(f"poll #{n:<2d}  (not indexed yet)")
            return
        extra = f"  not_indexed_count={s.get('not_indexed_count')}  retry_count={s.get('retry_count')}"
        log(f"poll #{n:<2d}  state={s.get('state')}{extra}")

    try:
        final = track_tx(cfg, args.tx_hash,
                         timeout_s=args.timeout, interval_s=args.interval,
                         initial_delay_s=0, on_poll=on_poll)
        log(f"DONE  final state: {final.get('state')}")
        print(json.dumps(final, indent=2, default=str))
    except TimeoutError as e:
        log(f"TIMEOUT  {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
