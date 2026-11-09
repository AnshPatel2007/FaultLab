"""Scaffold a FaultLab service: one C adapter and one versioned contract.

    python host/new_service.py pressure-limit --title "Pressure limit"

creates examples/pressure-limit/service.c and contracts/services/pressure-limit-v1.json.
The stub rejects every request with ENOSYS, so its first run FAILs the two cases whose
answer is delivered (normal reply and fresh endpoint) until you write the real vectors
and implement it. A vector may also expect a rejection: {"request": "...", "error": "EINVAL"}.
Nothing else needs registering: CMake, the host evaluator, run-service.ps1 and the
workbench all discover the pair. Existing files are never overwritten.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")

ADAPTER = """\
#include "service_adapter.h"

#include <errno.h>

/* {title}: replace this body with your application logic.
 *
 * Receive one unsigned 64-bit request. Write *reply and return 0, or return a
 * QNX errno to reject the request. FaultLab owns IPC, scheduling, fault hooks
 * and process lifetime; keep diagnostics on stderr (stdout carries harness
 * events). Each test case starts a fresh process and sends one request.
 *
 * Until implemented, every normal reply fails contracts/services/{id}.json. */
int faultlab_service_handle(uint64_t request, uint64_t *reply)
{{
    (void)request;
    (void)reply;
    return ENOSYS;
}}
"""


def scaffold(name: str, title: str | None = None, root: Path = ROOT) -> list[Path]:
    if not NAME.fullmatch(name) or len(name) > 60 or re.search(r"-v[0-9]+\Z", name):
        raise ValueError("Use a lowercase name such as pressure-limit: letters, digits and single hyphens, "
                         "starting with a letter, without a -vN suffix (the contract adds -v1).")
    title = name.replace("-", " ").capitalize() if title is None else title
    if not title.strip() or len(title) > 80 or not title.isprintable():
        raise ValueError("Use a printable title of at most 80 characters.")
    service_id = f"{name}-v1"
    adapter = root/"examples"/name/"service.c"
    contract = root/"contracts"/"services"/f"{service_id}.json"
    existing = [p for p in (adapter.parent, contract) if p.exists()]
    existing += sorted((root/"contracts"/"services").glob(f"{name}-v*.json"))
    if existing:
        raise FileExistsError("Already exists: " + ", ".join(sorted({p.relative_to(root).as_posix() for p in existing}))
                              + ". To change expectations, add a new contract version instead.")
    document = {
        "schema_version": 1,
        "id": service_id,
        "title": title,
        "request_unit": "unsigned integer",
        "reply_meaning": "Describe what each reply value means",
        "vectors": [{"request": "0", "reply": "0"}],
    }
    adapter.parent.mkdir(parents=True)
    contract.parent.mkdir(parents=True, exist_ok=True)
    with adapter.open("x", encoding="utf-8", newline="\n") as output:
        output.write(ADAPTER.format(title=title.replace("*/", "* /"), id=service_id))
    with contract.open("x", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(document, indent=2) + "\n")
    return [adapter, contract]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", help="service name, e.g. pressure-limit")
    parser.add_argument("--title", help="human-readable title shown in the workbench and reports")
    args = parser.parse_args()
    try:
        created = scaffold(args.name, args.title)
    except (ValueError, FileExistsError) as error:
        print(error, file=sys.stderr)
        return 2
    service_id = f"{args.name}-v1"
    for path in created:
        print("Created " + path.relative_to(ROOT).as_posix())
    print(f"""
Next:
  1. Write the expected request/reply pairs in contracts/services/{service_id}.json.
  2. Implement faultlab_service_handle() in examples/{args.name}/service.c.
  3. Build, deploy and run all five IPC fault cases for every vector:
       .\\scripts\\run-service.ps1 -Service {service_id} -Iterations <number of vectors or more>
     or restart the workbench and choose it under IPC request/reply service.""")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
