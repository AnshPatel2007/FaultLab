"""Optional, advisory AI explanation of a saved FaultLab run.

The AI writes prose; FaultLab fills validated fact and verdict placeholders.

- The model sees a facts table built from the evaluator's report and the run's
  fault plan. PIDs, addresses, paths and host names are left out.
- It answers with templates that cite values as {{fact:KEY}}, contract results
  as {{check:NAME}} and the run verdict as {{verdict}}.
- FaultLab substitutes the real values. The whole explanation is rejected if,
  outside a placeholder, it contains:
  - a digit or a recognized number word;
  - a verdict word (pass, fail, inconclusive and their forms);
  - an unknown placeholder.
- The verdict shown next to an explanation always comes from the report. An
  explanation never feeds back into evaluation.

Requires the optional `anthropic` package (pip install anthropic) and Anthropic
credentials: ANTHROPIC_API_KEY, or an `ant auth login` profile. Nothing is sent
unless explicitly requested. Accepted results are cached in <run>/explanation.json.

    python host/explain.py artifacts/<run-id>            # explain (calls the API)
    python host/explain.py artifacts/<run-id> --facts    # print what would be sent
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
SCHEMA_VERSION = 1
MAX_POINTS, MAX_NEXT_STEPS = 6, 3
MAX_SUMMARY, MAX_ITEM = 700, 450
MAX_CHECKS = 240

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}},
        "next_steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "points", "next_steps"],
    "additionalProperties": False,
}

SYSTEM = """You explain one saved FaultLab run to an engineer who builds systems on QNX.

FaultLab injects faults into native QNX 8 processes and measures how the system responds. It records evidence on the QNX guest clock, and a deterministic evaluator decides every verdict. You never decide or change a verdict. You explain what the recorded evidence shows.

Background:
- Conveyor runs. The processes are the sensor (priority 30), the controller (40), the plant (50) and the runner (20). The controller asks the sensor for a sample with MsgSend every 10 ms period.
- Profiles. "baseline": the controller's MsgSend to the sensor has no time bound. "hardened": TimerTimeout bounds the SEND and REPLY states (2 ms), so a frozen sensor yields ETIMEDOUT and the controller latches a stop.
- Hooks. "before": the sensor is frozen (SIGSTOP) before MsgReceive, so the controller is SEND-blocked. "after": the sensor is frozen after MsgReceive and before MsgReply, so the controller is REPLY-blocked. "crash": the sensor is killed and a supervised replacement process must validate fresh samples. "cpu": pinned low-priority load on every CPU, with no sensor fault. "delay": the sensor holds each reply for a fixed time. "none": no fault.
- The plant brakes on a controller stop command, or on its own when its lease expires. After any fault, motion resumes only after an explicit, authorized rearm.
- Service runs check a native QNX request/reply service against declared contract cases: normal replies, SEND- and REPLY-blocked timeouts, crashes and declared error replies (MsgError errno).

