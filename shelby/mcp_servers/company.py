"""A small, READ-ONLY MCP server with sample company data: HR policies and Jira tickets.

Shelby starts it as a subprocess and talks to it over stdio (see shelby/mcp_client.py).
Every tool only reads; there is deliberately no tool that changes anything.
The data in sample_data/ is fictional. Replace the loaders with real API calls to use real systems,
and keep them read-only.

Run it by hand to check it starts:  python -m shelby.mcp_servers.company
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).parent / "sample_data"
MAX_RESULTS = 3
MAX_QUERY_CHARS = 200


@lru_cache(maxsize=None)
def _load(name: str, key: str) -> list[dict]:
    return json.loads((DATA_DIR / name).read_text())[key]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def search_policies(query: str) -> str:
    """The HR policies that best match the query, best first (plain keyword overlap)."""
    wanted = _words(query[:MAX_QUERY_CHARS]) - {"the", "a", "an", "of", "to", "is", "what", "how", "do", "i", "for", "my"}
    scored = []
    for policy in _load("hr_policies.json", "policies"):
        # A title match counts double: asking about "remote work" should find the remote work policy.
        score = len(wanted & _words(policy["text"])) + 2 * len(wanted & _words(policy["title"]))
        if score:
            scored.append((score, policy))
    if not scored:
        return "No matching HR policy found."
    scored.sort(key=lambda pair: -pair[0])
    return "\n\n".join(f"{p['id']} - {p['title']}: {p['text']}" for _, p in scored[:MAX_RESULTS])


def _format_ticket(t: dict) -> str:
    return f"{t['key']} [{t['status']}] {t['summary']} (assignee: {t['assignee']}, priority: {t['priority']})"


def get_ticket(key: str) -> str:
    for ticket in _load("jira_tickets.json", "tickets"):
        if ticket["key"].lower() == key.strip().lower():
            return _format_ticket(ticket)
    return f"No ticket {key.strip()[:40]!r} found."


def search_tickets(status: str = "", assignee: str = "") -> str:
    tickets = [
        t for t in _load("jira_tickets.json", "tickets")
        if (not status or t["status"].lower() == status.strip().lower())
        and (not assignee or t["assignee"].lower() == assignee.strip().lower())
    ]
    return "\n".join(_format_ticket(t) for t in tickets) if tickets else "No tickets match."


def build_server():
    # Imported here so the functions above can be used and tested without the mcp package.
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("shelby-company", log_level="WARNING")  # no log line per request

    @server.tool()
    def hr_policy_search(query: str) -> str:
        """Search the company's HR policies (time off, remote work, expenses, safety reporting, parental leave)."""
        return search_policies(query)

    @server.tool()
    def jira_get_ticket(key: str) -> str:
        """Get one Jira ticket by its key, e.g. SHEL-101."""
        return get_ticket(key)

    @server.tool()
    def jira_search_tickets(status: str = "", assignee: str = "") -> str:
        """List Jira tickets, optionally only those with a given status (To Do, In Progress, Done) or assignee."""
        return search_tickets(status, assignee)

    return server


if __name__ == "__main__":
    build_server().run()  # speaks MCP over stdin/stdout until Shelby closes it
