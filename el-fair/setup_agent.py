"""EL fair — Universal Agent Installer & Live Credit Sync CLI.

Designed for Antigravity (Carbon / Neon), Claude Code, OpenAI Codex, and Cursor.
When a user says "이거 설치해줘" ("Install this for me"), the LLM agent runs:
  1. python setup_agent.py probe
  2. (Asks the user which platforms & subscription tiers they own)
  3. python setup_agent.py configure --owned zcre,dreamina,xbrush --import-detected --install-skill --create-shortcut --launch
And whenever media is generated via CLI / MCP / API:
  - python setup_agent.py sync
  - python setup_agent.py deduct <platform_id> <credits_used>
  - python setup_agent.py set-balance <platform_id> <new_balance> --conn "MCP 실시간"
The running EL fair desktop widget watches its config file every 1 second and updates live on screen.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from mcp_bridge import (
    KNOWN_ENV_KEYS,
    extract_api_key_from_mcp_or_env,
    get_config_dir,
    probe_environment,
    scan_local_mcp_servers,
)

BUILTIN_IDS: tuple[str, ...] = (
    "zcre",
    "gentri",
    "dropshot",
    "xbrush",
    "morphic",
    "dreamina",
    "higgsfield",
    "newtake",
    "fal",
    "replicate",
    "wavespeed",
    "together",
    "siliconflow",
    "pollo",
    "freepik",
    "krea",
    "seaart",
    "runway",
    "kling",
    "luma",
    "hailuo",
    "pixverse",
    "pika",
    "vidu",
    "sora",
    "veo",
)

FX_KRW_DEFAULT = 1450.0

APP_DIR = Path(__file__).resolve().parent
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def _config_file_paths() -> list[Path]:
    """Returns active config path(s) so both frozen .exe and source mode stay in sync."""
    cfg_dir = get_config_dir()
    primary = cfg_dir / "1_widget_config.json"
    local_seed = APP_DIR / "1_widget_config.json"
    paths = [primary]
    if os.environ.get("EL_FAIR_CONFIG_DIR"):
        return paths
    if local_seed.is_file() and local_seed.resolve() != primary.resolve():
        paths.append(local_seed)
    return paths


def load_cfg() -> dict:
    primary = get_config_dir() / "1_widget_config.json"
    fallback = APP_DIR / "1_widget_config.json"
    for p in (primary, fallback):
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(d, dict):
                    return d
            except Exception:
                pass
    return {}


def save_cfg(cfg: dict) -> Path:
    cfg["updatedAt"] = dt.datetime.now().strftime("%H:%M:%S")
    cfg["externalRevision"] = int(time.time() * 1000)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    paths = _config_file_paths()
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(str(tmp), str(p))
    return paths[0]


def _clean_num(val: float) -> int | float:
    f = float(val)
    return int(round(f)) if abs(f - round(f)) < 1e-6 else round(f, 1)


def _parse_kv_pairs(raw: str | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if not raw:
        return out
    for item in raw.split(","):
        s = item.strip()
        if "=" in s:
            k, v = s.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def install_agent_skills() -> list[str]:
    """Installs el-fair-sync skill for Antigravity/Codex (~/.agents/skills) and Claude (~/.claude/skills)."""
    src_skill = APP_DIR / "skills" / "el-fair-sync" / "SKILL.md"
    if not src_skill.is_file():
        return []
    template = src_skill.read_text(encoding="utf-8")
    rendered = template.replace("{{EL_FAIR_DIR}}", str(APP_DIR))

    installed: list[str] = []
    home = Path.home()
    targets = [
        home / ".agents" / "skills" / "el-fair-sync" / "SKILL.md",
        home / ".claude" / "skills" / "el-fair-sync" / "SKILL.md",
    ]
    for t in targets:
        try:
            t.parent.mkdir(parents=True, exist_ok=True)
            t.write_text(rendered, encoding="utf-8")
            installed.append(str(t))
        except Exception:
            pass
    return installed


def create_desktop_shortcut() -> str | None:
    if os.name != "nt":
        return None
    exe_candidates = sorted(APP_DIR.glob("EL_fair*.exe"))
    target_exe = exe_candidates[-1] if exe_candidates else None
    desktop = Path.home() / "Desktop"
    if not desktop.is_dir():
        return None
    lnk_path = desktop / "EL fair.lnk"
    icon_path = APP_DIR / "widget_icon.ico"

    if target_exe and target_exe.is_file():
        target_str = str(target_exe)
        args_str = ""
    else:
        pyw = shutil.which("pythonw") or sys.executable
        target_str = str(pyw)
        args_str = f'-B "{APP_DIR / "widget_app.py"}"'

    ps_script = f"""
