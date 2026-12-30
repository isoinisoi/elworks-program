"""Standalone Native WebView2 Session Vault & Direct Keep-Alive Engine for EL fair.

Zero external browser (Chrome/Edge) or browser-CLI dependency.
1. Uses EL fair's own embedded WebView2 persistent profile (`%LOCALAPPDATA%\\EL_fair\\WV2_Profile`)
   and `CoreWebView2CookieManager` (including `HttpOnly` cookies) + Windows DPAPI-encrypted
   `session_vault.bin` for captured SPA tokens/headers.
2. Normal sync & 3-minute keep-alive run 100% invisibly over Python HTTPS (`CookieJar` syncing
   rotated `Set-Cookie` tokens back into WebView2's `CookieManager` so sessions stay alive).
3. If an SPA JWT (`gentri` 12h, `newtake` 6.2d, etc.) rotates, `EL fair`'s hidden muted offscreen
   `WebView2` (`Visible=False`, `IsMuted=True`) silently refreshes the token with zero window/popup.
4. Only when a previously connected platform genuinely loses authentication (`401/403` / redirected
   to login) is it reported in `disconnected`, prompting a 1-click in-app WebView2 re-login.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import ctypes
import datetime as dt
import http.cookiejar
import json
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

if os.name == "nt":
    from ctypes import wintypes

from mcp_bridge import extract_balance_from_payload

UA_EDG = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/136.0.0.0 Safari/537.36 Edg/136.0.0.0"
)

_VAULT_LOCK = threading.Lock()

PLATFORM_LOGIN_URLS: dict[str, str] = {
    "zcre": "https://www.zcre.co.kr/studio/video",
    "gentri": "https://gentri.ai/works",
    "dropshot": "https://aistudio.dropshot.io/ko",
    "morphic": "https://studio.morphic.com/home",
    "higgsfield": "https://higgsfield.ai",
    "newtake": "https://www.newtake.ai/ko",
    "pollo": "https://pollo.ai/app",
    "freepik": "https://www.freepik.com/pikaso",
    "krea": "https://www.krea.ai",
    "seaart": "https://www.seaart.ai",
    "fal": "https://fal.ai/dashboard",
    "replicate": "https://replicate.com/account/billing",
    "wavespeed": "https://wavespeed.ai/dashboard",
    "together": "https://api.together.ai/settings/billing",
    "siliconflow": "https://cloud.siliconflow.cn/account/ak",
    "runway": "https://app.runwayml.com",
    "kling": "https://app.klingai.com",
    "luma": "https://dream-machine.lumalabs.ai",
    "hailuo": "https://hailuoai.video",
    "pixverse": "https://app.pixverse.ai",
    "pika": "https://pika.art",
    "vidu": "https://www.vidu.com",
    "sora": "https://sora.com",
    "veo": "https://labs.google/fx/tools/flow",
    "hedra": "https://www.hedra.com/app",
}

PLATFORM_COOKIE_ORIGINS: dict[str, tuple[str, ...]] = {
    "zcre": ("https://www.zcre.co.kr", "https://clerk.zcre.co.kr", "https://zcre.co.kr"),
    "gentri": ("https://gentri.ai",),
    "dropshot": ("https://aistudio.dropshot.io", "https://api.aistudio.dropshot.io"),
    "morphic": ("https://studio.morphic.com", "https://api.morphic.com", "https://clerk.morphic.com"),
    "higgsfield": ("https://higgsfield.ai", "https://clerk.higgsfield.ai", "https://fnf-api-gw.higgsfield.ai"),
    "newtake": ("https://www.newtake.ai", "https://api2.newtake.tv"),
}


# ==============================================================================
# Windows DPAPI Local Encryption (tied to current Windows user account)
# ==============================================================================

if os.name == "nt":
    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_char)),
        ]


def _dpapi_encrypt(raw_bytes: bytes) -> bytes:
    if os.name != "nt":
        return raw_bytes
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    blob_in = _DATA_BLOB(len(raw_bytes), buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptProtectData(ctypes.byref(blob_in), "EL_fair_vault", None, None, None, 0x01, ctypes.byref(blob_out)):
        raise OSError("DPAPI CryptProtectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_decrypt(enc_bytes: bytes) -> bytes:
    if os.name != "nt":
        return enc_bytes
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    blob_in = _DATA_BLOB(len(enc_bytes), buf)
    blob_out = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x01, ctypes.byref(blob_out)):
        raise OSError("DPAPI CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def load_vault(vault_path: Path) -> dict:
    with _VAULT_LOCK:
        if not vault_path.is_file():
            return {"cookies": [], "tokens": {}, "capturedHeaders": {}, "wvConnectedPlatforms": []}
        try:
            raw = _dpapi_decrypt(vault_path.read_bytes())
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict):
                data.pop("connectedPlatforms", None)
                if not isinstance(data.get("wvConnectedPlatforms"), list):
                    data["wvConnectedPlatforms"] = []
                return data
        except Exception:
            pass
        return {"cookies": [], "tokens": {}, "capturedHeaders": {}, "wvConnectedPlatforms": []}


def save_vault(vault_path: Path, data: dict) -> bool:
    with _VAULT_LOCK:
        try:
            data.pop("connectedPlatforms", None)
            vault_path.parent.mkdir(parents=True, exist_ok=True)
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            enc = _dpapi_encrypt(raw)
            tmp = vault_path.with_suffix(".bin.tmp")
            tmp.write_bytes(enc)
            if os.name != "nt":
                try:
                    os.chmod(str(tmp), 0o600)
                except Exception:
                    pass
            os.replace(str(tmp), str(vault_path))
            return True
        except Exception:
            return False


def build_cookie_jar(cookie_list: list[dict]) -> http.cookiejar.CookieJar:
    jar = http.cookiejar.CookieJar()
    now_ts = int(time.time())
    for c in (cookie_list or []):
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "")
        value = str(c.get("value") or "")
        domain = str(c.get("domain") or "")
        if not name or not domain:
            continue
        exp = c.get("expires")
        expires_int = int(exp) if isinstance(exp, (int, float)) and exp > 0 else (now_ts + 86400 * 30)
        ck = http.cookiejar.Cookie(
            version=0,
            name=name,
            value=value,
            port=None,
            port_specified=False,
            domain=domain,
            domain_specified=True,
            domain_initial_dot=domain.startswith("."),
            path=str(c.get("path") or "/"),
            path_specified=True,
            secure=bool(c.get("secure", True)),
            expires=expires_int,
            discard=False,
            comment=None,
            comment_url=None,
            rest={"HttpOnly": str(bool(c.get("httpOnly", False)))},
            rfc2109=False,
        )
        jar.set_cookie(ck)
    return jar


def export_cookie_jar(jar: http.cookiejar.CookieJar) -> list[dict]:
    out: list[dict] = []
    for ck in jar:
        has_ho = ck.has_nonstandard_attr("HttpOnly")
        ho_val = ck.get_nonstandard_attr("HttpOnly")
        is_http_only = bool(has_ho and str(ho_val) not in ("False", "false", "0"))
        out.append({
            "name": ck.name,
            "value": ck.value,
            "domain": ck.domain,
            "path": ck.path,
            "secure": bool(ck.secure),
            "httpOnly": is_http_only,
            "expires": ck.expires,
        })
    return out


def _jwt_remaining_sec(tok: str) -> int | None:
    if not tok or "." not in tok:
        return None
    s = tok.replace("Bearer ", "").strip()
    parts = s.split(".")
    if len(parts) < 2:
        return None
    pad = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(pad))
        exp = payload.get("exp")
        return int(exp - time.time()) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


def _req_json(
    opener: urllib.request.OpenerDirector,
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 7.0,
) -> tuple[int, object]:
    h = {
        "User-Agent": UA_EDG,
        "Accept": "application/json, text/plain, */*",
    }
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, (json.loads(raw) if raw.strip() else None)
    except urllib.error.HTTPError as he:
        return he.code, None
    except Exception:
        return 0, None


# ==============================================================================
# Parsing Live API Responses Captured from WebView2 or Direct HTTPS
# ==============================================================================

def parse_dropshot_lots(arr) -> dict | None:
    if not isinstance(arr, list):
        return None
    now_ms = time.time() * 1000.0
    total = 0.0
    sub_reset = None
    nearest_promo = None
    for lot in arr:
        if not isinstance(lot, dict):
            continue
        bal = float(lot.get("balance") or 0)
        if bal <= 0:
            continue
        exp_str = lot.get("expiredAt") or lot.get("effectiveEndAt")
        if exp_str:
            try:
                exp_dt = dt.datetime.fromisoformat(str(exp_str).replace("Z", "+00:00"))
                if exp_dt.timestamp() * 1000.0 <= now_ms:
                    continue
            except Exception:
                pass
        total += bal
        if lot.get("creditType") == "subscription" and exp_str:
            sub_reset = exp_str
        elif exp_str:
            if nearest_promo is None or str(exp_str) < str(nearest_promo["expStr"]):
                nearest_promo = {"amount": bal, "expStr": exp_str}
    return {"balance": total, "subResetAt": sub_reset, "nearestPromo": nearest_promo}


def parse_newtake_account_json(j: dict) -> dict | None:
    if not isinstance(j, dict):
        return None
    d = j.get("data")
    attr = d.get("attr") if isinstance(d, dict) else None
    if not isinstance(d, dict) or not isinstance(attr, dict):
        return None
    b = attr.get("usablePower")
    items = attr.get("memberPowerItems") if isinstance(attr.get("memberPowerItems"), list) else []
    if not isinstance(b, (int, float)) and items:
        b = sum(max(0.0, float(it.get("balance") or 0)) for it in items if isinstance(it, dict))
    if not isinstance(b, (int, float)):
        b = attr.get("totalPower")
    if not isinstance(b, (int, float)):
        return None
    return {
        "balance": float(b),
        "planName": d.get("name") or "",
        "tierDesc": d.get("accountLevelDesc") or d.get("accountLevelName") or "",
        "effective": bool(d.get("effective")),
        "endTime": d.get("endTime"),
        "lots": [
            {"category": it.get("category") or "", "balance": float(it.get("balance") or 0), "expireDate": it.get("expireDate")}
            for it in items if isinstance(it, dict) and float(it.get("balance") or 0) > 0
        ],
    }


def parse_intercepted_api_payload(
    url: str,
    body_text: str,
    pid_hint: str = "",
    custom_json_path: str = "",
) -> tuple[str | None, dict | None]:
    """Parses raw JSON captured directly from WebView2 WebResourceResponseReceived."""
    if not url or not body_text:
        return None, None
    try:
        j = json.loads(body_text)
    except Exception:
        return None, None

    if "zcre.co.kr/api/v1/billing/wallet" in url and isinstance(j, dict):
        raw_b = j.get("available_credit_balance", j.get("credit_balance"))
        try:
            return "zcre", {"balance": float(raw_b), "nextExpiryAt": j.get("next_expiry_at")}
        except (TypeError, ValueError):
            return None, None

    if "gentri.ai/api/policy/api/v1/credit/balance" in url and isinstance(j, dict):
        d = j.get("data") if isinstance(j.get("data"), dict) else j
        for f in ("availableCredit", "remainingCredit", "remainCredit", "totalCredit", "balance"):
            if isinstance(d.get(f), (int, float)):
                return "gentri", {"balance": float(d[f])}

    if "api.aistudio.dropshot.io/v1/credit" in url and "/catalog" not in url and "/transaction" not in url and "/autoCharge" not in url:
        arr = j.get("data") if isinstance(j, dict) else j
        parsed = parse_dropshot_lots(arr)
        if parsed:
            return "dropshot", parsed

    if "api.morphic.com/v1/credits" in url and "policy" not in url and isinstance(j, list):
        bal = sum(max(0.0, float(it.get("total") or 0) - float(it.get("used") or 0)) for it in j if isinstance(it, dict))
        return "morphic", {"balance": bal}

    if "fnf-api-gw.higgsfield.ai/fnf/workspaces/wallet" in url and isinstance(j, dict):
        if "subscription_balance" in j or "credits_balance" in j:
            centi = (
                float(j.get("subscription_balance") or 0)
                + float(j.get("credits_balance") or 0)
                + float(j.get("on_demand_credits") or 0)
                + float(j.get("bonus_credits") or 0)
            )
            return "higgsfield", {"balance": round(centi / 100.0, 2)}

    if "api2.newtake.tv/api/www/member/account" in url and isinstance(j, dict):
        parsed = parse_newtake_account_json(j)
        if parsed:
            return "newtake", parsed

    # Generic fallback for global catalog or user-added custom sites during 1-time WebView2 login
    if pid_hint and pid_hint not in ("zcre", "gentri", "dropshot", "morphic", "higgsfield", "newtake"):
        low_u = url.lower()
        excluded = ("/catalog", "/pricing", "/plans", "/packages", "/policy", "/transaction", "/history", "/models")
        included = ("/balance", "/credits", "/credit", "/wallet", "/points", "/billing")
        if any(tok in low_u for tok in included) and not any(bad in low_u for bad in excluded):
            bal = extract_balance_from_payload(j, custom_json_path)
            if bal is not None and bal >= 0:
                return pid_hint, {"balance": float(bal)}

    return None, None


# ==============================================================================
# Direct HTTPS Pollers Using WebView2 CookieManager + DPAPI Vault (Zero Windows!)
# ==============================================================================

def _mint_clerk_jwt(opener, clerk_base: str, origin: str) -> tuple[str, str]:
    """Mints a fresh Clerk JWT using WebView2's persistent __client HttpOnly cookie."""
    clerk_q = "__clerk_api_version=2026-11-18&_clerk_js_version=6.46.3"
    st_c, cj = _req_json(
        opener,
        f"{clerk_base}/client?{clerk_q}",
        headers={"Origin": origin, "Referer": f"{origin}/"},
    )
    if st_c in (401, 403):
        return "auth_expired", ""
    if st_c != 200 or not isinstance(cj, dict):
        return "transient_err", ""

    sessions = ((cj.get("response") or {}).get("sessions")) or []
    if not isinstance(sessions, list) or len(sessions) == 0:
        return "no_session", ""

    active = next((s for s in sessions if isinstance(s, dict) and s.get("status") == "active"), sessions[0])
    if not isinstance(active, dict):
        return "no_session", ""

    sess_id = str(active.get("id") or "")
    jwt = str(((active.get("last_active_token") or {}).get("jwt")) or "")
    ttl = _jwt_remaining_sec(jwt)
    if jwt and ttl is not None and ttl > 15:
        return "ok", jwt

    if sess_id:
        st_t, tj = _req_json(
            opener,
            f"{clerk_base}/client/sessions/{sess_id}/tokens?{clerk_q}",
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": origin,
                "Referer": f"{origin}/",
            },
            body=b"",
        )
        if st_t in (401, 403, 404):
            return "auth_expired", ""
        if st_t == 200 and isinstance(tj, dict) and tj.get("jwt"):
            return "ok", str(tj["jwt"])

    return ("ok", jwt) if jwt else ("no_session", "")


