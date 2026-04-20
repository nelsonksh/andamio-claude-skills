"""
Check Cardano address balances via Blockfrost.

Usage:
    python check_balance.py                      # all wallets in ./wallets/*.addr
    python check_balance.py admin user           # named wallets from ./wallets/
    python check_balance.py addr_test1...        # raw bech32 address(es)

Reads BLOCKFROST_PROJECT_ID and BLOCKFROST_URL from ./.env at project root.
"""
import glob
import os
import sys
import requests

ADA_LOVELACE = 1_000_000


def load_env(env_path: str) -> dict:
    env = {}
    if not os.path.exists(env_path):
        return env
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def resolve_addresses(args: list[str], wallets_dir: str) -> list[tuple[str, str]]:
    """Return list of (label, address) tuples."""
    results = []
    if not args:
        for addr_file in sorted(glob.glob(f"{wallets_dir}/*.addr")):
            name = os.path.splitext(os.path.basename(addr_file))[0]
            with open(addr_file) as f:
                results.append((name, f.read().strip()))
        return results

    for arg in args:
        if arg.startswith("addr"):
            results.append((arg[:20] + "...", arg))
        else:
            addr_file = f"{wallets_dir}/{arg}.addr"
            if not os.path.exists(addr_file):
                print(f"! wallet '{arg}' not found at {addr_file}", file=sys.stderr)
                continue
            with open(addr_file) as f:
                results.append((arg, f.read().strip()))
    return results


def fetch_address(base_url: str, project_id: str, address: str) -> dict | None:
    url = f"{base_url}/addresses/{address}"
    resp = requests.get(url, headers={"project_id": project_id}, timeout=15)
    if resp.status_code == 404:
        return None  # address never seen on-chain
    if not resp.ok:
        print(f"! HTTP {resp.status_code} for {address[:20]}...: {resp.text}", file=sys.stderr)
        return None
    return resp.json()


def format_balance(data: dict) -> str:
    lovelace = 0
    tokens = []
    for amt in data.get("amount", []):
        if amt["unit"] == "lovelace":
            lovelace = int(amt["quantity"])
        else:
            tokens.append(f"  {amt['quantity']} × {amt['unit']}")
    ada = lovelace / ADA_LOVELACE
    lines = [f"{ada:,.6f} ADA ({lovelace:,} lovelace)"]
    if tokens:
        lines.append("  tokens:")
        lines.extend(tokens)
    return "\n".join(lines)


def main():
    cwd = os.getcwd()
    env = load_env(os.path.join(cwd, ".env"))
    project_id = env.get("BLOCKFROST_PROJECT_ID") or os.environ.get("BLOCKFROST_PROJECT_ID")
    base_url = env.get("BLOCKFROST_URL") or os.environ.get(
        "BLOCKFROST_URL", "https://cardano-preprod.blockfrost.io/api/v0"
    )

    if not project_id:
        print("ERROR: BLOCKFROST_PROJECT_ID not set in .env or environment", file=sys.stderr)
        sys.exit(1)

    wallets_dir = os.path.join(cwd, "wallets")
    targets = resolve_addresses(sys.argv[1:], wallets_dir)

    if not targets:
        print("No addresses to check.", file=sys.stderr)
        sys.exit(1)

    for label, address in targets:
        print(f"\n{label}  ({address})")
        data = fetch_address(base_url, project_id, address)
        if data is None:
            print("  no on-chain activity yet (unfunded or not seen)")
            continue
        print(f"  {format_balance(data)}")


if __name__ == "__main__":
    main()