$sh = New-Object -ComObject WScript.Shell
$lnk = $sh.CreateShortcut('{str(lnk_path).replace("'", "''")}')
$lnk.TargetPath = '{target_str.replace("'", "''")}'
$lnk.Arguments = '{args_str.replace("'", "''")}'
$lnk.WorkingDirectory = '{str(APP_DIR).replace("'", "''")}'
if (Test-Path -LiteralPath '{str(icon_path).replace("'", "''")}') {{
  $lnk.IconLocation = '{str(icon_path).replace("'", "''")},0'
}}
$lnk.Description = 'EL fair — 영상 생성 플랫폼 공정 단가 및 크레딧 현황판'
$lnk.Save()
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=NO_WINDOW,
        )
        if proc.returncode == 0 and lnk_path.is_file():
            return str(lnk_path)
    except Exception:
        pass
    return None


def launch_widget_detached() -> dict:
    exe_candidates = sorted(APP_DIR.glob("EL_fair*.exe"))
    target_exe = exe_candidates[-1] if exe_candidates else None

    if os.name == "nt":
        if target_exe and target_exe.is_file():
            cmd_line = f'"{target_exe}"'
        else:
            pyw = shutil.which("pythonw") or sys.executable
            cmd_line = f'"{pyw}" -B "{APP_DIR / "widget_app.py"}"'

        # Use WMI Win32_Process.Create so the GUI survives after LLM agent tool shells close
        ps = (
            "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{"
            f"CommandLine = '{cmd_line.replace(chr(39), chr(39)*2)}'; "
            f"CurrentDirectory = '{str(APP_DIR).replace(chr(39), chr(39)*2)}'"
            "}; Write-Output ($r.ProcessId)"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=NO_WINDOW,
            )
            pid_str = (proc.stdout or "").strip()
            if proc.returncode == 0 and pid_str.isdigit():
                return {"launched": True, "pid": int(pid_str), "target": cmd_line}
        except Exception:
            pass

    if sys.platform == "darwin":
        mac_apps = [
            Path("/Applications/EL fair.app"),
            Path.home() / "Applications" / "EL fair.app",
            APP_DIR / "EL fair.app",
        ]
        for app_bundle in mac_apps:
            if app_bundle.is_dir():
                subprocess.Popen(["open", "-a", str(app_bundle)], close_fds=True)
                return {"launched": True, "pid": 0, "target": str(app_bundle)}
        cmd = [sys.executable, "-B", str(APP_DIR / "widget_app.py")]
        p = subprocess.Popen(cmd, cwd=str(APP_DIR), close_fds=True, start_new_session=True)
        return {"launched": True, "pid": p.pid, "target": " ".join(cmd)}

    # Fallback detached Popen
    cmd = [str(target_exe)] if (target_exe and target_exe.is_file()) else [sys.executable, "-B", str(APP_DIR / "widget_app.py")]
    flags = (NO_WINDOW | 0x00000008) if os.name == "nt" else 0
    p = subprocess.Popen(cmd, cwd=str(APP_DIR), close_fds=True, creationflags=flags)
    return {"launched": True, "pid": p.pid, "target": " ".join(cmd)}


def run_sync_now(include_web_vault: bool = True) -> dict:
    from widget_app import WidgetApi

    api = WidgetApi()
    if include_web_vault:
        res = api.sync_all_wallets()
    else:
        res = api.sync_direct()
    merged = dict(res.get("updates") or {})
    return {
        "ok": True,
        "count": len(merged),
        "updatedPlatforms": list(merged.keys()),
        "updates": merged,
    }


