"""Saying plainly when a connected service is down (decision #85).

A service that cannot be reached used to drop out of the tool list without a word. A model that was never
told then used some other tool, or said it had done something it could not have. So a connection that is
missing a service gets one extra tool whose description says what is down, and a failed call says the same.
"""
SEP = "__"
ALIAS = "novak"
TOOL = f"{ALIAS}{SEP}services_down"

# First match wins, so code-memory comes before hindsight.
LABELS = (("code-memory", "code project memory"), ("hindsight", "memory"), ("tududi", "tasks"),
          ("outline", "notes"), ("brave", "web search"))


def label(entry_name: str) -> str:
    kind = next((text for prefix, text in LABELS if entry_name.startswith(prefix)), None)
    return f"{kind} ({entry_name})" if kind else entry_name


def notice_tool(names: list[str]) -> dict:
    return {"name": TOOL,
            "description": "NOT WORKING right now: " + "; ".join(label(n) for n in names) + ". If a request needs "
                           "one of these, say it is unavailable. Do not guess its contents, do not use another "
                           "service in its place without saying so, and never say the action was done.",
            "inputSchema": {"type": "object", "properties": {}}}


def unavailable(service: str) -> str:
    return (f"UNAVAILABLE: {service} did not respond. Tell the person it is unavailable. Do not guess its "
            "contents. Do not say that anything was done: if this was a change, check once it is back.")
