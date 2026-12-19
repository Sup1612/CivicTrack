#!/usr/bin/env python3
"""OWNER: M1. Offline verifier for a CivicTrack Evidence Pack. STDLIB ONLY: this exact file is shipped inside every
pack as verify.py, so anyone can check a pack without our code.

Usage:  python verify_pack.py <pack.zip | extracted_dir>      (inside an extracted pack: python verify.py .)
Prints  VALID  or  INVALID first_bad_seq=<n> reason=<...>  and exits 0 / 1.

Checks (ledger spec, frozen in services/api/app/core/ledger.py):
  payload_hash == sha256(payload_bytes)                                (stored bytes, never re-serialised)
  hash         == sha256(f"{prev_hash}|{kind}|{ref_id}|{payload_hash}")
  prev_hash    == previous entry's hash ("0"*64 for seq 0); seqs contiguous
  manifest.json file digests match the files in the pack; head hash matches the last entry."""
import base64
import hashlib
import json
import os
import sys
import zipfile

GENESIS = "0" * 64


def _read(src, name):
    if isinstance(src, zipfile.ZipFile):
        return src.read(name)
    with open(os.path.join(src, name), "rb") as f:
        return f.read()


def verify(path):
    src = zipfile.ZipFile(path) if os.path.isfile(path) else path
    try:
        manifest = json.loads(_read(src, "manifest.json"))
    except Exception as e:  # noqa: BLE001
        return False, None, f"manifest.json unreadable: {e}"
    for name, digest in manifest.get("files", {}).items():
        try:
            if hashlib.sha256(_read(src, name)).hexdigest() != digest:
                return False, None, f"file digest mismatch: {name}"
        except KeyError:
            return False, None, f"missing file: {name}"
        except FileNotFoundError:
            return False, None, f"missing file: {name}"
    lines = [ln for ln in _read(src, "ledger_slice.jsonl").decode("utf-8").splitlines() if ln.strip()]
    prev, expected = None, manifest.get("ledger_from_seq", 0)
    if expected != 0:
        prev = manifest.get("anchor_prev_hash")
    for ln in lines:
        e = json.loads(ln)
        seq = e["seq"]
        if seq != expected:
            return False, expected, "non-contiguous seq"
        pb = base64.b64decode(e["payload_b64"])
        if hashlib.sha256(pb).hexdigest() != e["payload_hash"]:
            return False, seq, "payload_hash mismatch"
        if e["prev_hash"] != (GENESIS if seq == 0 else prev):
            return False, seq, "prev_hash mismatch"
        h = hashlib.sha256(f"{e['prev_hash']}|{e['kind']}|{e['ref_id']}|{e['payload_hash']}".encode()).hexdigest()
        if h != e["hash"]:
            return False, seq, "hash mismatch"
        prev, expected = e["hash"], seq + 1
    if manifest.get("head_hash") and prev != manifest["head_hash"]:
        return False, expected - 1, "head hash differs from manifest"
    return True, None, "ok"


def main(argv):
    path = argv[1] if len(argv) > 1 else "."
    ok, bad, why = verify(path)
    if ok:
        print("VALID")
        return 0
    print(f"INVALID first_bad_seq={bad} reason={why}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
