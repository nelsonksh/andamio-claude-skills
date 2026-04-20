/**
 * Sign an unsigned Cardano tx CBOR hex with MeshJS.
 *
 * Why this exists: some Andamio txs register a stake script whose certificate
 * is witnessed by a native (multisig) script — e.g. `project_create` attaches
 * a stake-registration cert under a multisig rule. The node's script-witness
 * accounting needs the signatures emitted in the layout CIP-30 signing
 * produces (via CSL), which Mesh does out of the box. Pycardano's
 * VerificationKeyWitness path appends a single vkey witness but doesn't
 * satisfy the script-hash accounting for these certs, so submit fails with a
 * bare `error` and no Plutus trace. Use this signer whenever an unsigned tx
 * carries a `certificates` field or a `required_signers` list.
 *
 * Inputs:
 *   --unsigned-hex <hex>        unsigned tx cbor hex (or use --unsigned-file)
 *   --unsigned-file <path>      file containing the unsigned hex
 *   --skey-file <path>          cardano-cli-format *.skey JSON ({"cborHex":"5820..."})
 *   --out <path>                write signed cbor hex here (default: stdout)
 *   --partial                   pass partialSign=true to signTx (default: true)
 *
 * Output: signed cbor hex (newline-terminated) to --out or stdout.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { MeshWallet } from "@meshsdk/core";

function arg(name: string): string | undefined {
  const i = process.argv.indexOf(`--${name}`);
  return i >= 0 ? process.argv[i + 1] : undefined;
}
function flag(name: string): boolean {
  return process.argv.includes(`--${name}`);
}

function die(msg: string): never {
  console.error(msg);
  process.exit(1);
}

async function main() {
  const unsignedHex =
    arg("unsigned-hex") ??
    (arg("unsigned-file")
      ? readFileSync(arg("unsigned-file")!, "utf8").trim()
      : undefined);
  if (!unsignedHex) die("pass --unsigned-hex or --unsigned-file");

  const skeyFile = arg("skey-file") ?? die("pass --skey-file");
  const skeyJson = JSON.parse(readFileSync(skeyFile, "utf8"));
  const paymentCborHex: string = skeyJson.cborHex;
  if (!paymentCborHex) die(`skey file ${skeyFile} missing cborHex`);

  const networkId = Number(arg("network") ?? "0");   // 0 = preprod/testnet

  const wallet = new MeshWallet({
    networkId,
    key: {
      type: "cli",
      payment: paymentCborHex,
    },
  });
  await wallet.init();

  const partial = !flag("no-partial");   // default: partialSign=true
  const signedHex = await wallet.signTx(unsignedHex, partial);

  const out = arg("out");
  if (out) {
    writeFileSync(out, signedHex + "\n");
    console.error(`wrote ${out}  (${signedHex.length / 2} bytes)`);
  } else {
    process.stdout.write(signedHex + "\n");
  }
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