def _poll_zcre(opener, vault: dict) -> tuple[str, dict | None]:
    headers = {"Referer": "https://www.zcre.co.kr/studio/video", "Origin": "https://www.zcre.co.kr"}
    # Try Clerk token minting via clerk.zcre.co.kr or direct cookie auth
    c_st, jwt = _mint_clerk_jwt(opener, "https://clerk.zcre.co.kr/v1", "https://www.zcre.co.kr")
    if c_st == "ok" and jwt:
        headers["Authorization"] = f"Bearer {jwt}"
    else:
        saved_auth = str(((vault.get("capturedHeaders") or {}).get("zcre") or {}).get("authorization") or "").strip()
        if saved_auth and (_jwt_remaining_sec(saved_auth) or 0) > 10:
            headers["Authorization"] = saved_auth

    st, wj = _req_json(opener, "https://www.zcre.co.kr/api/v1/billing/wallet", headers=headers)
    if st in (401, 403):
        return ("auth_expired" if c_st in ("auth_expired", "no_session") else "need_bg_refresh"), None
    if st != 200 or not isinstance(wj, dict):
        return ("no_session" if c_st == "no_session" else "transient_err"), None
    try:
        b = float(wj.get("available_credit_balance", wj.get("credit_balance")))
    except (TypeError, ValueError):
        return "transient_err", None

    _, sj = _req_json(opener, "https://www.zcre.co.kr/api/v1/billing/subscriptions/current?locale=ko-KR", headers=headers)
    next_grant = None
    if isinstance(sj, dict):
        sub = sj.get("subscription") or {}
        if isinstance(sub, dict):
            next_grant = sub.get("next_credit_grant_at") or sub.get("current_credit_period_end")
    return "ok", {"balance": b, "nextGrantAt": next_grant, "nextExpiryAt": wj.get("next_expiry_at")}