Output rules. These are strict; an answer that breaks any rule is discarded.
1. Never write a number: no digits and no number words. To cite a value, write {{fact:KEY}} with a key from the facts table. FaultLab inserts the value with its unit, so do not add the unit yourself.
2. Never write the words pass, passed, passes, passing, fail, failed, fails, failing or inconclusive. To cite a contract result, write {{check:NAME}}; FaultLab inserts the name, verdict and measurement. To cite the run's overall verdict, write {{verdict}}.
3. Use only keys and check names that appear in the input. Do not invent placeholders.
4. summary: two or three sentences: what was injected, how the system responded, and why that matters.
5. points: three to six short points that connect the measured evidence to QNX behaviour (blocking states, TimerTimeout, priorities, supervision). Each point cites at least one placeholder.
6. next_steps: up to three concrete follow-up experiments or checks an engineer could run with FaultLab.
7. Plain prose only: no markdown, no headings and no code blocks. Say plainly when the evidence is incomplete, and never speculate beyond the input."""

PLACEHOLDER = re.compile(r"\{\{\s*(fact|check|verdict)\s*(?::\s*([^{}]+?))?\s*\}\}")
LEFTOVER = re.compile(r"\{\{|\}\}")
NUMBER_WORDS = re.compile(
    r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|"
    r"sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|"
    r"hundreds?|thousands?|millions?|billions?|dozens?|percent|twice|thrice|half)\b",
    re.IGNORECASE)
# Verdict verbs only. Fault vocabulary such as "restart failures" stays allowed.
VERDICT_WORDS = re.compile(r"\b(pass|passed|passes|passing|fail|failed|fails|failing|inconclusive(?:ly)?)\b", re.IGNORECASE)
# Identifiers that could point at a machine or a person never leave the host.
SENSITIVE = re.compile(r"pid|path|address|host|directory|token|user|ident|serial|mac\b|_ip\b|^ip\b", re.IGNORECASE)
SCRUB = ((re.compile(r"[A-Za-z]:[\\/][^\s'\"]*"), "<path>"),
         (re.compile(r"(?<![\w.])/(?:data|home|root|tmp|usr|proc|var|Users)/[^\s'\"]*"), "<path>"),
         (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?\b"), "<address>"),
         (re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"), "<email>"))
MAX_DETAIL = 240
PLAN_KEYS = {
    "profile", "hook", "fixture", "duration_ms", "fault_ms", "release_ms", "rearm_ms", "delay_ns", "period_ns",
    "rpc_timeout_ns", "freshness_ns", "lease_ns", "cycle_limit_ns", "brake_limit_ns", "stationary_limit_ns",
    "speed_um_s", "valid_samples", "restart_limit", "restart_failures", "restart_failure_mode", "load_workers",
    "configured_cpus", "iterations", "timing_profile", "max_elapsed_ns", "client_priority", "server_priority",
    "id", "title", "request_unit", "reply_meaning", "description", "implementation",
}


class ExplainError(RuntimeError):
    """The explanation is unavailable or was rejected; the report is unaffected."""


def _format(key, value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, str) and not re.fullmatch(r"-?\d+", value):
        return value
    number = int(value) if isinstance(value, str) else value
    if not isinstance(number, (int, float)):
        return None
    if key.endswith("_ns"):
        return f"{number / 1e6:.3f} ms"
    if key.endswith("_um_s"):
        return f"{number / 1000:.1f} mm/s"
    if key.endswith("_um_s2"):
        return f"{number / 1000:.1f} mm/s²"
    if key.endswith("_ms"):
        return f"{number} ms"
    return str(number)


def scrub(text):
    """Remove local paths, addresses and emails from free text; keep it short."""
    for pattern, replacement in SCRUB:
        text = pattern.sub(replacement, text)
    text = " ".join(text.split())
    return text if len(text) <= MAX_DETAIL else text[:MAX_DETAIL - 1] + "…"


def _flatten(prefix, value, out, depth=0):
    if isinstance(value, dict) and depth < 3:
        for key, item in value.items():
            if not SENSITIVE.search(str(key)):
                _flatten(f"{prefix}.{key}" if prefix else str(key), item, out, depth + 1)
    elif not isinstance(value, (dict, list)) and value is not None:
        text = _format(prefix.rsplit(".", 1)[-1], value)
        if text is not None:
            out[prefix] = scrub(text)


def build_facts(report, config):
    """Facts the model may cite. Keys are stable; values are display strings with units."""
    facts = {}
    _flatten("metrics", report.get("metrics", {}), facts)
    plan = {}
    for key, value in (config if isinstance(config, dict) else {}).items():
        if key in PLAN_KEYS:
            plan[key] = value
        elif key in {"contract", "service_contract"} and isinstance(value, dict):
            plan[key] = {k: v for k, v in value.items() if k in PLAN_KEYS}
    _flatten("plan", plan, facts)
    checks = {}
    for check in report.get("checks", [])[:MAX_CHECKS]:
        if not isinstance(check, dict) or not {"name", "verdict"} <= set(check):
            continue
        entry = {"verdict": check["verdict"], "detail": scrub(str(check.get("detail", "")))}
        if check.get("measured_ns") is not None:
            entry["measured"] = _format("x_ns", check["measured_ns"])
        if check.get("limit_ns") is not None:
            entry["limit"] = _format("x_ns", check["limit_ns"])
            entry["comparison"] = check.get("comparison", "at_most")
        checks[check["name"]] = entry
    return {"verdict": report["verdict"], "facts": facts, "checks": checks}


def render_check(name, entry):
    """e.g. 'fault_to_brake [PASS · 11.705 ms, limit 50.000 ms]'."""
    text = f"{name} [{entry['verdict']}"
    if "measured" in entry and "limit" in entry:
        bound = "at least" if entry.get("comparison") == "at_least" else "limit"
        text += f" · {entry['measured']}, {bound} {entry['limit']}"
    elif "measured" in entry:
        text += f" · {entry['measured']}"
    return text + "]"


def render_segments(template, table):
    """Validate a template and split it into model text and FaultLab-inserted values.

    Raises ExplainError for anything FaultLab cannot vouch for."""
    if not isinstance(template, str):
        raise ExplainError("Explanation rejected: expected text.")
    def substitute(match):
        kind, key = match.group(1), (match.group(2) or "").strip()
        if kind == "verdict" and not key:
            return table["verdict"]
        if kind == "fact" and key in table["facts"]:
            return table["facts"][key]
        if kind == "check" and key in table["checks"]:
            return render_check(key, table["checks"][key])
        raise ExplainError(f"Explanation rejected: unknown placeholder {match.group(0)[:80]!r}.")
    prose = PLACEHOLDER.sub(" ", template)
    if LEFTOVER.search(prose):
        raise ExplainError("Explanation rejected: malformed placeholder.")
    for pattern, reason in ((re.compile(r"\d"), "a number outside a FaultLab placeholder"),
                            (NUMBER_WORDS, "a number word outside a FaultLab placeholder"),
                            (VERDICT_WORDS, "a verdict word outside a FaultLab placeholder")):
        found = pattern.search(prose)
        if found:
            raise ExplainError(f"Explanation rejected: {reason} ({found.group(0)!r}).")
    segments, last = [], 0
    for match in PLACEHOLDER.finditer(template):
        segments += [{"text": template[last:match.start()], "faultlab": False},
                     {"text": substitute(match), "faultlab": True}]
        last = match.end()
    segments.append({"text": template[last:], "faultlab": False})
    for segment in segments:
        segment["text"] = re.sub(r"\s+", " ", segment["text"])
    segments[0]["text"] = segments[0]["text"].lstrip()
    segments[-1]["text"] = segments[-1]["text"].rstrip()
    return [segment for segment in segments if segment["text"]]


def render(template, table):
    """Plain text with every placeholder replaced by FaultLab's value."""
    return "".join(segment["text"] for segment in render_segments(template, table))


