"""EL fair — Open-Source Edition (Free / No Commercial Sale).

- 9:16 Windows 11 DirectComposition translucent glass desktop widget (100% opaque typography)
- Universal API / CLI / MCP / Built-in WebView2 balance bridge for Carbon, Neon, Claude Code, and Codex
- Zero external browser dependency: standalone 1-time WebView2 login + silent background keep-alive
- Live 1.0s config hot-reload + 180s silent background balance auto-sync
- GitHub Releases & Google Drive filename-change auto-updater
"""
from __future__ import annotations

import ctypes
import datetime as dt
from email.message import Message
import html
import http.cookiejar
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
import zipfile

from mcp_bridge import (
    DIRECT_REST_SPECS,
    extract_api_key_from_mcp_or_env,
    get_config_dir,
    query_mcp_balance_for_platform,
    resolve_dreamina_bin,
    run_declarative_connector,
    scan_local_mcp_servers,
)
from session_vault import (
    PLATFORM_COOKIE_ORIGINS,
    PLATFORM_LOGIN_URLS,
    build_cookie_jar,
    export_cookie_jar,
    load_vault,
    parse_intercepted_api_payload,
    save_vault,
    sync_web_wallets_native,
)
from zcre_live_pricing import discover_live_xbrush_pricing, discover_live_zcre_pricing, sort_res_list

sys.dont_write_bytecode = True

IS_FROZEN = bool(getattr(sys, "frozen", False))
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
EXE_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent
LOCAL_DATA_DIR = get_config_dir()

UI_HTML = BUNDLE_DIR / "widget_ui.html"
ICON_PATH = BUNDLE_DIR / "widget_icon.ico"
CONFIG_PATH = LOCAL_DATA_DIR / "1_widget_config.json"
SEED_CONFIG_PATH = EXE_DIR / "1_widget_config.json"
VAULT_PATH = LOCAL_DATA_DIR / "session_vault.bin"
BUNDLED_PRICING_PATH = BUNDLE_DIR / "pricing.json"
PRICING_CACHE_PATH = LOCAL_DATA_DIR / "pricing_cache.json"

WEBVIEW2_DATA_DIR = LOCAL_DATA_DIR / "WV2_Cache"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0

TARGET_W = 414
TARGET_H = 736

KST_JST = dt.timezone(dt.timedelta(hours=9))

PLATFORM_DISPLAY_NAMES: dict[str, str] = {
    "zcre": "지크 (ZCRE)",
    "gentri": "젠트리 (Gentri)",
    "dropshot": "드롭샷 (Dropshot)",
    "morphic": "Morphic",
    "dreamina": "드리미나 (Dreamina)",
    "xbrush": "xbrush",
    "higgsfield": "힉스필드 (Higgsfield)",
    "newtake": "뉴테이크 (Newtake)",
    "pollo": "Pollo AI",
    "freepik": "Freepik AI",
    "krea": "Krea AI",
    "seaart": "SeaArt AI",
    "fal": "fal.ai",
    "replicate": "Replicate",
    "wavespeed": "WaveSpeed AI",
    "together": "Together AI",
    "siliconflow": "SiliconFlow",
    "runway": "Runway (공식)",
    "kling": "Kling AI (공식)",
    "luma": "Luma Dream Machine",
    "hailuo": "Hailuo MiniMax",
    "pixverse": "PixVerse (공식)",
    "pika": "Pika (공식)",
    "vidu": "Vidu (공식)",
    "sora": "Sora (OpenAI)",
    "veo": "Google Flow (Veo)",
    "hedra": "Hedra",
}

# 배포 기준 파일명 (GitHub Releases / 구글 드라이브 / 홈페이지 링크 파일명이 달라지면 업데이트 창 표시)
BUILD_RELEASE_FILENAME = "EL_fair_v1.2_macOS.dmg" if sys.platform == "darwin" else "EL_fair_v1.2.exe"
DEFAULT_GITHUB_REPO = os.environ.get("EL_FAIR_GITHUB_REPO", "isoinisoi/elworks-program").strip()
DEFAULT_PRICING_URL = os.environ.get(
    "EL_FAIR_PRICING_URL",
    f"https://raw.githubusercontent.com/{DEFAULT_GITHUB_REPO}/main/el-fair/pricing.json",
).strip()
HOMEPAGE_DOWNLOAD_URLS = (
    "https://elworksgroup.com/downloads/",
    "https://elworkswebsite.web.app/downloads/",
)
PRODUCT_SECTION_ID = "el-fair"
PRODUCT_SECTION_IDS = ("el-fair", "el-credit-widget")
UPDATE_CHECK_INTERVAL_SEC = 21600  # 6시간 주기 백그라운드 체크
PRICING_SYNC_INTERVAL_SEC = 1800   # 30분 주기 백그라운드 단가표(pricing.json) 무음 동기화
AUTO_SYNC_INTERVAL_SEC = 180       # 3분 주기 백그라운드 API/CLI/MCP 자동 잔액 갱신


def _wait_for_pid_exit(pid: int, timeout: float = 15.0) -> None:
    if os.name != "nt" or pid <= 0:
        return
    try:
        SYNCHRONIZE = 0x00100000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not handle:
            return
        try:
            kernel32.WaitForSingleObject(handle, int(timeout * 1000))
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass


def _now_hms() -> str:
    return dt.datetime.now(KST_JST).strftime("%H:%M:%S")


def _parse_iso_to_jst_date(iso_str: str) -> dt.date | None:
    if not iso_str or not isinstance(iso_str, str):
        return None
    s = iso_str.strip()
    try:
        if len(s) == 10 and s[4] == "-" and s[7] == "-":
            return dt.date.fromisoformat(s)
        cleaned = s.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=KST_JST)
        return parsed.astimezone(KST_JST).date()
    except Exception:
        return None


def _days_until(iso_str: str) -> int | None:
    exp_date = _parse_iso_to_jst_date(iso_str)
    if exp_date is None:
        return None
    today = dt.datetime.now(KST_JST).date()
    return (exp_date - today).days


def _fmt_num_clean(val: float) -> int | float:
    f = float(val)
    return int(round(f)) if abs(f - round(f)) < 1e-6 else round(f, 1)


def _http_json(url: str, headers: dict[str, str] | None = None, timeout: float = 8.0):
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "EL-fair/1.0",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)


def _read_xbrush_key(cfg: dict, servers: list[dict] | None = None) -> str:
    return extract_api_key_from_mcp_or_env("xbrush", cfg=cfg, servers=servers)


def load_saved_config() -> dict:
    target = CONFIG_PATH
    if not target.is_file() and SEED_CONFIG_PATH.is_file() and SEED_CONFIG_PATH.resolve() != target.resolve():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(SEED_CONFIG_PATH, target)
        except Exception:
            pass
    if not target.is_file():
        return {}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_config_file(data: dict) -> bool:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_PATH.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(str(tmp), str(CONFIG_PATH))
        return True
    except Exception:
        return False


def _pricing_version_sort_key(item: dict) -> tuple[str, int, str]:
    ver = str(item.get("version") or "")
    base_ver = ver.split("+", 1)[0]
    has_live = 1 if "+" in ver else 0
    return (base_ver, has_live, ver)


def write_pricing_cache(payload: dict) -> None:
    PRICING_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PRICING_CACHE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(PRICING_CACHE_PATH))


def _refresh_dday_badge_str(dday: str) -> str:
    """Dynamically recalculates 'M/D (리셋|만료|지급)(D-N)' against today's real KST/JST date."""
    s = str(dday or "").strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})\s*(리셋|만료|지급)\s*\(D-\d+\)$", s)
    if not m:
        return s
    mon, day, kind = int(m.group(1)), int(m.group(2)), m.group(3)
    today = dt.datetime.now(KST_JST).date()
    for yr in (today.year, today.year + 1):
        try:
            cand = dt.date(yr, mon, day)
        except ValueError:
            return s
        diff = (cand - today).days
        if diff >= -15:
            return f"{mon}/{day} {kind}(D-{max(0, diff)})"
    return s


def _detect_active_direct_platforms(cfg: dict) -> set[str]:
    """Returns platform IDs that genuinely have an active local CLI/REST/MCP direct bridge right now."""
    active: set[str] = set()
    if _resolve_dreamina_bin():
        active.add("dreamina")
    servers = scan_local_mcp_servers()
    if _read_xbrush_key(cfg, servers=servers):
        active.add("xbrush")
    for rest_pid in DIRECT_REST_SPECS:
        if extract_api_key_from_mcp_or_env(rest_pid, cfg=cfg, servers=servers):
            active.add(rest_pid)
    connectors = cfg.get("connectors") if isinstance(cfg.get("connectors"), dict) else {}
    for c_pid, c_spec in connectors.items():
        if isinstance(c_spec, dict) and c_spec.get("type") in ("rest", "cli", "mcp"):
            active.add(str(c_pid))
    for srv in servers:
        pid = srv.get("platformId")
        tr = srv.get("transport")
        if not pid or pid in active or tr not in ("stdio", "http"):
            continue
        cmd = str(srv.get("command") or "").lower()
        args = [str(a).lower() for a in (srv.get("args") or [])]
        if "mcp-remote" in cmd or any("mcp-remote" in a for a in args):
            continue
        if tr == "http" and not (srv.get("headers") or srv.get("env")):
            continue
        active.add(pid)
    return active


def _overlay_cached_live_zcre(remote: dict, prev: dict | None) -> dict:
    """Preserves live-discovered ZCRE & xBrush rates/resolutions from local cache when merging remote pricing.json."""
    if not isinstance(prev, dict) or not isinstance(remote, dict):
        return remote
    prev_rc = prev.get("zcreRateCardVersion")
    rem_rc = remote.get("zcreRateCardVersion")
    prev_cat = {str(m["id"]): m for m in (prev.get("modelCatalog") or []) if isinstance(m, dict) and m.get("id")}
    rem_cat_list = remote.setdefault("modelCatalog", [])
    rem_cat_ids = {str(m["id"]) for m in rem_cat_list if isinstance(m, dict) and m.get("id")}

    for m in rem_cat_list:
        if isinstance(m, dict) and m.get("id") in prev_cat:
            merged_res = sort_res_list(set(m.get("res") or []) | set(prev_cat[m["id"]].get("res") or []))
            if merged_res:
                m["res"] = merged_res
    for cid, pm in prev_cat.items():
        if cid not in rem_cat_ids:
            rem_cat_list.append(pm)

    if isinstance(prev_rc, int) and (not isinstance(rem_rc, int) or prev_rc >= rem_rc):
        remote["zcreRateCardVersion"] = prev_rc
        if prev.get("zcreEnabledSig"):
            remote["zcreEnabledSig"] = prev["zcreEnabledSig"]
        prev_zm = ((prev.get("platforms") or {}).get("zcre") or {}).get("models")
        if isinstance(prev_zm, dict) and prev_zm:
            remote.setdefault("platforms", {}).setdefault("zcre", {})["models"] = prev_zm

    if prev.get("xbrushModelsSig") and not remote.get("xbrushModelsSig"):
        remote["xbrushModelsSig"] = prev["xbrushModelsSig"]
        prev_xb = ((prev.get("platforms") or {}).get("xbrush") or {}).get("models")
        if isinstance(prev_xb, dict) and prev_xb:
            remote.setdefault("platforms", {}).setdefault("xbrush", {})["models"] = prev_xb
    return remote


def load_cached_or_bundled_pricing() -> dict | None:
    """로컬 캐시된 최신 원격 단가표(pricing_cache.json) 또는 내장 pricing.json 중 최신본을 반환합니다."""
    candidates: list[dict] = []
    for p in (PRICING_CACHE_PATH, EXE_DIR / "pricing.json", BUNDLED_PRICING_PATH):
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict) and isinstance(d.get("platforms"), dict):
                candidates.append(d)
        except Exception:
            pass
    if not candidates:
        return None
    candidates.sort(key=_pricing_version_sort_key, reverse=True)
    return candidates[0]