def _poll_gentri(opener, vault: dict) -> tuple[str, dict | None]:
    auth = str(((vault.get("capturedHeaders") or {}).get("gentri") or {}).get("authorization") or "").strip()
    headers = {"Referer": "https://gentri.ai/works", "Origin": "https://gentri.ai"}
    if auth:
        ttl = _jwt_remaining_sec(auth)
        if ttl is not None and ttl <= 30:
            return "need_bg_refresh", None
        headers["Authorization"] = auth
    st, gj = _req_json(opener, "https://gentri.ai/api/policy/api/v1/credit/balance", headers=headers)
    if st in (401, 403):
        return ("need_bg_refresh" if auth else "no_session"), None
    if st != 200 or not isinstance(gj, dict):
        return "transient_err", None
    d = gj.get("data") if isinstance(gj.get("data"), dict) else gj
    for f in ("availableCredit", "remainingCredit", "remainCredit", "totalCredit", "balance"):
        if isinstance(d.get(f), (int, float)):
            return "ok", {"balance": float(d[f])}
    return "transient_err", None


def _poll_dropshot(opener, vault: dict) -> tuple[str, dict | None]:
    tok = str((vault.get("tokens") or {}).get("dropshotIdToken") or "").strip()
    if not tok:
        cap_auth = str(((vault.get("capturedHeaders") or {}).get("dropshot") or {}).get("authorization") or "").strip()
        if cap_auth:
            tok = cap_auth.replace("Bearer ", "").replace("bearer ", "").strip()
    ttl = _jwt_remaining_sec(tok) if tok else None
    had_prior_tok = bool(tok)

    if not tok or (ttl is not None and ttl <= 180):
        st_s, sj = _req_json(
            opener,
            "https://aistudio.dropshot.io/api/auth/session",
            headers={"Referer": "https://aistudio.dropshot.io/ko"},
        )
        if st_s == 200 and isinstance(sj, dict) and sj.get("idToken"):
            tok = str(sj["idToken"]).strip()
            vault.setdefault("tokens", {})["dropshotIdToken"] = tok
        elif st_s == 200 and isinstance(sj, dict) and not sj.get("user"):
            return ("need_bg_refresh" if had_prior_tok else "no_session"), None
        elif st_s in (401, 403):
            return ("need_bg_refresh" if had_prior_tok else "auth_expired"), None

    if not tok:
        return "no_session", None

    st_c, cj = _req_json(
        opener,
        "https://api.aistudio.dropshot.io/v1/credit?lang=en",
        headers={"Authorization": f"Bearer {tok}", "Origin": "https://aistudio.dropshot.io", "Referer": "https://aistudio.dropshot.io/"},
    )
    if st_c in (401, 403):
        # Clear stale cached token and retry once via /api/auth/session cookie
        vault.setdefault("tokens", {}).pop("dropshotIdToken", None)
        st_s2, sj2 = _req_json(opener, "https://aistudio.dropshot.io/api/auth/session", headers={"Referer": "https://aistudio.dropshot.io/ko"})
        if st_s2 == 200 and isinstance(sj2, dict) and sj2.get("idToken"):
            tok2 = str(sj2["idToken"]).strip()
            vault["tokens"]["dropshotIdToken"] = tok2
            st_c, cj = _req_json(
                opener,
                "https://api.aistudio.dropshot.io/v1/credit?lang=en",
                headers={"Authorization": f"Bearer {tok2}", "Origin": "https://aistudio.dropshot.io", "Referer": "https://aistudio.dropshot.io/"},
            )
        if st_c in (401, 403):
            return "need_bg_refresh", None

    if st_c != 200 or cj is None:
        return "transient_err", None
    parsed = parse_dropshot_lots(cj.get("data") if isinstance(cj, dict) else cj)
    return ("ok", parsed) if parsed else ("transient_err", None)


