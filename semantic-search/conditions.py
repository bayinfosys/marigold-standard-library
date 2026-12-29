"""Conditions on an item's data, as a Postgres jsonpath.

    {"company": "acme", "year": {"gt": 2021}}

becomes

    $."company" == "acme" && $."year" > 2021

It is passed to the database as one value, so no part of a statement is
made from what a caller sends.
"""

import json

COMPARISONS = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<=", "ne": "!="}


def _one(field: str, comparison: str, value) -> str:
    if comparison == "in":
        if not isinstance(value, list) or not value:
            raise ValueError(f"'in' for '{field}' takes a list of values")
        return "(" + " || ".join(_one(field, "eq", v) for v in value) + ")"

    if isinstance(value, (list, dict)):
        raise ValueError(f"'{field}' is compared with a single value, or with a list under 'in'")

    sign = "==" if comparison == "eq" else COMPARISONS.get(comparison)

    if sign is None:
        known = ", ".join([*COMPARISONS, "in"])
        raise ValueError(f"'{comparison}' for '{field}' is not a comparison; use one of {known}")

    # A name and a value are written the same way in jsonpath and in JSON.
    return f"$.{json.dumps(field)} {sign} {json.dumps(value)}"


def jsonpath(data: dict) -> str:
    """The path for these conditions; empty when there are none."""
    parts = []

    for field, wanted in data.items():
        if isinstance(wanted, dict):
            if not wanted:
                raise ValueError(f"'{field}' has no comparison")
            parts += [_one(field, comparison, value) for comparison, value in wanted.items()]
        else:
            parts.append(_one(field, "eq", wanted))

    return " && ".join(parts)
