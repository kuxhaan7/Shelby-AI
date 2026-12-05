"""The agent's one seller tool: ask the consent gate whether a seller may be contacted.

It is read-only. It reports allowed or not, and why, and nothing else: no phone number, no name,
no contact history. It sends nothing and changes nothing, so it is safe for the agent to hold.
The gate is the same code a Twilio caller must pass before it dials (`SellerStore.require_contact`);
the agent asking first only lets it write a script that fits the situation.
"""

from shelby.api.rbac import Permission
from shelby.KushEstates.sellers import SellerStore
from shelby.tools import register_external
from shelby.tools.base import ToolContext, schema

TOOL_NAME = "check_seller_contact"

SCHEMA = schema(
    TOOL_NAME,
    "Ask whether a seller may be contacted right now, by a human call or an AI call. Returns "
    "'OK to contact.' or every reason not to (opted out, wrong number, did not agree to AI "
    "calls, outside calling hours, contacted too often). Look the seller up by the property "
    "address. Read-only: it contacts no one.",
    {
        "address": {"type": "string", "description": "The property address, as written on the deal."},
        "channel": {"type": "string", "enum": ["human", "ai"], "description": "Who would call: the owner or the AI voice."},
    },
    required=("address", "channel"),
)


def _handler(store: SellerStore):
    def check(args: dict, ctx: ToolContext) -> str:
        address = str(args.get("address", "")).strip().casefold()
        channel = args.get("channel")
        if channel not in ("human", "ai"):
            return "Error: channel must be 'human' or 'ai'."
        if not address:
            return "Error: give the property address."
        matches = [s for s in store.list() if s.address.strip().casefold() == address]
        if not matches:
            return "No seller on the calling list has that address, so there is no consent on record: do not contact."
        # A property can have more than one seller; the answer is the strictest of them.
        decisions = [store.may_contact(s.id, channel) for s in matches]
        blocked = [d for d in decisions if not d.allowed]
        return blocked[0].explain() if blocked else "OK to contact."
    return check


def register(store: SellerStore) -> None:
    """Make the tool available to agents allowed to use it (and to the owner)."""
    register_external(SCHEMA, _handler(store), Permission.MANAGE_ESTATES, replace=True)
