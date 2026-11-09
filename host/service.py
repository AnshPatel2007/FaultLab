"""Evaluate the IPC service fixture from raw measured facts, never native PASS labels."""
from __future__ import annotations
import json
from pathlib import Path
import re
from contracts import Contracts

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT/"contracts/ipc-service-v1.json"
CONTRACT = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
CASES = CONTRACT["cases"]
SERVICE_ID = re.compile(r"(?P<base>[a-z][a-z0-9]*(?:-[a-z0-9]+)*)-v(?P<version>[1-9][0-9]*)\Z")
MAX_SERVICE_VECTORS = 20  # The browser offers at most 20 iterations; each vector needs one.
# Errors a contract may expect, with their QNX values (SDP errno.h). ESRCH, ETIMEDOUT and EINTR
# are excluded: they are the harness's own IPC outcomes and must never be faked by an adapter.
QNX_ERRNO = {"EPERM": 1, "EIO": 5, "EAGAIN": 11, "EACCES": 13, "EBUSY": 16, "EINVAL": 22, "EDOM": 33,
             "ERANGE": 34, "ECANCELED": 47, "ENOTSUP": 48, "ENODATA": 61, "EPROTO": 71, "EBADMSG": 77,
             "EOVERFLOW": 79, "ENOSYS": 89, "EOPNOTSUPP": 103}


def validate_service_contract(contract, stem):
    """Reject a contract the native oracle, evaluator or browser could misread."""
    def text(name, limit):
        value = contract.get(name)
        if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
            raise ValueError(f'"{name}" must be printable text of at most {limit} characters')
    if not isinstance(contract, dict) or type(contract.get("schema_version")) is not int or contract["schema_version"] != 1:
        raise ValueError('expected an object with "schema_version": 1')
    if contract.get("id") != stem or not SERVICE_ID.fullmatch(stem):
        raise ValueError(f'"id" must equal the file name and look like name-v1, not {contract.get("id")!r}')
    text("title", 80); text("request_unit", 80); text("reply_meaning", 200)
    vectors = contract.get("vectors")
    if not isinstance(vectors, list) or not 1 <= len(vectors) <= MAX_SERVICE_VECTORS:
        raise ValueError(f'"vectors" must list 1 to {MAX_SERVICE_VECTORS} request/reply pairs')
    for index, vector in enumerate(vectors):
        if not isinstance(vector, dict) or set(vector) not in ({"request", "reply"}, {"request", "error"}):
            raise ValueError(f"vectors[{index}] must contain request and exactly one of reply or error")
        if "error" in vector and vector["error"] not in QNX_ERRNO:
            raise ValueError(f"vectors[{index}].error must be one of {', '.join(QNX_ERRNO)}")
        for field in ("request", "reply") if "reply" in vector else ("request",):
            value = vector[field]
            if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,19}", value) or int(value) >= 2**64:
                raise ValueError(f"vectors[{index}].{field} must be a canonical unsigned 64-bit decimal string")
    if len({v["request"] for v in vectors}) != len(vectors):
        raise ValueError("each request may appear only once")


def discover_services(root=ROOT):
    """Same convention as cmake/faultlab_services.cmake.

    contracts/services/<name>-v<N>.json is the expectation; examples/<name>/*.c
    implements the highest N. Older versions stay registered for saved evidence.
    Returns (contracts by id, build names by launchable id, source files by launchable id).
    """
    root = Path(root)
    contracts, latest = {}, {}
    for path in sorted((root/"contracts"/"services").glob("*.json")):
        try:
            contract = json.loads(path.read_text(encoding="utf-8"))
            validate_service_contract(contract, path.stem)
        except (OSError, UnicodeError, ValueError) as error:
            raise ValueError(f"Invalid service contract {path.relative_to(root).as_posix()}: {error}") from None
        match = SERVICE_ID.fullmatch(contract["id"])
        contracts[contract["id"]] = contract
        if int(match["version"]) > latest.get(match["base"], (0, ""))[0]:
            latest[match["base"]] = (int(match["version"]), contract["id"])
    binaries, sources = {}, {}
    for base, (_, service_id) in sorted(latest.items()):
        implementation = root/"examples"/base
        if (implementation/"service.c").is_file():
            binaries[service_id] = "service_" + base.replace("-", "_")
            sources[service_id] = sorted(p.relative_to(root).as_posix() for p in implementation.glob("*.c") if p.is_file())
    return contracts, binaries, sources