def fetch_and_cache_remote_pricing(cfg: dict | None = None, timeout: float = 8.0) -> tuple[bool, dict | None]:
    """GitHub Raw(또는 설정된 pricingUrl)에서 최신 pricing.json을 무음 조회해 캐시하고 변경 여부를 반환합니다."""
    url = str(
        os.environ.get("EL_FAIR_PRICING_URL")
        or ((cfg or {}).get("pricingUrl") or "")
        or DEFAULT_PRICING_URL
    ).strip()
    if not url.startswith(("https://", "http://")):
        return False, None
    try:
        sep = "&" if "?" in url else "?"
        req = urllib.request.Request(
            f"{url}{sep}_t={int(time.time() // 60)}",
            headers={"User-Agent": "EL-fair-PricingSync/1.2", "Cache-Control": "no-cache"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_text = resp.read(2_097_152).decode("utf-8", errors="replace")
        remote = json.loads(raw_text)
        if not isinstance(remote, dict) or not isinstance(remote.get("platforms"), dict):
            return False, None

        prev = load_cached_or_bundled_pricing()
        prev_ver = str((prev or {}).get("version") or "")
        remote = _overlay_cached_live_zcre(remote, prev)
        new_ver = str(remote.get("version") or "")

        write_pricing_cache(remote)

        changed = bool(new_ver and new_ver != prev_ver) or (prev is None)
        return changed, remote
    except Exception:
        return False, None


def _resolve_dreamina_bin() -> str:
    return resolve_dreamina_bin() or ""


def sync_dreamina_cli() -> dict | None:
    try:
        dreamina_bin = _resolve_dreamina_bin()
        proc = subprocess.run(
            [dreamina_bin, "auth", "account"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=12,
            creationflags=NO_WINDOW,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        payload = json.loads(proc.stdout)
        if not payload.get("ok"):
            return None
        d = payload.get("data") or {}
        avail = float(d.get("availableCredits") or (d.get("credits") or {}).get("available") or 0)
        details = (d.get("credits") or {}).get("details") or []
        urgent = False
        dday_text = "CLI 실시간"
        valid_lots: list[tuple[int, float]] = []
        for lot in details:
            amt = float(lot.get("available") or 0)
            exp = lot.get("expiresAt") or ""
            days = _days_until(exp)
            if amt > 0 and days is not None:
                valid_lots.append((days, amt))
        if valid_lots:
            valid_lots.sort(key=lambda x: x[0])
            nearest_days, nearest_amt = valid_lots[0]
            if nearest_days <= 0:
                urgent = True
                if len(valid_lots) > 1:
                    d2, _ = valid_lots[1]
                    dday_text = f"오늘 {int(nearest_amt)}C·D-{max(0, d2)}"
                else:
                    dday_text = "오늘 소멸"
            elif nearest_days <= 10:
                urgent = True
                dday_text = f"D-{nearest_days} 소멸"
            else:
                dday_text = f"D-{nearest_days} 만료"
        return {
            "balance": _fmt_num_clean(avail),
            "dday": dday_text,
            "urgent": urgent,
            "vipLevel": d.get("vipLevel") or "ultra",
            "conn": "CLI 실시간",
        }
    except Exception:
        return None


def sync_xbrush_api(cfg: dict) -> dict | None:
    key = _read_xbrush_key(cfg)
    if not key:
        return None
    try:
        bal_data = _http_json(
            "https://api.xbrush.ai/v1/balance",
            headers={"X-API-Key": key},
            timeout=8.0,
        )
        val = None
        if isinstance(bal_data, dict):
            for field in ("balance", "points", "availablePoints", "available", "teamPoints"):
                if isinstance(bal_data.get(field), (int, float)):
                    val = float(bal_data[field])
                    break
                if isinstance(bal_data.get("data"), dict) and isinstance(bal_data["data"].get(field), (int, float)):
                    val = float(bal_data["data"][field])
                    break
        if val is not None:
            return {
                "balance": _fmt_num_clean(val),
                "dday": "API 실시간",
                "urgent": val < 100.0,
                "conn": "API 실시간",
            }
    except Exception:
        pass
    return None


def _format_browser_wallet_entry(pid: str, pval: dict) -> dict | None:
    if not isinstance(pval, dict) or "balance" not in pval:
        return None
    try:
        bal = _fmt_num_clean(float(pval["balance"]))
    except Exception:
        return None

    entry: dict = {
        "balance": bal,
        "conn": "세션 실시간",
    }

    if pid == "zcre":
        grant_iso = pval.get("nextGrantAt")
        d = _parse_iso_to_jst_date(grant_iso) if grant_iso else None
        days = _days_until(grant_iso) if grant_iso else None
        if d is not None and days is not None:
            entry["dday"] = f"{d.month}/{d.day} 지급(D-{max(0, days)})"
        entry["urgent"] = float(bal) < 1000.0

    elif pid == "gentri":
        entry["dday"] = "매월소멸·충전불가"
        entry["urgent"] = float(bal) < 1000.0

    elif pid == "dropshot":
        sub_iso = pval.get("subResetAt")
        promo = pval.get("nearestPromo") if isinstance(pval.get("nearestPromo"), dict) else None
        p_days = _days_until(promo.get("expStr")) if promo else None
        p_amt = int(round(float(promo.get("amount") or 0))) if promo else 0
        s_date = _parse_iso_to_jst_date(sub_iso) if sub_iso else None
        s_days = _days_until(sub_iso) if sub_iso else None

        if promo and p_days is not None and p_days <= 7 and p_amt > 0:
            if s_date is not None:
                entry["dday"] = (
                    f"오늘{p_amt}C·{s_date.month}/{s_date.day}리셋"
                    if p_days <= 0
                    else f"D-{p_days} {p_amt}C·{s_date.month}/{s_date.day}"
                )
            else:
                entry["dday"] = f"오늘 {p_amt}C 소멸" if p_days <= 0 else f"D-{p_days} {p_amt}C소멸"
            entry["urgent"] = p_days <= 3 or float(bal) < 2000.0
        elif s_date is not None and s_days is not None:
            entry["dday"] = f"{s_date.month}/{s_date.day} 리셋(D-{max(0, s_days)})"
            entry["urgent"] = float(bal) < 2000.0
        else:
            entry["urgent"] = float(bal) < 2000.0

    elif pid == "morphic":
        exp_iso = pval.get("expiresAt")
        e_date = _parse_iso_to_jst_date(exp_iso) if exp_iso else None
        e_days = _days_until(exp_iso) if exp_iso else None
        if e_date is not None and e_days is not None:
            entry["dday"] = f"{e_date.month}/{e_date.day} 만료(D-{max(0, e_days)})"
            entry["urgent"] = e_days <= 7 or float(bal) < 500.0
        else:
            entry["urgent"] = float(bal) < 500.0

    elif pid == "higgsfield":
        end_iso = pval.get("periodEnd")
        e_date = _parse_iso_to_jst_date(end_iso) if end_iso else None
        e_days = _days_until(end_iso) if end_iso else None
        plan_type = str(pval.get("planType") or "").strip()
        if plan_type:
            entry["conn"] = f"{plan_type.capitalize()} · 실시간"
        if e_date is not None and e_days is not None:
            entry["dday"] = f"{e_date.month}/{e_date.day} 리셋(D-{max(0, e_days)})"
        entry["urgent"] = float(bal) < 50.0

    elif pid == "newtake":
        tier_desc = str(pval.get("tierDesc") or "").strip()
        if pval.get("effective") and tier_desc:
            entry["conn"] = f"{tier_desc} · 실시간"
        lots = pval.get("lots") if isinstance(pval.get("lots"), list) else []
        parsed_lots: list[tuple[int, dt.date, float, str]] = []
        for lt in lots:
            amt = float(lt.get("balance") or 0)
            exp_s = lt.get("expireDate") or ""
            ld = _parse_iso_to_jst_date(exp_s)
            ldays = _days_until(exp_s)
            if amt > 0 and ld is not None and ldays is not None:
                parsed_lots.append((ldays, ld, amt, str(lt.get("category") or "")))
        parsed_lots.sort(key=lambda x: x[0])
        if parsed_lots:
            d0, _, amt0, _ = parsed_lots[0]
            if d0 <= 0 and len(parsed_lots) > 1:
                _, date1, _, _ = parsed_lots[-1]
                entry["dday"] = f"오늘{int(amt0)}C·{date1.month}/{date1.day}만료"
                entry["urgent"] = True
            elif d0 <= 0:
                entry["dday"] = "오늘 소멸"
                entry["urgent"] = True
            elif d0 <= 7 and len(parsed_lots) > 1:
                _, date1, _, _ = parsed_lots[-1]
                entry["dday"] = f"D-{d0} {int(amt0)}C·{date1.month}/{date1.day}"
                entry["urgent"] = True
            else:
                _, date_main, _, _ = parsed_lots[-1]
                d_main = (date_main - dt.datetime.now(KST_JST).date()).days
                entry["dday"] = f"{date_main.month}/{date_main.day} 만료(D-{max(0, d_main)})"
                entry["urgent"] = d_main <= 7 or float(bal) < 500.0
        else:
            end_s = pval.get("endTime")
            ed = _parse_iso_to_jst_date(end_s) if end_s else None
            edays = _days_until(end_s) if end_s else None
            if ed is not None and edays is not None:
                entry["dday"] = f"{ed.month}/{ed.day} 만료(D-{max(0, edays)})"
                entry["urgent"] = edays <= 7 or float(bal) < 500.0
            else:
                entry["urgent"] = float(bal) < 500.0

    return entry


# ==============================================================================
# SILENT GOOGLE DRIVE + HOMEPAGE FILENAME-CHANGE AUTO-UPDATER
# ==============================================================================

def _parse_cd_filename(cd_header: str) -> str | None:
    if not cd_header:
        return None
    m_star = re.search(r"filename\*\s*=\s*([^;\r\n]+)", cd_header, re.I)
    if m_star:
        val = m_star.group(1).strip().strip('"')
        if "''" in val:
            enc, _, encoded = val.partition("''")
            try:
                return urllib.parse.unquote(encoded, encoding=enc or "utf-8").strip()
            except Exception:
                return urllib.parse.unquote(encoded).strip()
    msg = Message()
    msg["Content-Disposition"] = cd_header
    fn = msg.get_filename()
    return fn.strip() if fn else None


def _extract_drive_target(url: str) -> tuple[str, str] | None:
    m_file = re.search(r"/file/d/([A-Za-z0-9_-]{10,100})", url)
    if m_file:
        return ("file", m_file.group(1))
    m_folder = re.search(r"/drive/(?:u/\d+/)?folders/([A-Za-z0-9_-]{10,100})", url)
    if m_folder:
        return ("folder", m_folder.group(1))
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    if qs.get("id"):
        return ("file", qs["id"][0])
    if parsed.scheme in ("http", "https") and parsed.path.lower().endswith((".exe", ".zip")):
        return ("direct", url)
    return None


def resolve_direct_url_meta(direct_url: str, timeout: float = 8.0) -> dict:
    req = urllib.request.Request(direct_url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        fn = _parse_cd_filename(resp.headers.get("Content-Disposition", ""))
        if not fn:
            fn = urllib.parse.unquote(Path(urllib.parse.urlparse(resp.geturl()).path).name)
        cl = resp.headers.get("Content-Length", "")
        if not fn:
            raise ValueError("Direct URL missing filename")
        return {
            "fileId": "",
            "fileName": fn,
            "bytes": int(cl) if cl.isdigit() else None,
            "downloadUrl": direct_url,
        }


def resolve_drive_file_meta(file_id: str, timeout: float = 8.0) -> dict:
    dl_url = f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
    try:
        req = urllib.request.Request(dl_url, headers={"User-Agent": "Mozilla/5.0"}, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            fn = _parse_cd_filename(resp.headers.get("Content-Disposition", ""))
            cl = resp.headers.get("Content-Length", "")
            if fn:
                return {
                    "fileId": file_id,
                    "fileName": fn,
                    "bytes": int(cl) if cl.isdigit() else None,
                    "downloadUrl": dl_url,
                }
    except Exception:
        pass

    view_url = f"https://drive.google.com/file/d/{file_id}/view"
    req = urllib.request.Request(view_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        page = resp.read(196_608).decode("utf-8", "replace")
    for pat in (
        r'<meta\s+property=["\']og:title["\']\s+content=["\']([^"\']+)["\']',
        r'<meta\s+itemprop=["\']name["\']\s+content=["\']([^"\']+)["\']',
    ):
        m = re.search(pat, page)
        if m:
            return {
                "fileId": file_id,
                "fileName": html.unescape(m.group(1)).strip(),
                "bytes": None,
                "downloadUrl": dl_url,
            }
    raise ValueError(f"Unable to resolve Google Drive filename for {file_id}")


def resolve_drive_folder_latest(folder_id: str, timeout: float = 8.0) -> dict:
    embed_url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    req = urllib.request.Request(embed_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        page = resp.read(262_144).decode("utf-8", "replace")
    entries = re.findall(
        r'href=["\']https://drive\.google\.com/file/d/([A-Za-z0-9_-]{10,100})/[^"\']*["\'][^>]*>.*?'
        r'class=["\']flip-entry-title["\'][^>]*>([^<]+)</div>',
        page,
        re.S | re.I,
    )
    win_entries = [
        (fid, html.unescape(title).strip())
        for fid, title in entries
        if html.unescape(title).strip().lower().endswith((".exe", ".zip"))
        and "mac" not in title.lower()
    ]
    if not win_entries:
        raise LookupError(f"No Windows .exe/.zip found in folder {folder_id}")
    win_entries.sort(key=lambda item: item[1])
    best_fid, _ = win_entries[-1]
    return resolve_drive_file_meta(best_fid, timeout=timeout)


def _resolve_target_meta(target: tuple[str, str]) -> dict:
    kind, val = target
    if kind == "file":
        return resolve_drive_file_meta(val)
    if kind == "folder":
        return resolve_drive_folder_latest(val)
    return resolve_direct_url_meta(val)


def resolve_github_release_latest(repo: str, timeout: float = 8.0) -> dict | None:
    """GitHub Releases (owner/repo) 최신 릴리즈의 OS별 에셋(.dmg on macOS / .exe·.zip on Windows) 파일명을 조회합니다."""
    clean_repo = (repo or "").strip().strip("/")
    if "/" not in clean_repo:
        return None
    api_url = f"https://api.github.com/repos/{clean_repo}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "EL-fair-Updater/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        rel = json.loads(resp.read().decode("utf-8", "replace"))
    assets = rel.get("assets") if isinstance(rel, dict) else []
    if not isinstance(assets, list):
        return None
    is_mac = sys.platform == "darwin"
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        low = name.lower()
        dl_url = str(asset.get("browser_download_url") or "").strip()
        if not dl_url:
            continue
        if is_mac:
            matched = low.endswith(".dmg") or (low.endswith(".zip") and "mac" in low)
        else:
            matched = low.endswith((".exe", ".zip")) and "mac" not in low
        if matched:
            return {
                "fileId": "",
                "fileName": name,
                "bytes": int(asset["size"]) if isinstance(asset.get("size"), int) else None,
                "downloadUrl": dl_url,
            }
    return None


def fetch_remote_release_info(cfg: dict | None = None) -> dict | None:
    """GitHub Releases, 설정된 Google Drive 링크, 또는 홈페이지 다운로드 섹션에서 최신 배포 파일명을 조용히 조회합니다."""
    try:
        gh_repo = (((cfg or {}).get("githubRepo") or "") or DEFAULT_GITHUB_REPO).strip()
        if gh_repo:
            gh_meta = resolve_github_release_latest(gh_repo)
            if gh_meta:
                return gh_meta

        override_url = (
            os.environ.get("EL_WIDGET_UPDATE_URL")
            or ((cfg or {}).get("updateSourceUrl") or "")
        ).strip()

        urls_to_scan: list[str] = []
        if override_url:
            direct_target = _extract_drive_target(override_url)
            if direct_target:
                return _resolve_target_meta(direct_target)
            urls_to_scan.append(override_url)
        else:
            urls_to_scan.extend(HOMEPAGE_DOWNLOAD_URLS)

        page_html = ""
        for base in urls_to_scan:
            try:
                sep = "&" if "?" in base else "?"
                req = urllib.request.Request(
                    f"{base}{sep}_t={int(time.time())}",
                    headers={"User-Agent": "EL-fair-Updater/1.0", "Cache-Control": "no-cache"},
                )
                with urllib.request.urlopen(req, timeout=8.0) as resp:
                    page_html = resp.read(262_144).decode("utf-8", "replace")
                    if page_html:
                        break
            except Exception:
                continue
        if not page_html:
            return None

        # 1차: <section class="downloads" id="el-fair"> (또는 하위 호환 id="el-credit-widget")
        block = ""
        for sec_id in PRODUCT_SECTION_IDS:
            sec_re = re.compile(
                rf'<section\b[^>]*\bid=["\']{re.escape(sec_id)}["\'][^>]*>(.*?)(?=<section\b[^>]*\bclass=["\']downloads["\']|</main>|$)',
                re.S | re.I,
            )
            m_sec = sec_re.search(page_html)
            if m_sec:
                block = m_sec.group(1)
                break

        # 2차: 섹션 ID 없이 제품명("EL fair", "EL 페어")으로 올린 경우 자동 탐지
        if not block:
            for cand in re.findall(
                r'<section\b[^>]*\bclass=["\'][^"\']*downloads[^"\']*["\'][^>]*>(.*?)(?=<section\b[^>]*\bclass=["\'][^"\']*downloads|</main>|$)',
                page_html,
                re.S | re.I,
            ):
                low = cand.lower()
                if (
                    ("el fair" in low)
                    or ("el_fair" in low)
                    or ("el-fair" in low)
                    or ("el 페어" in low)
                    or ("credit widget" in low)
                    or ("credit_widget" in low)
                    or ("크레딧 위젯" in cand)
                ):
                    block = cand
                    break

        if not block:
            return None

        m_win = re.search(r"<h3>\s*Windows\s*</h3>(.*?)</section>", block, re.S | re.I)
        scope = m_win.group(1) if m_win else block
        m_href = re.search(r'href=["\']([^"\']+)["\']', scope, re.I)
        if not m_href:
            return None
        href = html.unescape(m_href.group(1)).strip()
        target = _extract_drive_target(href)
        if not target:
            return None
        return _resolve_target_meta(target)
    except Exception:
        return None


def get_installed_release_filename(cfg: dict) -> str:
    override_cur = (os.environ.get("EL_WIDGET_CURRENT_FILENAME") or "").strip()
    if override_cur:
        return override_cur

    if IS_FROZEN:
        st = Path(sys.executable).stat()
        exe_sig = f"{st.st_size}:{int(st.st_mtime)}"
    else:
        exe_sig = f"dev:{BUILD_RELEASE_FILENAME}"

    meta = cfg.get("releaseMeta") if isinstance(cfg.get("releaseMeta"), dict) else {}
    pending = cfg.get("pendingReleaseFile")
    if isinstance(pending, str) and pending.strip():
        cfg.pop("pendingReleaseFile", None)
        cfg["releaseMeta"] = {"exeSig": exe_sig, "releaseFile": pending.strip()}
        save_config_file(cfg)
        return pending.strip()

    if meta.get("exeSig") == exe_sig and isinstance(meta.get("releaseFile"), str) and meta["releaseFile"].strip():
        return meta["releaseFile"].strip()

    actual_name = Path(sys.executable).name if IS_FROZEN else BUILD_RELEASE_FILENAME
    clean_actual = re.sub(r"\s*\(\d+\)(?=\.[^.]+$)", "", actual_name)
    chosen = BUILD_RELEASE_FILENAME if (sys.platform == "darwin" or not IS_FROZEN) else clean_actual
    cfg["releaseMeta"] = {"exeSig": exe_sig, "releaseFile": chosen}
    save_config_file(cfg)
    return chosen


def download_release_payload(release_info: dict, dest_path: Path, progress_cb=None) -> Path:
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    file_id = (release_info.get("fileId") or "").strip()
    url = (
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"
        if file_id
        else str(release_info.get("downloadUrl") or "")
    )
    if not url:
        raise ValueError("Missing update download URL")

    headers = {"User-Agent": "Mozilla/5.0"}
    resp = opener.open(urllib.request.Request(url, headers=headers), timeout=30)
    ct = resp.headers.get("Content-Type", "")
    if "text/html" in ct and file_id:
        body = resp.read(262_144).decode("utf-8", "replace")
        resp.close()
        m_act = re.search(r'<form[^>]+action=["\']([^"\']+)["\']', body, re.I)
        inputs = dict(re.findall(r'<input[^>]+name=["\']([^"\']+)["\'][^>]+value=["\']([^"\']*)["\']', body, re.I))
        if not m_act or not inputs:
            raise RuntimeError("Google Drive HTML 확인 페이지를 통과하지 못했습니다.")
        confirm_url = html.unescape(m_act.group(1)) + "?" + urllib.parse.urlencode(inputs)
        resp = opener.open(urllib.request.Request(confirm_url, headers=headers), timeout=60)
        if "text/html" in resp.headers.get("Content-Type", ""):
            resp.close()
            raise RuntimeError("Google Drive 바이너리 응답 대신 HTML 페이지가 반환되었습니다.")

    total = int(resp.headers.get("Content-Length") or release_info.get("bytes") or 0)
    part = dest_path.with_suffix(dest_path.suffix + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    downloaded = 0
    try:
        with resp, open(part, "wb") as f:
            while True:
                chunk = resp.read(262_144)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if progress_cb and total > 0:
                    progress_cb(min(99, int(downloaded * 100 / total)))
    except Exception:
        part.unlink(missing_ok=True)
        raise

    if total > 0 and downloaded != total:
        part.unlink(missing_ok=True)
        raise RuntimeError(f"다운로드 크기 불일치 ({downloaded}/{total} bytes)")

    os.replace(str(part), str(dest_path))
    if progress_cb:
        progress_cb(100)
    return dest_path


def apply_downloaded_update(downloaded_file: Path, remote_filename: str, save_before_exit_cb) -> None:
    """다운로드된 업데이트 패키지를 검증 후 적용합니다(Windows .exe/.zip 자동 교체, macOS .dmg 다운로드 열기)."""
    if sys.platform == "darwin":
        downloads_dir = Path.home() / "Downloads"
        downloads_dir.mkdir(parents=True, exist_ok=True)
        target_pkg = downloads_dir / (Path(remote_filename).name or downloaded_file.name)
        shutil.copy2(downloaded_file, target_pkg)
        save_before_exit_cb(remote_filename)
        subprocess.Popen(["open", str(target_pkg)], close_fds=True)
        return

    if not IS_FROZEN:
        # 개발(.py) 모드에서는 pythonw.exe를 절대 덮어쓰지 않고, ZIP 내 스크립트 업데이트만 허용
        if zipfile.is_zipfile(downloaded_file):
            with zipfile.ZipFile(downloaded_file) as zf:
                names = set(zf.namelist())
                if "widget_ui.html" in names or "widget_app.py" in names:
                    for member in ("widget_ui.html", "widget_app.py", "widget_icon.ico"):
                        if member in names:
                            target = EXE_DIR / member
                            with zf.open(member) as src, open(target, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                    save_before_exit_cb(remote_filename)
                    env = os.environ.copy()
                    env["EL_WIDGET_WAIT_PID"] = str(os.getpid())
                    subprocess.Popen(
                        [sys.executable, "-B", str(EXE_DIR / "widget_app.py")],
                        cwd=str(EXE_DIR),
                        env=env,
                        close_fds=True,
                        creationflags=NO_WINDOW | 0x00000008,
                    )
                    return
        raise RuntimeError("배포용 .exe 실행본에서 자동 교체 업데이트가 작동합니다.")

    current_exe = Path(sys.executable).resolve()
    exe_dir = current_exe.parent
    work_dir = Path(tempfile.mkdtemp(prefix="el_widget_upd_"))

    swap_mode = "exe"
    staged_exe = work_dir / "new_app.exe"
    staged_dir = work_dir / "new_dir"

    lower_name = remote_filename.lower()
    if lower_name.endswith(".zip") or zipfile.is_zipfile(downloaded_file):
        with zipfile.ZipFile(downloaded_file) as zf:
            if zf.testzip() is not None:
                raise RuntimeError("다운로드된 ZIP 파일이 손상되었습니다.")
            staged_dir.mkdir(parents=True, exist_ok=True)
            zf.extractall(staged_dir)
        exes = [p for p in staged_dir.rglob("*.exe") if "uninstall" not in p.name.lower()]
        all_files = [p for p in staged_dir.rglob("*") if p.is_file()]
        if len(exes) == 1 and len(all_files) == 1:
            shutil.copy2(exes[0], staged_exe)
        elif exes:
            swap_mode = "dir"
            top_items = list(staged_dir.iterdir())
            if len(top_items) == 1 and top_items[0].is_dir():
                staged_dir = top_items[0]
            staged_exe = next(p for p in staged_dir.rglob("*.exe") if "uninstall" not in p.name.lower())
        else:
            raise RuntimeError("업데이트 ZIP 안에 실행 파일(.exe)이 없습니다.")
    else:
        with open(downloaded_file, "rb") as f:
            if f.read(2) != b"MZ":
                raise RuntimeError("유효한 Windows 실행 파일(.exe)이 아닙니다.")
        shutil.copy2(downloaded_file, staged_exe)

    # 바탕화면·작업표시줄 바로가기가 절대 깨지지 않도록 로컬 실행 파일 경로는 유지하고,
    # 설치된 배포 파일명 메타데이터(releaseMeta.releaseFile)를 새 파일명으로 갱신합니다.
    final_exe = current_exe
    save_before_exit_cb(remote_filename)

    our_pid = os.getpid()
    cmd_path = work_dir / "apply_update.cmd"
    if swap_mode == "exe":
        cmd_script = f"""@echo off
setlocal
set "NEW_STAGE={staged_exe}"
set "FINAL_EXE={final_exe}"
set "PYINSTALLER_RESET_ENVIRONMENT=1"
set "_MEIPASS2="
set "EL_WIDGET_WAIT_PID={our_pid}"

for /L %%i in (1,1,60) do (
    move /Y "%NEW_STAGE%" "%FINAL_EXE%" >nul 2>&1
    if not errorlevel 1 goto :launched
    timeout /t 1 /nobreak >nul
)
goto :cleanup

:launched
start "" "%FINAL_EXE%"

:cleanup
rmdir /S /Q "{work_dir}" >nul 2>&1
"""
    else:
        rel_exe = staged_exe.relative_to(staged_dir)
        target_launch = exe_dir / rel_exe
        cmd_script = f"""@echo off
setlocal
set "PYINSTALLER_RESET_ENVIRONMENT=1"
set "_MEIPASS2="
set "EL_WIDGET_WAIT_PID={our_pid}"

for /L %%i in (1,1,60) do (
    del /F /Q "{current_exe}" >nul 2>&1
    if not exist "{current_exe}" goto :copyfiles
    timeout /t 1 /nobreak >nul
)
:copyfiles
xcopy "{staged_dir}\\*" "{exe_dir}\\" /E /H /Y /Q >nul 2>&1
start "" "{target_launch}"
rmdir /S /Q "{work_dir}" >nul 2>&1
"""
    cmd_path.write_text(cmd_script, encoding="mbcs", errors="replace")

    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env["EL_WIDGET_WAIT_PID"] = str(our_pid)
    env.pop("_MEIPASS2", None)
    subprocess.Popen(
        ["cmd.exe", "/c", str(cmd_path)],
        env=env,
        close_fds=True,
        creationflags=NO_WINDOW | 0x00000008,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


class WidgetApi:
    """백엔드 동기화·내장 WebView2 1회 로그인/세션 유지·외부 브라우저 열기·자동 업데이트 브리지."""

    def __init__(self, form=None) -> None:
        self._form = form
        self._send_js_cb = None
        self._latest_remote_release: dict | None = None
        self._updating_lock = threading.Lock()
        self._is_updating = False
        self._sync_lock = threading.Lock()
        self._intercepted_wallets: dict[str, tuple[float, dict]] = {}
        self._active_logins: set[str] = set()

    def attach_form(self, form, send_js_cb=None) -> None:
        self._form = form
        self._send_js_cb = send_js_cb

    def get_state(self) -> dict:
        cfg = load_saved_config()
        vault = load_vault(VAULT_PATH)
        disc_set = set(cfg.get("disconnectedPlatforms") or [])
        wv_conn = (set(vault.get("wvConnectedPlatforms") or []) - disc_set) | _detect_active_direct_platforms(cfg)
        live_b = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}
        for pid, v in live_b.items():
            if not isinstance(v, dict):
                continue
            if v.get("dday"):
                v["dday"] = _refresh_dday_badge_str(str(v["dday"]))
            if pid not in wv_conn and pid not in ("suno",):
                c_txt = str(v.get("conn") or "")
                if "실시간" in c_txt:
                    v["conn"] = "재로그인 필요" if pid in disc_set else "1회 로그인 필요"
        cfg["liveBalances"] = live_b
        cfg["connectedPlatforms"] = sorted(wv_conn)
        cfg["currentReleaseFile"] = get_installed_release_filename(cfg)
        cfg["isFrozen"] = IS_FROZEN
        pricing_payload = load_cached_or_bundled_pricing()
        if pricing_payload:
            cfg["remotePricing"] = pricing_payload
        return cfg

    def sync_live_pricing(self, force: bool = False) -> dict:
        """1) GitHub pricing.json 동기화 + 2) 지크(ZCRE) 및 xBrush 실시간 신규 화질·모델·요금표 직접 조회·캐시."""
        cfg = load_saved_config()
        prev = load_cached_or_bundled_pricing()
        prev_ver = str((prev or {}).get("version") or "")
        rem_chg, remote = fetch_and_cache_remote_pricing(cfg)
        working = remote if isinstance(remote, dict) else (prev or {})
        z_chg = False
        xb_chg = False
        if working:
            try:
                z_chg, working = discover_live_zcre_pricing(
                    vault_path=VAULT_PATH,
                    base_pricing=working,
                    wv_get_cookies_cb=self._wv_get_cookies if self._form is not None else None,
                    wv_upsert_cookies_cb=self._wv_upsert_cookies if self._form is not None else None,
                    force=force,
                )
            except Exception:
                pass
            try:
                xb_key = _read_xbrush_key(cfg)
                if xb_key:
                    xb_chg, working = discover_live_xbrush_pricing(
                        api_key=xb_key,
                        base_pricing=working,
                        force=force,
                    )
            except Exception:
                pass
            if z_chg or xb_chg or rem_chg:
                write_pricing_cache(working)
        new_ver = str((working or {}).get("version") or "")
        changed = bool(rem_chg or z_chg or xb_chg or (new_ver and new_ver != prev_ver))
        return {
            "ok": bool(working),
            "changed": changed,
            "version": new_ver,
            "zcreRateCardVersion": (working or {}).get("zcreRateCardVersion"),
            "xbrushModelsSig": (working or {}).get("xbrushModelsSig"),
            "pricing": working if working else None,
        }

    def sync_remote_pricing_silent(self) -> dict | None:
        res = self.sync_live_pricing(force=False)
        if res.get("pricing") and (res.get("changed") or self._send_js_cb is not None):
            return {"changed": bool(res.get("changed")), "pricing": res["pricing"]}
        return None

    def save_state(self, state: dict) -> dict:
        if not isinstance(state, dict):
            return {"ok": False}
        cur = load_saved_config()
        cur.update(state)
        cur["updatedAt"] = _now_hms()
        ok = save_config_file(cur)
        return {"ok": ok, "updatedAt": cur["updatedAt"]}

    def set_on_top(self, flag: bool) -> dict:
        on_top_val = bool(flag)
        cur = load_saved_config()
        cur["alwaysOnTop"] = on_top_val
        save_config_file(cur)
        return {"ok": True, "onTop": on_top_val}

    def open_external_url(self, url: str) -> dict:
        cleaned = (url or "").strip()
        if not cleaned.startswith(("https://", "http://")):
            return {"ok": False, "error": "invalid-scheme"}
        try:
            if os.name == "nt":
                os.startfile(cleaned)
            else:
                webbrowser.open(cleaned)
            return {"ok": True}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------
    # Native WebView2 CookieManager & Hidden Muted Refresh Callbacks
    # ------------------------------------------------------------------

    def seed_vault_cookies_into_webview2(self) -> None:
        if self._form is None:
            return
        try:
            vault = load_vault(VAULT_PATH)
            allowed_domains: list[str] = []
            for origins in PLATFORM_COOKIE_ORIGINS.values():
                for u in origins:
                    host = urllib.parse.urlparse(u).hostname or ""
                    if host:
                        allowed_domains.append(host.lower())
            cks = [
                c for c in (vault.get("cookies") or [])
                if isinstance(c, dict)
                and not (str(c.get("name") or "").startswith("__client_uat") and str(c.get("value") or "") == "0")
                and any(
                    str(c.get("domain") or "").lstrip(".").lower().endswith(ad)
                    or ad.endswith(str(c.get("domain") or "").lstrip(".").lower())
                    for ad in allowed_domains
                )
            ]
            if cks:
                self._form.UpsertCookiesJson(json.dumps(cks, ensure_ascii=False))
        except Exception:
            pass

    def _wv_get_cookies(self, urls: list[str]) -> list[dict]:
        if self._form is None or not urls:
            return []
        import System
        evt = threading.Event()
        holder = ["[]"]

        def _done(raw_json: str) -> None:
            holder[0] = raw_json or "[]"
            evt.set()

        try:
            arr = System.Array[System.String]([str(u) for u in urls])
            self._form.BeginReadCookies(arr, System.Action[System.String](_done))
            evt.wait(6.0)
            parsed = json.loads(holder[0])
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []

    def _wv_upsert_cookies(self, cookies: list[dict]) -> None:
        if self._form is None or not cookies:
            return
        try:
            self._form.UpsertCookiesJson(json.dumps(cookies, ensure_ascii=False))
        except Exception:
            pass

    def _wv_silent_refresh(self, pid: str, url: str) -> dict:
        if self._form is None:
            return {"ok": False}
        import System
        t0 = time.time()
        evt = threading.Event()
        final_src = [""]

        def _done(src: str) -> None:
            final_src[0] = src or ""
            evt.set()

        try:
            self._form.BeginSilentRefresh(
                str(pid),
                str(url),
                8500,
                System.Action[System.String](_done),
            )
            evt.wait(10.0)
        except Exception:
            return {"ok": False}

        hit = self._intercepted_wallets.get(pid)
        if hit and hit[0] >= t0:
            return {"ok": True, "wallet": hit[1]}

        # Check if fresh token/cookie captured during silent refresh now succeeds over HTTPS
        res = sync_web_wallets_native(
            vault_path=VAULT_PATH,
            target_ids=[pid],
            formatter_fn=lambda _p, val: val,
            wv_get_cookies_cb=self._wv_get_cookies,
            wv_upsert_cookies_cb=self._wv_upsert_cookies,
            wv_silent_refresh_cb=None,
        )
        raw_w = (res.get("updates") or {}).get(pid)
        if raw_w:
            return {"ok": True, "wallet": raw_w}
        return {"ok": False, "finalUrl": final_src[0]}

    def handle_intercepted_auth(self, kind: str, url: str, payload: str) -> None:
        """Processes live headers, localStorage tokens, and 200 OK wallet responses from WebView2."""
        try:
            k_str = str(kind or "")
            u_str = str(url or "")
            p_str = str(payload or "")

            if k_str.startswith("header:"):
                _, pid, hname = (k_str.split(":", 2) + ["", ""])[:3]
                if pid and hname and p_str.strip():
                    vault = load_vault(VAULT_PATH)
                    vault.setdefault("capturedHeaders", {}).setdefault(pid, {})[hname.lower()] = p_str.strip()
                    if pid == "newtake" and hname.lower() == "token":
                        vault.setdefault("tokens", {})["newtakeToken"] = p_str.strip()
                    save_vault(VAULT_PATH, vault)
                return

            if k_str == "localStorage:newtake_userinfo":
                raw_val = p_str
                try:
                    if raw_val.startswith('"'):
                        raw_val = json.loads(raw_val)
                    obj = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
                    inner = obj.get("value") if isinstance(obj, dict) and isinstance(obj.get("value"), dict) else obj
                    tok = ""
                    if isinstance(inner, dict):
                        tok = str(inner.get("token") or inner.get("usertoken") or inner.get("userToken") or inner.get("accessToken") or "").strip()
                    if tok:
                        vault = load_vault(VAULT_PATH)
                        vault.setdefault("tokens", {})["newtakeToken"] = tok
                        save_vault(VAULT_PATH, vault)
                        if "newtake" in self._active_logins:
                            threading.Thread(target=self._verify_login_after_nav, args=("newtake",), daemon=True).start()
                except Exception:
                    pass
                return

            if k_str.startswith("nav_done:"):
                pid = k_str.split(":", 1)[1].strip()
                if pid in self._active_logins:
                    threading.Thread(target=self._verify_login_after_nav, args=(pid,), daemon=True).start()
                return

            if k_str == "response" or k_str.startswith("response:"):
                pid_hint = k_str.split(":", 1)[1].strip() if ":" in k_str else ""
                if "aistudio.dropshot.io/api/auth/session" in u_str:
                    try:
                        sj = json.loads(p_str)
                        if isinstance(sj, dict) and sj.get("idToken"):
                            vault = load_vault(VAULT_PATH)
                            vault.setdefault("tokens", {})["dropshotIdToken"] = str(sj["idToken"]).strip()
                            save_vault(VAULT_PATH, vault)
                    except Exception:
                        pass
                    return

                pid, parsed_wallet = parse_intercepted_api_payload(u_str, p_str, pid_hint=pid_hint)
                if pid and parsed_wallet:
                    self._intercepted_wallets[pid] = (time.time(), parsed_wallet)
                    if self._form is not None:
                        try:
                            self._form.MarkWalletCaptured(pid)
                        except Exception:
                            pass
                    threading.Thread(
                        target=self._finalize_captured_wallet,
                        args=(pid, parsed_wallet),
                        daemon=True,
                    ).start()
        except Exception:
            pass

    def _verify_login_after_nav(self, pid: str) -> None:
        if pid not in self._active_logins:
            return
        res = self.sync_all_wallets(target_subset=[pid], allow_silent_wv=False)
        if pid in (res.get("updates") or {}):
            self._active_logins.discard(pid)
            if self._form is not None:
                try:
                    self._form.CloseLoginWindowDelayed(pid, 650)
                except Exception:
                    pass
            if self._send_js_cb is not None:
                self._send_js_cb({
                    "event": "loginCompleted",
                    "data": {
                        "platformId": pid,
                        "entry": res["updates"][pid],
                        "connectedPlatforms": res.get("connectedPlatforms") or [],
                        "disconnected": res.get("disconnected") or [],
                        "syncedAt": res.get("syncedAt") or _now_hms(),
                    },
                })

    def _finalize_captured_wallet(self, pid: str, parsed_wallet: dict) -> None:
        fmt = _format_browser_wallet_entry(pid, parsed_wallet)
        if not fmt:
            return

        # Pull fresh cookies (including HttpOnly) from WebView2 CookieManager into DPAPI vault
        origins = list(PLATFORM_COOKIE_ORIGINS.get(pid, ()))
        if not origins:
            cfg_tmp = load_saved_config()
            for cp in (cfg_tmp.get("customPlatforms") or []):
                if isinstance(cp, dict) and cp.get("id") == pid and str(cp.get("url") or "").startswith("http"):
                    pu = urllib.parse.urlparse(str(cp["url"]))
                    origins.append(f"{pu.scheme}://{pu.netloc}")
            if not origins and pid in PLATFORM_LOGIN_URLS:
                pu = urllib.parse.urlparse(PLATFORM_LOGIN_URLS[pid])
                origins.append(f"{pu.scheme}://{pu.netloc}")
        fresh_cks = self._wv_get_cookies(origins)
        vault = load_vault(VAULT_PATH)
        jar = build_cookie_jar(vault.get("cookies") or [])
        for ck in build_cookie_jar(fresh_cks):
            jar.set_cookie(ck)
        vault["cookies"] = export_cookie_jar(jar)
        conn_set = set(vault.get("wvConnectedPlatforms") or [])
        conn_set.add(pid)
        vault["wvConnectedPlatforms"] = sorted(conn_set)
        vault["lastKeepAliveAt"] = int(time.time())
        save_vault(VAULT_PATH, vault)

        synced_at = _now_hms()
        cfg = load_saved_config()
        cached = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}
        manual = cfg.get("manualBalances") if isinstance(cfg.get("manualBalances"), dict) else {}
        cached[pid] = fmt
        manual[pid] = fmt["balance"]
        cfg["liveBalances"] = cached
        cfg["manualBalances"] = manual
        disc = [x for x in (cfg.get("disconnectedPlatforms") or []) if x != pid]
        cfg["disconnectedPlatforms"] = disc
        cfg["connectedPlatforms"] = sorted(conn_set)
        cfg["lastSyncedAt"] = synced_at
        save_config_file(cfg)

        was_logging_in = pid in self._active_logins
        self._active_logins.discard(pid)
        if was_logging_in and self._form is not None:
            try:
                self._form.CloseLoginWindowDelayed(pid, 650)
            except Exception:
                pass

        if self._send_js_cb is not None:
            self._send_js_cb({
                "event": "loginCompleted",
                "data": {
                    "platformId": pid,
                    "entry": fmt,
                    "connectedPlatforms": sorted(conn_set),
                    "disconnected": disc,
                    "syncedAt": synced_at,
                },
            })
            if pid == "zcre":
                def _bg_zcre_rates() -> None:
                    pr = self.sync_live_pricing(force=True)
                    if pr.get("pricing") and self._send_js_cb is not None:
                        self._send_js_cb({"event": "remotePricingUpdated", "data": pr["pricing"]})
                threading.Thread(target=_bg_zcre_rates, daemon=True).start()

    def open_platform_login(self, platform_id: str, custom_url: str = "", custom_name: str = "", lang: str = "") -> dict:
        pid = (platform_id or "").strip().lower()
        url = (custom_url or "").strip() if str(custom_url or "").strip().startswith(("https://", "http://")) else PLATFORM_LOGIN_URLS.get(pid, "")
        if not url:
            cfg_tmp = load_saved_config()
            for cp in (cfg_tmp.get("customPlatforms") or []):
                if isinstance(cp, dict) and str(cp.get("id") or "").lower() == pid and str(cp.get("url") or "").startswith(("https://", "http://")):
                    url = str(cp["url"]).strip()
                    if not custom_name:
                        custom_name = str(cp.get("name") or "")
                    break
        if not url:
            return {"ok": False, "error": f"unsupported-login-platform:{pid}"}
        if self._form is None:
            return {"ok": False, "error": "gui-not-initialized"}

        import System
        self._active_logins.add(pid)
        eff_lang = (lang or "").strip().lower()
        if eff_lang not in ("ko", "en"):
            eff_lang = str(load_saved_config().get("lang") or "ko").lower()
        p_name = (custom_name or "").strip() or PLATFORM_DISPLAY_NAMES.get(pid, pid)
        if eff_lang == "en":
            p_name = re.sub(r"^[가-힣]+\s*\(([^)]+)\)$", r"\1", p_name).replace("(공식)", "(Official)")

        def _on_closed(closed_pid: str) -> None:
            cp = str(closed_pid or pid)
            was_active = cp in self._active_logins
            self._active_logins.discard(cp)
            if was_active:
                def _bg_after_close():
                    res = self.sync_all_wallets(target_subset=[cp], allow_silent_wv=False)
                    if self._send_js_cb is not None:
                        self._send_js_cb({"event": "liveBalancesPushed", "data": res})
                threading.Thread(target=_bg_after_close, daemon=True).start()

        try:
            self._form.OpenLoginWindow(
                pid,
                p_name,
                url,
                eff_lang,
                System.Action[System.String](_on_closed),
            )
            return {"ok": True, "platformId": pid, "url": url}
        except Exception as exc:
            self._active_logins.discard(pid)
            return {"ok": False, "error": str(exc)}

    def sync_direct(self) -> dict:
        cfg = load_saved_config()
        owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}
        connectors = cfg.get("connectors") if isinstance(cfg.get("connectors"), dict) else {}
        servers = scan_local_mcp_servers()
        updates: dict[str, dict] = {}

        def _is_owned(pid: str) -> bool:
            return bool(owned_map.get(pid, False))

        # 1. Dreamina CLI
        if _is_owned("dreamina"):
            dm = sync_dreamina_cli()
            if dm:
                updates["dreamina"] = dm

        # 2. XBrush REST API (or MCP fallback)
        if _is_owned("xbrush"):
            xb_key = _read_xbrush_key(cfg, servers=servers)
            if xb_key:
                cfg_with_key = dict(cfg)
                cfg_with_key["apiKeys"] = {**(cfg.get("apiKeys") or {}), "xbrush": xb_key}
                xb = sync_xbrush_api(cfg_with_key)
                if xb:
                    updates["xbrush"] = xb
            if "xbrush" not in updates:
                mcp_bal = query_mcp_balance_for_platform("xbrush", servers=servers)
                if mcp_bal is not None:
                    updates["xbrush"] = {
                        "balance": _fmt_num_clean(mcp_bal),
                        "dday": "MCP 실시간",
                        "urgent": mcp_bal < 100.0,
                        "conn": "MCP 실시간",
                    }

        # 2b. Built-in global REST API balance endpoints (WaveSpeed, SiliconFlow, etc.)
        for rest_pid, rspec in DIRECT_REST_SPECS.items():
            if _is_owned(rest_pid) and rest_pid not in updates:
                rkey = extract_api_key_from_mcp_or_env(rest_pid, cfg=cfg, servers=servers)
                if rkey:
                    r_res = run_declarative_connector(
                        rest_pid,
                        {
                            "type": "rest",
                            "url": rspec["url"],
                            "headers": {rspec["header"]: f"{rspec.get('prefix', '')}{rkey}"},
                            "jsonPath": rspec.get("jsonPath", ""),
                            "label": "API 실시간",
                        },
                        servers=servers,
                    )
                    if r_res:
                        updates[rest_pid] = r_res

        # 3. Direct MCP balance tools for any joined catalog platform
        for mcp_pid in ("gentri", "newtake", "dropshot", "fal", "replicate", "wavespeed", "pollo"):
            if _is_owned(mcp_pid) and mcp_pid not in updates:
                mcp_bal = query_mcp_balance_for_platform(mcp_pid, servers=servers)
                if mcp_bal is not None:
                    updates[mcp_pid] = {
                        "balance": _fmt_num_clean(mcp_bal),
                        "dday": "MCP 실시간",
                        "urgent": mcp_bal <= 0,
                        "conn": "MCP 실시간",
                    }

        # 4. User- or Agent-wired declarative connectors (REST / CLI / MCP for ANY catalog or custom platform)
        custom_owned = {
            str(cp.get("id")): (cp.get("owned") is not False)
            for cp in (cfg.get("customPlatforms") or [])
            if isinstance(cp, dict) and cp.get("id")
        }
        for c_pid, c_spec in connectors.items():
            if c_pid in updates:
                continue
            is_active = bool(owned_map.get(c_pid, False)) or bool(custom_owned.get(c_pid, False))
            if not is_active:
                continue
            c_res = run_declarative_connector(c_pid, c_spec, servers=servers)
            if c_res:
                updates[c_pid] = c_res

        synced_at = _now_hms()
        if updates:
            cached = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}
            manual = cfg.get("manualBalances") if isinstance(cfg.get("manualBalances"), dict) else {}
            for pid, pdata in updates.items():
                cached[pid] = pdata
                if "balance" in pdata:
                    manual[pid] = pdata["balance"]
            for cp in (cfg.get("customPlatforms") or []):
                if isinstance(cp, dict) and cp.get("id") in updates:
                    cp["balance"] = updates[cp["id"]]["balance"]
            cfg["liveBalances"] = cached
            if manual:
                cfg["manualBalances"] = manual
            cfg["lastSyncedAt"] = synced_at
            save_config_file(cfg)

        return {
            "ok": True,
            "syncedAt": synced_at,
            "updates": updates,
            "count": len(updates),
        }

    def sync_all_wallets(
        self,
        target_subset: list[str] | None = None,
        allow_silent_wv: bool = True,
    ) -> dict:
        with self._sync_lock:
            direct = self.sync_direct()
            updates = dict(direct.get("updates") or {})
            cfg = load_saved_config()
            owned_map = cfg.get("ownedMap") if isinstance(cfg.get("ownedMap"), dict) else {}

            all_web_ids = ["zcre", "gentri", "dropshot", "morphic", "higgsfield", "newtake"]
            already_disc = set(cfg.get("disconnectedPlatforms") or [])
            if target_subset:
                web_targets = [pid for pid in target_subset if pid in all_web_ids]
            else:
                web_targets = [pid for pid in all_web_ids if bool(owned_map.get(pid, False)) and pid not in updates]

            def _guarded_silent_refresh(pid: str, url: str) -> dict:
                if not target_subset and pid in already_disc:
                    return {"ok": False, "skipped": "already-disconnected"}
                return self._wv_silent_refresh(pid, url)

            web_res = sync_web_wallets_native(
                vault_path=VAULT_PATH,
                target_ids=web_targets,
                formatter_fn=_format_browser_wallet_entry,
                wv_get_cookies_cb=self._wv_get_cookies if self._form is not None else None,
                wv_upsert_cookies_cb=self._wv_upsert_cookies if self._form is not None else None,
                wv_silent_refresh_cb=(_guarded_silent_refresh if (self._form is not None and allow_silent_wv) else None),
            )
            for pid, pdata in (web_res.get("updates") or {}).items():
                updates[pid] = pdata

            if target_subset:
                prev_disc = set(cfg.get("disconnectedPlatforms") or [])
                for pid in target_subset:
                    if pid in updates:
                        prev_disc.discard(pid)
                for pid in (web_res.get("disconnected") or []):
                    if pid not in updates:
                        prev_disc.add(pid)
                disconnected = sorted(prev_disc)
            else:
                disconnected = [pid for pid in (web_res.get("disconnected") or []) if pid not in updates]

            conn_platforms = set(web_res.get("connectedPlatforms") or []) | _detect_active_direct_platforms(cfg)
            for pid in updates:
                conn_platforms.add(pid)

            synced_at = _now_hms()
            cfg = load_saved_config()
            cached = cfg.get("liveBalances") if isinstance(cfg.get("liveBalances"), dict) else {}
            manual = cfg.get("manualBalances") if isinstance(cfg.get("manualBalances"), dict) else {}
            for pid, pdata in updates.items():
                cached[pid] = pdata
                if "balance" in pdata:
                    manual[pid] = pdata["balance"]
            disc_set = set(disconnected)
            for pid, v in cached.items():
                if not isinstance(v, dict):
                    continue
                if v.get("dday"):
                    v["dday"] = _refresh_dday_badge_str(str(v["dday"]))
                if pid not in conn_platforms and pid not in ("suno",):
                    c_txt = str(v.get("conn") or "")
                    if "실시간" in c_txt:
                        v["conn"] = "재로그인 필요" if pid in disc_set else "1회 로그인 필요"
            cfg["liveBalances"] = cached
            if manual:
                cfg["manualBalances"] = manual
            cfg["connectedPlatforms"] = sorted(conn_platforms)
            cfg["disconnectedPlatforms"] = disconnected
            cfg["lastSyncedAt"] = synced_at
            save_config_file(cfg)
            return {
                "ok": True,
                "syncedAt": synced_at,
                "updates": updates,
                "disconnected": disconnected,
                "connectedPlatforms": sorted(conn_platforms),
                "count": len(updates),
            }

    def reconnect_platforms(self, platforms: list[str] | None = None) -> dict:
        """세션이 만료된 플랫폼은 먼저 무음 갱신을 시도하고, 여전히 만료 상태면 내장 1회 로그인 창을 엽니다."""
        targets = [str(p).strip().lower() for p in (platforms or []) if str(p).strip()]
        res = self.sync_all_wallets(target_subset=targets or None, allow_silent_wv=True)
        still_disc = [p for p in (res.get("disconnected") or []) if (not targets or p in targets)]
        if still_disc and self._form is not None:
            self.open_platform_login(still_disc[0])
        return res

    def check_remote_update_silent(self) -> dict | None:
        cfg = load_saved_config()
        current_file = get_installed_release_filename(cfg)
        remote = fetch_remote_release_info(cfg)
        if not remote or not remote.get("fileName"):
            return None
        remote_name = str(remote["fileName"]).strip()
        if not remote_name or remote_name == current_file:
            return None
        self._latest_remote_release = remote
        return {
            "available": True,
            "currentFile": current_file,
            "remoteFile": remote_name,
            "bytes": remote.get("bytes"),
            "fileId": remote.get("fileId") or "",
            "downloadUrl": remote.get("downloadUrl") or "",
        }

    def perform_update(self, progress_notify_cb, close_form_cb) -> dict:
        with self._updating_lock:
            if self._is_updating:
                return {"ok": False, "error": "이미 업데이트가 진행 중입니다."}
            self._is_updating = True

        try:
            remote = self._latest_remote_release or fetch_remote_release_info(load_saved_config())
            if not remote or not remote.get("fileName"):
                return {"ok": False, "error": "원격 업데이트 파일 정보를 찾을 수 없습니다."}

            remote_name = str(remote["fileName"]).strip()
            dl_dir = Path(tempfile.mkdtemp(prefix="el_widget_dl_"))
            safe_name = Path(remote_name).name or "update_pkg.exe"
            dest = dl_dir / safe_name

            download_release_payload(remote, dest, progress_cb=progress_notify_cb)

            def _save_pending(new_rel_name: str) -> None:
                cur_cfg = load_saved_config()
                cur_cfg["pendingReleaseFile"] = new_rel_name
                if self._form is not None:
                    try:
                        cur_cfg["windowPos"] = [self._form.Location.X, self._form.Location.Y]
                        cur_cfg["windowSize"] = [self._form.Size.Width, self._form.Size.Height]
                    except Exception:
                        pass
                save_config_file(cur_cfg)

            apply_downloaded_update(dest, remote_name, _save_pending)
            close_form_cb()
            return {"ok": True, "restarting": True, "remoteFile": remote_name}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            with self._updating_lock:
                self._is_updating = False


CSHARP_GLASS_FORM = r"""
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

public class DCompGlassForm : Form {
    [DllImport("user32.dll")]
    private static extern bool ReleaseCapture();

    [DllImport("user32.dll")]
    private static extern IntPtr SendMessage(IntPtr hWnd, int Msg, int wParam, int lParam);

    [DllImport("user32.dll")]
    private static extern uint GetDpiForWindow(IntPtr hwnd);

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    public WebView2 MainWv;
    public WebView2 BgWv;
    public CoreWebView2Environment SharedEnv;

    private Dictionary<string, Form> _loginForms = new Dictionary<string, Form>();
    private Dictionary<string, long> _walletHitTicks = new Dictionary<string, long>();
    private object _tickLock = new object();
    private Action<string, string, string> _authCb;

    public DCompGlassForm() {
        this.FormBorderStyle = FormBorderStyle.None;
        this.AutoScaleDimensions = new SizeF(96F, 96F);
        this.AutoScaleMode = AutoScaleMode.Dpi;
        this.DoubleBuffered = false;
    }

    private static void ApplyDarkTitleBar(IntPtr handle, bool roundCorners) {
        try {
            int dark = 1;
            DwmSetWindowAttribute(handle, 20, ref dark, 4);
            if (roundCorners) {
                int round = 2;
                DwmSetWindowAttribute(handle, 33, ref round, 4);
            }
        } catch { }
    }

    protected override void OnHandleCreated(EventArgs e) {
        base.OnHandleCreated(e);
        ApplyDarkTitleBar(this.Handle, true);
    }

    protected override CreateParams CreateParams {
        get {
            CreateParams cp = base.CreateParams;
            cp.ExStyle |= 0x00200000; // WS_EX_NOREDIRECTIONBITMAP
            cp.Style |= 0x00020000;
            return cp;
        }
    }

    protected override void OnPaintBackground(PaintEventArgs e) { }
    protected override void OnPaint(PaintEventArgs e) { }

    public double GetScaleFactor() {
        try {
            uint dpi = GetDpiForWindow(this.Handle);
            if (dpi > 0) return (double)dpi / 96.0;
        } catch { }
        return 1.0;
    }

    public void StartNativeDrag() {
        ReleaseCapture();
        SendMessage(this.Handle, 0x00A1, 2, 0);
    }

    public void StartNativeResize(int hitCode) {
        ReleaseCapture();
        SendMessage(this.Handle, 0x00A1, hitCode, 0);
    }

    public void MarkWalletCaptured(string pid) {
        if (string.IsNullOrEmpty(pid)) return;
        lock (this._tickLock) {
            this._walletHitTicks[pid] = DateTime.UtcNow.Ticks;
        }
    }

    private bool HasWalletSince(string pid, long sinceTicks) {
        if (string.IsNullOrEmpty(pid)) return false;
        lock (this._tickLock) {
            long t;
            if (this._walletHitTicks.TryGetValue(pid, out t)) {
                return t >= sinceTicks;
            }
        }
        return false;
    }

    private void AttachAuthSniffer(CoreWebView2 core, string pidHint) {
        if (core == null) return;
        try {
            core.AddWebResourceRequestedFilter("https://gentri.ai/api/*", CoreWebView2WebResourceContext.All);
            core.AddWebResourceRequestedFilter("https://www.zcre.co.kr/api/*", CoreWebView2WebResourceContext.All);
            core.AddWebResourceRequestedFilter("https://api.morphic.com/v1/*", CoreWebView2WebResourceContext.All);
            core.AddWebResourceRequestedFilter("https://api2.newtake.tv/api/*", CoreWebView2WebResourceContext.All);
            core.AddWebResourceRequestedFilter("https://api.aistudio.dropshot.io/v1/*", CoreWebView2WebResourceContext.All);
            core.AddWebResourceRequestedFilter("https://fnf-api-gw.higgsfield.ai/*", CoreWebView2WebResourceContext.All);
        } catch { }

        core.WebResourceRequested += delegate(object sender, CoreWebView2WebResourceRequestedEventArgs e) {
            try {
                if (this._authCb == null || e.Request == null || e.Request.Headers == null) return;
                string u = e.Request.Uri ?? "";
                CoreWebView2HttpRequestHeaders h = e.Request.Headers;
                if (u.IndexOf("gentri.ai/api/", StringComparison.OrdinalIgnoreCase) >= 0 && h.Contains("Authorization")) {
                    this._authCb("header:gentri:authorization", u, h.GetHeader("Authorization"));
                } else if (u.IndexOf("zcre.co.kr/api/", StringComparison.OrdinalIgnoreCase) >= 0 && h.Contains("Authorization")) {
                    this._authCb("header:zcre:authorization", u, h.GetHeader("Authorization"));
                } else if (u.IndexOf("api.morphic.com/v1/", StringComparison.OrdinalIgnoreCase) >= 0) {
                    if (h.Contains("x-morphic-org-id")) {
                        this._authCb("header:morphic:x-morphic-org-id", u, h.GetHeader("x-morphic-org-id"));
                    }
                    if (h.Contains("Authorization")) {
                        this._authCb("header:morphic:authorization", u, h.GetHeader("Authorization"));
                    }
                } else if (u.IndexOf("api2.newtake.tv/api/", StringComparison.OrdinalIgnoreCase) >= 0 && h.Contains("token")) {
                    this._authCb("header:newtake:token", u, h.GetHeader("token"));
                } else if (u.IndexOf("api.aistudio.dropshot.io/v1/", StringComparison.OrdinalIgnoreCase) >= 0 && h.Contains("Authorization")) {
                    this._authCb("header:dropshot:authorization", u, h.GetHeader("Authorization"));
                } else if (u.IndexOf("fnf-api-gw.higgsfield.ai/", StringComparison.OrdinalIgnoreCase) >= 0 && h.Contains("Authorization")) {
                    this._authCb("header:higgsfield:authorization", u, h.GetHeader("Authorization"));
                }
            } catch { }
        };

        core.WebResourceResponseReceived += async delegate(object sender, CoreWebView2WebResourceResponseReceivedEventArgs e) {
            try {
                if (this._authCb == null || e.Response == null || e.Request == null) return;
                if (e.Response.StatusCode != 200 || e.Request.Method == "OPTIONS") return;
                string u = e.Request.Uri ?? "";
                bool match =
                    u.IndexOf("zcre.co.kr/api/v1/billing/wallet", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    u.IndexOf("gentri.ai/api/policy/api/v1/credit/balance", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    u.IndexOf("aistudio.dropshot.io/api/auth/session", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    (u.IndexOf("api.aistudio.dropshot.io/v1/credit", StringComparison.OrdinalIgnoreCase) >= 0 &&
                     u.IndexOf("/catalog", StringComparison.OrdinalIgnoreCase) < 0 &&
                     u.IndexOf("/transaction", StringComparison.OrdinalIgnoreCase) < 0 &&
                     u.IndexOf("/autoCharge", StringComparison.OrdinalIgnoreCase) < 0) ||
                    (u.IndexOf("api.morphic.com/v1/credits", StringComparison.OrdinalIgnoreCase) >= 0 &&
                     u.IndexOf("policy", StringComparison.OrdinalIgnoreCase) < 0) ||
                    u.IndexOf("fnf-api-gw.higgsfield.ai/fnf/workspaces/wallet", StringComparison.OrdinalIgnoreCase) >= 0 ||
                    u.IndexOf("api2.newtake.tv/api/www/member/account", StringComparison.OrdinalIgnoreCase) >= 0;

                bool genericLoginMatch = false;
                if (!match && !string.IsNullOrEmpty(pidHint)) {
                    genericLoginMatch =
                        (u.IndexOf("/balance", StringComparison.OrdinalIgnoreCase) >= 0 ||
                         u.IndexOf("/credits", StringComparison.OrdinalIgnoreCase) >= 0 ||
                         u.IndexOf("/credit", StringComparison.OrdinalIgnoreCase) >= 0 ||
                         u.IndexOf("/wallet", StringComparison.OrdinalIgnoreCase) >= 0 ||
                         u.IndexOf("/points", StringComparison.OrdinalIgnoreCase) >= 0 ||
                         u.IndexOf("/billing", StringComparison.OrdinalIgnoreCase) >= 0) &&
                        u.IndexOf("/catalog", StringComparison.OrdinalIgnoreCase) < 0 &&
                        u.IndexOf("/pricing", StringComparison.OrdinalIgnoreCase) < 0 &&
                        u.IndexOf("/plans", StringComparison.OrdinalIgnoreCase) < 0 &&
                        u.IndexOf("/policy", StringComparison.OrdinalIgnoreCase) < 0 &&
                        u.IndexOf("/transaction", StringComparison.OrdinalIgnoreCase) < 0;
                }

                if (!match && !genericLoginMatch) return;
                Stream st = await e.Response.GetContentAsync();
                if (st != null) {
                    using (StreamReader sr = new StreamReader(st, Encoding.UTF8)) {
                        string body = await sr.ReadToEndAsync();
                        if (!string.IsNullOrEmpty(body) && this._authCb != null) {
                            string evKind = string.IsNullOrEmpty(pidHint) ? "response" : ("response:" + pidHint);
                            this._authCb(evKind, u, body);
                        }
                    }
                }
            } catch { }
        };

        core.NavigationCompleted += async delegate(object sender, CoreWebView2NavigationCompletedEventArgs e) {
            try {
                string src = core.Source ?? "";
                if (src.IndexOf("newtake.ai", StringComparison.OrdinalIgnoreCase) >= 0) {
                    string rawJs = await core.ExecuteScriptAsync("localStorage.getItem('newtake_userinfo')");
                    if (!string.IsNullOrEmpty(rawJs) && rawJs != "null" && this._authCb != null) {
                        this._authCb("localStorage:newtake_userinfo", src, rawJs);
                    }
                }
                if (!string.IsNullOrEmpty(pidHint) && src != "about:blank" && this._authCb != null) {
                    this._authCb("nav_done:" + pidHint, src, "");
                }
            } catch { }
        };
    }

    public void InitWebViews(
        string userDataDir,
        string startUri,
        Action<string> onWebMsg,
        Action<string, string, string> onAuth,
        Action onReady
    ) {
        this._authCb = onAuth;
        this.InitWebViewsInternalAsync(userDataDir, startUri, onWebMsg, onReady);
    }

    private async void InitWebViewsInternalAsync(
        string userDataDir,
        string startUri,
        Action<string> onWebMsg,
        Action onReady
    ) {
        try {
            CoreWebView2EnvironmentOptions opts = new CoreWebView2EnvironmentOptions("--disable-features=ElasticOverscroll");
            this.SharedEnv = await CoreWebView2Environment.CreateAsync(null, userDataDir, opts);

            this.MainWv = new WebView2();
            this.MainWv.Dock = DockStyle.Fill;
            this.MainWv.DefaultBackgroundColor = Color.Transparent;
            this.Controls.Add(this.MainWv);

            this.BgWv = new WebView2();
            this.BgWv.Visible = false;
            this.BgWv.Size = new Size(1, 1);
            this.BgWv.Location = new Point(-2000, -2000);
            this.Controls.Add(this.BgWv);

            await this.MainWv.EnsureCoreWebView2Async(this.SharedEnv);
            this.MainWv.CoreWebView2.Settings.AreDefaultContextMenusEnabled = false;
            this.MainWv.CoreWebView2.Settings.IsStatusBarEnabled = false;
            this.MainWv.CoreWebView2.Settings.IsZoomControlEnabled = false;
            this.MainWv.CoreWebView2.WebMessageReceived += delegate(object s, CoreWebView2WebMessageReceivedEventArgs e) {
                if (onWebMsg != null) {
                    try { onWebMsg(e.WebMessageAsJson); } catch { }
                }
            };
            this.MainWv.CoreWebView2.Navigate(startUri);

            await this.BgWv.EnsureCoreWebView2Async(this.SharedEnv);
            this.BgWv.CoreWebView2.IsMuted = true;
            this.BgWv.CoreWebView2.NewWindowRequested += delegate(object s, CoreWebView2NewWindowRequestedEventArgs e) {
                e.Handled = true;
            };
            this.AttachAuthSniffer(this.BgWv.CoreWebView2, "");

            if (onReady != null) onReady();
        } catch { }
    }

    public void PostJsonToMain(string jsonStr) {
        if (this.IsDisposed) return;
        if (this.InvokeRequired) {
            try {
                this.BeginInvoke((MethodInvoker)delegate { this.PostJsonToMain(jsonStr); });
            } catch { }
            return;
        }
        try {
            if (this.MainWv != null && this.MainWv.CoreWebView2 != null) {
                this.MainWv.CoreWebView2.PostWebMessageAsJson(jsonStr);
            }
        } catch { }
    }

    public void BeginReadCookies(string[] urls, Action<string> onDone) {
        if (this.IsDisposed) {
            if (onDone != null) onDone("[]");
            return;
        }
        if (this.InvokeRequired) {
            try {
                this.BeginInvoke((MethodInvoker)delegate { this.BeginReadCookies(urls, onDone); });
            } catch {
                if (onDone != null) onDone("[]");
            }
            return;
        }
        this.ReadCookiesInternalAsync(urls, onDone);
    }

    private async void ReadCookiesInternalAsync(string[] urls, Action<string> onDone) {
        try {
            if (this.MainWv == null || this.MainWv.CoreWebView2 == null || urls == null) {
                if (onDone != null) onDone("[]");
                return;
            }
            CoreWebView2CookieManager cm = this.MainWv.CoreWebView2.CookieManager;
            List<Dictionary<string, object>> list = new List<Dictionary<string, object>>();
            HashSet<string> seen = new HashSet<string>();
            DateTime epoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);

            for (int i = 0; i < urls.Length; i++) {
                string u = urls[i];
                if (string.IsNullOrEmpty(u)) continue;
                try {
                    List<CoreWebView2Cookie> cks = await cm.GetCookiesAsync(u);
                    if (cks == null) continue;
                    for (int j = 0; j < cks.Count; j++) {
                        CoreWebView2Cookie ck = cks[j];
                        string key = (ck.Domain ?? "") + "|" + (ck.Path ?? "/") + "|" + (ck.Name ?? "");
                        if (!seen.Add(key)) continue;
                        long expSec = 0;
                        if (!ck.IsSession) {
                            try {
                                expSec = (long)Math.Max(0, (ck.Expires.ToUniversalTime() - epoch).TotalSeconds);
                            } catch { expSec = 0; }
                        }
                        Dictionary<string, object> item = new Dictionary<string, object>();
                        item["name"] = ck.Name ?? "";
                        item["value"] = ck.Value ?? "";
                        item["domain"] = ck.Domain ?? "";
                        item["path"] = ck.Path ?? "/";
                        item["secure"] = ck.IsSecure;
                        item["httpOnly"] = ck.IsHttpOnly;
                        item["expires"] = expSec;
                        list.Add(item);
                    }
                } catch { }
            }
            JavaScriptSerializer ser = new JavaScriptSerializer();
            ser.MaxJsonLength = 8388608;
            if (onDone != null) onDone(ser.Serialize(list));
        } catch {
            if (onDone != null) onDone("[]");
        }
    }

    public void UpsertCookiesJson(string cookiesJson) {
        if (this.IsDisposed || string.IsNullOrEmpty(cookiesJson)) return;
        if (this.InvokeRequired) {
            try {
                this.BeginInvoke((MethodInvoker)delegate { this.UpsertCookiesJson(cookiesJson); });
            } catch { }
            return;
        }
        try {
            if (this.MainWv == null || this.MainWv.CoreWebView2 == null) return;
            CoreWebView2CookieManager cm = this.MainWv.CoreWebView2.CookieManager;
            JavaScriptSerializer ser = new JavaScriptSerializer();
            ser.MaxJsonLength = 8388608;
            List<Dictionary<string, object>> items = ser.Deserialize<List<Dictionary<string, object>>>(cookiesJson);
            if (items == null) return;
            DateTime epoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
            for (int i = 0; i < items.Count; i++) {
                Dictionary<string, object> it = items[i];
                if (it == null) continue;
                object nObj, vObj, dObj, pObj, sObj, hObj, eObj;
                string name = it.TryGetValue("name", out nObj) && nObj != null ? nObj.ToString() : "";
                string val = it.TryGetValue("value", out vObj) && vObj != null ? vObj.ToString() : "";
                string dom = it.TryGetValue("domain", out dObj) && dObj != null ? dObj.ToString() : "";
                string path = it.TryGetValue("path", out pObj) && pObj != null ? pObj.ToString() : "/";
                if (string.IsNullOrEmpty(name) || string.IsNullOrEmpty(dom)) continue;
                try {
                    CoreWebView2Cookie ck = cm.CreateCookie(name, val, dom, string.IsNullOrEmpty(path) ? "/" : path);
                    if (it.TryGetValue("secure", out sObj) && sObj is bool) ck.IsSecure = (bool)sObj;
                    if (it.TryGetValue("httpOnly", out hObj) && hObj is bool) ck.IsHttpOnly = (bool)hObj;
                    if (it.TryGetValue("expires", out eObj) && eObj != null) {
                        long expSec = Convert.ToInt64(eObj);
                        if (expSec > 0) {
                            ck.Expires = epoch.AddSeconds(expSec);
                        }
                    }
                    cm.AddOrUpdateCookie(ck);
                } catch { }
            }
        } catch { }
    }

    public void BeginSilentRefresh(string pid, string url, int timeoutMs, Action<string> onDone) {
        if (this.IsDisposed) {
            if (onDone != null) onDone("");
            return;
        }
        if (this.InvokeRequired) {
            try {
                this.BeginInvoke((MethodInvoker)delegate { this.BeginSilentRefresh(pid, url, timeoutMs, onDone); });
            } catch {
                if (onDone != null) onDone("");
            }
            return;
        }
        this.SilentRefreshInternalAsync(pid, url, timeoutMs, onDone);
    }

    private async void SilentRefreshInternalAsync(string pid, string url, int timeoutMs, Action<string> onDone) {
        string finalSrc = "";
        try {
            if (this.BgWv == null || this.BgWv.CoreWebView2 == null) {
                if (onDone != null) onDone("");
                return;
            }
            long startTicks = DateTime.UtcNow.Ticks;
            this.BgWv.CoreWebView2.IsMuted = true;
            this.BgWv.CoreWebView2.Navigate(url);
            int elapsed = 0;
            while (elapsed < timeoutMs) {
                await Task.Delay(250);
                elapsed += 250;
                if (this.HasWalletSince(pid, startTicks)) break;
                finalSrc = this.BgWv.CoreWebView2.Source ?? "";
                if (elapsed >= 1750) {
                    string low = finalSrc.ToLowerInvariant();
                    if (low.IndexOf("/login") >= 0 || low.IndexOf("/sign-in") >= 0 || low.IndexOf("/signin") >= 0) {
                        break;
                    }
                }
            }
            finalSrc = this.BgWv.CoreWebView2.Source ?? "";
            try { this.BgWv.CoreWebView2.Navigate("about:blank"); } catch { }
        } catch { }
        if (onDone != null) onDone(finalSrc);
    }

    public void OpenLoginWindow(string pid, string pName, string url, string lang, Action<string> onClosed) {
        if (this.IsDisposed) return;
        if (this.InvokeRequired) {
            try {
                this.BeginInvoke((MethodInvoker)delegate { this.OpenLoginWindow(pid, pName, url, lang, onClosed); });
            } catch { }
            return;
        }
        this.OpenLoginWindowInternalAsync(pid, pName, url, lang, onClosed);
    }

    private async void OpenLoginWindowInternalAsync(string pid, string pName, string url, string lang, Action<string> onClosed) {
        bool isEn = string.Equals(lang, "en", StringComparison.OrdinalIgnoreCase);
        try {
            Form existing;
            if (this._loginForms.TryGetValue(pid, out existing) && existing != null && !existing.IsDisposed) {
                existing.WindowState = FormWindowState.Normal;
                existing.BringToFront();
                existing.Activate();
                return;
            }

            double sc = this.GetScaleFactor();
            Form dlg = new Form();
            dlg.Text = isEn ? ("EL fair — " + pName + " One-Time Sign-In") : ("EL fair — " + pName + " 1회 로그인");
            dlg.Size = new Size((int)Math.Round(980 * sc), (int)Math.Round(720 * sc));
            dlg.MinimumSize = new Size((int)Math.Round(640 * sc), (int)Math.Round(520 * sc));
            dlg.StartPosition = FormStartPosition.CenterScreen;
            dlg.BackColor = Color.FromArgb(13, 15, 20);
            dlg.ForeColor = Color.FromArgb(240, 242, 247);
            if (this.Icon != null) dlg.Icon = this.Icon;
            dlg.HandleCreated += delegate { ApplyDarkTitleBar(dlg.Handle, true); };

            Panel topBar = new Panel();
            topBar.Dock = DockStyle.Top;
            topBar.Height = (int)Math.Round(44 * sc);
            topBar.BackColor = Color.FromArgb(19, 22, 30);
            topBar.Padding = new Padding((int)Math.Round(14 * sc), 0, (int)Math.Round(12 * sc), 0);

            Label infoLbl = new Label();
            infoLbl.Text = isEn ? (pName + " One-Time Sign-In — Balance syncs automatically and closes once signed in.") : (pName + " 최초 1회 로그인 — 로그인 완료 시 잔액이 자동 연동되고 창이 닫힙니다.");
            infoLbl.ForeColor = Color.FromArgb(215, 222, 236);
            infoLbl.Font = new Font("Segoe UI", 9.5F, FontStyle.Regular);
            infoLbl.Dock = DockStyle.Fill;
            infoLbl.TextAlign = ContentAlignment.MiddleLeft;

            Button doneBtn = new Button();
            doneBtn.Text = isEn ? "Connected · Close" : "연결 완료 · 닫기";
            doneBtn.Dock = DockStyle.Right;
            doneBtn.Width = (int)Math.Round(132 * sc);
            doneBtn.FlatStyle = FlatStyle.Flat;
            doneBtn.FlatAppearance.BorderColor = Color.FromArgb(56, 189, 248);
            doneBtn.FlatAppearance.BorderSize = 1;
            doneBtn.BackColor = Color.FromArgb(20, 44, 62);
            doneBtn.ForeColor = Color.FromArgb(186, 230, 253);
            doneBtn.Font = new Font("Segoe UI", 9.0F, FontStyle.Bold);
            doneBtn.Cursor = Cursors.Hand;
            doneBtn.Click += delegate {
                try { if (!dlg.IsDisposed) dlg.Close(); } catch { }
            };

            topBar.Controls.Add(infoLbl);
            topBar.Controls.Add(doneBtn);

            WebView2 loginWv = new WebView2();
            loginWv.Dock = DockStyle.Fill;
            loginWv.DefaultBackgroundColor = Color.FromArgb(13, 15, 20);

            dlg.Controls.Add(loginWv);
            dlg.Controls.Add(topBar);

            this._loginForms[pid] = dlg;
            dlg.FormClosed += delegate {
                this._loginForms.Remove(pid);
                try { loginWv.Dispose(); } catch { }
                if (onClosed != null) {
                    try { onClosed(pid); } catch { }
                }
            };

            dlg.Show();
            await loginWv.EnsureCoreWebView2Async(this.SharedEnv);
            this.AttachAuthSniffer(loginWv.CoreWebView2, pid);

            loginWv.CoreWebView2.NewWindowRequested += async delegate(object s2, CoreWebView2NewWindowRequestedEventArgs e2) {
                CoreWebView2Deferral deferral = e2.GetDeferral();
                try {
                    Form pop = new Form();
                    pop.Text = isEn ? (pName + " — Sign In") : (pName + " — 인증");
                    pop.Size = new Size((int)Math.Round(540 * sc), (int)Math.Round(680 * sc));
                    pop.StartPosition = FormStartPosition.CenterParent;
                    pop.BackColor = Color.FromArgb(16, 18, 24);
                    if (this.Icon != null) pop.Icon = this.Icon;
                    pop.HandleCreated += delegate { ApplyDarkTitleBar(pop.Handle, true); };

                    WebView2 popWv = new WebView2();
                    popWv.Dock = DockStyle.Fill;
                    pop.Controls.Add(popWv);
                    pop.FormClosed += delegate {
                        try { popWv.Dispose(); } catch { }
                    };
                    pop.Show(dlg);

                    await popWv.EnsureCoreWebView2Async(this.SharedEnv);
                    this.AttachAuthSniffer(popWv.CoreWebView2, pid);
                    popWv.CoreWebView2.WindowCloseRequested += delegate {
                        try { if (!pop.IsDisposed) pop.Close(); } catch { }
                    };
                    e2.NewWindow = popWv.CoreWebView2;
                    e2.Handled = true;
                } catch {
                } finally {
                    deferral.Complete();
                }
            };

            loginWv.CoreWebView2.Navigate(url);
        } catch { }
    }

    public void CloseLoginWindowDelayed(string pid, int delayMs) {
        if (this.IsDisposed || string.IsNullOrEmpty(pid)) return;
        if (this.InvokeRequired) {
            try {
                this.BeginInvoke((MethodInvoker)delegate { this.CloseLoginWindowDelayed(pid, delayMs); });
            } catch { }
            return;
        }
        this.CloseLoginInternalAsync(pid, delayMs);
    }

    private async void CloseLoginInternalAsync(string pid, int delayMs) {
        try {
            if (delayMs > 0) await Task.Delay(delayMs);
            Form dlg;
            if (this._loginForms.TryGetValue(pid, out dlg) && dlg != null && !dlg.IsDisposed) {
                dlg.Close();
            }
        } catch { }
    }
}
"""


def _ensure_visible_on_screens(x: int, y: int, w: int, h: int, WF) -> tuple[int, int]:
    """다중 모니터 환경에서 저장된 좌표가 화면 밖으로 벗어났을 경우 주 모니터 안으로 복원합니다."""
    try:
        for scr in WF.Screen.AllScreens:
            b = scr.WorkingArea
            overlap_x = min(x + w, b.Right) - max(x, b.Left)
            overlap_y = min(y + h, b.Bottom) - max(y, b.Top)
            if overlap_x >= 120 and overlap_y >= 120:
                return (x, y)
    except Exception:
        pass
    wa = WF.Screen.PrimaryScreen.WorkingArea
    return (max(20, wa.Right - w - 28), max(20, wa.Top + 36))


def run_macos_widget(initial_x: int | None = None, initial_y: int | None = None) -> None:
    """macOS native WKWebView translucent 9:16 desktop widget via pywebview (Cocoa)."""
    import webview

    cfg = load_saved_config()
    always_on_top = bool(cfg.get("alwaysOnTop", True))
    api = WidgetApi()

    saved_size = cfg.get("windowSize")
    if (
        isinstance(saved_size, list)
        and len(saved_size) == 2
        and os.environ.get("EL_WIDGET_IGNORE_SAVED_SIZE") != "1"
    ):
        init_w = max(276, int(saved_size[0]))
        init_h = max(490, int(saved_size[1]))
    else:
        init_w, init_h = TARGET_W, TARGET_H

    sx: int | None = int(initial_x) if initial_x is not None else None
    sy: int | None = int(initial_y) if initial_y is not None else None
    if sx is None or sy is None:
        saved_pos = cfg.get("windowPos")
        if isinstance(saved_pos, list) and len(saved_pos) == 2:
            sx, sy = int(saved_pos[0]), int(saved_pos[1])

    stop_evt = threading.Event()
    win_holder: dict[str, object] = {"win": None}
    login_wins: dict[str, object] = {}
    mac_cpp_state = {"open": False, "panel_w": 280}

    def send_to_js(payload: dict) -> None:
        w = win_holder.get("win")
        if w is None:
            return
        try:
            msg_json = json.dumps(payload, ensure_ascii=False)
            js_arg = json.dumps(msg_json, ensure_ascii=False)
            w.evaluate_js(f"window.__elDispatchHostMessage && window.__elDispatchHostMessage({js_arg})")
        except Exception:
            pass

    api.attach_form(None, send_js_cb=send_to_js)

    def persist_geometry() -> None:
        w = win_holder.get("win")
        if w is None:
            return
        try:
            cur_cfg = load_saved_config()
            save_w = int(w.width)
            if mac_cpp_state["open"]:
                zoom = max(0.65, int(w.height) / float(TARGET_H))
                save_w = max(276, int(round(save_w - mac_cpp_state["panel_w"] * zoom)))
            cur_cfg["windowPos"] = [int(w.x), int(w.y)]
            cur_cfg["windowSize"] = [save_w, int(w.height)]
            save_config_file(cur_cfg)
        except Exception:
            pass

    def close_win_threadsafe() -> None:
        w = win_holder.get("win")
        if w is None:
            return
        try:
            persist_geometry()
            w.destroy()
        except Exception:
            pass

    def open_mac_login(pid: str, custom_url: str = "", custom_name: str = "", lang: str = "") -> dict:
        clean_pid = (pid or "").strip().lower()
        url = (custom_url or "").strip() if str(custom_url or "").strip().startswith(("https://", "http://")) else PLATFORM_LOGIN_URLS.get(clean_pid, "")
        if not url:
            cfg_tmp = load_saved_config()
            for cp in (cfg_tmp.get("customPlatforms") or []):
                if isinstance(cp, dict) and str(cp.get("id") or "").lower() == clean_pid and str(cp.get("url") or "").startswith(("https://", "http://")):
                    url = str(cp["url"]).strip()
                    if not custom_name:
                        custom_name = str(cp.get("name") or "")
                    break
        if not url:
            return {"ok": False, "error": f"unsupported-login-platform:{clean_pid}"}

        eff_lang = (lang or "").strip().lower()
        if eff_lang not in ("ko", "en"):
            eff_lang = str(load_saved_config().get("lang") or "ko").lower()
        p_name = (custom_name or "").strip() or PLATFORM_DISPLAY_NAMES.get(clean_pid, clean_pid)
        if eff_lang == "en":
            p_name = re.sub(r"^[가-힣]+\s*\(([^)]+)\)$", r"\1", p_name).replace("(공식)", "(Official)")

        title = f"EL fair — {p_name} One-Time Sign-In" if eff_lang == "en" else f"EL fair — {p_name} 1회 로그인"
        try:
            existing = login_wins.get(clean_pid)
            if existing is not None:
                try:
                    existing.restore()
                    return {"ok": True, "platformId": clean_pid, "url": url}
                except Exception:
                    login_wins.pop(clean_pid, None)

            dlg = webview.create_window(title, url=url, width=1020, height=740, resizable=True)
            login_wins[clean_pid] = dlg

            def _on_login_closed():
                login_wins.pop(clean_pid, None)

                def _bg_after():
                    res = api.sync_all_wallets(target_subset=[clean_pid], allow_silent_wv=False)
                    send_to_js({"event": "liveBalancesPushed", "data": res})

                threading.Thread(target=_bg_after, daemon=True).start()

            dlg.events.closed += _on_login_closed
            return {"ok": True, "platformId": clean_pid, "url": url}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    class MacBridge:
        def post_message(self, raw_json: str) -> None:
            try:
                msg = json.loads(raw_json)
                if isinstance(msg, str):
                    msg = json.loads(msg)
            except Exception:
                return
            if not isinstance(msg, dict):
                return

            cmd = msg.get("cmd")
            req_id = msg.get("reqId")
            w = win_holder.get("win")

            if cmd in ("drag", "resize"):
                return
            elif cmd == "setCppDock":
                want_open = bool(msg.get("open", False))
                panel_w = max(200, min(420, int(msg.get("panelW", 280))))
                if w is not None and want_open != mac_cpp_state["open"]:
                    try:
                        zoom = max(0.65, int(w.height) / float(TARGET_H))
                        delta = int(round(panel_w * zoom))
                        new_w = (int(w.width) + delta) if want_open else max(276, int(w.width) - delta)
                        w.resize(new_w, int(w.height))
                    except Exception:
                        pass
                mac_cpp_state["open"] = want_open
                mac_cpp_state["panel_w"] = panel_w
                if req_id:
                    send_to_js({"reqId": req_id, "data": {"ok": True, "open": want_open}})
            elif cmd == "resetSize":
                if w is not None:
                    try:
                        eff_w = TARGET_W + (mac_cpp_state["panel_w"] if mac_cpp_state["open"] else 0)
                        w.resize(eff_w, TARGET_H)
                        persist_geometry()
                    except Exception:
                        pass
                if req_id:
                    send_to_js({"reqId": req_id, "data": {"ok": True}})
            elif cmd == "minimize":
                if w is not None:
                    try:
                        w.minimize()
                    except Exception:
                        pass
            elif cmd == "close":
                close_win_threadsafe()
            elif cmd == "setOnTop":
                flag = bool(msg.get("value", True))
                if w is not None:
                    try:
                        w.on_top = flag
                    except Exception:
                        pass
                api.set_on_top(flag)
                if req_id:
                    send_to_js({"reqId": req_id, "data": {"ok": True, "onTop": flag}})
            elif cmd == "openExternal":
                res = api.open_external_url(str(msg.get("url") or ""))
                if req_id:
                    send_to_js({"reqId": req_id, "data": res})
            elif cmd == "loginPlatform":
                pid = str(msg.get("platformId") or "")
                c_url = str(msg.get("url") or "")
                c_name = str(msg.get("name") or "")
                c_lang = str(msg.get("lang") or "")
                res = open_mac_login(pid, custom_url=c_url, custom_name=c_name, lang=c_lang)
                if req_id:
                    send_to_js({"reqId": req_id, "data": res})
            elif cmd == "saveState":
                res = api.save_state(msg.get("state") or {})
                if req_id:
                    send_to_js({"reqId": req_id, "data": res})
            elif cmd == "getState":
                send_to_js({"reqId": req_id, "data": api.get_state()})
            elif cmd == "syncDirect":
                def _bg_direct():
                    res = api.sync_direct()
                    send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_direct, daemon=True).start()
            elif cmd in ("syncWallets", "syncBrowser"):
                def _bg_wallets():
                    res = api.sync_all_wallets(allow_silent_wv=False)
                    send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_wallets, daemon=True).start()
            elif cmd == "syncPricing":
                force_flag = bool(msg.get("force", False))
                def _bg_pricing():
                    res = api.sync_live_pricing(force=force_flag)
                    if req_id:
                        send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_pricing, daemon=True).start()
            elif cmd == "reconnectPlatforms":
                targets = msg.get("platforms") if isinstance(msg.get("platforms"), list) else None
                def _bg_reconn():
                    res = api.sync_all_wallets(target_subset=targets or None, allow_silent_wv=False)
                    still_disc = [p for p in (res.get("disconnected") or []) if (not targets or p in targets)]
                    if still_disc:
                        open_mac_login(still_disc[0])
                    send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_reconn, daemon=True).start()
            elif cmd == "checkUpdate":
                def _bg_chk():
                    info = api.check_remote_update_silent()
                    if req_id:
                        send_to_js({"reqId": req_id, "data": info or {"available": False}})
                threading.Thread(target=_bg_chk, daemon=True).start()
            elif cmd == "startUpdate":
                def _bg_upd():
                    def _on_prog(pct: int):
                        send_to_js({"event": "updateProgress", "data": {"percent": pct}})
                    res = api.perform_update(_on_prog, close_win_threadsafe)
                    if req_id:
                        send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_upd, daemon=True).start()

    def _bg_pricing_watcher() -> None:
        if stop_evt.wait(1.5):
            return
        while not stop_evt.is_set():
            try:
                res = api.sync_live_pricing(force=False)
                if res.get("pricing"):
                    send_to_js({"event": "remotePricingUpdated", "data": res["pricing"]})
            except Exception:
                pass
            if stop_evt.wait(PRICING_SYNC_INTERVAL_SEC):
                break

    def _bg_update_watcher() -> None:
        if stop_evt.wait(2.5):
            return
        while not stop_evt.is_set():
            info = api.check_remote_update_silent()
            if info and info.get("available"):
                send_to_js({"event": "updateAvailable", "data": info})
            if stop_evt.wait(UPDATE_CHECK_INTERVAL_SEC):
                break

    def _bg_config_watcher() -> None:
        last_rev = load_saved_config().get("externalRevision", 0)
        while not stop_evt.wait(1.0):
            try:
                cur = load_saved_config()
                rev = cur.get("externalRevision", 0)
                if rev and rev != last_rev:
                    last_rev = rev
                    send_to_js({"event": "externalStateUpdated", "data": api.get_state()})
            except Exception:
                pass

    def _bg_auto_sync_watcher() -> None:
        while not stop_evt.wait(AUTO_SYNC_INTERVAL_SEC):
            try:
                res = api.sync_all_wallets(allow_silent_wv=False)
                if res and (res.get("updates") or res.get("disconnected") is not None):
                    send_to_js({"event": "liveBalancesPushed", "data": res})
            except Exception:
                pass

    target_uri = UI_HTML.as_uri() + "?desktop=1&mac=1"
    win_kwargs: dict[str, object] = {
        "title": "EL fair",
        "url": target_uri,
        "width": init_w,
        "height": init_h,
        "min_size": (276, 490),
        "frameless": True,
        "easy_drag": False,
        "transparent": True,
        "resizable": True,
        "on_top": always_on_top,
        "js_api": MacBridge(),
    }
    if sx is not None and sy is not None:
        win_kwargs["x"] = sx
        win_kwargs["y"] = sy

    win = webview.create_window(**win_kwargs)
    win_holder["win"] = win

    def _on_closed():
        stop_evt.set()
        persist_geometry()

    win.events.closed += _on_closed

    def _on_started():
        threading.Thread(target=_bg_pricing_watcher, daemon=True).start()
        threading.Thread(target=_bg_update_watcher, daemon=True).start()
        threading.Thread(target=_bg_config_watcher, daemon=True).start()
        threading.Thread(target=_bg_auto_sync_watcher, daemon=True).start()

    wk_dir = LOCAL_DATA_DIR / "WKWebView_Data"
    wk_dir.mkdir(parents=True, exist_ok=True)
    try:
        webview.start(_on_started, private_mode=False, storage_path=str(wk_dir))
    except TypeError:
        webview.start(_on_started, private_mode=False)


def run_desktop_widget(initial_x: int | None = None, initial_y: int | None = None) -> None:
    wait_pid_str = (os.environ.get("EL_WIDGET_WAIT_PID") or "").strip()
    if wait_pid_str.isdigit():
        _wait_for_pid_exit(int(wait_pid_str), timeout=15.0)

    if sys.platform == "darwin":
        run_macos_widget(initial_x=initial_x, initial_y=initial_y)
        return

    try:
        import clr
    except Exception:
        os.environ["PYTHONNET_RUNTIME"] = "netfx"
        import clr

    def _resolve_wv2_path(rel_item: str) -> str:
        bundled = BUNDLE_DIR / "webview_lib" / rel_item
        if bundled.exists():
            return str(bundled)
        from webview.util import interop_dll_path
        return interop_dll_path(rel_item)

    clr.AddReference("System")
    clr.AddReference("System.Core")
    clr.AddReference("System.Drawing")
    clr.AddReference("System.Windows.Forms")
    clr.AddReference("System.Web.Extensions")
    clr.AddReference("Microsoft.CSharp")
    wv_core_dll = _resolve_wv2_path("Microsoft.Web.WebView2.Core.dll")
    wv_forms_dll = _resolve_wv2_path("Microsoft.Web.WebView2.WinForms.dll")
    clr.AddReference(wv_core_dll)
    clr.AddReference(wv_forms_dll)

    for plat in ("win-arm64", "win-x64", "win-x86"):
        try:
            dll_dir = _resolve_wv2_path(str(Path("runtimes") / plat / "native"))
            if not os.path.isdir(dll_dir):
                dll_dir = _resolve_wv2_path(plat)
            if os.path.isdir(dll_dir):
                os.environ["Path"] += ";" + dll_dir
        except Exception:
            pass

    import System
    from System.CodeDom.Compiler import CompilerParameters
    import System.Drawing as SD
    import System.Windows.Forms as WF
    from Microsoft.CSharp import CSharpCodeProvider

    cp = CompilerParameters()
    cp.GenerateInMemory = True
    cp.ReferencedAssemblies.Add("System.dll")
    cp.ReferencedAssemblies.Add("System.Core.dll")
    cp.ReferencedAssemblies.Add("System.Drawing.dll")
    cp.ReferencedAssemblies.Add("System.Windows.Forms.dll")
    cp.ReferencedAssemblies.Add("System.Web.Extensions.dll")
    cp.ReferencedAssemblies.Add(wv_core_dll)
    cp.ReferencedAssemblies.Add(wv_forms_dll)
    comp = CSharpCodeProvider().CompileAssemblyFromSource(cp, CSHARP_GLASS_FORM)
    if comp.Errors.HasErrors:
        errs = "; ".join(str(e) for e in comp.Errors)
        raise RuntimeError(f"DCompGlassForm compile failed: {errs}")
    GlassFormType = comp.CompiledAssembly.GetType("DCompGlassForm")

    cfg = load_saved_config()
    always_on_top = bool(cfg.get("alwaysOnTop", True))
    api = WidgetApi()

    def sta_entry() -> None:
        WF.Application.EnableVisualStyles()
        WF.Application.SetCompatibleTextRenderingDefault(False)

        form = System.Activator.CreateInstance(GlassFormType)
        form.Text = "EL fair"
        if ICON_PATH.is_file():
            try:
                form.Icon = SD.Icon(str(ICON_PATH))
            except Exception:
                pass
        form.TopMost = always_on_top
        api.attach_form(form)

        scale = form.GetScaleFactor()
        default_w = int(round(TARGET_W * scale))
        default_h = int(round(TARGET_H * scale))
        min_w = int(round(276 * scale))
        min_h = int(round(490 * scale))
        form.MinimumSize = SD.Size(min_w, min_h)

        saved_size = cfg.get("windowSize")
        if (
            isinstance(saved_size, list)
            and len(saved_size) == 2
            and os.environ.get("EL_WIDGET_IGNORE_SAVED_SIZE") != "1"
        ):
            init_w = max(min_w, int(saved_size[0]))
            init_h = max(min_h, int(saved_size[1]))
        else:
            init_w, init_h = default_w, default_h
        form.Size = SD.Size(init_w, init_h)

        if initial_x is not None and initial_y is not None:
            form.StartPosition = WF.FormStartPosition.Manual
            form.Location = SD.Point(int(initial_x), int(initial_y))
        else:
            saved_pos = cfg.get("windowPos")
            if isinstance(saved_pos, list) and len(saved_pos) == 2:
                sx, sy = _ensure_visible_on_screens(int(saved_pos[0]), int(saved_pos[1]), init_w, init_h, WF)
            else:
                wa = WF.Screen.PrimaryScreen.WorkingArea
                sx, sy = max(20, wa.Right - init_w - 28), max(20, wa.Top + 36)
            form.StartPosition = WF.FormStartPosition.Manual
            form.Location = SD.Point(sx, sy)

        WEBVIEW2_DATA_DIR.mkdir(parents=True, exist_ok=True)
        stop_evt = threading.Event()
        win_cpp_state = {"open": False, "panel_w": 280}

        def persist_geometry() -> None:
            try:
                if form.WindowState == WF.FormWindowState.Normal:
                    cur_cfg = load_saved_config()
                    save_w = int(form.Size.Width)
                    if win_cpp_state["open"]:
                        zoom = max(0.65, form.Size.Height / float(TARGET_H))
                        save_w = max(min_w, int(round(save_w - win_cpp_state["panel_w"] * zoom)))
                    cur_cfg["windowPos"] = [form.Location.X, form.Location.Y]
                    cur_cfg["windowSize"] = [save_w, form.Size.Height]
                    save_config_file(cur_cfg)
            except Exception:
                pass

        def send_to_js(payload: dict) -> None:
            try:
                msg_str = json.dumps(payload, ensure_ascii=False)
                form.PostJsonToMain(msg_str)
            except Exception:
                pass

        api.attach_form(form, send_js_cb=send_to_js)

        def close_form_threadsafe() -> None:
            def _do_close():
                try:
                    if not form.IsDisposed:
                        form.Close()
                except Exception:
                    pass

            try:
                if form.IsHandleCreated and not form.IsDisposed:
                    form.BeginInvoke(WF.MethodInvoker(_do_close))
            except Exception:
                pass

        def _bg_pricing_watcher() -> None:
            # 시작 1.5초 후 GitHub pricing.json + 지크 실시간 화질·단가 무음 반영 -> 이후 30분마다 조용히 갱신 (재설치·팝업 없음)
            if stop_evt.wait(1.5):
                return
            while not stop_evt.is_set():
                try:
                    res = api.sync_live_pricing(force=False)
                    if res.get("pricing"):
                        send_to_js({"event": "remotePricingUpdated", "data": res["pricing"]})
                except Exception:
                    pass
                if stop_evt.wait(PRICING_SYNC_INTERVAL_SEC):
                    break

        def _bg_update_watcher() -> None:
            # 시작 2.5초 후 첫 업데이트 체크 -> 이후 6시간마다 조용히 반복
            if stop_evt.wait(2.5):
                return
            while not stop_evt.is_set():
                info = api.check_remote_update_silent()
                if info and info.get("available"):
                    send_to_js({"event": "updateAvailable", "data": info})
                if stop_evt.wait(UPDATE_CHECK_INTERVAL_SEC):
                    break

        def _bg_config_watcher() -> None:
            """외부 에이전트·CLI·MCP가 잔액이나 보유 사이트 설정을 바꾸면 1초 내로 위젯 화면에 즉시 반영합니다."""
            last_rev = load_saved_config().get("externalRevision", 0)
            while not stop_evt.wait(1.0):
                try:
                    cur = load_saved_config()
                    rev = cur.get("externalRevision", 0)
                    if rev and rev != last_rev:
                        last_rev = rev
                        send_to_js({"event": "externalStateUpdated", "data": api.get_state()})
                except Exception:
                    pass

        def _bg_auto_sync_watcher() -> None:
            """창 열림·팝업 없는 무음 Keep-Alive로 보유 사이트 세션을 연장하고 잔액을 3분 주기로 자동 갱신합니다."""
            while not stop_evt.wait(AUTO_SYNC_INTERVAL_SEC):
                try:
                    res = api.sync_all_wallets(allow_silent_wv=True)
                    if res and (res.get("updates") or res.get("disconnected") is not None):
                        send_to_js({"event": "liveBalancesPushed", "data": res})
                except Exception:
                    pass

        def on_web_message_raw(raw_json: str) -> None:
            try:
                msg = json.loads(raw_json)
                if isinstance(msg, str):
                    msg = json.loads(msg)
            except Exception:
                return
            if not isinstance(msg, dict):
                return

            cmd = msg.get("cmd")
            req_id = msg.get("reqId")

            if cmd == "drag":
                form.StartNativeDrag()
                persist_geometry()
            elif cmd == "resize":
                hit = int(msg.get("hit", 17))
                form.StartNativeResize(hit)
                persist_geometry()
            elif cmd == "setCppDock":
                want_open = bool(msg.get("open", False))
                panel_w = max(200, min(420, int(msg.get("panelW", 280))))
                if want_open != win_cpp_state["open"]:
                    sc = form.GetScaleFactor()
                    zoom = max(0.65, form.Size.Height / float(TARGET_H))
                    delta = int(round(panel_w * zoom))
                    if want_open:
                        new_min_w = int(round((276 + round(panel_w * 276 / TARGET_W)) * sc))
                        form.MinimumSize = SD.Size(new_min_w, min_h)
                        new_w = form.Size.Width + delta
                        form.Size = SD.Size(new_w, form.Size.Height)
                        try:
                            scr = WF.Screen.FromControl(form).WorkingArea
                            if form.Location.X + new_w > scr.Right:
                                new_x = max(scr.Left + 8, scr.Right - new_w - 8)
                                form.Location = SD.Point(new_x, form.Location.Y)
                        except Exception:
                            pass
                    else:
                        form.MinimumSize = SD.Size(min_w, min_h)
                        new_w = max(min_w, form.Size.Width - delta)
                        form.Size = SD.Size(new_w, form.Size.Height)
                    win_cpp_state["open"] = want_open
                    win_cpp_state["panel_w"] = panel_w
                if req_id:
                    send_to_js({"reqId": req_id, "data": {"ok": True, "open": want_open}})
            elif cmd == "resetSize":
                sc = form.GetScaleFactor()
                eff_w = TARGET_W + (win_cpp_state["panel_w"] if win_cpp_state["open"] else 0)
                form.Size = SD.Size(int(round(eff_w * sc)), int(round(TARGET_H * sc)))
                persist_geometry()
                if req_id:
                    send_to_js({"reqId": req_id, "data": {"ok": True}})
            elif cmd == "minimize":
                form.WindowState = WF.FormWindowState.Minimized
            elif cmd == "close":
                persist_geometry()
                form.Close()
            elif cmd == "setOnTop":
                flag = bool(msg.get("value", True))
                form.TopMost = flag
                api.set_on_top(flag)
                if req_id:
                    send_to_js({"reqId": req_id, "data": {"ok": True, "onTop": flag}})
            elif cmd == "openExternal":
                res = api.open_external_url(str(msg.get("url") or ""))
                if req_id:
                    send_to_js({"reqId": req_id, "data": res})
            elif cmd == "loginPlatform":
                pid = str(msg.get("platformId") or "")
                c_url = str(msg.get("url") or "")
                c_name = str(msg.get("name") or "")
                c_lang = str(msg.get("lang") or "")
                res = api.open_platform_login(pid, custom_url=c_url, custom_name=c_name, lang=c_lang)
                if req_id:
                    send_to_js({"reqId": req_id, "data": res})
            elif cmd == "saveState":
                res = api.save_state(msg.get("state") or {})
                if req_id:
                    send_to_js({"reqId": req_id, "data": res})
            elif cmd == "getState":
                send_to_js({"reqId": req_id, "data": api.get_state()})
            elif cmd == "syncDirect":
                def _bg_direct():
                    res = api.sync_direct()
                    send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_direct, daemon=True).start()
            elif cmd in ("syncWallets", "syncBrowser"):
                def _bg_wallets():
                    res = api.sync_all_wallets(allow_silent_wv=True)
                    send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_wallets, daemon=True).start()
            elif cmd == "syncPricing":
                force_flag = bool(msg.get("force", False))
                def _bg_pricing():
                    res = api.sync_live_pricing(force=force_flag)
                    if req_id:
                        send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_pricing, daemon=True).start()
            elif cmd == "reconnectPlatforms":
                targets = msg.get("platforms") if isinstance(msg.get("platforms"), list) else None
                def _bg_reconn():
                    res = api.reconnect_platforms(targets)
                    send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_reconn, daemon=True).start()
            elif cmd == "checkUpdate":
                def _bg_chk():
                    info = api.check_remote_update_silent()
                    if req_id:
                        send_to_js({"reqId": req_id, "data": info or {"available": False}})
                threading.Thread(target=_bg_chk, daemon=True).start()
            elif cmd == "startUpdate":
                def _bg_upd():
                    def _on_prog(pct: int):
                        send_to_js({"event": "updateProgress", "data": {"percent": pct}})
                    res = api.perform_update(_on_prog, close_form_threadsafe)
                    if req_id:
                        send_to_js({"reqId": req_id, "data": res})
                threading.Thread(target=_bg_upd, daemon=True).start()

        def on_wvs_ready() -> None:
            api.seed_vault_cookies_into_webview2()
            threading.Thread(target=_bg_pricing_watcher, daemon=True).start()
            threading.Thread(target=_bg_update_watcher, daemon=True).start()
            threading.Thread(target=_bg_config_watcher, daemon=True).start()
            threading.Thread(target=_bg_auto_sync_watcher, daemon=True).start()

        def on_closed(sender, args) -> None:
            stop_evt.set()
            WF.Application.ExitThread()

        form.FormClosed += on_closed
        form.Show()
        target_uri = UI_HTML.as_uri() + "?desktop=1"
        form.InitWebViews(
            str(WEBVIEW2_DATA_DIR),
            target_uri,
            System.Action[System.String](on_web_message_raw),
            System.Action[System.String, System.String, System.String](api.handle_intercepted_auth),
            System.Action(on_wvs_ready),
        )
        WF.Application.Run(form)

    sta = System.Threading.Thread(System.Threading.ThreadStart(sta_entry))
    sta.SetApartmentState(System.Threading.ApartmentState.STA)
    sta.Start()
    sta.Join()


def main() -> None:
    agent_cmds = {
        "probe", "configure", "set-balance", "deduct", "add-platform", "remove-platform",
        "sync", "sync-pricing", "install-skill", "launch",
        "cpp-status", "cpp-set", "cpp-add", "cpp-done", "cpp-remove",
        "--help", "-h",
    }
    if len(sys.argv) > 1 and sys.argv[1] in agent_cmds:
        try:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        import setup_agent
        raise SystemExit(setup_agent.main())

    pos_x = int(os.environ["EL_WIDGET_X"]) if "EL_WIDGET_X" in os.environ else None
    pos_y = int(os.environ["EL_WIDGET_Y"]) if "EL_WIDGET_Y" in os.environ else None
    run_desktop_widget(initial_x=pos_x, initial_y=pos_y)


if __name__ == "__main__":
    main()