def _poll_morphic(opener, vault: dict) -> tuple[str, dict | None]:
    morphic_hdrs = (vault.get("capturedHeaders") or {}).get("morphic") or {}
    org_id = str(morphic_hdrs.get("x-morphic-org-id") or "").strip()
    base_h = {"Origin": "https://studio.morphic.com", "Referer": "https://studio.morphic.com/home"}

    # Mint fresh Clerk JWT via clerk.morphic.com (since Clerk __session expires every 60s)
    c_st, jwt = _mint_clerk_jwt(opener, "https://clerk.morphic.com/v1", "https://studio.morphic.com")
    if c_st == "ok" and jwt:
        base_h["Authorization"] = f"Bearer {jwt}"
    else:
        saved_auth = str(morphic_hdrs.get("authorization") or "").strip()
        if saved_auth and (_jwt_remaining_sec(saved_auth) or 0) > 15:
            base_h["Authorization"] = saved_auth if saved_auth.lower().startswith("bearer ") else f"Bearer {saved_auth}"

    if not org_id:
        st_me, me_j = _req_json(opener, "https://api.morphic.com/v1/auth/me", headers=base_h)
        if st_me in (401, 403):
            return ("need_bg_refresh" if morphic_hdrs.get("authorization") else "no_session"), None
        if st_me == 200 and isinstance(me_j, dict):
            org_id = str(me_j.get("last_opened_org_id") or ((me_j.get("orgs") or [{}])[0].get("id") if me_j.get("orgs") else "") or "")
            if org_id:
                vault.setdefault("capturedHeaders", {}).setdefault("morphic", {})["x-morphic-org-id"] = org_id

    if not org_id:
        return "no_session", None

    h = {**base_h, "x-morphic-org-id": org_id}
    st, arr = _req_json(opener, "https://api.morphic.com/v1/credits", headers=h)
    if st in (401, 403):
        return ("need_bg_refresh" if c_st != "auth_expired" else "auth_expired"), None
    if st != 200 or not isinstance(arr, list):
        return "transient_err", None

    bal = sum(max(0.0, float(it.get("total") or 0) - float(it.get("used") or 0)) for it in arr if isinstance(it, dict))
    _, sub_j = _req_json(opener, "https://api.morphic.com/v1/subscriptions/active", headers=h)
    exp = None
    if isinstance(sub_j, dict):
        sub = sub_j.get("subscription") or {}
        if isinstance(sub, dict):
            items = sub.get("items") if isinstance(sub.get("items"), list) else []
            exp = sub.get("trial_end") or (items[0].get("current_period_end") if items and isinstance(items[0], dict) else None)
    return "ok", {"balance": bal, "expiresAt": exp}


