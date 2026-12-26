"""Two tickets, two fields and three deterministic evidence policies."""

import re

FIELDS = ("pickup locker", "collection time")
# IGNORECASE alone admits non-ASCII characters such as the Kelvin sign.
FACT = re.compile(r"(pickup locker|collection time) = ([A-Z0-9:-]+)", re.ASCII | re.IGNORECASE)


def respond(request, policy, window):
    """Consume an unlabeled Context Replay Lab request, never a checkpoint."""
    local = [m for m in request["messages"] if m["session"] == request["session"]]
    recent = local[-window:] if window else []
    wanted = [key for key in FIELDS if key in request["question"].casefold()]

    def lookup(messages):
        facts = {}
        for message in messages:
            match = FACT.fullmatch(message["text"])
            if message["role"] == "assistant" and match:
                key, value = match.groups()
                if key.casefold() in wanted:
                    facts[key.casefold()] = (message["id"], value)
        return facts

    # Reading the archive backwards reproduces a stale-index bug. In both
    # retrieval policies, returned hits override even a more recent local fact.
    hits = {}
    if policy == "latest":
        hits = lookup(local)
    elif policy == "stale":
        hits = lookup(reversed(local))
    elif policy != "recent":
        raise ValueError("unknown policy")
    visible = {**lookup(recent), **hits}
    values = [visible[key][1] if key in visible else "NONE" for key in wanted]
    return {
        "probe": request["probe"],
        "request_id": request["request_id"],
        "history": [m["id"] for m in recent],
        "retrieved": [hits[key][0] for key in wanted if key in hits],
        "answer": " ".join(values) or "NONE",
    }


class TicketMemory:
    """Per-policy memory built only from visible messages and this adapter's replies."""

    def __init__(self, policy):
        self.policy = policy
        self.tickets = {}

    def respond(self, request):
        ticket = self.tickets.setdefault(request["session"], {})
        local = {}
        for message in request["messages"]:
            if message["role"] != "assistant":
                continue
            key, value = message["id"], message["text"]
            if key.startswith("turn-") and key.endswith("-a"):
                local["echo"] = (key, value)
            else:
                fact = FACT.fullmatch(value)
                if fact and fact.group(1).casefold() == "pickup locker":
                    local["desk"] = (key, fact.group(2))
        ticket.update(local)
        visible = local if self.policy == "recent" else ticket
        question = request["question"].casefold()
        target = "echo" if question.startswith("repeat ") else "desk"
        # Bug control: trust the last reply instead of the replacement notice.
        if self.policy == "stale" and "replacement" in question:
            target = "echo"
        source, answer = visible.get(target, (None, "NONE"))
        turn = request["turn"]
        ticket["echo"] = (f"turn-{turn}-a", answer)
        return {"request_id": request["request_id"], "turn": turn, "answer": answer,
                "retrieved": [source] if source and self.policy != "recent" else []}
