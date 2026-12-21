"""Container smoke test: one synthetic import and the late events through the running stack.

Usage: python scripts/smoke.py http://127.0.0.1:8080 [--docker docker]

Checks, in order: readiness; an unknown demo user; an import that the worker takes to its
change set without writing to the catalog; refused approvals by the person who started the
import and by a person without the reviewer role; an approval by a reviewer, after which
every proposal is applied once; the late events, one of them delivered twice; two reviewers
approving the same proposal at the same moment, which gives one catalog write; a replay of
the event log that adds no write and no proposal; the tool list of the MCP endpoint; and
the user, file system and capabilities of the containers. Exits non-zero on the first
failed check.

It expects a fresh stack (`make smoke` starts one).
"""

from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parent.parent
# Written out here, not imported: a tool added to the endpoint must fail this test.
MCP_TOOLS = [
    "catalog_item",
    "dead_letters",
    "get_proposal",
    "review_queue",
    "run_status",
    "status",
]
SERVICES = ("api", "worker")
BUSY = ("queued", "leased")


def check(condition: bool, label: str, detail: Any = "") -> None:
    print(
        f"  {'ok  ' if condition else 'FAIL'} {label}"
        + (f" ({detail})" if detail and not condition else "")
    )
    if not condition:
        sys.exit(1)


def as_user(name: str) -> dict[str, str]:
    return {"X-Demo-User": name}


VIEWER, REVIEWER_1, REVIEWER_2 = as_user("viewer-1"), as_user("reviewer-1"), as_user("reviewer-2")
OPERATOR, FEED = as_user("operator-1"), as_user("ledger-feed")


def wait_ready(client: httpx.Client, seconds: float = 60) -> httpx.Response | None:
    deadline = time.monotonic() + seconds
    response = None
    while time.monotonic() < deadline:
        try:
            response = client.get("/readyz")
            if response.status_code == 200:
                return response
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    return response


def wait_for_run(
    client: httpx.Client, run_id: str, done: set[str], seconds: float = 120
) -> dict[str, Any]:
    deadline = time.monotonic() + seconds
    view: dict[str, Any] = {}
    while time.monotonic() < deadline:
        view = client.get(f"/api/imports/{run_id}", headers=VIEWER).json()
        if view.get("status") in done:
            return view
        time.sleep(0.5)
    return view


def settle(client: httpx.Client, seconds: float = 120) -> dict[str, Any]:
    """Wait until the worker has nothing queued or in hand. Returns the last status."""
    deadline = time.monotonic() + seconds
    status: dict[str, Any] = {}
    quiet = 0
    while time.monotonic() < deadline:
        status = client.get("/api/status", headers=VIEWER).json()
        busy = sum(status[part].get(state, 0) for part in ("inbox", "jobs") for state in BUSY)
        quiet = quiet + 1 if busy == 0 else 0
        if quiet >= 2:
            return status
        time.sleep(0.5)
    return status


def mcp_tools(base_url: str) -> tuple[list[str], bool]:
    """Tool names the MCP endpoint lists, and whether one read-only call returned an error."""

    async def go() -> tuple[list[str], bool]:
        async with (
            streamable_http_client(f"{base_url}/tools/mcp") as streams,
            ClientSession(streams[0], streams[1]) as session,
        ):
            await session.initialize()
            names = sorted(tool.name for tool in (await session.list_tools()).tools)
            result = await session.call_tool("status", {})
            return names, bool(result.is_error)

    return asyncio.run(go())


