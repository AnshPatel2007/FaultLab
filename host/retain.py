"""Verify a separate host archive before removing bulky completed-run guest copies."""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
from datetime import datetime, timezone

FILES = ("status.json", "config.json", "events.jsonl", "runner.log")
REMOTE = "/data/home/root/faultlab"
ROOT = Path(__file__).resolve().parents[1]


def parse_inventory(text):
    inventory = {}
    for line in text.splitlines():
        name, size, digest = line.split()
        if name not in FILES or name in inventory or not size.isdigit() or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid guest inventory")
        inventory[name] = {"bytes": int(size), "sha256": digest}
    if set(inventory) != set(FILES):
        raise ValueError("Incomplete guest inventory")
    return inventory


def verify(directory, inventory):
    for name in FILES:
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing/unsafe archive file: {name}")
        data = path.read_bytes()
        if len(data) != inventory[name]["bytes"] or hashlib.sha256(data).hexdigest() != inventory[name]["sha256"]:
            raise ValueError(f"Archive mismatch: {name}; guest evidence retained")


def save_receipt(directory, inventory, target, state):
    receipt = {"schema_version": 1, "state": state, "run_id": directory.name, "target": target,
               "verified_utc": datetime.now(timezone.utc).isoformat(), "files": inventory,
               "guest_files_removed": ["events.jsonl", "runner.log"] if state == "retired" else []}
    temporary = directory / "retention.tmp"
    with temporary.open("w", encoding="utf-8") as out:
        json.dump(receipt, out, indent=2)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())
    temporary.replace(directory / "retention.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", required=True)
    parser.add_argument("--key", type=Path, required=True)
    parser.add_argument("--known-hosts", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Retire only copies whose host archive verifies")
    mode.add_argument("--archive-only", action="store_true", help="Copy and verify a host archive; leave every guest file intact")
    parser.add_argument("run_ids", nargs="*")
    args = parser.parse_args()
    ipaddress.IPv4Address(args.target)
    for path in (args.key, args.known_hosts):
        if not path.is_file():
            raise ValueError(f"Missing SSH file: {path}")
    options = ["-o", "MACs=hmac-sha2-256-etm@openssh.com", "-o", "BatchMode=yes",
               "-o", "ConnectTimeout=8", "-o", "StrictHostKeyChecking=yes", "-o", "IdentitiesOnly=yes",
               "-o", f"UserKnownHostsFile={args.known_hosts}", "-i", str(args.key)]
    openssh = Path(os.environ["SystemRoot"]) / "System32" / "OpenSSH"
    destination = f"root@{args.target}"

    def remote(command):
        result = subprocess.run([str(openssh / "ssh.exe"), *options, destination, command],
                                capture_output=True, text=True, timeout=45, check=True)
        return result.stdout

    helper = f"{REMOTE}/tools/faultlab_storage"
    ids = args.run_ids or remote(f"{helper} list").splitlines()
    freed = 0
    for run_id in ids:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", run_id):
            raise ValueError("Invalid run ID")
        inventory = parse_inventory(remote(f"{helper} inspect {run_id}"))
        if not args.apply and not args.archive_only:
            print(f"ELIGIBLE {run_id}: {inventory['events.jsonl']['bytes']} event bytes", flush=True)
            continue
        archive = ROOT / "artifacts" / "retained" / run_id
        archive.mkdir(parents=True, exist_ok=True)
        if archive.is_symlink():
            raise ValueError("Unsafe archive directory")
        for name in FILES:
            path = archive / name
            if path.exists():
                continue  # Never overwrite retained evidence, including failed runs.
            subprocess.run([str(openssh / "scp.exe"), *options,
                            f"{destination}:{REMOTE}/runs/{run_id}/{name}", str(path)],
                           capture_output=True, timeout=45, check=True)
            with path.open("rb+") as saved:
                os.fsync(saved.fileno())
        verify(archive, inventory)
        save_receipt(archive, inventory, args.target, "verified")
        if args.archive_only:
            print(f"VERIFIED ARCHIVE; GUEST UNCHANGED {run_id}", flush=True)
            continue
        hashes = " ".join(inventory[name]["sha256"] for name in FILES)
        if remote(f"{helper} retire {run_id} {hashes}").strip() != "RETIRED":
            raise ValueError("Guest retention did not confirm completion")
        save_receipt(archive, inventory, args.target, "retired")
        freed += inventory["events.jsonl"]["bytes"] + inventory["runner.log"]["bytes"]
        print(f"VERIFIED + RETIRED {run_id}", flush=True)
    print(f"Runs considered: {len(ids)}; guest bytes retired: {freed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