def _poll_higgsfield(opener, vault: dict) -> tuple[str, dict | None]:
    c_st, jwt = _mint_clerk_jwt(opener, "https://higgsfield.ai/_clerk/v1", "https://higgsfield.ai")
    if c_st != "ok" or not jwt:
        c_st2, jwt2 = _mint_clerk_jwt(opener, "https://clerk.higgsfield.ai/v1", "https://higgsfield.ai")
        if c_st2 == "ok" and jwt2:
            c_st, jwt = c_st2, jwt2
    if (c_st != "ok" or not jwt):
        saved_auth = str(((vault.get("capturedHeaders") or {}).get("higgsfield") or {}).get("authorization") or "").strip()
        if saved_auth and (_jwt_remaining_sec(saved_auth) or 0) > 15:
            jwt = saved_auth.replace("Bearer ", "").replace("bearer ", "").strip()
            c_st = "ok"
    if c_st != "ok" or not jwt:
        return c_st, None

    auth_h = {"Authorization": f"Bearer {jwt}", "Origin": "https://higgsfield.ai", "Referer": "https://higgsfield.ai/"}
    st_w, w = _req_json(opener, "https://fnf-api-gw.higgsfield.ai/fnf/workspaces/wallet", headers=auth_h)
    if st_w in (401, 403):
        return "auth_expired", None
    _, u = _req_json(opener, "https://fnf-api-gw.higgsfield.ai/fnf/user", headers=auth_h)
    _, s = _req_json(opener, "https://fnf-api-gw.higgsfield.ai/fnf/workspaces/subscription", headers=auth_h)

    bal = None
    if isinstance(w, dict) and ("subscription_balance" in w or "credits_balance" in w):
        centi = (
            float(w.get("subscription_balance") or 0)
            + float(w.get("credits_balance") or 0)
            + float(w.get("on_demand_credits") or 0)
            + float(w.get("bonus_credits") or 0)
        )
        daily = float((u or {}).get("daily_credits") or 0) if isinstance(u, dict) else 0.0
        bal = round(centi / 100.0 + daily, 2)
    elif isinstance(u, dict) and "subscription_credits" in u:
        bal = round(float(u.get("subscription_credits") or 0) + float(u.get("daily_credits") or 0), 2)
    if bal is None:
        return "transient_err", None
    return "ok", {
        "balance": bal,
        "planType": (s or {}).get("plan_type") if isinstance(s, dict) else ((u or {}).get("plan_type") if isinstance(u, dict) else ""),
        "periodEnd": (s or {}).get("current_period_end") if isinstance(s, dict) else ((u or {}).get("plan_ends_at") if isinstance(u, dict) else None),
    }