def container_uid(docker: str, service: str) -> str:
    done = subprocess.run(
        [docker, "compose", "exec", "-T", service, "id", "-u"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return done.stdout.strip() or done.stderr.strip()


def container_python(docker: str, service: str, code: str) -> str:
    """Run a line of Python inside a running container and return what it printed."""
    done = subprocess.run(
        [docker, "compose", "exec", "-T", service, "python", "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    return done.stdout.strip() or done.stderr.strip()


WRITE_PROBE = (
    "import pathlib\n"
    "try:\n"
    "    pathlib.Path('/smoke-probe').write_text('x'); print('writable')\n"
    "except OSError:\n"
    "    print('read-only')"
)
CAPABILITIES = "print(next(line.split()[1] for line in open('/proc/self/status') if line.startswith('CapEff')))"


def import_checks(client: httpx.Client) -> int:
    """The scheduled path. Returns the number of catalog writes it made."""
    # reviewer-2 holds the operator and the reviewer role, and starts the import.
    started = client.post("/api/imports", json={}, headers=REVIEWER_2)
    check(started.status_code == 202, "an operator starts an import", started.text)
    run_id = started.json()["run_id"]
    view = wait_for_run(client, run_id, {"awaiting_approval", "completed", "failed"})
    check(
        view.get("status") == "awaiting_approval",
        "the worker takes the import to its change set",
        {"status": view.get("status"), "outcome": view.get("outcome")},
    )
    proposals = view["change_set"]["proposals"]
    status = client.get("/api/status", headers=VIEWER).json()
    check(
        proposals > 0 and status["effects_applied"] == 0,
        "nothing is written to the catalog before an approval",
        {"proposals": proposals, "effects": status["effects_applied"]},
    )
    check(
        status["review_items"].get("open", 0) > 0,
        "records without a safe automatic outcome wait for a person",
        status["review_items"],
    )
    body = {"action": "approve", "digest": view["change_set"]["digest"]}
    path = f"/api/imports/{run_id}/decision"

    own = client.post(path, json=body, headers=REVIEWER_2)
    check(
        own.status_code == 403 and own.json() == {"error": "SELF_APPROVAL_NOT_ALLOWED"},
        "the person who started the import cannot approve it",
        own.text,
    )
    no_role = client.post(path, json=body, headers=OPERATOR)
    check(
        no_role.status_code == 403 and no_role.json() == {"error": "REVIEWER_ROLE_REQUIRED"},
        "a person without the reviewer role cannot approve it",
        no_role.text,
    )
    other = client.post(path, json={**body, "digest": "0" * 16}, headers=REVIEWER_1)
    check(other.status_code == 409, "an approval of another change set is refused", other.text)
    approved = client.post(path, json=body, headers=REVIEWER_1)
    check(
        approved.status_code == 202, "a different reviewer approves the change set", approved.text
    )
    view = wait_for_run(client, run_id, {"completed", "failed", "rejected"})
    check(
        view.get("status") == "completed",
        "the approved changes are applied",
        {"status": view.get("status"), "outcome": view.get("outcome")},
    )
    status = settle(client)
    check(
        status["effects_applied"] == proposals,
        "each approved proposal changed the catalog once",
        {"proposals": proposals, "effects": status["effects_applied"]},
    )
    return proposals


def event_checks(client: httpx.Client, written: int) -> None:
    """The live path, after the import."""
    sent = client.post("/api/events/simulate", json={}, headers=FEED)
    check(sent.status_code == 202, "the ledger feed publishes the late events", sent.text)
    check(
        sent.json()["duplicates"] == 1,
        "the event that is delivered twice is taken into the queue once",
        sent.json(),
    )
    status = settle(client)
    check(
        status["effects_applied"] == written,
        "an event proposes a change and writes nothing",
        status["effects_applied"],
    )
    kinds = {n["kind"] for n in client.get("/api/feed", headers=VIEWER).json()}
    check(
        {"proposal.waiting", "event.dead_lettered"} <= kinds,
        "the notification feed shows the waiting proposals and the dead letters",
        sorted(kinds),
    )
    waiting = client.get("/api/proposals", headers=REVIEWER_1).json()
    check(len(waiting) > 0, "proposals from the live path wait for a reviewer", len(waiting))
    one = waiting[0]
    body = {"action": "approve", "digest": one["digest"]}
    path = f"/api/proposals/{one['proposal_id']}/decision"

    def approve(headers: dict[str, str]) -> int:
        return client.post(path, json=body, headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(approve, (REVIEWER_1, REVIEWER_2)))
    check(
        codes == [202, 400],
        "two reviewers approve one proposal at the same moment: one approval is recorded",
        codes,
    )
    status = settle(client)
    check(
        status["effects_applied"] == written + 1,
        "that proposal changed the catalog once",
        status["effects_applied"],
    )
    shown = client.get(f"/api/proposals/{one['proposal_id']}", headers=VIEWER).json()
    check(shown["state"] == "applied", "the proposal is marked applied", shown["state"])

    before = client.get("/api/status", headers=VIEWER).json()
    replayed = client.post("/api/replay", json={}, headers=OPERATOR)
    check(replayed.status_code == 202, "an operator replays the event log", replayed.text)
    after = settle(client)
    check(
        after["effects_applied"] == before["effects_applied"]
        and after["proposals"] == before["proposals"],
        "the replay adds no catalog write and no proposal",
        {"before": before["proposals"], "after": after["proposals"]},
    )
    dead = client.get("/api/dead-letters", headers=OPERATOR).json()
    check(len(dead) > 0, "records and events that could not be read are kept as dead letters", dead)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("base_url", nargs="?", default="http://127.0.0.1:8080")
    parser.add_argument("--docker", default="docker", help="docker command for the user check")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    print(f"Smoke test against {base_url} (synthetic data)")
    with httpx.Client(base_url=base_url, timeout=30) as client:
        ready = wait_ready(client)
        check(
            ready is not None and ready.status_code == 200 and ready.json()["ready"],
            "service is ready",
            ready.text if ready is not None else "no answer",
        )
        unknown = client.get("/api/status", headers=as_user("nobody-known"))
        check(unknown.status_code == 403, "unknown demo user is refused", unknown.text)
        page = client.get("/")
        check(
            page.status_code == 200 and "synthetic" in page.text.lower(),
            "the status page is served and says the data is synthetic",
            page.status_code,
        )
        written = import_checks(client)
        event_checks(client, written)

    names, is_error = mcp_tools(base_url)
    check(names == MCP_TOOLS, "MCP endpoint lists exactly the six read-only tools", names)
    check(not is_error, "a read-only tool call over MCP returns a result")

    for service in SERVICES:
        uid = container_uid(args.docker, service)
        check(uid.isdigit() and uid != "0", f"{service} container runs as a non-root user", uid)
        root_fs = container_python(args.docker, service, WRITE_PROBE)
        check(
            root_fs == "read-only",
            f"{service} container cannot write to its root file system",
            root_fs,
        )
        caps = container_python(args.docker, service, CAPABILITIES)
        check(caps.strip("0") == "", f"{service} container holds no Linux capability", caps)
    print("Smoke test passed.")


if __name__ == "__main__":
    main()
