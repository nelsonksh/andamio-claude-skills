"""
Generate Cardano preprod testnet wallets using PyCardano.

Usage:
    python generate_wallet.py [NAME ...]

If no names are given, generates "admin" and "user" wallets.
Keys are saved to ./wallets/<name>.{payment,stake}.{skey,vkey} and ./wallets/<name>.addr.
"""
import os
import sys
from pycardano import (
    PaymentSigningKey,
    PaymentVerificationKey,
    StakeSigningKey,
    StakeVerificationKey,
    Address,
    Network,
)

NETWORK = Network.TESTNET


def generate_wallet(name: str, wallets_dir: str) -> dict:
    psk = PaymentSigningKey.generate()
    pvk = PaymentVerificationKey.from_signing_key(psk)
    ssk = StakeSigningKey.generate()
    svk = StakeVerificationKey.from_signing_key(ssk)

    addr = Address(payment_part=pvk.hash(), network=NETWORK)

    psk.save(f"{wallets_dir}/{name}.payment.skey")
    pvk.save(f"{wallets_dir}/{name}.payment.vkey")
    ssk.save(f"{wallets_dir}/{name}.stake.skey")
    svk.save(f"{wallets_dir}/{name}.stake.vkey")
    with open(f"{wallets_dir}/{name}.addr", "w") as f:
        f.write(str(addr))

    return {"name": name, "address": str(addr)}


def main():
    names = sys.argv[1:] or ["admin", "user"]
    wallets_dir = os.path.join(os.getcwd(), "wallets")
    os.makedirs(wallets_dir, exist_ok=True)

    for name in names:
        addr_file = f"{wallets_dir}/{name}.addr"
        if os.path.exists(addr_file):
            with open(addr_file) as f:
                print(f"{name:10s} → {f.read().strip()}  (already exists, skipped)")
            continue
        wallet = generate_wallet(name, wallets_dir)
        print(f"{wallet['name']:10s} → {wallet['address']}")

    print(f"\nKeys saved to: {wallets_dir}/")


if __name__ == "__main__":
    main()