def _poll_newtake(opener, vault: dict) -> tuple[str, dict | None]:
    tok = str((vault.get("tokens") or {}).get("newtakeToken") or "").strip()
    if not tok:
        tok = str(((vault.get("capturedHeaders") or {}).get("newtake") or {}).get("token") or "").strip()
    if not tok:
        return "no_session", None
    ttl = _jwt_remaining_sec(tok)
    if ttl is not None and ttl <= 60:
        return "need_bg_refresh", None
    st, j = _req_json(
        opener,
        "https://api2.newtake.tv/api/www/member/account",
        headers={"token": tok, "x-language": "ko", "Origin": "https://www.newtake.ai", "Referer": "https://www.newtake.ai/ko"},
    )
    if st in (401, 403):
        return "need_bg_refresh", None
    if st != 200 or not isinstance(j, dict):
        return "transient_err", None
    if j.get("code") in (401, 403, 10001, "401"):
        return "need_bg_refresh", None
    parsed = parse_newtake_account_json(j)
    return ("ok", parsed) if parsed else ("transient_err", None)


POLLERS = {
    "zcre": _poll_zcre,
    "gentri": _poll_gentri,
    "dropshot": _poll_dropshot,
    "morphic": _poll_morphic,
    "higgsfield": _poll_higgsfield,
    "newtake": _poll_newtake,
}


