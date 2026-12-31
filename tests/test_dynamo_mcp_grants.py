"""The heartbeat must not revoke an MCP server's agents.

`PUT /mcp/server` is what a running MCP server calls every `HEART_BEAT_INTERVAL_SEC`
seconds, and it passes no grants. DynamoDB's `put_item` replaces the whole item, so
writing the item on that path dropped `allowed-agents` -- a grant set by hand
survived until the next heartbeat and then disappeared, with nothing logged and the
registration still looking correct.

Observed in prod on 2026-12-31: grant set at 12:38:33, gone by 12:39:30.
"""

from typing import Any

from distributed_a2a.registry_server.dynamo_db import (ALLOWED_AGENTS_FIELD,
                                                       MCP_SERVER_COLUMN,
                                                       DynamoDbMcpRegistryLookup)
from distributed_a2a.registry_server.model import McpServer


class _FakeTable:
    """Just enough DynamoDB to tell `put_item` from `update_item`."""

    def __init__(self, item: dict[str, Any] | None = None) -> None:
        self.item = item

    def get_item(self, Key: dict[str, str]) -> dict[str, Any]:
        if self.item is None or self.item["id"] != Key["id"]:
            return {}
        return {"Item": self.item}

    def put_item(self, Item: dict[str, Any]) -> None:
        self.item = Item

    def update_item(
        self,
        Key: dict[str, str],
        UpdateExpression: str,
        ExpressionAttributeNames: dict[str, str],
        ExpressionAttributeValues: dict[str, Any],
    ) -> None:
        assert UpdateExpression == "SET #col = :server"
        item = self.item if self.item is not None else dict(Key)
        item[ExpressionAttributeNames["#col"]] = ExpressionAttributeValues[":server"]
        self.item = item


def _storage(item: dict[str, Any] | None = None) -> DynamoDbMcpRegistryLookup:
    storage = DynamoDbMcpRegistryLookup.__new__(DynamoDbMcpRegistryLookup)
    storage.table = _FakeTable(item)
    return storage


def _server(description: str = "a server") -> McpServer:
    return McpServer(
        name="sales-profile-mcp",
        url="https://example.invalid/mcp",
        protocol="http",
        description=description,
    )


def test_heartbeat_keeps_existing_grants() -> None:
    storage = _storage()
    storage.put_mcp_server(server=_server())
    storage.enable_mcp_server_for_agent(server_name="sales-profile-mcp", agent_name="sales-profile")

    # What the running server sends every heartbeat interval.
    storage.put_mcp_server(server=_server(description="refreshed"))

    assert storage.get_allowed_agents(server_name="sales-profile-mcp") == {"sales-profile"}
    assert "refreshed" in storage.table.item[MCP_SERVER_COLUMN]


def test_revoking_the_last_agent_removes_the_field() -> None:
    storage = _storage()
    storage.put_mcp_server(server=_server())
    storage.enable_mcp_server_for_agent(server_name="sales-profile-mcp", agent_name="sales-profile")

    storage.disable_mcp_server_for_agent(server_name="sales-profile-mcp", agent_name="sales-profile")

    assert storage.get_allowed_agents(server_name="sales-profile-mcp") == set()
    assert ALLOWED_AGENTS_FIELD not in storage.table.item


def test_a_first_registration_still_creates_the_item() -> None:
    storage = _storage()

    storage.put_mcp_server(server=_server())

    assert storage.get_mcp_server(name="sales-profile-mcp") is not None
