"""Checks answers against contracts/account.schema.json and contracts/admin.schema.json."""

import json

from jsonschema import Draft202012Validator
from offbeat_api import mock
from referencing import Registry, Resource

FILES = ("account.schema.json", "admin.schema.json")
SCHEMAS = {
    name: json.loads((mock.REPO_ROOT / "contracts" / name).read_text(encoding="utf-8"))
    for name in FILES
}
REGISTRY = Registry().with_resources(
    (name, Resource.from_contents(schema)) for name, schema in SCHEMAS.items()
)


def matches(value, name):
    file = next(f for f in FILES if name in SCHEMAS[f]["$defs"])
    Draft202012Validator({"$ref": f"{file}#/$defs/{name}"}, registry=REGISTRY).validate(value)


def check(res, name, status=200):
    assert res.status_code == status, res.text
    matches(res.json(), name)
    return res.json()


def fails(res, status, code):
    if res.request.method == "HEAD":  # has no body
        assert res.status_code == status
        return
    assert check(res, "error", status)["code"] == code
