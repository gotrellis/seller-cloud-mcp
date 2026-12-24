"""Names used against the API must exist in it; a wrong one would come back as an empty column."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
from conftest import CONTRACT
from fastmcp import Client

from seller_cloud_mcp import reports, server, shape

FIELDS = {name: value for name, value in vars(shape).items() if name.isupper() and not name.startswith("_")}


@pytest.mark.parametrize("name", FIELDS)
def test_every_mapped_field_is_in_the_api(name):
    sources = {source[0] if isinstance(source, tuple) else source for source in FIELDS[name].values()}
    assert sources <= set(CONTRACT["fields"][name])


def test_profit_fields_are_in_the_api():
    assert set(reports.PROFIT_FIELDS.values()) <= set(CONTRACT["fields"]["PROFIT"])
    assert set(reports.PROFIT_ITEM_FIELDS.values()) <= set(CONTRACT["fields"]["PROFIT_ITEM"])


@pytest.mark.parametrize("file", ["reports.py", "shape.py", "server.py"])
def test_fields_read_directly_are_in_the_api(file):
    known = {field for fields in CONTRACT["fields"].values() for field in fields}
    source = (Path(shape.__file__).parent / file).read_text()
    read = set(re.findall(r'\.get\("([A-Z]\w+)"\)', source))
    assert read <= known


def test_filters_are_in_the_api():
    known = {param for params in CONTRACT["endpoints"].values() for param in params}
    source = Path(server.__file__).read_text()
    assert set(re.findall(r'"(model\.\w+)"', source)) <= known


def _tools():
    async def run():
        async with Client(server.mcp) as session:
            return await session.list_tools()

    return asyncio.run(run())


def test_tools_are_declared_read_only_and_described():
    tools = _tools()
    assert len(tools) == 22
    for tool in tools:
        assert tool.annotations.read_only_hint is True, tool.name
        assert tool.description, tool.name
        for name, schema in tool.input_schema["properties"].items():
            assert schema.get("description"), f"{tool.name}.{name}"


def test_names_read_as_reads_to_a_client_that_goes_by_verb():
    # clio-idx infers an undeclared tool's class from its name, and treats a write verb as a write.
    write = (
        r"(^|_)(create|update|delete|set|add|remove|upload|insert|put|patch|bulk_actions|switch|run|generate|send"
        r"|apply|cancel|pause|enable|disable|archive|mutate)"
    )
    for tool in _tools():
        assert re.match(r"sellercloud_(get|list)_", tool.name)
        assert not re.search(write, tool.name)