def service_catalog(contracts, binaries):
    """Browser-facing description of every registered contract; only launchable ones are offered."""
    catalog = []
    for service_id, contract in contracts.items():
        requests = [v["request"] for v in contract["vectors"]]
        catalog.append({"id": service_id, "title": contract["title"], "launchable": service_id in binaries,
                        "minimum": len(requests), "maximum": MAX_SERVICE_VECTORS,
                        "request_unit": contract["request_unit"], "reply_meaning": contract["reply_meaning"],
                        "requests": requests,
                        "errors": {v["request"]: v["error"] for v in contract["vectors"] if "error" in v},
                        "detail": f"Inputs ({contract['request_unit']}): "
                                  f"{', '.join(v['request'] + (' → ' + v['error'] if 'error' in v else '') for v in contract['vectors'])}. "
                                  f"Expected replies: {contract['reply_meaning']}."})
    return sorted(catalog, key=lambda s: (s["title"].casefold(), s["id"]))


SERVICE_CONTRACTS, SERVICE_BINARIES, SERVICE_SOURCES = discover_services()
SERVICE_CATALOG = service_catalog(SERVICE_CONTRACTS, SERVICE_BINARIES)
NS_FIELDS = ("start_ns", "finish_ns", "elapsed_ns", "timeout_ns", "max_elapsed_ns", "reply_sequence", "reply_value")
INT_FIELDS = ("ordinal", "iteration", "server_pid", "chid", "ready", "received", "done", "stop_signal",
              "done_errno", "errno", "rpc_result", "reply_valid", "reply_magic", "reply_version", "reply_bytes",
              "reply_kind", "client_priority", "server_priority", "reaped", "clean_wait", "exit_code", "exit_signal")


def duration(value):
    if not isinstance(value, str) or not re.fullmatch(r"0|[1-9][0-9]{0,19}", value) or int(value) >= 2**64:
        raise ValueError("Expected a canonical unsigned 64-bit decimal string")
    return int(value)


def service_contract(config):
    """Legacy schema-2 runs have the original fixed 41 -> 42 contract."""
    if "service_contract" not in config:
        return SERVICE_CONTRACTS["increment-v1"]
    declared = config["service_contract"]
    name = declared.get("id") if isinstance(declared, dict) else None
    if (not isinstance(name, str) or name not in SERVICE_CONTRACTS or
            json.dumps(declared, sort_keys=True) != json.dumps(SERVICE_CONTRACTS[name], sort_keys=True)):
        raise ValueError("Unknown or changed versioned application service contract")
    return SERVICE_CONTRACTS[name]