def validate(answer, table):
    if not isinstance(answer, dict) or set(answer) != {"summary", "points", "next_steps"}:
        raise ExplainError("Explanation rejected: unexpected structure.")
    points, steps = answer["points"], answer["next_steps"]
    if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
        raise ExplainError("Explanation rejected: wrong number of points.")
    if not isinstance(steps, list) or len(steps) > MAX_NEXT_STEPS:
        raise ExplainError("Explanation rejected: too many next steps.")
    if not isinstance(answer["summary"], str) or len(answer["summary"]) > MAX_SUMMARY or any(not isinstance(p, str) or len(p) > MAX_ITEM for p in points + steps):
        raise ExplainError("Explanation rejected: text too long.")
    segments = {"summary": render_segments(answer["summary"], table),
                "points": [render_segments(p, table) for p in points],
                "next_steps": [render_segments(s, table) for s in steps]}
    join = lambda parts: "".join(part["text"] for part in parts)
    return {"summary": join(segments["summary"]),
            "points": [join(p) for p in segments["points"]],
            "next_steps": [join(s) for s in segments["next_steps"]],
            "segments": segments}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def prompt_for(table):
    return ("Explain this FaultLab run. The input JSON is the complete evidence you may use.\n\n"
            + json.dumps(table, indent=1, sort_keys=True))


def available():
    try:
        import anthropic  # noqa: F401  (optional dependency)
    except ImportError:
        return False, "Install the optional package: pip install anthropic"
    # The SDK resolves credentials itself (ANTHROPIC_API_KEY, or an `ant auth login` profile).
    return True, f"Sends one run's checks, metrics and fault plan to Anthropic ({MODEL})."


def _api_error(error):
    """A short message for a typed Anthropic SDK error, or None for anything else."""
    try:
        import anthropic
    except ImportError:
        return None
    for kind, message in ((anthropic.AuthenticationError, "Anthropic rejected the credentials."),
                          (anthropic.PermissionDeniedError, "The Anthropic key lacks permission for this model."),
                          (anthropic.RateLimitError, "Anthropic rate limit reached; try again later."),
                          (anthropic.APIConnectionError, "Cannot reach the Anthropic API.")):
        if isinstance(error, kind):
            return message
    if isinstance(error, anthropic.APIStatusError):
        return f"Anthropic API error {error.status_code}."
    return None


