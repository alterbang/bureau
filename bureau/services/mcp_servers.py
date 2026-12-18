"""Management of configured MCP servers and chat associations."""

import json
import re
import sqlite3
import uuid

from bureau.core.service_result import localized_message


SERVER_NAME = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]{0,60}$")


class McpServerService:
    def list(self, db):
        rows = db.execute(
            "SELECT id, name, config_json, enabled FROM mcp_servers ORDER BY name",
        ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "config": json.loads(row["config_json"]),
                "enabled": bool(row["enabled"]),
            }
            for row in rows
        ], 200

    def create(self, db, data, validate_config):
        data = data or {}
        name = data.get("name")
        config = validate_config(data.get("config"))
        if (
            not isinstance(name, str)
            or not SERVER_NAME.fullmatch(name)
            or config is None
        ):
            return {
                "error": localized_message("api.mcp.invalidConfiguration"),
            }, 400
        server_id = str(uuid.uuid4())
        try:
            db.execute(
                "INSERT INTO mcp_servers VALUES (?, ?, ?, 1)",
                (server_id, name, json.dumps(config)),
            )
            db.commit()
        except sqlite3.IntegrityError:
            return {"error": localized_message("api.mcp.alreadyExists")}, 409
        return {
            "id": server_id,
            "name": name,
            "config": config,
            "enabled": True,
        }, 201

    def delete(self, db, server_id):
        result = db.execute(
            "DELETE FROM mcp_servers WHERE id = ?", (server_id,),
        )
        if not result.rowcount:
            return {"error": localized_message("api.mcp.notFound")}, 404
        rows = db.execute("SELECT id, mcp_servers FROM chats").fetchall()
        for row in rows:
            selected = json.loads(row["mcp_servers"])
            if server_id in selected:
                db.execute(
                    "UPDATE chats SET mcp_servers = ? WHERE id = ?",
                    (
                        json.dumps(
                            [server for server in selected if server != server_id],
                        ),
                        row["id"],
                    ),
                )
        db.commit()
        return {"ok": True}, 200

    def update(self, db, server_id, data, validate_config):
        data = data or {}
        existing = db.execute(
            "SELECT * FROM mcp_servers WHERE id = ?", (server_id,),
        ).fetchone()
        if not existing:
            return {"error": localized_message("api.mcp.notFound")}, 404
        name = data.get("name", existing["name"])
        config = (
            validate_config(data["config"])
            if "config" in data
            else json.loads(existing["config_json"])
        )
        enabled = data.get("enabled", bool(existing["enabled"]))
        if (
            not isinstance(name, str)
            or not SERVER_NAME.fullmatch(name)
            or config is None
            or not isinstance(enabled, bool)
        ):
            return {
                "error": localized_message("api.mcp.invalidConfiguration"),
            }, 400
        try:
            db.execute(
                "UPDATE mcp_servers SET name = ?, config_json = ?, enabled = ? "
                "WHERE id = ?",
                (name, json.dumps(config), int(enabled), server_id),
            )
            db.commit()
        except sqlite3.IntegrityError:
            return {"error": localized_message("api.mcp.alreadyExists")}, 409
        return {
            "id": server_id,
            "name": name,
            "config": config,
            "enabled": enabled,
        }, 200

    def update_chat_servers(self, db, chat_id, data):
        servers = (data or {}).get("servers")
        if (
            not isinstance(servers, list)
            or len(servers) > 20
            or any(not isinstance(server, str) for server in servers)
            or len(set(servers)) != len(servers)
        ):
            return {"error": localized_message("api.mcp.invalidServerList")}, 400
        known = {
            row["id"]
            for row in db.execute("SELECT id FROM mcp_servers").fetchall()
        }
        if any(server not in known for server in servers):
            return {"error": localized_message("api.mcp.selectedServerNotFound")}, 400
        result = db.execute(
            "UPDATE chats SET mcp_servers = ? WHERE id = ?",
            (json.dumps(servers), chat_id),
        )
        if not result.rowcount:
            return {"error": localized_message("api.chat.notFound")}, 404
        db.commit()
        return {"ok": True}, 200

    def update_chat_tools(self, db, chat_id, data, validate_permissions):
        tools = validate_permissions((data or {}).get("tools"))
        if tools is None:
            return {
                "error": localized_message("api.mcp.invalidToolPermissions"),
            }, 400
        result = db.execute(
            "UPDATE chats SET tool_permissions = ? WHERE id = ?",
            (json.dumps(tools), chat_id),
        )
        if not result.rowcount:
            return {"error": localized_message("api.chat.notFound")}, 404
        db.commit()
        return {"ok": True}, 200
