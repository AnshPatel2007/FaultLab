"""Loopback-only FaultLab workbench. QNX owns timing; this host only orchestrates."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

from evaluate import evaluate_directory
import explain
from reporting import html_report, junit_report, reproduce
from service import (CASES as SERVICE_CASES, INT_FIELDS as SERVICE_INTS, NS_FIELDS as SERVICE_NS, duration,
                     SERVICE_CONTRACTS, SERVICE_BINARIES, SERVICE_CATALOG)

ROOT = Path(__file__).resolve().parents[1]
ID = re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
SERVICE = "ipc-service-v1"
# Matched comparisons: stall and slow-reply runs only, labelled the way the workbench names them.
COMPARE_HOOKS = ("before", "after", "delay")
COMPARE_TITLES = {"before": "Request not received", "after": "Reply withheld", "delay": "Slow reply",
                  "crash": "Crash & recovery", "cpu": "CPU pressure", "none": "No-fault control"}
RUN_STAMP = re.compile(r"(\d{8})T(\d{6})")
MIN_START_FREE_KIB = 8192  # Host deployment/collection margin; native timing contracts are unchanged.
MIN_START_FREE_FILES = 32  # QNX6 can exhaust file entries while data blocks remain free.
FIXTURES = [
    {"id": "conveyor", "title": "Conveyor", "detail": "Measured plant simulation, fault recovery, and explicit rearm."},
    {"id": SERVICE, "title": "IPC request/reply service", "default_iterations": 5, "min_iterations": 1, "max_iterations": 20,
     "detail": "Five native IPC cases per iteration. Final measurements appear after retrieval; no live motion or rearm."},
]
SCENARIOS = [
    {"id": "stall-after", "hook": "after", "title": "Stall · reply withheld", "family": "Sensor stall", "timed": True,
     "detail": "At the fault time, suspend the sensor service after it receives a software request, before it replies; release it when the fault ends. Parcel position does not trigger this test."},
    {"id": "stall-before", "hook": "before", "title": "Stall · request not received", "family": "Sensor stall", "timed": True,
     "detail": "At the fault time, suspend the sensor service before it receives a software request; release it when the fault ends. Parcel position does not trigger this test."},
    {"id": "slow-reply", "hook": "delay", "title": "Slow reply · delayed answers", "family": "Sensor delay", "timed": True,
     "detail": "From the fault time until it ends, the sensor holds every request for the chosen delay before replying. A strict timeout may stop the line; an unbounded wait may overrun the control cycle."},
    {"id": "sensor-crash", "hook": "crash", "title": "Sensor crash & recovery", "family": "Sensor crash", "timed": True,
     "detail": "At the fault time, kill the owned sensor, reconnect a new generation, and hold stopped until explicit rearm."},
    {"id": "cpu-pressure", "hook": "cpu", "title": "CPU pressure", "family": "CPU pressure",
     "detail": "Run one priority-5 worker per online vCPU from 5–10 s. Verify CPU time and cycle gaps."},
    {"id": "normal", "hook": "none", "title": "No-fault control", "family": "Control",
     "detail": "Observe normal motion for 15 seconds with the same timing contracts."},
]


class RequestError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def data_free_kib(output):
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[-1].rstrip('/') == '/data' and all(v.isdigit() for v in fields[1:4]):
            return int(fields[3])
    raise ValueError('Could not verify QNX /data free space')


def storage_message(free):
    return (f'QNX storage is low: {free / 1024:.2f} MiB free; at least '
            f'{MIN_START_FREE_KIB / 1024:.0f} MiB is required before deployment. '
            'Archive and verify completed evidence before removing guest duplicates. No new experiment was started.')


def data_free_files(output):
    matches = re.findall(r'^\s*Files\s*:\s*\d+\s+total\s+(\d+)\s+avail\s*$', output, re.M)
    if len(matches) != 1:
        raise ValueError('Could not verify QNX /data free file entries')
    return int(matches[0])


def storage_warning(free, files):
    if free is not None and free < MIN_START_FREE_KIB:
        return storage_message(free)
    if files is not None and files < MIN_START_FREE_FILES:
        return (f'QNX storage has only {files} free file entries; at least {MIN_START_FREE_FILES} '
                'are required before deployment. Archive and verify completed evidence before removing '
                'guest duplicates. No new experiment was started.')
    if free is None or files is None:
        return 'Experiment did not start: QNX storage could not be verified before deployment. Check the target connection and retry.'
    return None


def read_json(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def atomic_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def validate_start(body):
    if not isinstance(body, dict):
        raise RequestError("Choose a supported application fixture.")
    fixture = body.get("fixture", "conveyor")
    if fixture == SERVICE:
        iterations = body.get("iterations", 5)
        service_id = body.get("service_id", "increment-v1")
        # Older contract versions stay readable for saved runs but cannot be launched.
        if not isinstance(service_id, str) or service_id not in SERVICE_BINARIES:
            raise RequestError("Choose a supported service implementation.")
        minimum = len(SERVICE_CONTRACTS[service_id]["vectors"])
        if set(body) - {"fixture", "iterations", "service_id"} or type(iterations) is not int or not minimum <= iterations <= 20:
            raise RequestError(f"This service requires {minimum} through 20 iterations and no conveyor controls.")
        return {"id": "ipc-service", "hook": "service", "fixture": SERVICE}, None, 0
    if fixture != "conveyor" or set(body) - {"fixture", "scenario", "profile", "scheduled_rearm",
                                              "fault_ms", "fault_duration_ms", "delay_ms"}:
        raise RequestError("Choose a supported scenario and profile.")
    scenario = next((s for s in SCENARIOS if s["id"] == body.get("scenario")), None)
    if not scenario or body.get("profile") not in ("hardened", "baseline"):
        raise RequestError("Unknown scenario or profile.")
    rearm = body.get("scheduled_rearm", False)
    if type(rearm) is not bool or (rearm and scenario["hook"] in {"none", "cpu"}):
        raise RequestError("Scheduled rearm is available only for sensor faults.")
    # Fault plan; the same bounds are enforced by run-conveyor.ps1, the QNX runner and the evaluator.
    hook = scenario["hook"]
    fault_ms, duration = body.get("fault_ms", 5000), body.get("fault_duration_ms", 3000)
    delay_ms = body.get("delay_ms", 5 if hook == "delay" else 0)
    if any(type(v) is not int for v in (fault_ms, duration, delay_ms)):
        raise RequestError("Fault time, duration and delay must be whole milliseconds.")
    if not 1000 <= fault_ms <= 12000 or not 100 <= duration <= 9000 or fault_ms + duration > 14000:
        raise RequestError("Start the fault between 1 and 12 s, last 0.1–9 s, and end by 14 s.")
    if hook in {"none", "cpu"} and (fault_ms, duration) != (5000, 3000):
        raise RequestError("No-fault and CPU runs use the fixed 5 s schedule.")
    if (hook == "delay") != (delay_ms != 0) or not 0 <= delay_ms <= 1000:
        raise RequestError("Choose a reply delay of 1–1000 ms for the slow-reply scenario only.")
    release_ms = fault_ms + duration
    rearm_ms = (min(14500, fault_ms + 6000) if hook == "crash" else min(14500, release_ms + 3000)) if rearm else 0
    return dict(scenario, plan={"fault_ms": fault_ms, "release_ms": release_ms, "delay_ms": delay_ms}), body["profile"], rearm_ms


@contextmanager
def host_lock(root):
    directory = Path(root)/'.local'
    directory.mkdir(exist_ok=True)
    with (directory/'workbench.lock').open('a+b') as lock:
        if lock.tell() == 0:
            lock.write(b'0'); lock.flush()
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError('Another FaultLab workbench is already running for this project.') from error
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == 'nt':
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


class Workbench:
    def __init__(self, root=ROOT, target="192.168.209.128", key=None, known_hosts=None, launch_threads=True, sdp=None):
        self.root, self.target = Path(root).resolve(), str(ipaddress.IPv4Address(target))
        self.artifacts = self.root / "artifacts"
        self.key = Path(key or Path.home()/".ssh/faultlab_qnx_ed25519")
        self.known_hosts = Path(known_hosts or Path.home()/"QNXProjects/targets/vmware-qnx800-x86_64/local/ssh-ident")
        self.sdp = Path(sdp or Path.home()/"qnx800")
        self.token = secrets.token_urlsafe(32)
        self.lock, self.control_lock = threading.RLock(), threading.Lock()
        # Optional AI explanations: one request at a time; tests inject a fake client.
        self.explain_lock, self.explain_client = threading.Lock(), None
        self.active = None
        self.jobs, self.event_cache, self.report_cache = {}, {}, {}
        self.directory_cache = {}
        self.stop_event = threading.Event()
        self.connection = {"state": "checking", "address": self.target, "detail": "Checking SSH connection", "checked_at": None}
        self.artifacts.mkdir(parents=True, exist_ok=True)
        for path in self.artifacts.glob("*/web-job.json"):
            job = read_json(path)
            if not isinstance(job, dict) or not ID.fullmatch(job.get("run_id", "")):
                continue
            if job.get("state") in {"STARTING", "RUNNING", "FETCHING"}:
                job.update(state="RECOVERABLE", error="Workbench restarted. Fetch this run's final evidence before starting another.")
                atomic_json(path, job)
            self.jobs[job["run_id"]] = job
        if launch_threads:
            threading.Thread(target=self._target_loop, daemon=True).start()

    def powershell(self, script, *args):
        executable = Path(os.environ.get("SystemRoot", "C:/Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
        return [str(executable), "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(self.root/"scripts"/script), *map(str, args)]

    @staticmethod
    def process_options():
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}

    def ssh_read(self, command, timeout=8):
        ssh = Path(os.environ.get('SystemRoot', 'C:/Windows'))/'System32/OpenSSH/ssh.exe'
        options = ['-o', 'MACs=hmac-sha2-256-etm@openssh.com', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=3',
                   '-o', 'ConnectionAttempts=1', '-o', 'StrictHostKeyChecking=yes', '-o', 'IdentitiesOnly=yes',
                   '-o', f'UserKnownHostsFile={self.known_hosts}', '-i', str(self.key)]
        return subprocess.run([str(ssh), *options, f'root@{self.target}', command],
                              capture_output=True, timeout=timeout, text=True, **self.process_options())

    def known_storage_rejection(self, job):
        """Resolve a storage refusal before launch, with a fresh remote absence check."""
        path = self.artifacts/job['run_id']
        if any((path/name).exists() for name in ('launch.json', 'config.json', 'status.json', 'events.jsonl')):
            return False
        log = path/'workbench.log'
        if not log.is_file():
            return False
        output = log.read_text(encoding='utf-8', errors='replace')
        if not any(marker in output for marker in (
                'At least 4 MiB guest space required; archive completed evidence first',
                'Deployment did not start.', 'deployment did not start.')):
            return False
        # Run IDs originate from validated workbench metadata; still validate before shell use.
        if not ID.fullmatch(job['run_id']):
            return False
        result = self.ssh_read(f"if test ! -e /data/home/root/faultlab/runs/{job['run_id']}; then echo ABSENT; else echo PRESENT; fi")
        if result.returncode != 0 or result.stdout.strip() != 'ABSENT':
            return False
        detail = 'Experiment did not start: QNX storage capacity was insufficient or could not be verified. There is no guest run to fetch. Check the connection and archive completed evidence before retrying.'
        atomic_json(path/'start-failure.json', {'run_id': job['run_id'], 'reason': 'native_storage_preflight',
                    'guest_run_absent': True, 'log_sha256': hashlib.sha256(log.read_bytes()).hexdigest(),
                    'confirmed_utc': datetime.now(timezone.utc).isoformat(), 'detail': detail})
        job.update(state='NOT_STARTED', error=detail)
        return True

    def known_runner_not_started(self, job):
        """Resolve a guest watchdog that stopped before creating the runner.

        runner.c writes ERROR with runner_pid 0 only when it cannot take the shared
        target lock (another experiment or evidence retention owns the target) or
        cannot fork; events.jsonl is created only by the runner. Both facts are
        rechecked on the guest, so nothing that actually ran is ever reclassified."""
        path = self.artifacts/job['run_id']
        status = read_json(path/'status.json', {})
        if (not isinstance(status, dict) or status.get('state') != 'ERROR' or status.get('exit_code') != 2 or
                status.get('runner_pid') != 0 or (path/'events.jsonl').exists() or not ID.fullmatch(job['run_id'])):
            return False
        directory = f"/data/home/root/faultlab/runs/{job['run_id']}"
        result = self.ssh_read(f"if test -d {directory} && test ! -e {directory}/events.jsonl && "
                               f"grep -q '\"runner_pid\":0' {directory}/status.json; then echo NOT_STARTED; else echo PRESENT; fi")
        if result.returncode != 0 or result.stdout.strip() != 'NOT_STARTED':
            return False
        detail = ('Experiment did not start: the QNX watchdog stopped before creating the runner, normally because another '
                  'FaultLab job or evidence retention held the target lock. No experiment ran, so there is no guest '
                  'evidence to fetch. Start a new run.')
        atomic_json(path/'start-failure.json', {'run_id': job['run_id'], 'reason': 'native_runner_not_started',
                    'guest_status': status, 'guest_events_absent': True,
                    'confirmed_utc': datetime.now(timezone.utc).isoformat(), 'detail': detail})
        job.update(state='NOT_STARTED', error=detail)
        return True

    def _target_loop(self):
        while not self.stop_event.is_set():
            # The active runner already samples SSH; avoid a second target poll.
            with self.lock:
                active = self.active
            if active:
                live = self.artifacts/active/"live-status.json"
                if self.jobs.get(active, {}).get("fixture") == SERVICE:
                    self.connection = {"state": "busy", "address": self.target,
                                       "detail": "Service job active. Final evidence arrives after retrieval; connection is not polled during the job.",
                                       "checked_at": None}
                if live.exists():
                    age = max(0, time.time()-live.stat().st_mtime)
                    self.connection = {"state": "connected" if age < 5 else "stale", "address": self.target,
                                       "detail": "Run telemetry connected" if age < 5 else "Telemetry delayed; guest watchdog remains bounded",
                                       "checked_at": datetime.fromtimestamp(live.stat().st_mtime, timezone.utc).isoformat()}
            else:
                try:
                    result = self.ssh_read('uname -sr; df -k /data; df -g /data', timeout=5)
                    connected = result.returncode == 0 and result.stdout.startswith("QNX")
                    free = files = None
                    try:
                        free = data_free_kib(result.stdout) if connected else None
                        files = data_free_files(result.stdout) if connected else None
                    except ValueError:
                        pass
                    self.connection = {"state": "connected" if connected else "offline", "address": self.target,
                                       "detail": (result.stdout.splitlines()[0] + (f' · {free / 1024:.1f} MiB free' if free is not None else ' · storage unverified')) if connected else self.offline_detail(),
                                       "free_kib": free, "free_files": files,
                                       "start_allowed": connected and storage_warning(free, files) is None,
                                       "storage_warning": storage_warning(free, files) if connected else None,
                                       "checked_at": datetime.now(timezone.utc).isoformat()}
                except (OSError, subprocess.SubprocessError):
                    self.connection = {"state": "offline", "address": self.target, "detail": self.offline_detail(),
                                       "checked_at": datetime.now(timezone.utc).isoformat()}
            self.stop_event.wait(2 if active else 8)

    def offline_detail(self):
        # start-workbench.ps1 falls back to loopback when it cannot find the VM: say so, instead of
        # asking for a VM that may already be running.
        if self.target == "127.0.0.1":
            return ("No VM address: the workbench started without finding the QNX VM. Restart it with the VM running, "
                    "or pass -TargetAddress. Saved runs remain available.")
        return "SSH unavailable. Start the QNX VM; saved runs remain available."

    def directories(self):
        # Prefer original evidence over a retained duplicate. No arbitrary browser paths.
        paths = {}
        candidates = list(self.artifacts.glob("*/config.json")) + list(self.artifacts.glob("*/*/config.json"))
        for config in candidates:
            metadata = read_json(config, {})
            if isinstance(metadata, dict) and metadata.get("fixture") not in (None, "conveyor", SERVICE):
                continue
            directory = config.parent
            if not ID.fullmatch(directory.name) or directory.is_symlink():
                continue
            resolved = directory.resolve()
            if not resolved.is_relative_to(self.artifacts.resolve()):
                continue
            if directory.name not in paths or (paths[directory.name].parent.name == "retained" and directory.parent.name != "retained"):
                paths[directory.name] = directory
        for run_id in self.jobs:
            paths.setdefault(run_id, self.artifacts/run_id)
        self.directory_cache = paths.copy()
        return paths

    def directory(self, run_id):
        if not isinstance(run_id, str) or not ID.fullmatch(run_id):
            raise RequestError("Invalid run ID.")
        # Live polling must not scan every saved config for each nested lookup.
        # Revalidate containment on every use; cached paths confer no authority.
        def valid(path):
            if path is None or not path.is_dir() or path.is_symlink():
                return False
            if path.name != run_id or not path.resolve().is_relative_to(self.artifacts.resolve()):
                return False
            if not (path/"config.json").is_file():
                return run_id in self.jobs and path == self.artifacts/run_id
            metadata = read_json(path/"config.json", {})
            return not isinstance(metadata, dict) or metadata.get("fixture") in (None, "conveyor", SERVICE)

        candidates = (self.artifacts/run_id, self.artifacts/"retained"/run_id, self.directory_cache.get(run_id))
        for path in candidates:
            if valid(path):
                self.directory_cache[run_id] = path
                return path
        path = self.directories().get(run_id)  # Legacy grouped evidence, or a real miss.
        if valid(path):
            return path
        raise RequestError("Run not found.", 404)

    def telemetry_age(self, run_id):
        path = self.directory(run_id)/"live-events.jsonl"
        return max(0, time.time()-path.stat().st_mtime) if self.active == run_id and path.exists() else None

    def featured(self):
        """Runs the demo catalog (docs/demo-catalog.json) features, in its order: key and title."""
        catalog = read_json(self.root/"docs"/"demo-catalog.json", {})
        entries = catalog.get("runs", []) if isinstance(catalog, dict) else []
        found = {}
        for order, entry in enumerate(entries if isinstance(entries, list) else []):
            if (isinstance(entry, dict) and isinstance(entry.get("run_id"), str) and isinstance(entry.get("key"), str)
                    and entry["run_id"] not in found):
                found[entry["run_id"]] = {"featured": entry["key"], "featured_order": order,
                                          "title": entry["title"] if isinstance(entry.get("title"), str) else None}
        return found

    def history(self):
        rows = []
        featured = self.featured()
        unlisted = {"featured": None, "featured_order": None, "title": None}
        for run_id, path in self.directories().items():
            config, report = read_json(path/"config.json", {}), read_json(path/"report.json", {})
            job = self.jobs.get(run_id, {})
            if not isinstance(config, dict): config = {}
            if not isinstance(report, dict): report = {}
            fixture = config.get("fixture", job.get("fixture", "conveyor"))
            application = config.get("service_contract", {})
            service_id = application.get("id", job.get("service_id", "increment-v1")) if isinstance(application, dict) else "unknown"
            rows.append({"run_id": run_id, "fixture": fixture, "iterations": config.get("iterations", job.get("iterations")),
                         "service_id": service_id if fixture == SERVICE else None,
                         "validation_fixture": config.get("validation_fixture"),
                         "diagnostic_trace": config.get("diagnostic_trace") is True,
                         "hook": config.get("hook", job.get("hook", "unknown")),
                         "profile": config.get("profile", job.get("profile", "unknown")),
                         "verdict": report.get("verdict", "UNREVIEWED"), "state": job.get("state", "SAVED"),
                         "saved_at": path.stat().st_mtime, "retained": path.parent.name == "retained",
                         **featured.get(run_id, unlisted)})
        return sorted(rows, key=lambda r: r["saved_at"], reverse=True)

    def fixture(self, run_id):
        config = read_json(self.directory(run_id)/"config.json", {})
        fallback = self.jobs.get(run_id, {}).get("fixture", "conveyor")
        return config.get("fixture", fallback) if isinstance(config, dict) else fallback

    @staticmethod
    def service_record(record, run_id, index):
        if (not isinstance(record, dict) or record.get("run_id") != run_id or
                type(record.get("schema_version")) is not int or record["schema_version"] != 2):
            raise ValueError("Invalid service identity/schema")
        kind = record.get("type")
        if kind == "case":
            if record.get("case") not in SERVICE_CASES or any(type(record.get(k)) is not int for k in SERVICE_INTS):
                raise ValueError("Invalid service case")
            values = {k: duration(record.get(k)) for k in SERVICE_NS}
            if "request_value" in record:
                duration(record["request_value"])
            if (record["ordinal"] < 1 or not 1 <= record["iteration"] <= 100 or record["server_pid"] <= 0 or
                    values["start_ns"] == 0 or values["finish_ns"] < values["start_ns"] or
                    values["elapsed_ns"] != values["finish_ns"] - values["start_ns"]):
                raise ValueError("Invalid service display measurement")
        elif kind == "start":
            if type(record.get("client_pid")) is not int or record["client_pid"] <= 0:
                raise ValueError("Invalid service client identity")
        elif kind not in ("summary", "supervisor"):
            raise ValueError("Unknown service record")
        # A display cursor is added to a copy. Raw evidence stays unchanged.
        return dict(record, receive_sequence=index)

    def events(self, run_id):
        directory = self.directory(run_id)
        live = self.active == run_id
        service = self.fixture(run_id) == SERVICE
        if service and live:
            return [], None  # Foreground fixture: never present partially transferred results as live measurements.
        path = directory/("live-events.jsonl" if live else "events.jsonl")
        if not path.exists():
            path = directory/"live-events.jsonl"
        if not path.exists():
            return [], None
        stat = path.stat()
        if stat.st_size > 8*1024*1024:
            raise RequestError("Evidence exceeds the workbench's 8 MiB viewing limit.", 413)
        key = (service, str(path), stat.st_mtime_ns, stat.st_size)
        cached = self.event_cache.get(run_id)
        if cached and cached[0] == key:
            return cached[1:]
        records, error = [], None
        raw = path.read_text(encoding="utf-8-sig")
        lines = raw.splitlines()
        for index, line in enumerate(lines):
            try:
                record = json.loads(line)
                if service:
                    records.append(self.service_record(record, run_id, index+1))
                    continue
                if not isinstance(record, dict) or record.get("run_id") != run_id or type(record.get("receive_sequence")) is not int:
                    raise ValueError("Invalid identity or sequence")
                if (not isinstance(record.get("role"), str) or not isinstance(record.get("event"), str) or
                    type(record.get("generation")) is not int or record["generation"] < 1 or
                    any(not isinstance(record.get(k), str) or not re.fullmatch(r"-?[0-9]{1,20}", record[k])
                        for k in ("time_ns", "a", "b", "c", "d")) or
                    not 0 <= int(record["time_ns"]) < 2**64):
                    raise ValueError("Invalid display payload")
                records.append(record)
            except ValueError:
                if not (live and index == len(lines)-1 and not raw.endswith("\n")):
                    error = "A raw event could not be decoded; final evaluation will verify completeness."
        self.event_cache[run_id] = (key, records, error)
        return records, error

    def report(self, run_id):
        directory = self.directory(run_id)
        if self.active == run_id or self.jobs.get(run_id, {}).get('state') == 'NOT_STARTED':
            return None
        signature = tuple((p.stat().st_mtime_ns, p.stat().st_size) if p.exists() else None for p in
                          (directory/"events.jsonl", directory/"status.json", directory/"config.json", directory/"transport.json"))
        cached = self.report_cache.get(run_id)
        if not cached or cached[0] != signature:
            self.report_cache[run_id] = (signature, evaluate_directory(directory))
        return self.report_cache[run_id][1]

    def run_detail(self, run_id):
        # Mode and report must describe one lifecycle snapshot. A worker can finish
        # while HTTP threads read files; never return a final PASS with mode=live.
        with self.lock:
            return self._run_detail(run_id)

    def _run_detail(self, run_id):
        path = self.directory(run_id)
        job = self.jobs.get(run_id, {})
        active = self.active == run_id
        status = read_json(path/("live-status.json" if active else "status.json"), {})
        status = status if isinstance(status, dict) else {}
        age = self.telemetry_age(run_id)
        config = read_json(path/"config.json", {"profile": job.get("profile"), "hook": job.get("hook"),
                                               "fixture": job.get("fixture", "conveyor"), "iterations": job.get("iterations")})
        # Normalize only the display; evaluation still reads the original evidence.
        config = config if isinstance(config, dict) else {}
        if not (path/"config.json").exists() and job.get("service_id") in SERVICE_CONTRACTS:
            config["service_contract"] = SERVICE_CONTRACTS[job["service_id"]]
        fixture = self.fixture(run_id)
        return {"run_id": run_id, "fixture": fixture, "mode": "live" if active else "replay", "state": job.get("state", "SAVED"),
                "status": status, "config": config, "report": self.report(run_id), "error": job.get("error"),
                "telemetry_age_seconds": age, "controls_available": active and fixture == "conveyor" and status.get("state") == "RUNNING",
                "trace_available": config.get("diagnostic_trace") is True and (path/"trace-report.json").is_file(),
                "recoverable": job.get("state") == "RECOVERABLE", "reproduce": reproduce(config)}

    def _save_job(self, job):
        with self.lock:
            self.jobs[job["run_id"]] = job
            atomic_json(self.artifacts/job["run_id"]/"web-job.json", job)

    def start(self, body):
        scenario, profile, rearm = validate_start(body)
        fixture = scenario.get("fixture", "conveyor")
        with self.lock:
            if self.active or any(j.get("state") == "RECOVERABLE" for j in self.jobs.values()):
                raise RequestError("Finish or fetch the outstanding run before starting another.", 409)
            if self.connection["state"] != "connected":
                raise RequestError("The QNX target is not connected. Start the VM and wait for SSH.", 409)
            if self.connection.get('free_kib') is not None and self.connection['free_kib'] < MIN_START_FREE_KIB:
                raise RequestError(storage_message(self.connection['free_kib']), 409)
            if self.connection.get('free_files') is not None and self.connection['free_files'] < MIN_START_FREE_FILES:
                raise RequestError(storage_warning(self.connection.get('free_kib'), self.connection['free_files']), 409)
            service_id = body.get("service_id", "increment-v1") if fixture == SERVICE else None
            binaries = ("ipc_check", SERVICE_BINARIES[service_id]) if fixture == SERVICE else ("runner", "sensor", "controller", "plant", "load")
            if any(not (self.root/"build/qnx-x86_64"/f"faultlab_{name}").is_file() for name in binaries):
                raise RequestError("Build the QNX binaries with scripts/build.ps1 first.", 409)
            run_id = ("web-service-" if fixture == SERVICE else "web-") + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + secrets.token_hex(4)
            # Reserve atomically in memory. run-conveyor creates the evidence directory.
            self.active = run_id
            job = {"run_id": run_id, "state": "STARTING", "scenario": scenario["id"], "hook": scenario["hook"],
                   "fixture": fixture, "iterations": body.get("iterations", 5) if fixture == SERVICE else None,
                   "service_id": service_id,
                   "profile": profile, "rearm_ms": rearm, "created_utc": datetime.now(timezone.utc).isoformat(), "error": None,
                   **(scenario.get("plan") or {})}
            job["workbench_sources"] = [{"file": name, "sha256": hashlib.sha256((self.root/name).read_bytes()).hexdigest()}
                for name in ("host/workbench.py", "host/reporting.py", "ui/index.html", "ui/style.css", "ui/model.js", "ui/service-model.js", "ui/app.js")]
            (self.artifacts/run_id).mkdir()
            self._save_job(job)
            threading.Thread(target=self._execute, args=(job, False), daemon=True).start()
            return {"run_id": run_id}

    def fetch(self, run_id):
        self.directory(run_id)
        with self.lock:
            if self.active:
                raise RequestError("Another run or fetch is active.", 409)
            if run_id not in self.jobs:
                raise RequestError("Fetch is available for workbench-owned runs only.", 409)
            if self.jobs[run_id].get('state') == 'NOT_STARTED':
                raise RequestError('This experiment never started. There is no guest evidence to fetch.', 409)
            self.active = run_id
            job = dict(self.jobs[run_id], state="FETCHING", error=None)
            self._save_job(job)
            threading.Thread(target=self._execute, args=(job, True), daemon=True).start()
        return {"run_id": run_id}

    def _execute(self, job, fetch):
        run_id = job["run_id"]
        path = self.artifacts/run_id
        # A workbench metadata/log directory is pre-created; the script is explicitly
        # allowed to use it only when no launch/configuration evidence exists.
        path.mkdir(exist_ok=True)
        self._save_job(job)
        service = job.get("fixture") == SERVICE
        script = "run-service.ps1" if service else "run-conveyor.ps1"
        arguments = ["-NoBuild", "-WorkbenchOwned", "-TargetAddress", self.target,
                     "-KeyPath", self.key, "-KnownHostsPath", self.known_hosts, "-PythonPath", sys.executable,
                     "-SdpPath", self.sdp]
        if not service:
            arguments += ["-LiveEvidence"]
        if fetch:
            arguments += ["-FetchRunId", run_id]
        elif service:
            arguments += ["-RunId", run_id, "-Iterations", job["iterations"], "-Service", job.get("service_id") or "increment-v1"]
        else:
            arguments += ["-RunId", run_id, "-Hook", job["hook"], "-Profile", job["profile"], "-RearmAtMs", job["rearm_ms"],
                          "-FaultAtMs", job.get("fault_ms", 5000), "-FaultDurationMs", job.get("release_ms", 8000) - job.get("fault_ms", 5000),
                          "-DelayMs", job.get("delay_ms", 0)]
        try:
            if fetch and (self.known_storage_rejection(job) or self.known_runner_not_started(job)):
                return
            if not fetch:
                # This read-only preflight runs before any deployment or launch command.
                free = files = None
                try:
                    probe = self.ssh_read('df -k /data; df -g /data')
                    free = data_free_kib(probe.stdout) if probe.returncode == 0 else None
                    files = data_free_files(probe.stdout) if probe.returncode == 0 else None
                except (ValueError, OSError, subprocess.SubprocessError):
                    pass
                detail = storage_warning(free, files)
                if detail:
                    atomic_json(path/'start-failure.json', {'run_id': run_id, 'reason': 'host_storage_preflight',
                                'free_kib': free, 'required_kib': MIN_START_FREE_KIB, 'detail': detail,
                                'free_files': files, 'required_files': MIN_START_FREE_FILES,
                                'confirmed_utc': datetime.now(timezone.utc).isoformat()})
                    job.update(state='NOT_STARTED', error=detail)
                    return
            previous_report = (path/"report.json").stat().st_mtime_ns if (path/"report.json").exists() else None
            with (path/"workbench.log").open("ab") as log:
                process = subprocess.Popen(self.powershell(script, *arguments), stdout=log, stderr=log,
                                           cwd=self.root, **self.process_options())
                job["host_pid"] = process.pid
                job["state"] = "FETCHING" if fetch else "RUNNING"
                self._save_job(job)
                try:
                    code = process.wait(timeout=110)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=10)
                    raise RuntimeError("Host retrieval timed out. QNX retains its own bounded watchdog. Fetch evidence again.")
            report = read_json(path/"report.json")
            if report is None or (path/"report.json").stat().st_mtime_ns == previous_report:
                if self.known_storage_rejection(job):
                    return
                raise RuntimeError("Evidence retrieval did not finish. Fetch again; inspect workbench.log for connection details.")
            transport, status = read_json(path/"transport.json", {}), read_json(path/"status.json", {})
            if (not isinstance(transport, dict) or transport.get("complete") is not True or
                    not isinstance(status, dict) or status.get("state") not in {"COMPLETE", "ERROR"}):
                if self.known_runner_not_started(job):
                    return
                raise RuntimeError("Final guest evidence has not been fully retrieved. Fetch again when the target is connected.")
            job.update(state="FINISHED", host_exit_code=code, error=None)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            job.update(state="RECOVERABLE", error=str(error))
        finally:
            job["updated_utc"] = datetime.now(timezone.utc).isoformat()
            self._save_job(job)
            with self.lock:
                self.active = None

    def saved_explanation(self, run_id):
        """The cached advisory explanation for this exact report, if one exists."""
        report = self.report(run_id)
        if report is None:
            return {"explanation": None}
        path = self.directory(run_id)
        return {"explanation": explain.cached(path, report, read_json(path/"config.json", {}))}

    def explain_run(self, run_id, body):
        """Ask Claude for an advisory explanation. Never changes evidence or verdicts."""
        if body.get("consent") is not True:
            raise RequestError("Explicit consent is required before anything is sent to Anthropic.")
        report = self.report(run_id)
        if report is None:
            raise RequestError("Explanations are available for saved runs with final evidence.", 409)
        if self.explain_client is None:
            ok, detail = explain.available()
            if not ok:
                raise RequestError(detail, 503)
        if not self.explain_lock.acquire(blocking=False):
            raise RequestError("Another explanation is in progress.", 409)
        try:
            path = self.directory(run_id)
            return {"explanation": explain.explain(path, report, read_json(path/"config.json", {}),
                                                   client=self.explain_client, refresh=body.get("refresh") is True)}
        except explain.ExplainError as error:
            raise RequestError(str(error), 502) from error
        finally:
            self.explain_lock.release()

    def control(self, run_id, action):
        self.directory(run_id)
        if action not in {"abort", "rearm"}:
            raise RequestError("Unknown control.")
        if self.fixture(run_id) == SERVICE:
            raise RequestError("Service cases have finite native deadlines; conveyor rearm/abort controls do not apply.", 409)
        with self.control_lock:
            if self.active != run_id or not self.run_detail(run_id)["controls_available"]:
                raise RequestError("Controls require the currently running QNX experiment.", 409)
            try:
                result = subprocess.run(self.powershell("control-conveyor.ps1", "-RunId", run_id, "-Action", action,
                                                       "-TargetAddress", self.target, "-KeyPath", self.key,
                                                       "-KnownHostsPath", self.known_hosts),
                                        capture_output=True, timeout=25, text=True, **self.process_options())
            except (OSError, subprocess.SubprocessError) as error:
                raise RequestError("Control request could not be confirmed. Check the recorded events.", 502) from error
            if result.returncode == 4:   # QNX refused it: /dev/faultlab answers EBUSY once the window closes
                raise RequestError(f"Too late: the 15-second QNX measurement window had already closed, so the {action} "
                                   "was not applied. The live view runs a few seconds behind QNX.", 409)
            if result.returncode:
                raise RequestError("QNX did not accept the control request. The run may already have ended.", 409)
            return {"requested": action, "detail": "Request delivered to QNX. The recorded events show whether the controller accepted it."}

    @staticmethod
    def comparison_identity(path):
        """(config, binaries) that decide whether two saved runs form a matched pair."""
        config, manifest = read_json(path/"config.json", {}), read_json(path/"manifest.json", {})
        config = config if isinstance(config, dict) else {}
        binaries = manifest.get("binaries") if isinstance(manifest, dict) else None
        binaries = sorted(json.dumps(b, sort_keys=True) for b in binaries) if isinstance(binaries, list) and binaries else None
        return config, binaries

    @staticmethod
    def match_key(config, binaries):
        """Same key = same fault, fault plan, settings and QNX binaries; only the profile may differ."""
        if binaries is None:
            return None
        normalized = {k: v for k, v in config.items() if k != "profile"}
        return hashlib.sha256(json.dumps([normalized, binaries], sort_keys=True).encode()).hexdigest()[:16]

    @staticmethod
    def mismatch_reasons(first, second, identities):
        """Every reason two runs are not a matched baseline/hardened pair (empty when they are)."""
        (a, a_binaries), (b, b_binaries) = identities
        title = lambda c: COMPARE_TITLES.get(c.get("hook"), str(c.get("hook", "unknown")))
        reasons = []
        if first == second:
            reasons.append("Run A and Run B are the same run.")
        profiles = (a.get("profile"), b.get("profile"))
        if set(profiles) != {"baseline", "hardened"}:
            reasons.append(f"Both runs use the {profiles[0]} profile. A comparison needs one baseline run and one hardened run."
                           if profiles[0] == profiles[1] else "A comparison needs one baseline run and one hardened run.")
        for name, config in (("Run A", a), ("Run B", b)):
            if config.get("hook") not in COMPARE_HOOKS:
                reasons.append(f"{name} is a {title(config).lower()} run. Only stall and slow-reply runs can be compared.")
            if config.get("diagnostic_trace") is True:
                reasons.append(f"{name} is an instrumented diagnostic run, which is kept out of timing comparisons.")
        if a.get("hook") != b.get("hook") and {a.get("hook"), b.get("hook")} <= set(COMPARE_HOOKS):
            reasons.append(f"Different faults: {title(a).lower()} versus {title(b).lower()}.")
        plan = lambda c: f"{c.get('fault_ms', 0) / 1000:g}–{c.get('release_ms', 0) / 1000:g} s"
        if (a.get("fault_ms"), a.get("release_ms")) != (b.get("fault_ms"), b.get("release_ms")):
            reasons.append(f"Different fault plans: fault at {plan(a)} versus {plan(b)}.")
        delay = lambda c: f"{int(c.get('delay_ns') or 0) / 1e6:g} ms"
        if str(a.get("delay_ns", "0")) != str(b.get("delay_ns", "0")):
            reasons.append(f"Different slow-reply delays: {delay(a)} versus {delay(b)}.")
        if a.get("rearm_ms") != b.get("rearm_ms"):
            reasons.append("Different scheduled rearm times.")
        covered = {"profile", "hook", "diagnostic_trace", "fault_ms", "release_ms", "delay_ns", "rearm_ms"}
        other = sorted(k for k in set(a) | set(b) if k not in covered and a.get(k) != b.get(k))
        if other:
            reasons.append(f"Different run settings: {', '.join(other[:4])}.")
        missing = [name for name, binaries in (("Run A", a_binaries), ("Run B", b_binaries)) if binaries is None]
        if missing:
            reasons.append(f"{' and '.join(missing)} {'has' if len(missing) == 1 else 'have'} no binary manifest, so identical code cannot be shown.")
        elif a_binaries != b_binaries:
            reasons.append("Different QNX binaries: the code was rebuilt between these runs.")
        return reasons

    def comparison(self, first, second):
        paths = [self.directory(first), self.directory(second)]
        if any(self.fixture(run_id) != "conveyor" for run_id in (first, second)):
            raise RequestError("Matched stall comparison requires two conveyor runs.", 400)
        reasons = self.mismatch_reasons(first, second, [self.comparison_identity(p) for p in paths])
        compatible = not reasons
        return {"compatible": compatible, "reasons": reasons,
                "detail": "Matching binaries and configuration; only the sensor timeout profile differs." if compatible else
                          "These runs are not a matched baseline/hardened pair:",
                "runs": [self.run_detail(first), self.run_detail(second)]}

    def comparison_candidates(self):
        """Saved runs that can take part in a comparison, plus ready-made matched pairs.

        Each baseline is paired with the hardened run of the same match key that ran closest
        in time. comparison() remains the authority; every listed pair satisfies it."""
        runs = []
        for row in self.history():
            if (row["fixture"] != "conveyor" or row["hook"] not in COMPARE_HOOKS or row["diagnostic_trace"] or
                    row["state"] in {"STARTING", "RUNNING", "FETCHING", "RECOVERABLE", "NOT_STARTED"}):
                continue
            config, binaries = self.comparison_identity(self.directory(row["run_id"]))
            if config.get("profile") not in {"baseline", "hardened"}:
                continue
            stamp = RUN_STAMP.search(row["run_id"])
            started = (datetime.strptime(stamp.group(1) + stamp.group(2), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
                       if stamp else datetime.fromtimestamp(row["saved_at"], timezone.utc))
            runs.append({"run_id": row["run_id"], "profile": config["profile"], "hook": config.get("hook"),
                         "verdict": row["verdict"], "fault_ms": config.get("fault_ms"), "release_ms": config.get("release_ms"),
                         "delay_ns": str(config.get("delay_ns", "0")), "started_utc": started.isoformat(),
                         "match": self.match_key(config, binaries), "_t": started.timestamp()})
        groups = {}
        for run in runs:
            if run["match"]:
                groups.setdefault(run["match"], {"baseline": [], "hardened": []})[run["profile"]].append(run)
        pairs = []
        for group in groups.values():
            for baseline in group["baseline"]:
                if group["hardened"]:
                    hardened = min(group["hardened"], key=lambda h: (abs(h["_t"] - baseline["_t"]), -h["_t"]))
                    pairs.append({"baseline": baseline["run_id"], "hardened": hardened["run_id"],
                                  "started_utc": baseline["started_utc"], "_t": baseline["_t"]})
        pairs.sort(key=lambda p: p["_t"], reverse=True)
        # Pairs the documentation and demo cite ("<x>baseline" + "<x>hardened" in the demo catalog) come first.
        catalog = read_json(self.root/"docs"/"demo-catalog.json", {})
        cited = {r.get("key"): r.get("run_id") for r in (catalog.get("runs", []) if isinstance(catalog, dict) else [])
                 if isinstance(r, dict) and isinstance(r.get("key"), str)}
        by_id = {run["run_id"]: run for run in runs}
        featured = []
        for key, baseline_id in cited.items():
            hardened_id = cited.get(key[:-len("baseline")] + "hardened") if key.endswith("baseline") else None
            baseline, hardened = by_id.get(baseline_id), by_id.get(hardened_id)
            if (baseline and hardened and baseline["profile"] == "baseline" and hardened["profile"] == "hardened"
                    and baseline["match"] and baseline["match"] == hardened["match"]):
                featured.append({"baseline": baseline_id, "hardened": hardened_id,
                                 "started_utc": baseline["started_utc"], "featured": True})
        cited_pairs = {(p["baseline"], p["hardened"]) for p in featured}
        pairs = featured + [p for p in pairs if (p["baseline"], p["hardened"]) not in cited_pairs]
        strip = lambda items: [{k: v for k, v in item.items() if k != "_t"} for item in items]
        return {"runs": strip(runs), "pairs": strip(pairs)}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, app):
        self.app = app
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, payload, status=200, mime="application/json; charset=utf-8", filename=None):
        if isinstance(payload, (dict, list)):
            payload = json.dumps(payload).encode()
        elif isinstance(payload, str):
            payload = payload.encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(payload)

    def dispatch(self, mutate=False):
        port = self.server.server_address[1]
        allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in allowed_hosts:
            raise RequestError("Loopback host required.", 403)
        app = self.server.app
        if mutate:
            if self.headers.get("Origin") not in {f"http://{host}" for host in allowed_hosts}:
                raise RequestError("Same-origin request required.", 403)
            if not secrets.compare_digest(self.headers.get("X-FaultLab-Token", ""), app.token):
                raise RequestError("Session token required. Reload the page.", 403)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 4096:
                raise RequestError("Request too large.", 413)
            if self.headers.get_content_type() != "application/json":
                raise RequestError("JSON required.", 415)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError as error:
                raise RequestError("Invalid JSON.") from error
            if not isinstance(body, dict):
                raise RequestError("JSON object required.")
        url = urlsplit(self.path)
        parts, query = url.path.strip("/").split("/"), parse_qs(url.query)
        if not mutate and url.path in {"/", "/app.js", "/model.js", "/service-model.js", "/style.css", "/trace.css", "/favicon.svg", "/favicon.ico"}:
            file, mime = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/model.js": ("model.js", "text/javascript"), "/service-model.js": ("service-model.js", "text/javascript"), "/style.css": ("style.css", "text/css"), "/trace.css": ("trace.css", "text/css"),
                          # Browsers probe /favicon.ico before reading <link rel="icon">; serve the same SVG.
                          "/favicon.svg": ("favicon.svg", "image/svg+xml"), "/favicon.ico": ("favicon.svg", "image/svg+xml")}[url.path]
            return self.send((app.root/"ui"/file).read_bytes(), mime=mime+"; charset=utf-8")
        if not mutate and url.path == "/api/health":
            return self.send({"ok": True, "session_token": app.token, "active_run": app.active,
                              "recoverable_runs": [j["run_id"] for j in app.jobs.values() if j.get("state") == "RECOVERABLE"]})
        if not mutate and url.path == "/api/target":
            return self.send(app.connection)
        if not mutate and url.path == "/api/scenarios":
            return self.send(SCENARIOS)
        if not mutate and url.path == "/api/fixtures":
            return self.send(FIXTURES)
        if not mutate and url.path == "/api/services":
            return self.send(SERVICE_CATALOG)
        if not mutate and url.path == "/api/explain":
            ok, detail = (True, "Test client") if app.explain_client is not None else explain.available()
            return self.send({"available": ok, "detail": detail, "model": explain.MODEL})
        if url.path == "/api/runs":
            return self.send(app.start(body), 202) if mutate else self.send(app.history())
        if not mutate and url.path == "/api/compare/candidates":
            return self.send(app.comparison_candidates())
        if not mutate and url.path == "/api/compare":
            return self.send(app.comparison(query.get("first", [""])[0], query.get("second", [""])[0]))
        if len(parts) in {3, 4} and parts[:2] == ["api", "runs"]:
            run_id = parts[2]
            path = app.directory(run_id)
            action = parts[3] if len(parts) == 4 else ""
            if mutate and action in {"abort", "rearm"}:
                return self.send(app.control(run_id, action))
            if mutate and action == "fetch":
                return self.send(app.fetch(run_id), 202)
            if mutate and action == "explain":
                return self.send(app.explain_run(run_id, body))
            if not mutate and action == "explanation":
                return self.send(app.saved_explanation(run_id))
            if not mutate and not action:
                return self.send(app.run_detail(run_id))
            if not mutate and action == "events":
                after = int(query.get("after", ["0"])[0])
                if after < 0:
                    raise RequestError("Invalid event cursor.")
                with app.lock:
                    records, error = app.events(run_id)
                    mode = "live" if app.active == run_id else "replay"
                    fixture = app.fixture(run_id)
                    age = app.telemetry_age(run_id)
                page = [e for e in records if e["receive_sequence"] > after][:1000]
                return self.send({"events": page, "mode": mode, "fixture": fixture, "telemetry_age_seconds": age, "after": page[-1]["receive_sequence"] if page else after,
                                  "more": bool(page and records[-1]["receive_sequence"] > page[-1]["receive_sequence"]), "error": error})
            if not mutate and action in {"trace-report.html", "trace-report.json", "diagnostic.txt"}:
                config = read_json(path/"config.json", {})
                if app.active == run_id or not isinstance(config, dict) or config.get("diagnostic_trace") is not True:
                    raise RequestError("Saved diagnostic evidence required.", 404)
                if action == "trace-report.html":
                    from trace_correlate import render
                    report = read_json(path/"trace-report.json", None)
                    if report is None: raise RequestError("Trace report unavailable.", 404)
                    page = render(report)
                    # The server keeps its strict style policy; offline HTML retains inline CSS.
                    page = re.sub(r'<style>.*?</style>', '<link rel="stylesheet" href="/trace.css">', page, flags=re.S)
                    page = page.replace('href="report.json"', 'href="report"')
                    return self.send(page, mime="text/html; charset=utf-8")
                artifact = path/action
                if artifact.is_symlink() or not artifact.resolve().is_relative_to(path.resolve()):
                    raise RequestError("Unsafe diagnostic artifact.", 404)
                return self.send(artifact.read_bytes(), mime="application/json" if action.endswith('.json') else "text/plain; charset=utf-8")
            if not mutate and action in {"report", "report.html", "junit.xml", "events.jsonl"}:
                report = app.report(run_id)
                if report is None:
                    raise RequestError("Final evidence is still being collected.", 409)
                if action == "report":
                    return self.send(report, filename=f"{run_id}-report.json")
                if action == "junit.xml":
                    return self.send(junit_report(run_id, report), mime="application/xml", filename=f"{run_id}-junit.xml")
                if action == "events.jsonl":
                    return self.send((path/"events.jsonl").read_bytes(), mime="application/x-ndjson", filename=f"{run_id}-events.jsonl")
                config = read_json(path/"config.json", {})
                config = config if isinstance(config, dict) else {}
                target = (path/"target.txt").read_text(encoding="utf-8-sig") if (path/"target.txt").exists() else "Target identity not present in this artifact directory."
                return self.send(html_report(run_id, config, report, app.events(run_id)[0], target), mime="text/html; charset=utf-8", filename=f"{run_id}.html")
        raise RequestError("Endpoint not found.", 404)

    def handle_request(self, mutate=False):
        try:
            self.dispatch(mutate)
        except RequestError as error:
            self.send({"error": str(error)}, error.code)
        except (ValueError, TypeError, KeyError):
            self.send({"error": "Invalid request or malformed evidence."}, 400)
        except (FileNotFoundError, PermissionError):
            self.send({"error": "Required local evidence is unavailable."}, 404)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:
            print(f"Workbench request error: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
            self.send({"error": "Local operation failed. Check the workbench console."}, 500)

    def do_GET(self):
        self.handle_request()

    def do_POST(self):
        self.handle_request(True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--target", default="192.168.209.128")
    parser.add_argument("--key", type=Path)
    parser.add_argument("--known-hosts", type=Path)
    parser.add_argument("--sdp", type=Path, help="QNX SDK root passed to launch/fetch scripts")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Use a port from 1024 to 65535")
    with host_lock(ROOT):
        app = Workbench(target=args.target, key=args.key, known_hosts=args.known_hosts, sdp=args.sdp)
        with Server(("127.0.0.1", args.port), app) as server:
            print(f"FaultLab workbench: http://127.0.0.1:{args.port}", flush=True)
            print("Local controls only. QNX owns experiment timing and cleanup. Ctrl+C stops this host server.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                app.stop_event.set()


if __name__ == "__main__":
    main()