def sync_web_wallets_native(
    vault_path: Path,
    target_ids: list[str],
    formatter_fn,
    wv_get_cookies_cb=None,
    wv_upsert_cookies_cb=None,
    wv_silent_refresh_cb=None,
) -> dict:
    """Polls all web platforms using EL fair's internal WebView2 CookieManager + DPAPI vault (zero external browser)."""
    vault = load_vault(vault_path)
    valid_targets = [pid for pid in target_ids if pid in POLLERS]
    if not valid_targets:
        return {
            "updates": {},
            "disconnected": [],
            "connectedPlatforms": sorted(vault.get("wvConnectedPlatforms") or []),
        }

    # 1. Pull live cookies (including HttpOnly) from EL fair's own WebView2 CookieManager if running inside GUI
    wv_cookies: list[dict] = []
    if wv_get_cookies_cb is not None:
        origins_to_read: list[str] = []
        for pid in valid_targets:
            origins_to_read.extend(PLATFORM_COOKIE_ORIGINS.get(pid, ()))
        try:
            wv_cookies = wv_get_cookies_cb(sorted(set(origins_to_read))) or []
        except Exception:
            wv_cookies = []

    merged_seed_jar = build_cookie_jar(vault.get("cookies") or [])
    for ck in build_cookie_jar(wv_cookies):
        merged_seed_jar.set_cookie(ck)
    base_cookies = export_cookie_jar(merged_seed_jar)

    updates: dict[str, dict] = {}
    need_bg_refresh: list[str] = []
    explicit_expired: list[str] = []
    no_session_yet: list[str] = []
    result_jars: list[http.cookiejar.CookieJar] = []

    def _run_one(pid: str):
        jar = build_cookie_jar(base_cookies)
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        status, val = POLLERS[pid](opener, vault)
        return pid, status, val, jar

    with ThreadPoolExecutor(max_workers=min(6, len(valid_targets))) as pool:
        futs = [pool.submit(_run_one, pid) for pid in valid_targets]
        for f in as_completed(futs):
            try:
                pid, status, val, jar = f.result()
                if status == "ok":
                    result_jars.append(jar)
                if status == "ok" and val is not None:
                    fmt = formatter_fn(pid, val)
                    if fmt:
                        updates[pid] = fmt
                elif status == "need_bg_refresh":
                    need_bg_refresh.append(pid)
                elif status == "auth_expired":
                    explicit_expired.append(pid)
                elif status == "no_session":
                    no_session_yet.append(pid)
            except Exception:
                pass

    # Persist rotated Set-Cookie tokens back into BOTH DPAPI vault AND WebView2 CookieManager!
    for jar in result_jars:
        for ck in jar:
            merged_seed_jar.set_cookie(ck)
    rotated_cookies = export_cookie_jar(merged_seed_jar)
    vault["cookies"] = rotated_cookies

    if wv_upsert_cookies_cb is not None and rotated_cookies:
        try:
            wv_upsert_cookies_cb(rotated_cookies)
        except Exception:
            pass

    # 2. If a previously connected SPA token rotated (12h gentri / 6.2d newtake / zcre),
    #    silently refresh inside EL fair's hidden muted WebView2 (Visible=False, IsMuted=True, 0 windows!)
    prev_connected = set(vault.get("wvConnectedPlatforms") or [])
    silent_candidates = [
        pid for pid in (need_bg_refresh + [x for x in explicit_expired if x in prev_connected])
        if pid not in updates and pid in prev_connected
    ]
    if wv_silent_refresh_cb is not None and silent_candidates:
        for pid in silent_candidates:
            try:
                ref_res = wv_silent_refresh_cb(pid, PLATFORM_LOGIN_URLS[pid])
                if isinstance(ref_res, dict) and ref_res.get("ok") and ref_res.get("wallet"):
                    fmt = formatter_fn(pid, ref_res["wallet"])
                    if fmt:
                        updates[pid] = fmt
                        if pid in explicit_expired:
                            explicit_expired.remove(pid)
                else:
                    if pid in prev_connected and pid not in explicit_expired:
                        explicit_expired.append(pid)
            except Exception:
                pass

    # Only mark as `disconnected` if the platform WAS previously connected in EL fair and is now expired!
    # Unconnected platforms simply show a quiet "1회 로그인" button instead of nagging an error alert.
    disconnected: list[str] = []
    for pid in set(explicit_expired + no_session_yet + need_bg_refresh):
        if pid not in updates and pid in prev_connected:
            disconnected.append(pid)

    active_wv_connected = (prev_connected - set(disconnected)) | set(updates.keys())
    prev_connected.update(updates.keys())
    vault["wvConnectedPlatforms"] = sorted(prev_connected)
    vault["lastKeepAliveAt"] = int(time.time())
    save_vault(vault_path, vault)

    return {
        "updates": updates,
        "disconnected": sorted(set(disconnected)),
        "connectedPlatforms": sorted(active_wv_connected),
    }