def evaluate(config, status, events, *, transport_complete=True):
    checks, problems, measured = Contracts(), [], []
    run_id = config.get("run_id") if isinstance(config, dict) else None
    try:
        if (not isinstance(config, dict) or not isinstance(status, dict) or not isinstance(events, list) or
                any(not isinstance(e, dict) for e in events)):
            raise ValueError("Configuration/status must be objects and evidence must contain records")
        if (type(config.get("schema_version")) is not int or config["schema_version"] != 1 or
                config.get("fixture") != "ipc-service-v1" or
                type(config.get("iterations")) is not int or not 1 <= config["iterations"] <= 100 or
                not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", run_id) or
                json.dumps(config.get("contract"), sort_keys=True) != json.dumps(CONTRACT, sort_keys=True)):
            raise ValueError("Unsupported fixture configuration or changed versioned contract")
        application = service_contract(config)
        vectors = application["vectors"]
        if config["iterations"] < len(vectors):
            raise ValueError("Too few iterations to cover every application test vector")
        expected_count = config["iterations"]*len(CASES)
        if not events or events[0].get("type") != "start":
            raise ValueError("Missing service start record")
        start = events[0]
        if (("service_contract" in config and start.get("service_id") != application["id"]) or
                ("service_id" in start and start["service_id"] != application["id"])):
            raise ValueError("Native service identity differs from its application contract")
        if (start.get("fixture") != "ipc-service-v1" or start.get("clock") != "CLOCK_MONOTONIC" or
                type(start.get("iterations")) is not int or start["iterations"] != config["iterations"] or
                type(start.get("client_pid")) is not int or start["client_pid"] <= 0 or
                any(type(start.get(k)) is not int or start[k] != v for k, v in
                    (("timeout_errno", 260), ("dead_errno", 3), ("stop_signal", 23), ("kill_signal", 9)))):
            raise ValueError("Invalid QNX service start identity/clock/constants")
        if any(type(e.get("schema_version")) is not int or e["schema_version"] != 2 or
               e.get("run_id") != run_id for e in events):
            raise ValueError("Unknown evidence schema or mixed run identities")
        cases = [e for e in events if e.get("type") == "case"]
        summaries = [e for e in events if e.get("type") == "summary"]
        supervisors = [e for e in events if e.get("type") == "supervisor"]
        if [e.get("type") for e in events] != ["start"]+["case"]*expected_count+["summary", "supervisor"]:
            problems.append("Missing, extra, or misordered case/summary/supervisor records")
        if (type(status.get("schema_version")) is not int or status["schema_version"] != 1 or
                status.get("state") != "COMPLETE" or type(status.get("exit_code")) is not int or
                status["exit_code"] not in {0, 1} or not transport_complete):
            problems.append("Incomplete target execution or evidence transfer")
        if len(supervisors) != 1:
            problems.append("Missing independent supervisor cleanup")
        else:
            guard = supervisors[0]
            if (guard.get("worker_pid") != start["client_pid"] or
                    any(type(guard.get(k)) is not int for k in ("worker_pid", "exit_code", "expired", "reaped", "group_cleaned")) or
                    guard.get("exit_code") != status.get("exit_code") or guard.get("exit_code") not in {0, 1} or
                    guard.get("expired") != 0 or guard.get("reaped") != 1 or guard.get("group_cleaned") != 1):
                problems.append("Independent supervisor did not confirm bounded, clean completion")
        if len(summaries) != 1:
            problems.append("Missing or duplicate final summary")
        else:
            summary = summaries[0]
            if (type(summary.get("cases")) is not int or summary["cases"] != expected_count or
                    type(summary.get("failures")) is not int or not 0 <= summary["failures"] <= expected_count or
                    summary["failures"] != sum(e.get("verdict") == "FAIL" for e in cases) or
                    summary.get("verdict") != ("FAIL" if summary["failures"] else "PASS") or
                    status.get("exit_code") != (1 if summary["failures"] else 0)):
                problems.append("Inconsistent native summary/status")
        previous_finish, pids = 0, set()
        for index, raw in enumerate(cases, 1):
            if any(type(raw.get(field)) is not int for field in INT_FIELDS):
                raise ValueError(f"Missing/invalid measured integer in case {index}")
            e = dict(raw)
            for field in NS_FIELDS:
                e[field] = duration(raw.get(field))
            vector = vectors[((index-1)//len(CASES)) % len(vectors)]
            if "service_contract" in config or "request_value" in raw:
                if duration(raw.get("request_value")) != int(vector["request"]):
                    raise ValueError(f"Wrong or missing application request vector in case {index}")
            e["expected_value"] = int(vector["reply"]) if "reply" in vector else None
            e["expected_app_errno"] = QNX_ERRNO[vector["error"]] if "error" in vector else 0
            e["expected_error"] = vector.get("error")
            e["request_value"] = int(vector["request"])
            # Rejection vectors need the native record of the application's answer (app_errno);
            # legacy records without it can only have run reply vectors.
            if "app_errno" in raw or "vector_errno" in raw:
                if any(type(raw.get(f)) is not int for f in ("app_errno", "vector_errno")):
                    raise ValueError(f"Invalid application errno record in case {index}")
                if raw["vector_errno"] != e["expected_app_errno"]:
                    raise ValueError(f"Native oracle disagrees with the contract's expected error in case {index}")
            elif "error" in vector:
                raise ValueError(f"Missing application errno evidence for a rejection vector in case {index}")
            label = CASES[(index-1) % len(CASES)]
            if (e["case"] != label or e["ordinal"] != index or e["iteration"] != (index-1)//len(CASES)+1 or
                    e["server_pid"] <= 0 or e["server_pid"] in pids or e["server_pid"] == start["client_pid"] or
                    e["chid"] < 0 or e["ready"] != 1 or e["client_priority"] != 40 or e["server_priority"] != 30 or
                    e["timeout_ns"] != int(CONTRACT["rpc_timeout_ns"]) or
                    e["max_elapsed_ns"] != int(CONTRACT["max_elapsed_ns"]) or
                    e["start_ns"] <= previous_finish or e["finish_ns"] < e["start_ns"] or
                    e["elapsed_ns"] != e["finish_ns"] - e["start_ns"] or
                    e["reaped"] != 1 or e["clean_wait"] != 1 or e.get("verdict") not in {"PASS", "FAIL"}):
                problems.append(f"Unverifiable identity, order, timing, or cleanup for case {index}")
                # Never use a duration whose endpoints or ordering are unverified.
                continue
            pids.add(e["server_pid"]); previous_finish = e["finish_ns"]
            measured.append(e)
        if len(measured) != expected_count:
            problems.append("The complete ordered case matrix was not measured")
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        checks("evidence_complete", "INCONCLUSIVE", str(error))
        return checks.report(run_id=run_id, fixture="ipc-service-v1")

    complete = not problems
    checks("evidence_complete", "PASS" if complete else "INCONCLUSIVE",
           "Ordered cases, QNX identities, monotonic endpoints, owned exits, and independent guard verified"
           if complete else "; ".join(dict.fromkeys(problems)))
    metrics = {"case_count": len(measured), "iterations": config["iterations"], "cases": {},
               "service_id": application["id"], "service_title": application["title"],
               "request_vectors": [str(v) for v in sorted({e["request_value"] for e in measured})]}
    for e in measured:
        label = e["case"]
        prefix = f"iteration_{e['iteration']}/{label}"
        timeout = label in {"send_blocked_timeout", "reply_blocked_timeout"}
        crash = label == "server_crash"
        send = label == "send_blocked_timeout"
        reply_stall = label == "reply_blocked_timeout"
        expected_errno = start["timeout_errno"] if timeout else start["dead_errno"] if crash else e["expected_app_errno"]
        rpc_ok = e["errno"] == expected_errno and e["rpc_result"] == (-1 if expected_errno else 0)
        boundary_ok = (e["stop_signal"] == (start["stop_signal"] if timeout else 0) and
                       e["received"] == (0 if send else 1) and e["done"] == (0 if send or crash else 1) and
                       e["done_errno"] == (-1 if send or crash else start["dead_errno"] if reply_stall else 0))
        # The application's own answer is judged where it is delivered; after a REPLY-blocked
        # timeout the late answer never reaches the client. Legacy records lack it (reply vectors only).
        if "app_errno" in e:
            boundary_ok = boundary_ok and (e["app_errno"] == -1 if send or crash else
                                           reply_stall or e["app_errno"] == e["expected_app_errno"])
        cleanup_ok = (e["exit_signal"] == (start["kill_signal"] if send or crash else 0) and
                      e["exit_code"] == (-1 if send or crash else 0))
        valid_reply = all(e[field] == value for field, value in
                          (("reply_magic", 0x464C4142), ("reply_version", 1), ("reply_bytes", 32),
                           ("reply_kind", 2), ("reply_sequence", 1), ("reply_value", e["expected_value"]), ("reply_valid", 1)))
        for name, valid, detail in (
            ("ipc_result", rpc_ok, "Measured MsgSend result and QNX errno match the injected case"),
            ("fault_boundary", boundary_ok, "Native readiness, receive, stop and late-reply facts match the case"),
            ("owned_exit", cleanup_ok, "The owned service exited with the expected status or SIGKILL")):
            checks(prefix+"/"+name, ("PASS" if complete else "INCONCLUSIVE") if valid else "FAIL", detail)
        if not timeout and not crash and e["expected_error"] is None:
            checks(prefix+"/reply", ("PASS" if complete else "INCONCLUSIVE") if valid_reply else "FAIL",
                   f"Wire fields and application reply: request {e['request_value']}, "
                   f"expected {e['expected_value']}, observed {e['reply_value']} ({application['id']})")
        elif not timeout and not crash:
            rejected = (e["rpc_result"] == -1 and e["errno"] == e["expected_app_errno"] and
                        e.get("app_errno") == e["expected_app_errno"])
            checks(prefix+"/rejection", ("PASS" if complete else "INCONCLUSIVE") if rejected else "FAIL",
                   f"Application rejection: request {e['request_value']}, expected {e['expected_error']} "
                   f"({e['expected_app_errno']}), observed errno {e['errno']} ({application['id']})")
        checks.bound(prefix+"/rpc_deadline", e["elapsed_ns"], int(CONTRACT["max_elapsed_ns"]),
                     "Guest monotonic duration across TimerTimeout and MsgSend", complete=complete)
        if timeout:
            checks.bound(prefix+"/timeout_not_early", e["elapsed_ns"], int(CONTRACT["rpc_timeout_ns"]),
                         "A blocked call cannot complete before its declared timeout", complete=complete, minimum=True)
        metrics["cases"].setdefault(label, []).append(e["elapsed_ns"])
    for label, samples in metrics["cases"].items():
        samples.sort()
        metrics["cases"][label] = {"samples": len(samples), "min_ns": str(samples[0]), "max_ns": str(samples[-1]),
                                  "p50_ns": str(samples[(len(samples)+1)//2-1]),
                                  "p95_ns": str(samples[(len(samples)*95+99)//100-1])}
    return checks.report(run_id=run_id, fixture="ipc-service-v1", metrics=metrics)


def evaluate_directory(directory):
    directory = Path(directory)
    try:
        config = json.loads((directory/"config.json").read_text(encoding="utf-8-sig"))
        status = json.loads((directory/"status.json").read_text(encoding="utf-8-sig"))
        transport = json.loads((directory/"transport.json").read_text(encoding="utf-8-sig"))
        events = [json.loads(line) for line in (directory/"events.jsonl").read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        report = evaluate(config, status, events, transport_complete=isinstance(transport, dict) and transport.get("complete") is True)
        if report.get("run_id") != directory.name:
            report.update(verdict="INCONCLUSIVE", exit_code=2)
            report["checks"].append(dict(name="run_identity", verdict="INCONCLUSIVE", detail="Directory and run identities differ"))
        return report
    except (OSError, ValueError, UnicodeError) as error:
        checks = Contracts(); checks("evidence_complete", "INCONCLUSIVE", str(error))
        return checks.report(fixture="ipc-service-v1")


def describe(service_id):
    """Build/deployment facts for scripts/run-service.ps1, from the shared registry."""
    if service_id not in SERVICE_BINARIES:
        known = ", ".join(sorted(SERVICE_BINARIES)) or "none"
        raise ValueError(f"{service_id} is not a launchable service. Launchable: {known}. A service needs "
                         "contracts/services/<name>-vN.json (highest N) and examples/<name>/service.c.")
    return {"id": service_id, "binary": "faultlab_" + SERVICE_BINARIES[service_id],
            "contract": f"contracts/services/{service_id}.json", "sources": SERVICE_SOURCES[service_id]}


if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Describe a registered FaultLab service.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--describe", metavar="SERVICE_ID")
    group.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for item in SERVICE_CATALOG:
            print(f"{item['id']:32} {'launchable' if item['launchable'] else 'saved runs only':16} {item['title']}")
        raise SystemExit(0)
    try:
        print(json.dumps(describe(args.describe)))
    except ValueError as error:
        print(error, file=sys.stderr)
        raise SystemExit(2)