def cmd_probe(_args: argparse.Namespace) -> int:
    print(json.dumps(probe_environment(), ensure_ascii=False, indent=2))
    return 0


def cmd_configure(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    existing_owned = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}
    owned_map = {pid: bool(existing_owned.get(pid, False)) for pid in BUILTIN_IDS}
    for k, v in existing_owned.items():
        if k not in owned_map:
            owned_map[k] = bool(v)
    plan_map = cfg.get("planIdxMap") if isinstance(cfg.get("planIdxMap"), dict) else {}
    manual_bal = cfg.get("manualBalances") if isinstance(cfg.get("manualBalances"), dict) else {}
    live_bal = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}
    api_keys = cfg.get("apiKeys") if isinstance(cfg.get("apiKeys"), dict) else {}
    connectors = cfg.get("connectors") if isinstance(cfg.get("connectors"), dict) else {}

    if args.owned:
        raw_owned = [x.strip().lower() for x in args.owned.split(",") if x.strip()]
        if "all" in raw_owned:
            for pid in BUILTIN_IDS:
                owned_map[pid] = True
        elif "none" in raw_owned:
            for pid in BUILTIN_IDS:
                owned_map[pid] = False
        else:
            for pid in BUILTIN_IDS:
                owned_map[pid] = pid in raw_owned
            # Also toggle custom platforms if specified
            for cp in (cfg.get("customPlatforms") or []):
                if isinstance(cp, dict) and cp.get("id"):
                    cp["owned"] = (cp["id"].lower() in raw_owned) or (str(cp.get("name", "")).lower() in raw_owned)

    for pid, p_idx in _parse_kv_pairs(args.plan).items():
        if p_idx.isdigit():
            plan_map[pid] = int(p_idx)

    for pid, b_val in _parse_kv_pairs(args.balance).items():
        try:
            num = _clean_num(float(b_val))
            manual_bal[pid] = num
            cur_entry = live_bal.get(pid) if isinstance(live_bal.get(pid), dict) else {}
            cur_entry.update({"balance": num, "conn": cur_entry.get("conn") or "에이전트 설정", "dday": cur_entry.get("dday") or "직접 설정"})
            live_bal[pid] = cur_entry
            if pid in BUILTIN_IDS:
                owned_map[pid] = True
        except ValueError:
            pass

    for pid, key_val in _parse_kv_pairs(args.api_key).items():
        if key_val:
            api_keys[pid] = key_val

    imported_connectors: list[str] = []
    if args.import_detected:
        servers = scan_local_mcp_servers()
        for pid in KNOWN_ENV_KEYS:
            if not api_keys.get(pid):
                found_key = extract_api_key_from_mcp_or_env(pid, cfg=cfg, servers=servers)
                if found_key:
                    api_keys[pid] = found_key
                    imported_connectors.append(f"apiKey:{pid}")
        for srv in servers:
            pid = srv.get("platformId")
            if pid and srv.get("transport") in ("stdio", "http") and pid not in connectors:
                connectors[pid] = {
                    "type": "mcp",
                    "serverName": srv["serverName"],
                    "label": f"MCP ({srv['source']})",
                }
                imported_connectors.append(f"mcp:{pid}<-{srv['serverName']}")

    if args.only_owned_in_rank is not None:
        cfg["onlyOwnedInRank"] = bool(args.only_owned_in_rank)
    elif "onlyOwnedInRank" not in cfg:
        cfg["onlyOwnedInRank"] = True

    if args.github_repo is not None:
        cfg["githubRepo"] = args.github_repo.strip()

    cfg["ownedMap"] = owned_map
    cfg["planIdxMap"] = plan_map
    cfg["manualBalances"] = manual_bal
    cfg["liveBalances"] = live_bal
    cfg["apiKeys"] = api_keys
    cfg["connectors"] = connectors

    saved_path = save_cfg(cfg)

    sync_result = None
    if args.import_detected or args.sync:
        sync_result = run_sync_now(include_web_vault=True)

    installed_skills = install_agent_skills() if args.install_skill else []
    shortcut_path = create_desktop_shortcut() if args.create_shortcut else None
    launch_info = launch_widget_detached() if args.launch else None

    print(json.dumps({
        "ok": True,
        "configPath": str(saved_path),
        "ownedPlatforms": [k for k, v in owned_map.items() if v],
        "importedConnectors": imported_connectors,
        "syncResult": sync_result,
        "installedSkills": installed_skills,
        "desktopShortcut": shortcut_path,
        "launched": launch_info,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_set_balance(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    pid = args.platform.strip().lower()
    bal = _clean_num(float(args.balance))

    owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}
    if pid in BUILTIN_IDS:
        owned_map[pid] = True
        cfg["ownedMap"] = owned_map

    manual_bal = cfg.get("manualBalances") if isinstance(cfg.get("manualBalances"), dict) else {}
    live_bal = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}

    manual_bal[pid] = bal
    prev = live_bal.get(pid) if isinstance(live_bal.get(pid), dict) else {}
    entry = {
        "balance": bal,
        "conn": args.conn or prev.get("conn") or "MCP·에이전트 실시간",
        "dday": args.dday or prev.get("dday") or f"{dt.datetime.now().strftime('%H:%M')} 갱신",
        "urgent": bool(args.urgent) if args.urgent is not None else bool(prev.get("urgent", False)),
    }
    live_bal[pid] = entry

    for cp in (cfg.get("customPlatforms") or []):
        if isinstance(cp, dict) and (cp.get("id", "").lower() == pid or cp.get("name", "").lower() == pid):
            cp["balance"] = bal
            cp["owned"] = True
            if args.dday:
                cp["dday"] = args.dday
            if args.conn:
                cp["conn"] = args.conn

    cfg["manualBalances"] = manual_bal
    cfg["liveBalances"] = live_bal
    cfg["lastSyncedAt"] = dt.datetime.now().strftime("%H:%M:%S")
    saved_path = save_cfg(cfg)

    print(json.dumps({
        "ok": True,
        "platform": pid,
        "balance": bal,
        "configPath": str(saved_path),
        "liveWidgetHotReload": "within 1.0s",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_deduct(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    pid = args.platform.strip().lower()
    used = float(args.credits)

    live_bal = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}
    manual_bal = cfg.get("manualBalances") if isinstance(cfg.get("manualBalances"), dict) else {}

    cur = None
    if isinstance(live_bal.get(pid), dict) and isinstance(live_bal[pid].get("balance"), (int, float)):
        cur = float(live_bal[pid]["balance"])
    elif isinstance(manual_bal.get(pid), (int, float)):
        cur = float(manual_bal[pid])
    else:
        for cp in (cfg.get("customPlatforms") or []):
            if isinstance(cp, dict) and (cp.get("id", "").lower() == pid or cp.get("name", "").lower() == pid):
                cur = float(cp.get("balance") or 0)
                break

    before = cur if cur is not None else 0.0
    after = _clean_num(max(0.0, before - used))

    ns = argparse.Namespace(
        platform=pid,
        balance=after,
        conn="사용 후 자동반영",
        dday=args.note or f"-{_clean_num(used)} 차감 ({dt.datetime.now().strftime('%H:%M')})",
        urgent=(after <= 0),
    )
    return cmd_set_balance(ns)


def cmd_add_platform(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    customs = cfg.get("customPlatforms") if isinstance(cfg.get("customPlatforms"), list) else []
    custom_models = cfg.get("customModels") if isinstance(cfg.get("customModels"), list) else []
    connectors = cfg.get("connectors") if isinstance(cfg.get("connectors"), dict) else {}
    owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}

    slug = args.id.strip().lower() if args.id else ("custom-" + args.name.strip().lower().replace(" ", "-"))
    pay_cur = (args.currency or "USD").strip().upper()
    paid_raw = max(0.01, float(args.paid_usd))
    paid_usd = (paid_raw / FX_KRW_DEFAULT) if pay_cur == "KRW" else paid_raw
    cred = max(0.01, float(args.credits))
    bal = _clean_num(max(0.0, float(args.balance)))
    r720 = max(0.0001, float(args.rate_720p))
    unit_usd = paid_usd / cred
    unit_sym = "$" if (pay_cur == "USD" and abs(cred - paid_raw) < 1e-6) else (args.unit or "C")

    single_model_id = ""
    if args.new_model_name:
        m_name = args.new_model_name.strip()
        single_model_id = "model-" + "".join(ch if ch.isalnum() else "-" for ch in m_name.lower()).strip("-")
        if not any(isinstance(m, dict) and m.get("id") == single_model_id for m in custom_models):
            custom_models.append({
                "id": single_model_id,
                "name": m_name,
                "short": m_name[:12],
                "fam": "others",
                "famLabel": "사용자 등록 · 기타",
                "maxDur": int(args.new_model_max_dur or 15),
                "res": ["480p", "720p", "1080p"],
                "vref": True,
                "desc": f"{args.name.strip()} 등록 모델",
            })
            cfg["customModels"] = custom_models

    palette = ["#60a5fa", "#2dd4bf", "#f59e0b", "#fb7185", "#4ade80", "#38bdf8", "#facc15"]
    color = palette[len(customs) % len(palette)]
    plan_label = (
        f"등록 정가 (₩{int(round(paid_raw)):,} / {cred:g}{unit_sym})"
        if pay_cur == "KRW"
        else f"등록 정가 (${paid_raw:g} / {cred:g}{unit_sym})"
    )

    entry: dict = {
        "id": slug,
        "name": args.name.strip(),
        "isCustom": True,
        "group": "custom",
        "url": (args.url or "").strip(),
        "color": color,
        "conn": args.conn or "에이전트 연결",
        "payCurrency": pay_cur,
        "paidRaw": paid_raw,
        "paidUsd": paid_usd,
        "grantedCredits": cred,
        "unit": unit_sym,
        "balance": bal,
        "quota": max(bal, cred),
        "dday": "실시간 연결",
        "urgent": False,
        "owned": True,
        "rate720": r720,
        "modelScope": args.model_scope or "all",
        "singleModelId": single_model_id,
        "plans": json.loads(args.plans_json) if args.plans_json else [{"label": plan_label, "usd": unit_usd}],
        "planIdx": 0,
    }
    if args.models_json:
        entry["models"] = json.loads(args.models_json)

    customs = [c for c in customs if not (isinstance(c, dict) and c.get("id") == slug)]
    customs.append(entry)
    cfg["customPlatforms"] = customs
    owned_map[slug] = True
    cfg["ownedMap"] = owned_map

    if args.connector_json:
        conn_obj = json.loads(args.connector_json)
        if isinstance(conn_obj, dict):
            connectors[slug] = conn_obj
            cfg["connectors"] = connectors

    saved_path = save_cfg(cfg)
    print(json.dumps({
        "ok": True,
        "addedPlatform": entry,
        "configPath": str(saved_path),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_remove_platform(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    pid = args.platform.strip().lower()
    owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}
    owned_map[pid] = False
    cfg["ownedMap"] = owned_map

    if args.delete_custom:
        cfg["customPlatforms"] = [
            c for c in (cfg.get("customPlatforms") or [])
            if not (isinstance(c, dict) and str(c.get("id") or "").lower() == pid)
        ]
    else:
        for cp in (cfg.get("customPlatforms") or []):
            if isinstance(cp, dict) and str(cp.get("id") or "").lower() == pid:
                cp["owned"] = False

    saved_path = save_cfg(cfg)
    print(json.dumps({"ok": True, "removedOrHidden": pid, "configPath": str(saved_path)}, ensure_ascii=False, indent=2))
    return 0


def cmd_sync(_args: argparse.Namespace) -> int:
    res = run_sync_now(include_web_vault=True)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_launch(_args: argparse.Namespace) -> int:
    print(json.dumps(launch_widget_detached(), ensure_ascii=False, indent=2))
    return 0


def cmd_install_skill(_args: argparse.Namespace) -> int:
    paths = install_agent_skills()
    print(json.dumps({"ok": True, "installedSkills": paths}, ensure_ascii=False, indent=2))
    return 0


def cmd_cpp_status(_args: argparse.Namespace) -> int:
    cfg = load_cfg()
    print(json.dumps({
        "ok": True,
        "cppMode": bool(cfg.get("cppMode", False)),
        "cppPlatforms": cfg.get("cppPlatforms") if isinstance(cfg.get("cppPlatforms"), dict) else {},
        "cppHomeworks": cfg.get("cppHomeworks") if isinstance(cfg.get("cppHomeworks"), list) else [],
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_cpp_set(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    pid = args.platform.strip().lower()
    cpp_map = cfg.get("cppPlatforms") if isinstance(cfg.get("cppPlatforms"), dict) else {}
    val = not bool(args.off)
    cpp_map[pid] = val
    cfg["cppPlatforms"] = cpp_map
    if val:
        owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}
        if pid in BUILTIN_IDS:
            owned_map[pid] = True
            cfg["ownedMap"] = owned_map
        if args.open_mode:
            cfg["cppMode"] = True
    saved_path = save_cfg(cfg)
    print(json.dumps({
        "ok": True,
        "platform": pid,
        "cpp": val,
        "cppMode": bool(cfg.get("cppMode", False)),
        "configPath": str(saved_path),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_cpp_add(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    pid = (args.platform or "general").strip().lower() or "general"
    title = (args.title or "").strip()
    if not title:
        print(json.dumps({"ok": False, "error": "empty-title"}, ensure_ascii=False))
        return 1
    due = (args.due or "").strip()
    hws = cfg.get("cppHomeworks") if isinstance(cfg.get("cppHomeworks"), list) else []
    item = {
        "id": f"hw_{int(time.time() * 1000)}_{len(hws) + 1}",
        "platformId": pid,
        "title": title,
        "due": due,
        "done": False,
        "source": "llm",
        "createdAt": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    hws.insert(0, item)
    cfg["cppHomeworks"] = hws
    if pid != "general":
        cpp_map = cfg.get("cppPlatforms") if isinstance(cfg.get("cppPlatforms"), dict) else {}
        cpp_map[pid] = True
        cfg["cppPlatforms"] = cpp_map
        owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}
        if pid in BUILTIN_IDS:
            owned_map[pid] = True
            cfg["ownedMap"] = owned_map
    if args.open_mode:
        cfg["cppMode"] = True
    saved_path = save_cfg(cfg)
    print(json.dumps({
        "ok": True,
        "added": item,
        "totalHomeworks": len(hws),
        "configPath": str(saved_path),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_cpp_done(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    hws = cfg.get("cppHomeworks") if isinstance(cfg.get("cppHomeworks"), list) else []
    target = args.homework_id.strip()
    found = None
    for h in hws:
        if isinstance(h, dict) and (str(h.get("id") or "") == target or target in str(h.get("title") or "")):
            h["done"] = not bool(args.undone)
            found = h
            break
    if not found:
        print(json.dumps({"ok": False, "error": f"homework-not-found:{target}"}, ensure_ascii=False))
        return 1
    cfg["cppHomeworks"] = hws
    saved_path = save_cfg(cfg)
    print(json.dumps({"ok": True, "updated": found, "configPath": str(saved_path)}, ensure_ascii=False, indent=2))
    return 0


def cmd_cpp_remove(args: argparse.Namespace) -> int:
    cfg = load_cfg()
    hws = cfg.get("cppHomeworks") if isinstance(cfg.get("cppHomeworks"), list) else []
    target = args.homework_id.strip()
    before = len(hws)
    new_hws = [h for h in hws if not (isinstance(h, dict) and str(h.get("id") or "") == target)]
    if len(new_hws) == before:
        print(json.dumps({"ok": False, "error": f"homework-not-found:{target}"}, ensure_ascii=False))
        return 1
    cfg["cppHomeworks"] = new_hws
    saved_path = save_cfg(cfg)
    print(json.dumps({"ok": True, "removedId": target, "remaining": len(new_hws), "configPath": str(saved_path)}, ensure_ascii=False, indent=2))
    return 0


def cmd_sync_pricing(_args: argparse.Namespace) -> int:
    from widget_app import WidgetApi, PRICING_CACHE_PATH
    cfg = load_cfg()
    res = WidgetApi().sync_live_pricing(force=True)
    remote = res.get("pricing")
    if not remote:
        print(json.dumps({"ok": False, "error": "remote-pricing-fetch-failed"}, ensure_ascii=False))
        return 1
    save_cfg(cfg)  # Bump externalRevision so live widget hot-reloads immediately
    print(json.dumps({
        "ok": True,
        "changed": bool(res.get("changed")),
        "version": remote.get("version"),
        "zcreRateCardVersion": remote.get("zcreRateCardVersion"),
        "updatedAt": remote.get("updatedAt"),
        "platformsCount": len(remote.get("platforms") or {}),
        "cachePath": str(PRICING_CACHE_PATH),
    }, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="EL fair — Agent Auto-Installer & Live Credit Bridge")
    sub = p.add_subparsers(dest="subcmd", required=True)

    sub.add_parser("probe", help="Detect local CLIs, API keys, and MCP servers across Carbon/Neon/Claude/Codex")

    c = sub.add_parser("configure", help="Configure owned platforms, plans, connectors, skills, shortcut, and launch")
    c.add_argument("--owned", help="Comma-separated owned platform IDs (e.g. zcre,dreamina,xbrush or 'all')")
    c.add_argument("--plan", help="Comma-separated platform=planIdx pairs (e.g. zcre=0,higgsfield=2)")
    c.add_argument("--balance", help="Comma-separated platform=credits pairs (e.g. zcre=3000,dropshot=15000)")
    c.add_argument("--api-key", help="Comma-separated platform=KEY pairs (e.g. xbrush=xb_...)")
    c.add_argument("--import-detected", action="store_true", help="Wire all detected local API/CLI/MCP connectors")
    c.add_argument("--sync", action="store_true", help="Run immediate sync after configuring")
    c.add_argument("--only-owned-in-rank", dest="only_owned_in_rank", action="store_true", default=None)
    c.add_argument("--all-in-rank", dest="only_owned_in_rank", action="store_false")
    c.add_argument("--github-repo", help="Optional GitHub owner/repo for GitHub Releases auto-update")
    c.add_argument("--install-skill", action="store_true", help="Install post-generation sync skill for Claude & Agents")
    c.add_argument("--create-shortcut", action="store_true", help="Create 'EL fair.lnk' on Desktop")
    c.add_argument("--launch", action="store_true", help="Launch EL fair desktop widget immediately")

    sb = sub.add_parser("set-balance", help="Push an exact credit balance to the live widget")
    sb.add_argument("platform", help="Platform ID (e.g. zcre, gentri, dreamina, xbrush, newtake, custom-...)")
    sb.add_argument("balance", type=float, help="Current credit/point balance")
    sb.add_argument("--conn", default="", help="Connection label (e.g. 'Gentri MCP', 'API 실시간')")
    sb.add_argument("--dday", default="", help="Expiry or note badge text")
    sb.add_argument("--urgent", action="store_true", default=None, help="Highlight expiry badge in amber")

    dd = sub.add_parser("deduct", help="Subtract spent credits after a generation so the widget updates immediately")
    dd.add_argument("platform", help="Platform ID")
    dd.add_argument("credits", type=float, help="Credits spent")
    dd.add_argument("--note", default="", help="Optional badge note")

    ap = sub.add_parser("add-platform", help="Register ANY custom platform and optional custom model/connector")
    ap.add_argument("--id", default="", help="Custom platform slug")
    ap.add_argument("--name", required=True, help="Display name")
    ap.add_argument("--url", default="", help="Studio/dashboard URL (enables Web open & 1-time WebView2 login)")
    ap.add_argument("--currency", default="USD", choices=["USD", "KRW"], help="Billing currency (USD or KRW)")
    ap.add_argument("--paid-usd", type=float, required=True, help="Regular monthly/pack price (in USD, or KRW if --currency KRW)")
    ap.add_argument("--credits", type=float, required=True, help="Credits granted for that price")
    ap.add_argument("--balance", type=float, default=0.0, help="Current balance")
    ap.add_argument("--rate-720p", type=float, default=10.0, help="Credits deducted per second at 720p")
    ap.add_argument("--model-scope", default="all", help="Model family scope (all, seedance, kling, wan, featured, others)")
    ap.add_argument("--models-json", default="", help="Optional exact per-model rate table JSON")
    ap.add_argument("--plans-json", default="", help="Optional list of plan objects JSON [{label, usd}]")
    ap.add_argument("--new-model-name", default="", help="Optional exclusive model name to add to MODEL_CATALOG")
    ap.add_argument("--new-model-max-dur", type=int, default=15, help="Max duration in seconds for --new-model-name")
    ap.add_argument("--unit", default="", help="Unit symbol (C, P, $)")
    ap.add_argument("--conn", default="에이전트 연결", help="Connection type label")
    ap.add_argument("--connector-json", default="", help="Optional declarative REST/CLI/MCP connector JSON")

    rp = sub.add_parser("remove-platform", help="Hide or delete an unjoined platform so it never appears in the widget")
    rp.add_argument("platform", help="Platform ID to hide/remove")
    rp.add_argument("--delete-custom", action="store_true", help="Permanently delete if custom platform")

    sub.add_parser("sync", help="Trigger immediate balance sync across configured API/CLI/MCP/WebView2 vault sessions")
    sub.add_parser("sync-pricing", help="Fetch latest remote pricing.json and hot-reload the running widget without restart")

    sub.add_parser("install-skill", help="Install post-generation sync skill into ~/.agents/skills and ~/.claude/skills")
    sub.add_parser("launch", help="Launch EL fair desktop widget detached")

    sub.add_parser("cpp-status", help="Show current CPP mode, CPP-checked platforms, and CPP homework checklist")

    cs = sub.add_parser("cpp-set", help="Check or uncheck CPP status for a platform")
    cs.add_argument("platform", help="Platform ID (e.g. zcre, gentri, dropshot, dreamina, higgsfield)")
    cs.add_argument("--off", action="store_true", help="Uncheck CPP for this platform")
    cs.add_argument("--open", dest="open_mode", action="store_true", help="Also open CPP mode in the live widget")

    ca = sub.add_parser("cpp-add", help="Add a CPP homework item to the live EL fair CPP side checklist")
    ca.add_argument("--platform", default="general", help="Platform ID (e.g. zcre, gentri, dropshot, or 'general')")
    ca.add_argument("--title", required=True, help="Homework description")
    ca.add_argument("--due", default="", help="Optional due date or schedule (e.g. '12/28', '매주 금')")
    ca.add_argument("--open", dest="open_mode", action="store_true", help="Also open CPP mode in the live widget")

    cd = sub.add_parser("cpp-done", help="Mark a CPP homework item done (or --undone)")
    cd.add_argument("homework_id", help="Homework ID (or substring of title)")
    cd.add_argument("--undone", action="store_true", help="Uncheck done state")

    cr = sub.add_parser("cpp-remove", help="Remove a CPP homework item by ID")
    cr.add_argument("homework_id", help="Homework ID to remove")
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    dispatch = {
        "probe": cmd_probe,
        "configure": cmd_configure,
        "set-balance": cmd_set_balance,
        "deduct": cmd_deduct,
        "add-platform": cmd_add_platform,
        "remove-platform": cmd_remove_platform,
        "sync": cmd_sync,
        "sync-pricing": cmd_sync_pricing,
        "install-skill": cmd_install_skill,
        "launch": cmd_launch,
        "cpp-status": cmd_cpp_status,
        "cpp-set": cmd_cpp_set,
        "cpp-add": cmd_cpp_add,
        "cpp-done": cmd_cpp_done,
        "cpp-remove": cmd_cpp_remove,
    }
    return dispatch[args.subcmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
