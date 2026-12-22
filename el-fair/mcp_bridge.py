"""Cross-agent API / CLI / MCP discovery and live balance connector engine for EL fair.

Supports automatic discovery across:
- Antigravity (Carbon / Neon): ~/.gemini/antigravity/*, ~/.gemini/config/plugins/*
- Claude Code & Claude Desktop: ~/.claude.json, claude_desktop_config.json
- OpenAI Codex: ~/.codex/config.toml
-Cursor: ~/.cursor/mcp.json
- Local CLIs (dreamina-canvas) & environment variables
- Built-in standalone WebView2 session profile (zero external browser extension dependency)
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None

NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

PLATFORM_ALIASES: dict[str, tuple[str, ...]] = {
    "zcre": ("zcre", "지크"),
    "gentri": ("gentri", "젠트리"),
    "dropshot": ("dropshot", "드롭샷"),
    "xbrush": ("xbrush", "엑스브러시"),
    "morphic": ("morphic", "모픽"),
    "dreamina": ("dreamina", "드리미나", "capcut"),
    "higgsfield": ("higgsfield", "힉스필드"),
    "newtake": ("newtake", "뉴테이크"),
    "fal": ("fal", "fal-ai", "fal.ai"),
    "replicate": ("replicate",),
    "wavespeed": ("wavespeed", "wavespeedai"),
    "together": ("together", "togetherai"),
    "siliconflow": ("siliconflow",),
    "pollo": ("pollo", "polloai", "pollo.ai"),
    "freepik": ("freepik", "pikaso"),
    "krea": ("krea", "krea.ai"),
    "seaart": ("seaart",),
    "runway": ("runway", "runwayml"),
    "kling": ("kling", "klingai"),
    "luma": ("luma", "lumalabs", "dream-machine"),
    "hailuo": ("hailuo", "minimax"),
    "pixverse": ("pixverse",),
    "pika": ("pika",),
    "vidu": ("vidu",),
    "sora": ("sora", "openai-video"),
    "veo": ("veo", "google-flow"),
    "hedra": ("hedra",),
}

DEFAULT_MCP_TOOLS: dict[str, tuple[tuple[str, dict], ...]] = {
    "xbrush": (("xbrush_get_balance", {}), ("get_balance", {})),
    "gentri": (("account_get", {}),),
    "newtake": (("account_user", {}),),
    "dropshot": (("get_balance", {}), ("account_get", {}), ("user_credits", {})),
    "fal": (("get_balance", {}), ("account_get", {}), ("billing_balance", {})),
    "replicate": (("get_balance", {}), ("account_get", {})),
    "wavespeed": (("get_balance", {}), ("check_balance", {})),
    "pollo": (("get_balance", {}), ("account_get", {})),
}

BALANCE_FIELD_CANDIDATES: tuple[str, ...] = (
    "availableCredits",
    "availablePoints",
    "usableCredits",
    "remainingCredits",
    "remain_credit",
    "totalCredits",
    "total_credits",
    "creditBalance",
    "credit_balance",
    "balance",
    "points",
    "credits",
    "available",
    "credit",
)

KNOWN_ENV_KEYS: dict[str, tuple[str, ...]] = {
    "xbrush": ("XBRUSH_API_KEY",),
    "fal": ("FAL_KEY", "FAL_API_KEY"),
    "replicate": ("REPLICATE_API_TOKEN",),
    "wavespeed": ("WAVESPEED_API_KEY",),
    "together": ("TOGETHER_API_KEY",),
    "siliconflow": ("SILICONFLOW_API_KEY",),
    "pollo": ("POLLO_API_KEY",),
    "freepik": ("FREEPIK_API_KEY",),
    "krea": ("KREA_API_KEY",),
    "seaart": ("SEAART_API_KEY",),
    "gentri": ("GENTRI_API_KEY", "GENTRI_TOKEN"),
    "newtake": ("NEWTAKE_API_KEY", "NEWTAKE_TOKEN"),
    "runway": ("RUNWAYML_API_SECRET", "RUNWAY_API_KEY"),
    "kling": ("KLING_API_KEY", "KLING_ACCESS_KEY"),
    "luma": ("LUMA_API_KEY", "LUMAAI_API_KEY"),
    "hailuo": ("MINIMAX_API_KEY", "HAILUO_API_KEY"),
    "pixverse": ("PIXVERSE_API_KEY",),
    "pika": ("PIKA_API_KEY",),
    "vidu": ("VIDU_API_KEY",),
    "sora": ("OPENAI_API_KEY",),
    "veo": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "hedra": ("HEDRA_API_KEY",),
    "dropshot": ("DROPSHOT_API_KEY",),
    "morphic": ("MORPHIC_API_KEY",),
    "higgsfield": ("HIGGSFIELD_API_KEY",),
}

DIRECT_REST_SPECS: dict[str, dict] = {
    "wavespeed": {
        "url": "https://api.wavespeed.ai/api/v3/balance",
        "header": "Authorization",
        "prefix": "Bearer ",
        "jsonPath": "data.balance",
    },
    "siliconflow": {
        "url": "https://api.siliconflow.cn/v1/user/info",
        "header": "Authorization",
        "prefix": "Bearer ",
        "jsonPath": "data.totalBalance",
    },
}


def get_config_dir() -> Path:
    override = (os.environ.get("EL_FAIR_CONFIG_DIR") or "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "EL_fair"
    if os.name != "nt":
        xdg = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        return xdg / "EL_fair"
    local_base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    return local_base / "EL_fair"


def mask_secret(val: str) -> str:
    s = (val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "***"
    return f"{s[:4]}...{s[-3:]}"


def match_platform_id(name: str) -> str | None:
    low = (name or "").lower()
    for pid, aliases in PLATFORM_ALIASES.items():
        if any(a in low for a in aliases):
            return pid
    return None


def resolve_dreamina_bin() -> str | None:
    local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
    candidates = [
        Path.home() / "bin" / "dreamina-canvas.exe",
        Path.home() / "bin" / "dreamina-canvas",
        Path.home() / ".local" / "bin" / "dreamina-canvas",
        Path("/opt/homebrew/bin/dreamina-canvas"),
        Path("/usr/local/bin/dreamina-canvas"),
        local_app / "Programs" / "dreamina-canvas" / "dreamina-canvas.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return shutil.which("dreamina-canvas")


def scan_local_mcp_servers() -> list[dict]:
    """Discovers MCP server definitions across Antigravity, Claude, Codex, and Cursor."""
    home = Path.home()
    app_data = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))

    json_sources: list[tuple[str, Path]] = [
        ("claude-code", home / ".claude.json"),
        ("claude-settings", home / ".claude" / "settings.json"),
        ("claude-desktop", app_data / "Claude" / "claude_desktop_config.json"),
        ("claude-desktop-mac", home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"),
        ("antigravity", home / ".gemini" / "antigravity" / "mcp_config.json"),
        ("gemini-cli", home / ".gemini" / "settings.json"),
        ("cursor", home / ".cursor" / "mcp.json"),
    ]

    plugins_root = home / ".gemini" / "config" / "plugins"
    if plugins_root.is_dir():
        for p in plugins_root.rglob("*.json"):
            if "mcp" in p.name.lower() or p.name == "plugin.json":
                json_sources.append((f"antigravity-plugin:{p.parent.name}", p))

    discovered: list[dict] = []

    for source_label, path in json_sources:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        servers = data.get("mcpServers")
        if not isinstance(servers, dict):
            continue
        for srv_name, spec in servers.items():
            if not isinstance(spec, dict):
                continue
            url = spec.get("url") or spec.get("httpUrl") or spec.get("serverUrl") or ""
            cmd = spec.get("command") or ""
            transport = "http" if url else ("stdio" if cmd else "unknown")
            discovered.append({
                "source": source_label,
                "configPath": str(path),
                "serverName": srv_name,
                "platformId": match_platform_id(srv_name),
                "transport": transport,
                "command": cmd,
                "args": spec.get("args") if isinstance(spec.get("args"), list) else [],
                "env": spec.get("env") if isinstance(spec.get("env"), dict) else {},
                "url": url,
                "headers": spec.get("headers") if isinstance(spec.get("headers"), dict) else {},
            })

    codex_toml = home / ".codex" / "config.toml"
    if tomllib is not None and codex_toml.is_file():
        try:
            tdata = tomllib.loads(codex_toml.read_text(encoding="utf-8", errors="replace"))
            servers = tdata.get("mcp_servers") or {}
            if isinstance(servers, dict):
                for srv_name, spec in servers.items():
                    if not isinstance(spec, dict):
                        continue
                    url = spec.get("url") or ""
                    cmd = spec.get("command") or ""
                    transport = "http" if url else ("stdio" if cmd else "unknown")
                    discovered.append({
                        "source": "codex",
                        "configPath": str(codex_toml),
                        "serverName": srv_name,
                        "platformId": match_platform_id(srv_name),
                        "transport": transport,
                        "command": cmd,
                        "args": spec.get("args") if isinstance(spec.get("args"), list) else [],
                        "env": spec.get("env") if isinstance(spec.get("env"), dict) else {},
                        "url": url,
                        "headers": spec.get("http_headers") if isinstance(spec.get("http_headers"), dict) else {},
                    })
        except Exception:
            pass

    # Host-managed Antigravity MCP schema folders (OAuth / built-in IDE plugins)
    agy_mcp_dir = home / ".gemini" / "antigravity" / "mcp"
    if agy_mcp_dir.is_dir():
        for sub in sorted(agy_mcp_dir.iterdir()):
            if not sub.is_dir():
                continue
            pid = match_platform_id(sub.name)
            tools = sorted(p.stem for p in sub.glob("*.json"))
            discovered.append({
                "source": "antigravity-host-mcp",
                "configPath": str(sub),
                "serverName": sub.name,
                "platformId": pid,
                "transport": "agent-host",
                "command": "",
                "args": [],
                "env": {},
                "url": "",
                "headers": {},
                "availableTools": tools[:25],
            })

    return discovered


def extract_api_key_from_mcp_or_env(platform_id: str, cfg: dict | None = None, servers: list[dict] | None = None) -> str:
    """Finds an API key from config, environment variables, or local MCP server definitions."""
    custom_keys = (cfg or {}).get("apiKeys") or {}
    if isinstance(custom_keys.get(platform_id), str) and custom_keys[platform_id].strip():
        return custom_keys[platform_id].strip()

    for env_name in KNOWN_ENV_KEYS.get(platform_id, ()):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val

    # Optional standard secret file under ~/.codex/secrets or ~/.config/el-fair
    for sec_path in (
        Path.home() / ".config" / "el-fair" / f"{platform_id}_api_key.txt",
        Path.home() / ".codex" / "secrets" / f"{platform_id}_api_key.txt",
    ):
        try:
            if sec_path.is_file():
                val = sec_path.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except Exception:
            pass

    for srv in (servers if servers is not None else scan_local_mcp_servers()):
        if srv.get("platformId") != platform_id:
            continue
        env_map = srv.get("env") or {}
        for k, v in env_map.items():
            if isinstance(v, str) and v.strip() and any(t in k.upper() for t in ("KEY", "TOKEN", "SECRET")):
                return v.strip()
        headers = srv.get("headers") or {}
        for hk, hv in headers.items():
            if isinstance(hv, str) and hv.strip() and hk.lower() in ("x-api-key", "authorization", "api-key"):
                cleaned = re.sub(r"^Bearer\s+", "", hv.strip(), flags=re.I)
                if cleaned:
                    return cleaned

    return ""


def _get_by_dot_path(obj, dot_path: str):
    cur = obj
    for part in dot_path.split("."):
        if not part:
            continue
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def extract_balance_from_payload(payload, dot_path: str = "") -> float | None:
    if payload is None:
        return None
    if isinstance(payload, (int, float)) and not isinstance(payload, bool):
        return float(payload)
    if isinstance(payload, str):
        s = payload.strip()
        try:
            parsed = json.loads(s)
            return extract_balance_from_payload(parsed, dot_path)
        except Exception:
            m = re.search(r"(?:balance|credits?|points?|잔액)[^\d-]*([0-9]+(?:\.[0-9]+)?)", s, re.I)
            if m:
                return float(m.group(1))
            if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", s):
                return float(s)
            return None

    if isinstance(payload, dict):
        if dot_path:
            hit = _get_by_dot_path(payload, dot_path)
            if isinstance(hit, (int, float)) and not isinstance(hit, bool):
                return float(hit)
            if isinstance(hit, str):
                res = extract_balance_from_payload(hit)
                if res is not None:
                    return res

        # MCP CallToolResult content array
        if isinstance(payload.get("content"), list):
            for item in payload["content"]:
                if isinstance(item, dict) and "text" in item:
                    res = extract_balance_from_payload(item["text"], dot_path)
                    if res is not None:
                        return res

        for field in BALANCE_FIELD_CANDIDATES:
            val = payload.get(field)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val)
            if isinstance(val, dict):
                res = extract_balance_from_payload(val)
                if res is not None:
                    return res

        for sub_key in ("data", "result", "user", "wallet", "account", "credit"):
            if sub_key in payload:
                res = extract_balance_from_payload(payload[sub_key], dot_path)
                if res is not None:
                    return res

    return None


def call_stdio_mcp_tool(server_spec: dict, tool_name: str, arguments: dict | None = None, timeout: float = 10.0):
    cmd = server_spec.get("command")
    if not cmd:
        return None
    args = [str(a) for a in (server_spec.get("args") or [])]
    # Never invoke mcp-remote from background sync: when OAuth tokens expire without a refresh_token
    # (e.g., Dropshot), mcp-remote forcibly opens a new default browser window for interactive login.
    if "mcp-remote" in str(cmd).lower() or any("mcp-remote" in a.lower() for a in args):
        return None
    env = os.environ.copy()
    for k, v in (server_spec.get("env") or {}).items():
        if isinstance(v, str):
            env[str(k)] = v

    init_msg = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "EL-fair", "version": "1.0.0"},
        },
    }
    inited_notif = {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}
    call_msg = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments or {}},
    }
    stdin_payload = (
        json.dumps(init_msg) + "\n"
        + json.dumps(inited_notif) + "\n"
        + json.dumps(call_msg) + "\n"
    )

    try:
        proc = subprocess.run(
            [cmd, *args],
            input=stdin_payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            creationflags=NO_WINDOW,
        )
        for line in (proc.stdout or "").splitlines():
            s = line.strip()
            if not s.startswith("{"):
                continue
            try:
                obj = json.loads(s)
            except Exception:
                continue
            if obj.get("id") == 2:
                if "result" in obj:
                    return obj["result"]
                if "error" in obj:
                    return None
    except Exception:
        return None
    return None


def call_http_mcp_tool(server_spec: dict, tool_name: str, arguments: dict | None = None, timeout: float = 8.0):
    url = (server_spec.get("url") or "").strip()
    if not url:
        return None
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "User-Agent": "EL-fair/1.0",
    }
    for k, v in (server_spec.get("headers") or {}).items():
        if isinstance(v, str):
            headers[str(k)] = _expand_env_vars(v)

    call_msg = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments or {}},
    }
    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(call_msg).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            for line in raw.splitlines():
                s = line.strip()
                if s.startswith("data:"):
                    s = s[5:].strip()
                if s.startswith("{"):
                    obj = json.loads(s)
                    if "result" in obj:
                        return obj["result"]
    except Exception:
        return None
    return None


def _expand_env_vars(text: str) -> str:
    def _repl(m):
        return os.environ.get(m.group(1), "")
    return re.sub(r"\$\{([A-Za-z0-9_]+)\}", _repl, text or "")


def query_mcp_balance_for_platform(platform_id: str, servers: list[dict] | None = None) -> float | None:
    all_servers = servers if servers is not None else scan_local_mcp_servers()
    candidates = [s for s in all_servers if s.get("platformId") == platform_id and s.get("transport") in ("stdio", "http")]
    if not candidates:
        return None
    tool_pairs = DEFAULT_MCP_TOOLS.get(platform_id, (("get_balance", {}), ("account_get", {})))
    for srv in candidates:
        for tool_name, tool_args in tool_pairs:
            res = (
                call_stdio_mcp_tool(srv, tool_name, tool_args)
                if srv["transport"] == "stdio"
                else call_http_mcp_tool(srv, tool_name, tool_args)
            )
            bal = extract_balance_from_payload(res)
            if bal is not None:
                return bal
    return None


def run_declarative_connector(platform_id: str, conn_spec: dict, servers: list[dict] | None = None) -> dict | None:
    """Executes an agent-configured REST, CLI, or MCP connector from 1_widget_config.json."""
    if not isinstance(conn_spec, dict):
        return None
    ctype = (conn_spec.get("type") or "").lower().strip()
    dot_path = str(conn_spec.get("jsonPath") or "").strip()
    label = str(conn_spec.get("label") or f"{ctype.upper()} 실시간").strip()

    if ctype == "rest":
        url = _expand_env_vars(str(conn_spec.get("url") or "").strip())
        if not url:
            return None
        headers = {"Accept": "application/json", "User-Agent": "EL-fair/1.0"}
        for hk, hv in (conn_spec.get("headers") or {}).items():
            if isinstance(hv, str):
                headers[str(hk)] = _expand_env_vars(hv)
        try:
            req = urllib.request.Request(url, headers=headers, method=str(conn_spec.get("method") or "GET").upper())
            with urllib.request.urlopen(req, timeout=8.0) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            bal = extract_balance_from_payload(data, dot_path)
            if bal is not None:
                return {"balance": _clean_num(bal), "conn": label, "dday": label, "urgent": bal <= 0}
        except Exception:
            return None

    elif ctype == "cli":
        cmd = conn_spec.get("command")
        if isinstance(cmd, str) and cmd.strip():
            cmd_list = [cmd]
        elif isinstance(cmd, list) and cmd:
            cmd_list = [str(x) for x in cmd]
        else:
            return None
        try:
            proc = subprocess.run(
                cmd_list,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=12.0,
                creationflags=NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                bal = extract_balance_from_payload(proc.stdout.strip(), dot_path)
                if bal is not None:
                    return {"balance": _clean_num(bal), "conn": label, "dday": label, "urgent": bal <= 0}
        except Exception:
            return None

    elif ctype == "mcp":
        srv_name = str(conn_spec.get("serverName") or "").strip()
        tool_name = str(conn_spec.get("toolName") or "get_balance").strip()
        tool_args = conn_spec.get("arguments") if isinstance(conn_spec.get("arguments"), dict) else {}
        all_servers = servers if servers is not None else scan_local_mcp_servers()
        for srv in all_servers:
            if srv.get("serverName") == srv_name or (not srv_name and srv.get("platformId") == platform_id):
                if srv.get("transport") == "stdio":
                    res = call_stdio_mcp_tool(srv, tool_name, tool_args)
                elif srv.get("transport") == "http":
                    res = call_http_mcp_tool(srv, tool_name, tool_args)
                else:
                    continue
                bal = extract_balance_from_payload(res, dot_path)
                if bal is not None:
                    return {"balance": _clean_num(bal), "conn": label or "MCP 실시간", "dday": "MCP 실시간", "urgent": bal <= 0}

    return None


def _clean_num(val: float) -> int | float:
    f = float(val)
    return int(round(f)) if abs(f - round(f)) < 1e-6 else round(f, 1)


def probe_environment() -> dict:
    """Produces a safe, secret-masked JSON report for Carbon / Neon / Claude / Codex."""
    servers = scan_local_mcp_servers()
    safe_servers = []
    for s in servers:
        safe_servers.append({
            "source": s["source"],
            "serverName": s["serverName"],
            "matchedPlatformId": s["platformId"],
            "transport": s["transport"],
            "availableTools": s.get("availableTools") or [],
            "hasCredentialsInEnvOrHeaders": bool(s.get("env") or s.get("headers")),
        })

    dreamina_bin = resolve_dreamina_bin()
    dreamina_status = {"installed": bool(dreamina_bin), "binary": dreamina_bin or "", "authenticated": False}
    if dreamina_bin:
        try:
            proc = subprocess.run(
                [dreamina_bin, "auth", "account"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=8,
                creationflags=NO_WINDOW,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                pj = json.loads(proc.stdout)
                if pj.get("ok"):
                    d = pj.get("data") or {}
                    avail = d.get("availableCredits") or (d.get("credits") or {}).get("available")
                    dreamina_status["authenticated"] = True
                    dreamina_status["availableCredits"] = avail
        except Exception:
            pass

    detected_api_keys = {}
    for pid in KNOWN_ENV_KEYS:
        k = extract_api_key_from_mcp_or_env(pid, cfg=None, servers=servers)
        if k:
            detected_api_keys[pid] = mask_secret(k)

    return {
        "ok": True,
        "os": sys.platform,
        "configDir": str(get_config_dir()),
        "catalogPlatformsCount": 26,
        "supportsUnlimitedCustomPlatforms": True,
        "supportsCustomModels": True,
        "catalogPlatforms": [
            {"id": "zcre", "name": "지크 (ZCRE)", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "agent-push", "manual"]},
            {"id": "gentri", "name": "젠트리 (Gentri)", "group": "multi", "autoSyncVia": ["mcp:account_get", "in-app-webview2-login", "agent-push"]},
            {"id": "dropshot", "name": "드롭샷 (Dropshot)", "group": "multi", "autoSyncVia": ["mcp", "in-app-webview2-login", "agent-push"]},
            {"id": "xbrush", "name": "xbrush", "group": "multi", "autoSyncVia": ["api:XBRUSH_API_KEY", "mcp:xbrush_get_balance", "agent-push"]},
            {"id": "morphic", "name": "Morphic", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "dreamina", "name": "드리미나 (Dreamina)", "group": "multi", "autoSyncVia": ["cli:dreamina-canvas", "agent-push"]},
            {"id": "higgsfield", "name": "힉스필드 (Higgsfield)", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "newtake", "name": "뉴테이크 (Newtake)", "group": "multi", "autoSyncVia": ["mcp:account_user", "in-app-webview2-login", "agent-push"]},
            {"id": "pollo", "name": "Pollo AI", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "freepik", "name": "Freepik AI", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "krea", "name": "Krea AI", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "seaart", "name": "SeaArt AI", "group": "multi", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "fal", "name": "fal.ai", "group": "api", "autoSyncVia": ["mcp", "in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "replicate", "name": "Replicate", "group": "api", "autoSyncVia": ["mcp", "in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "wavespeed", "name": "WaveSpeed AI", "group": "api", "autoSyncVia": ["api:WAVESPEED_API_KEY", "in-app-webview2-login", "agent-push"]},
            {"id": "together", "name": "Together AI", "group": "api", "autoSyncVia": ["in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "siliconflow", "name": "SiliconFlow", "group": "api", "autoSyncVia": ["api:SILICONFLOW_API_KEY", "in-app-webview2-login", "agent-push"]},
            {"id": "runway", "name": "Runway (공식)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "kling", "name": "Kling AI (공식)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "luma", "name": "Luma Dream Machine", "group": "official", "autoSyncVia": ["in-app-webview2-login", "rest-connector", "agent-push"]},
            {"id": "hailuo", "name": "Hailuo MiniMax (공식)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "pixverse", "name": "PixVerse (공식)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "pika", "name": "Pika (공식)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "vidu", "name": "Vidu (공식)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "sora", "name": "Sora (OpenAI)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
            {"id": "veo", "name": "Google Flow (Veo)", "group": "official", "autoSyncVia": ["in-app-webview2-login", "agent-push"]},
        ],
        "detectedClis": {
            "dreaminaCanvas": dreamina_status,
        },
        "detectedApiKeysMasked": detected_api_keys,
        "detectedMcpServers": safe_servers,
        "agentInstructions": (
            "1) Ask the user ONLY which video generation platforms they are actually signed up for (unjoined sites MUST remain hidden!). "
            "2) Run `python setup_agent.py configure --owned <comma-separated-joined-ids> --import-detected --install-skill --create-shortcut --launch`. "
            "3) If the user uses ANY site outside the 26 built-in catalog platforms, register it immediately via `python setup_agent.py add-platform --name ... --url ... --paid-usd ... --credits ... --models-json ... --connector-json ...`. "
            "4) For web-only platforms without an API/MCP, tell the user they can click [1회 로그인] once inside EL fair's [잔액 · 요금제] tab. "
            "5) Call any active host MCP balance tools and push live balances via `python setup_agent.py set-balance <id> <balance> --conn \"MCP 실시간\"`."
        ),
    }
