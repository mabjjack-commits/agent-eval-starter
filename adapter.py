"""Two tickets, two fields and three deterministic evidence policies."""

import re

FIELDS = ("pickup locker", "collection time")
FACT = re.compile(r"(pickup locker|collection time) = ([A-Z0-9:-]+)", re.I)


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
