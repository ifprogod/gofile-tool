import json
from importlib.resources import files

import pytest
from jsonschema import validate

from gofile_tool.cli.engine import run


@pytest.mark.parametrize(
    "args",
    [["unknown"], ["i"], ["rm", "abc"], ["completion", "bash"], ["completion", "unsupported"]],
)
def test_cli_schema(args):
    envelope, _, _ = run(args)
    schema = json.loads(files("gofile_tool").joinpath("schema.json").read_text())
    validate(envelope, schema)