def request_for(table):
    """The exact Messages API request FaultLab sends."""
    return {
        "model": MODEL,
        "max_tokens": 16000,
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",   # server-side: a declined request is retried on Anthropic's recommended model
        "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        "system": SYSTEM,
        "messages": [{"role": "user", "content": prompt_for(table)}],
    }


def _call(client, table):
    try:
        response = client.beta.messages.create(**request_for(table))
    except TypeError as error:  # an SDK too old for server-side fallbacks / output_config
        raise ExplainError("Upgrade the optional package: pip install --upgrade anthropic") from error
    except Exception as error:
        message = _api_error(error)
        if message is None:
            raise
        raise ExplainError(message) from error
    if response.stop_reason == "refusal":
        raise ExplainError("Claude declined to explain this run.")
    if response.stop_reason == "max_tokens":
        raise ExplainError("The explanation was cut off; nothing was saved.")
    text = next((block.text for block in response.content if getattr(block, "type", None) == "text"), None)
    if text is None:
        raise ExplainError("The response contained no explanation.")
    try:
        answer = json.loads(text)
    except ValueError as error:
        raise ExplainError("Explanation rejected: not valid JSON.") from error
    iterations = getattr(getattr(response, "usage", None), "iterations", None) or []
    usage = getattr(response, "usage", None)
    return answer, {
        "model": getattr(response, "model", MODEL),
        "fallback_used": any(getattr(item, "type", None) == "fallback_message" for item in iterations),
        "input_tokens": getattr(usage, "input_tokens", None),
        "output_tokens": getattr(usage, "output_tokens", None),
    }


def cached(directory, report, config):
    """The saved explanation if it was made from this exact report and prompt, else None."""
    path = Path(directory) / "explanation.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(saved, dict):
        return None
    table = build_facts(report, config)
    if saved.get("report_sha256") != _digest(report) or saved.get("prompt_sha256") != _digest([MODEL, SYSTEM, SCHEMA, prompt_for(table)]):
        return None
    try:
        # Reconstruct display values from the validated template and current facts;
        # cached rendered prose is not an independent source of measurements.
        saved.update(validate(saved.get("template"), table))
    except ExplainError:
        return None
    saved["verdict"] = report["verdict"]   # always the evaluator's, never the stored copy
    return saved


def explain(directory, report, config, client=None, refresh=False):
    """Return an accepted explanation (cached unless refresh). Raises ExplainError."""
    directory = Path(directory)
    if not refresh:
        hit = cached(directory, report, config)
        if hit is not None:
            return hit
    table = build_facts(report, config)
    if client is None:
        ok, detail = available()
        if not ok:
            raise ExplainError(detail)
        import anthropic
        try:
            client = anthropic.Anthropic()
        except Exception as error:  # missing credentials surface here, before any request
            raise ExplainError("No Anthropic credentials: set ANTHROPIC_API_KEY or run `ant auth login`.") from error
    answer, meta = _call(client, table)
    rendered = validate(answer, table)
    record = {
        "schema_version": SCHEMA_VERSION,
        "run_id": report.get("run_id", directory.name),
        "verdict": report["verdict"],
        "advisory": "AI explanation. FaultLab's verdict and measurements are unchanged.",
        **rendered,
        "template": answer,
        "requested_model": MODEL,
        **meta,
        "report_sha256": _digest(report),
        "prompt_sha256": _digest([MODEL, SYSTEM, SCHEMA, prompt_for(table)]),
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    temporary = directory / "explanation.json.tmp"
    temporary.write_text(json.dumps(record, indent=1), encoding="utf-8")
    os.replace(temporary, directory / "explanation.json")
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--facts", action="store_true", help="print the exact input that would be sent, then exit")
    parser.add_argument("--refresh", action="store_true", help="ignore a cached explanation")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from evaluate import evaluate_directory
    report = evaluate_directory(args.directory)
    config = json.loads((args.directory / "config.json").read_text(encoding="utf-8-sig"))
    if args.facts:
        print(prompt_for(build_facts(report, config)))
        return 0
    try:
        record = explain(args.directory, report, config, refresh=args.refresh)
    except ExplainError as error:
        print(f"No explanation: {error}", file=sys.stderr)
        return 3
    print(f"FaultLab verdict: {record['verdict']}  (AI explanation below is advisory)\n")
    print(record["summary"] + "\n")
    for point in record["points"]:
        print(f"- {point}")
    if record["next_steps"]:
        print("\nNext steps:")
        for step in record["next_steps"]:
            print(f"- {step}")
    print(f"\nModel: {record['model']}{' (fallback)' if record.get('fallback_used') else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
