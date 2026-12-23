"""Publish agentpace's estimate to the local T3 thread panel endpoint."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import http.client
import ipaddress
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from time import sleep
from typing import Any
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from agentpace import deliverable, local_runs, panel_html, plan_state

PANEL_ENV = ("T3_PANEL_URL", "T3_THREAD_ID", "T3_PANEL_TOKEN")
PANEL_LIMIT = 2048
HTML_LIMIT = 2_000_000
ERROR_BODY_LIMIT = 1024
TIMEOUT_S = 2


def connected() -> bool:
    return all(os.environ.get(name) for name in PANEL_ENV)


def launch(plan: Path, now: float) -> None:
    """Hand publishing to a worker so the CLI can exit after saving the plan."""
    if not connected():
        return
    try:
        # Keep stderr attached for the worker's single diagnostic. The token
        # stays in the environment and is never passed on the command line.
        # Packaged launchers (Nix wrappers) add agentpace to sys.path, not PYTHONPATH.
        package_root = str(Path(__file__).resolve().parents[1])
        inherited = os.environ.get("PYTHONPATH")
        subprocess.Popen(
            [sys.executable, "-m", "agentpace.t3_panels", str(plan), str(now)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            env={
                **os.environ,
                "PYTHONPATH": os.pathsep.join(filter(None, (package_root, inherited))),
            },
        )
    except OSError:
        _warn("could not start the T3 estimate panel update.")


def _warn(message: str) -> None:
    print(f"agentpace: {message}", file=sys.stderr)


def _shorten(text: str, limit: int) -> str:
    units = text.encode("utf-16-le")
    if len(units) <= limit * 2:
        return text
    return units[: (limit - 1) * 2].decode("utf-16-le", errors="ignore") + "…"


def _utc(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def _local_time(at: float, clock: str = "locale") -> str:
    zone = os.environ.get("AGENTPACE_TIMEZONE")
    local = datetime.fromtimestamp(at, ZoneInfo(zone) if zone else None)
    if clock == "24h":
        return local.strftime("%H:%M")
    hour = local.hour % 12 or 12
    return f"{hour}:{local.minute:02} {'AM' if local.hour < 12 else 'PM'}"


def _panel(
    plan: dict[str, Any], forecast: dict[str, Any], now: float, export: Path
) -> dict[str, Any]:
    starts = [
        local_runs.epoch(task["started_at"])
        for task in plan["tasks"]
        if task.get("started_at") is not None
    ]
    started = min(starts) if starts else local_runs.epoch(plan.get("created_at", now))
    p50 = max(started, now + forecast["p50"])
    p80 = max(p50, now + forecast["p80"])
    data: dict[str, Any] = {"startedAt": _utc(started), "p50At": _utc(p50), "p80At": _utc(p80)}
    running = next((task for task in plan["tasks"] if task.get("status") == "running"), None)
    if running:
        phase = running.get("name") or running.get("label") or running["id"]
        data["nowPhase"] = _shorten(phase, 40)
    target = plan.get("target_s")
    if target is not None:
        data["behindS"] = math.ceil(p50 - started - float(target))

    short_name = (plan.get("short_name") or "").strip()
    if not short_name:
        name = plan.get("deliverable") or plan.get("id") or "Deliverable"
        short_name = " ".join(name.split()[:3])
    suffix = f" ~{_local_time(p50, forecast.get('clock', 'locale'))}"
    return {
        "kind": "estimate",
        "source": "agentpace",
        "title": _shorten(f"{short_name} estimate", 40),
        "short": _shorten(short_name + suffix, 40),
        "placement": {"bar": True, "inbox": True, "order": 10},
        "data": data,
        "html": {"path": str(export)},
    }


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _send(
    url: str, thread: str, token: str, body: bytes | None
) -> tuple[int, str | None, str | None]:
    origin = urlsplit(url)
    host = origin.hostname or ""
    if host == "localhost":
        host = "127.0.0.1"
    if (
        origin.scheme != "http"
        or not ipaddress.ip_address(host).is_loopback
        or origin.path not in ("", "/")
        or origin.query
        or origin.fragment
        or origin.username is not None
    ):
        raise ValueError("T3 panel URL must be a loopback HTTP origin")

    connection = http.client.HTTPConnection(host, origin.port, timeout=TIMEOUT_S)
    endpoint = f"/api/threads/{quote(thread, safe='')}/panels/agentpace"
    method = "DELETE" if body is None else "PUT"
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    try:
        connection.request(method, endpoint, body, headers)
        with connection.getresponse() as response:
            code = None
            if not 200 <= response.status < 300:
                with suppress(OSError, http.client.HTTPException, ValueError):
                    error = json.loads(response.read(ERROR_BODY_LIMIT))
                    candidate = error.get("code") if isinstance(error, dict) else None
                    if isinstance(candidate, str) and re.fullmatch(r"[A-Za-z0-9_.-]+", candidate):
                        code = candidate
            return response.status, response.getheader("Retry-After"), code
    finally:
        connection.close()


def _fingerprint(token: str, body: bytes | None, export: Path | None) -> bytes:
    """Key of what T3 holds. T3 pins the HTML file's device and inode at PUT,
    so a rename over the file must change the key and re-send the panel."""
    placed = b""
    if export is not None:
        stat = export.stat()
        placed = f"{stat.st_dev}:{stat.st_ino}".encode()
    return hashlib.sha256(token.encode() + b"\0" + (body or b"") + b"\0" + placed).hexdigest().encode()


def _export_dir(path: Path, state: Path, plan_cwd: str) -> Path:
    cwd = Path.cwd()
    git_paths = local_runs.git(
        cwd, "rev-parse", "--show-toplevel", "--absolute-git-dir", "--git-common-dir"
    ).splitlines()
    if len(git_paths) == 3:
        checkout, git_dir, common_dir = git_paths
        common = (cwd / common_dir).resolve()
        root = Path(checkout).resolve()
        if common.name == ".git" and common != Path(git_dir).resolve():
            root = common.parent
        research = Path(f"{root}.research") / "agentpace"
        try:
            research.mkdir(parents=True, exist_ok=True)
        except OSError:
            return root / ".agentpace"
        return research

    checkout = Path(plan_cwd).resolve()
    research = Path(f"{checkout}.research") if checkout.name else checkout
    if path.parent.is_relative_to(checkout) or path.parent.is_relative_to(research):
        return path.parent
    return state.parent


def _refresh(path: Path, now: float, state: Path, url: str, thread: str, token: str) -> None:
    plan = plan_state.load(path)
    tasks = plan["tasks"]
    if not tasks:
        return

    previous = state.read_bytes() if state.exists() else b""
    export = None
    body = None
    if any(task.get("status") not in ("done", "removed") for task in tasks):
        events = plan.get("events", [])
        now = max(now, max((local_runs.epoch(event["at"]) for event in events), default=now))
        parser = argparse.ArgumentParser(add_help=False)
        deliverable.eta_arguments(parser)
        args = parser.parse_args([str(path), "--now", str(now)])
        plan, forecast, _ = deliverable.forecast_eta(args, sync_ledger=False, plan=plan)
        html = panel_html.render(forecast, plan).encode("utf-8")
        if len(html) > HTML_LIMIT:
            raise ValueError("ETA HTML exceeds the T3 view limit")

        parent = _export_dir(path, state, plan["cwd"])
        prefix = f"agentpace-{state.stem}-{local_runs.identity(str(path))}-"
        export = parent / (prefix + hashlib.sha256(html).hexdigest()[:20] + ".html")
        body = json.dumps(
            _panel(plan, forecast, now, export), ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        if len(body) > PANEL_LIMIT:
            raise ValueError("estimate exceeds the T3 panel size limit")
    export_exists = export is None or (export.is_file() and not export.is_symlink())
    fingerprint = _fingerprint(token, body, export if export_exists else None)
    if fingerprint == previous and export_exists:
        return
    # A changed page uses a fresh path so the existing panel stays readable
    # until the request succeeds.
    if export is not None and not export_exists:
        _atomic_write(export, html)
        fingerprint = _fingerprint(token, body, export)
    status, retry_after, code = _send(url, thread, token, body)
    if status == 429:
        delay = 1
        if retry_after and retry_after.isascii() and retry_after.isdigit():
            delay = max(1, min(int(retry_after), 60))
        sleep(delay)
        status, _, code = _send(url, thread, token, body)
    if not 200 <= status < 300:
        detail = f"{status} {code}" if code else str(status)
        _warn(f"T3 estimate panel update failed (HTTP {detail}).")
        return
    _atomic_write(state, fingerprint)
    if export is not None:
        for stale in export.parent.glob(f"{prefix}*.html"):
            if stale != export:
                with suppress(OSError):
                    stale.unlink(missing_ok=True)


def _run(path: Path, now: float) -> None:
    if not connected():
        return
    url, thread, token = (os.environ[name] for name in PANEL_ENV)
    try:
        state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
        state_dir = (state_home / "agentpace" / "panels").resolve()
        # The lock orders writers to a thread. Each worker reloads the plan
        # after taking it, and the cache survives separate CLI invocations.
        state = state_dir / (local_runs.identity((url, thread)) + ".sent")
        state_dir.mkdir(parents=True, exist_ok=True)
        with state.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            _refresh(path.resolve(), now, state, url, thread, token)
    except TimeoutError:
        _warn("T3 estimate panel update timed out.")
    except Exception as error:  # Forecast, export and transport failures are best-effort.
        detail = f"{type(error).__name__}: {error}".replace(token, "[redacted]")
        _warn(f"could not update the T3 estimate panel: {detail}")


if __name__ == "__main__":
    _run(Path(sys.argv[1]), float(sys.argv[2]))
