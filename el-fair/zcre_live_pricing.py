"""Zero-human-intervention live ZCRE model, resolution, and rate-card auto-discovery for EL fair.

Two-stage live discovery without any hardcoded model release overrides:
1. Public Zero-Login Catalog Scan (`scan_zcre_public_video_catalog`):
   Reads `https://www.zcre.co.kr/api/system/model-availability` and the live `/studio/video`
   Next.js catalog bundle to detect newly enabled video models and newly opened resolutions
   (e.g. when a model adds 480p / 2K / 4K) even before the user signs in.
2. Authenticated Live Rate-Card Probe (`discover_live_zcre_pricing`):
   Uses EL fair's internal WebView2 ZCRE Clerk session (`_mint_clerk_jwt`) to query
   `POST https://www.zcre.co.kr/api/v1/b2c/generation-credit-quote` directly.
   Uses `rate_card_version` as a fast 150ms canary so unchanged rate cards return immediately,
   and automatically runs a parallel multi-resolution quote sweep whenever ZCRE bumps
   `rate_card_version` or opens a new resolution/model.
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re
import threading
import time
import urllib.request

from session_vault import (
    PLATFORM_COOKIE_ORIGINS,
    UA_EDG,
    _jwt_remaining_sec,
    _mint_clerk_jwt,
    _req_json,
    build_cookie_jar,
    export_cookie_jar,
    load_vault,
    save_vault,
)

RES_ORDER: tuple[str, ...] = ("480p", "720p", "1080p", "2K", "4K")

# Bidirectional naming normalization between ZCRE wire IDs and EL fair canonical catalog IDs
ZCRE_TO_CANONICAL_ID: dict[str, str] = {
    "seedance-2": "seedance-2.0",
    "seedance-2-fast": "seedance-2.0-fast",
    "seedance-2-mini": "seedance-2.0-mini",
    "kling-4": "kling-4.0",
    "kling-4-omni": "kling-4.0-omni",
    "kling-3": "kling-3.0",
    "happy-horse-1": "happyhorse-1.0",
    "gemini-omni-flash-1.2": "gemini-omni-1.2-flash",
    "grok-imagine-video-1.5": "grok-video-1.5",
    "grok-imagine-video-1.5-lite": "grok-video-1.5-lite",
}
CANONICAL_TO_ZCRE_WIRE: dict[str, str] = {v: k for k, v in ZCRE_TO_CANONICAL_ID.items()}

# Non-generative utility/tool action IDs on ZCRE that are not text/image-to-video clip generators
ZCRE_UTILITY_SKIP_IDS: set[str] = {
    "bytedance-audio-separation",
    "bytedance-interpolate-video",
    "bytedance-reframe-video-vertical",
    "bytedance-upscale-video",
    "bytedance-video-depth",
    "heygen-video-translate-precision",
    "heygen-video-translate-speed",
    "mirelo-sfx-2.0",
    "topaz-upscale-video",
    "topaz-upscale-video-precision",
    "topaz-upscale-video-generative",
    "topaz-upscale-video-creative",
    "topaz-interpolate-video",
    "kling-3-motion-control",
}

_PUBLIC_CHUNK_CACHE_LOCK = threading.Lock()
_PUBLIC_CHUNK_CACHE: dict[str, dict] = {}
_DISCOVERY_LOCK = threading.Lock()


def normalize_res_token(tok: str) -> str | None:
    s = (tok or "").strip().lower()
    if s in ("360p", "480p"):
        return "480p"
    if s in ("720p", "768p"):
        return "720p"
    if s == "1080p":
        return "1080p"
    if s in ("1440p", "2k"):
        return "2K"
    if s in ("2160p", "4k"):
        return "4K"
    return None


def sort_res_list(res_items: list[str] | set[str]) -> list[str]:
    valid = {r for r in res_items if r in RES_ORDER}
    return [r for r in RES_ORDER if r in valid]


def _extract_jwt_sub(jwt_str: str) -> str:
    s = (jwt_str or "").replace("Bearer ", "").strip()
    parts = s.split(".")
    if len(parts) < 2:
        return ""
    pad = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(pad))
        return str(payload.get("sub") or "").strip()
    except Exception:
        return ""


def _http_get_text(url: str, timeout: float = 8.0) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA_EDG,
            "Accept": "text/html,application/javascript,application/json,*/*",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(2_500_000).decode("utf-8", errors="replace")


def _parse_video_specs_from_js_chunk(js_text: str) -> list[dict]:
    """Extracts `{id?, label, resolutions, rawResolutions}` entries for video models from ZCRE's bundle."""
    specs: list[dict] = []
    # Match object bodies containing label:"..." and resolutions:[...]
    # Handles both literal `id:"..."` and variable `id:s.g` / spread `{...X,id:s.g,label:"...",resolutions:[...]}`
    pattern = re.compile(
        r'\{[^{}]{0,450}?label:"([^"]+)"[^{}]{0,1200}?resolutions:\[([^\]]*)\]',
        re.S,
    )
    for m in pattern.finditer(js_text):
        block = m.group(0)
        if 'mediaType:"image"' in block or 'mediaType:"audio"' in block or "actionOnly:!0" in block:
            continue
        label = m.group(1).strip()
        raw_res_str = m.group(2)
        raw_tokens = [x.strip() for x in re.findall(r'"([^"]+)"', raw_res_str)]
        if not raw_tokens and "Kling 3" not in label:
            continue
        id_match = re.search(r'\bid:"([^"]+)"', block)
        raw_id = id_match.group(1).strip() if id_match else ""
        if raw_id.startswith("dreamina-web-") or raw_id.endswith("-coming-soon") or raw_id in ZCRE_UTILITY_SKIP_IDS:
            continue
        norm_map: dict[str, str] = {}
        for tok in raw_tokens:
            nr = normalize_res_token(tok)
            if nr and nr not in norm_map:
                norm_map[nr] = tok
        vref = ("supportsReferenceVideos:!0" in block) or ("maxReferenceVideos:" in block and "maxReferenceVideos:0" not in block)
        gen_audio = "supportsGenerateAudio:!0" in block
        specs.append({
            "rawId": raw_id,
            "label": label,
            "res": sort_res_list(list(norm_map.keys())),
            "wireResMap": norm_map,
            "vref": vref,
            "genAudio": gen_audio,
        })
    return specs


def scan_zcre_public_video_catalog(existing_catalog: list[dict]) -> dict:
    """Zero-login scan of ZCRE's live `/api/system/model-availability` and `/studio/video` bundle."""
    enabled_models: set[str] = set()
    try:
        avail_raw = _http_get_text("https://www.zcre.co.kr/api/system/model-availability", timeout=6.0)
        avail_json = json.loads(avail_raw)
        if isinstance(avail_json, dict) and isinstance(avail_json.get("enabled_models"), list):
            enabled_models = {str(x).strip() for x in avail_json["enabled_models"] if str(x).strip()}
    except Exception:
        pass

    label_to_canonical: dict[str, str] = {}
    id_set: set[str] = set()
    for item in (existing_catalog or []):
        if not isinstance(item, dict) or not item.get("id"):
            continue
        cid = str(item["id"]).strip()
        id_set.add(cid)
        nm = str(item.get("name") or "").strip().lower()
        if nm:
            label_to_canonical[nm] = cid
            # Also index without parenthetical suffixes e.g. "PixVerse V7"
            clean_nm = re.sub(r"\s*\([^)]*\)\s*", "", nm).strip()
            if clean_nm:
                label_to_canonical[clean_nm] = cid

    discovered_by_cid: dict[str, dict] = {}
    try:
        studio_html = _http_get_text("https://www.zcre.co.kr/studio/video", timeout=7.0)
        chunk_paths = sorted(set(re.findall(r"/_next/static/[^\"' >]+\.js", studio_html)))

        # Check cached chunks first
        uncached: list[str] = []
        cached_specs: list[dict] = []
        with _PUBLIC_CHUNK_CACHE_LOCK:
            for cp in chunk_paths:
                if cp in _PUBLIC_CHUNK_CACHE:
                    cached_specs.extend(_PUBLIC_CHUNK_CACHE[cp].get("specs") or [])
                else:
                    uncached.append(cp)

        if uncached:
            def _fetch_one(cp: str) -> tuple[str, list[dict]]:
                try:
                    txt = _http_get_text("https://www.zcre.co.kr" + cp, timeout=7.0)
                    if "resolutions:[" in txt and ("seedance" in txt or "kling" in txt or "pixverse" in txt):
                        return cp, _parse_video_specs_from_js_chunk(txt)
                    return cp, []
                except Exception:
                    return cp, []

            with ThreadPoolExecutor(max_workers=8) as pool:
                for cp, sp_list in pool.map(_fetch_one, uncached):
                    with _PUBLIC_CHUNK_CACHE_LOCK:
                        _PUBLIC_CHUNK_CACHE[cp] = {"specs": sp_list}
                    if sp_list:
                        cached_specs.extend(sp_list)

        for sp in cached_specs:
            raw_id = sp["rawId"]
            lbl_low = sp["label"].lower()
            cid = ""
            wire_id = raw_id
            if raw_id:
                cid = ZCRE_TO_CANONICAL_ID.get(raw_id, raw_id)
            elif lbl_low in label_to_canonical:
                cid = label_to_canonical[lbl_low]
                wire_id = CANONICAL_TO_ZCRE_WIRE.get(cid, cid)
            else:
                # Slugify label e.g. "Seedance 2.6 Flash" -> "seedance-2.6-flash"
                slug = re.sub(r"[^a-z0-9.]+", "-", lbl_low).strip("-")
                if slug in ZCRE_TO_CANONICAL_ID or slug in id_set or slug in enabled_models:
                    wire_id = slug
                    cid = ZCRE_TO_CANONICAL_ID.get(slug, slug)
            if not cid:
                continue
            prev = discovered_by_cid.get(cid)
            merged_res = sort_res_list(set((prev["res"] if prev else []) + sp["res"]))
            merged_wire_map = dict(prev["wireResMap"] if prev else {})
            merged_wire_map.update(sp["wireResMap"])
            discovered_by_cid[cid] = {
                "canonicalId": cid,
                "wireId": wire_id or CANONICAL_TO_ZCRE_WIRE.get(cid, cid),
                "label": sp["label"],
                "res": merged_res,
                "wireResMap": merged_wire_map,
                "vref": bool(sp["vref"] or (prev and prev.get("vref"))),
                "genAudio": bool(sp["genAudio"] or (prev and prev.get("genAudio"))),
            }
    except Exception:
        pass

    return {
        "enabledModels": sorted(enabled_models),
        "models": discovered_by_cid,
    }


def _fit_zcre_rate_curve(d1: float, c1: int, bc1: int, d2: float, c2: int, bc2: int, disc_str: str | None) -> dict:
    """Fits ZCRE's exact `c = ceil(ceil(beforeBase + dur * beforeRate) * (1 - disc))` billing curve."""
    disc = 0.0
    if disc_str:
        try:
            disc = float(disc_str)
            if not math.isfinite(disc) or disc < 0 or disc >= 1:
                disc = 0.0
        except Exception:
            disc = 0.0

    # Fit undiscounted curve `(beforeRate, beforeBase)` from `(d1, bc1)` and `(d2, bc2)`
    low = max((bc1 - 1.0) / d1, (bc2 - 1.0) / d2)
    high = min(bc1 / d1, bc2 / d2)
    if low < high - 1e-9:
        before_base = 0.0
        mid = (low + high) / 2.0
        # Prefer clean 2-decimal rate if it lies strictly inside (low, high]
        cand2 = round(mid, 2)
        if not (low < cand2 <= high):
            cand2 = round(high - 1e-4, 2)
        before_rate = cand2 if (low < cand2 <= high) else round(mid, 4)
    else:
        before_rate = round((bc2 - bc1) / (d2 - d1), 4)
        # Choose smallest non-negative base so ceil(base + d1*rate) == bc1 and ceil(base + d2*rate) == bc2
        b_low = max(bc1 - 1.0 - d1 * before_rate, bc2 - 1.0 - d2 * before_rate)
        b_high = min(bc1 - d1 * before_rate, bc2 - d2 * before_rate)
        before_base = round(max(0.0, (b_low + b_high) / 2.0), 4) if b_low <= b_high else round(max(0.0, bc1 - d1 * before_rate - 0.4), 4)

    # Also compute effective display per-second `rate` and `baseAdd` for compatibility
    eff_low = max((c1 - 1.0) / d1, (c2 - 1.0) / d2)
    eff_high = min(c1 / d1, c2 / d2)
    if eff_low < eff_high - 1e-9:
        eff_rate = round((eff_low + eff_high) / 2.0, 2)
        if not (eff_low < eff_rate <= eff_high):
            eff_rate = round(eff_high - 1e-4, 2)
        eff_base = 0
    else:
        eff_rate = round((c2 - c1) / (d2 - d1), 2)
        eff_base = max(0, int(round(c1 - d1 * eff_rate)))

    return {
        "rate": eff_rate,
        "baseAdd": eff_base,
        "beforeRate": round(before_rate, 2),
        "formula": {
            "beforeRate": round(before_rate, 4),
            "beforeBase": round(before_base, 4),
            "disc": round(disc, 6),
        },
        "discPct": int(round(disc * 100)) if disc > 0 else 0,
    }


def _quote_once(opener, headers: dict, workspace_id: str, wire_model: str, wire_res: str, dur_str: str, extra_params: dict | None = None) -> tuple[int, dict | None]:
    params: dict = {
        "aspect": "16:9",
        "duration": str(dur_str),
        "imageToVideo": False,
        "mode": "text-to-video",
    }
    if wire_res:
        params["resolution"] = wire_res
    if extra_params:
        params.update(extra_params)

    payload = {
        "kind": "video",
        "workspaceId": workspace_id,
        "model": wire_model,
        "prompt": "test",
        "params": params,
        "refs": [],
        "referenceMentions": [],
        "inputAssets": [],
    }
    st, j = _req_json(
        opener,
        "https://www.zcre.co.kr/api/v1/b2c/generation-credit-quote",
        method="POST",
        headers={**headers, "Content-Type": "application/json", "Accept": "application/json"},
        body=json.dumps(payload).encode("utf-8"),
        timeout=7.0,
    )
    return st, (j if isinstance(j, dict) else None)


def _wire_res_candidates(canonical_Id: str, canonical_res: str, known_map: dict[str, str]) -> list[str]:
    if canonical_res in known_map:
        primary = known_map[canonical_res]
    else:
        primary = {"480p": "480p", "720p": "720p", "1080p": "1080p", "2K": "2k", "4K": "4k"}[canonical_res]
    cands = [primary]
    fallbacks = {
        "480p": ["480p", "360p"],
        "720p": ["720p", "768p", "768P"],
        "1080p": ["1080p"],
        "2K": ["2k", "2K", "1440p"],
        "4K": ["4k", "4K"],
    }[canonical_res]
    for fb in fallbacks:
        if fb not in cands:
            cands.append(fb)
    return cands


def _durations_for_model(canonical_id: str) -> tuple[tuple[str, float], tuple[str, float]]:
    if canonical_id.startswith("veo-3.1"):
        return ("4s", 4.0), ("8s", 8.0)
    if canonical_id.startswith("grok-"):
        return ("6", 6.0), ("10", 10.0)
    return ("5", 5.0), ("10", 10.0)


def discover_live_zcre_pricing(
    vault_path: Path,
    base_pricing: dict,
    wv_get_cookies_cb=None,
    wv_upsert_cookies_cb=None,
    force: bool = False,
) -> tuple[bool, dict]:
    """Discovers live ZCRE models, resolutions, and exact credit quotes without hardcoded overrides."""
    with _DISCOVERY_LOCK:
        pricing = copy.deepcopy(base_pricing) if isinstance(base_pricing, dict) else {}
        catalog: list[dict] = pricing.setdefault("modelCatalog", [])
        platforms: dict = pricing.setdefault("platforms", {})
        zcre_plat: dict = platforms.setdefault("zcre", {"models": {}})
        zcre_models: dict = zcre_plat.setdefault("models", {})

        changed = False

        # ------------------------------------------------------------------
        # Stage 1: Public Zero-Login ZCRE Video Catalog & Resolution Scan
        # ------------------------------------------------------------------
        pub = scan_zcre_public_video_catalog(catalog)
        pub_models: dict[str, dict] = pub.get("models") or {}
        enabled_list: list[str] = pub.get("enabledModels") or []
        enabled_sig = hashlib.sha1(",".join(enabled_list).encode("utf-8")).hexdigest()[:10] if enabled_list else ""

        cat_by_id: dict[str, dict] = {str(m["id"]): m for m in catalog if isinstance(m, dict) and m.get("id")}

        for cid, pinfo in pub_models.items():
            pub_res = pinfo.get("res") or []
            if cid in cat_by_id:
                cur_res = list(cat_by_id[cid].get("res") or [])
                merged = sort_res_list(set(cur_res) | set(pub_res))
                if merged != cur_res and merged:
                    cat_by_id[cid]["res"] = merged
                    changed = True
            else:
                # Brand-new video model launched on ZCRE!
                wire_id = pinfo.get("wireId") or cid
                if (not enabled_list or wire_id in enabled_list) and pub_res:
                    fam = "other"
                    fam_lbl = "신규·기타"
                    low_c = cid.lower()
                    if "seedance" in low_c:
                        fam, fam_lbl = "seedance", "Seedance 계열"
                    elif "kling" in low_c:
                        fam, fam_lbl = "kling", "Kling 계열"
                    elif "wan" in low_c:
                        fam, fam_lbl = "wan", "Wan · Happy 계열"
                    elif "veo" in low_c or "sora" in low_c or "grok" in low_c or "gemini" in low_c:
                        fam, fam_lbl = "flagship", "글로벌 플래그십"
                    new_meta = {
                        "id": cid,
                        "name": pinfo.get("label") or cid,
                        "short": pinfo.get("label") or cid,
                        "fam": fam,
                        "famLabel": fam_lbl,
                        "maxDur": 15,
                        "res": pub_res,
                        "vref": bool(pinfo.get("vref")),
                        "desc": f"{pinfo.get('label') or cid} (지크 실시간 자동 감지)",
                    }
                    catalog.append(new_meta)
                    cat_by_id[cid] = new_meta
                    changed = True

            # Mark any newly opened ZCRE resolution that lacks a rate yet as `pendingAuthRes`
            if pub_res:
                m_entry = zcre_models.get(cid)
                if isinstance(m_entry, dict):
                    rates_map = m_entry.get("rates") if isinstance(m_entry.get("rates"), dict) else {}
                    missing_res = [r for r in pub_res if r not in rates_map]
                    prev_pending = m_entry.get("pendingAuthRes") or []
                    if missing_res != prev_pending:
                        if missing_res:
                            m_entry["pendingAuthRes"] = missing_res
                        else:
                            m_entry.pop("pendingAuthRes", None)
                        changed = True

        # ------------------------------------------------------------------
        # Stage 2: Authenticated ZCRE Live Rate-Card & Quote Auto-Discovery
        # ------------------------------------------------------------------
        vault = load_vault(vault_path)
        wv_cookies: list[dict] = []
        if wv_get_cookies_cb is not None:
            try:
                wv_cookies = wv_get_cookies_cb(list(PLATFORM_COOKIE_ORIGINS["zcre"])) or []
            except Exception:
                wv_cookies = []

        seed_jar = build_cookie_jar(vault.get("cookies") or [])
        for ck in build_cookie_jar(wv_cookies):
            seed_jar.set_cookie(ck)
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(seed_jar))

        headers = {"Referer": "https://www.zcre.co.kr/studio/video", "Origin": "https://www.zcre.co.kr"}
        c_st, jwt = _mint_clerk_jwt(opener, "https://clerk.zcre.co.kr/v1", "https://www.zcre.co.kr")
        auth_header = ""
        if c_st == "ok" and jwt:
            auth_header = f"Bearer {jwt}"
        else:
            saved_auth = str(((vault.get("capturedHeaders") or {}).get("zcre") or {}).get("authorization") or "").strip()
            if saved_auth and (_jwt_remaining_sec(saved_auth) or 0) > 15:
                auth_header = saved_auth if saved_auth.lower().startswith("bearer ") else f"Bearer {saved_auth}"

        user_sub = _extract_jwt_sub(auth_header)
        if auth_header and user_sub:
            headers["Authorization"] = auth_header
            workspace_id = f"personal:{user_sub}"

            # Persist rotated valid Clerk cookies safely
            if c_st == "ok":
                rotated = export_cookie_jar(seed_jar)
                vault["cookies"] = rotated
                save_vault(vault_path, vault)
                if wv_upsert_cookies_cb is not None and rotated:
                    try:
                        wv_upsert_cookies_cb(rotated)
                    except Exception:
                        pass

            # Fast 150ms canary quote to check live `rate_card_version`
            st_can, can_j = _quote_once(opener, headers, workspace_id, "seedance-2.5", "720p", "5")
            live_rc_ver = int(can_j["rate_card_version"]) if (st_can == 200 and isinstance(can_j, dict) and str(can_j.get("rate_card_version") or "").isdigit()) else None

            has_pending_res = any(
                isinstance(v, dict) and bool(v.get("pendingAuthRes"))
                for v in zcre_models.values()
            )
            prev_rc_ver = pricing.get("zcreRateCardVersion")
            prev_en_sig = pricing.get("zcreEnabledSig")

            need_full_sweep = (
                live_rc_ver is not None
                and (
                    live_rc_ver != prev_rc_ver
                    or has_pending_res
                    or (enabled_sig and enabled_sig != prev_en_sig)
                )
            )

            if need_full_sweep:
                # Build candidate models to probe: all existing ZCRE models + any newly discovered public models
                candidate_cids: list[str] = []
                for cid in list(zcre_models.keys()) + list(pub_models.keys()):
                    if cid not in candidate_cids:
                        candidate_cids.append(cid)

                def _probe_model(cid: str) -> tuple[str, dict | None, list[str]]:
                    pinfo = pub_models.get(cid) or {}
                    wire_model = pinfo.get("wireId") or CANONICAL_TO_ZCRE_WIRE.get(cid, cid)
                    known_wire_map = pinfo.get("wireResMap") or {}
                    (d1_str, d1_num), (d2_str, d2_num) = _durations_for_model(cid)

                    # Special resolution-less model (`kling-3` uses empty resolution on ZCRE)
                    if cid == "kling-3.0":
                        st1, j1 = _quote_once(opener, headers, workspace_id, wire_model, "", d1_str)
                        st2, j2 = _quote_once(opener, headers, workspace_id, wire_model, "", d2_str)
                        if st1 != 200 or st2 != 200 or not j1 or not j2:
                            return cid, None, []
                        c1, c2 = int(j1["estimated_credit_amount"]), int(j2["estimated_credit_amount"])
                        bc1 = int(j1.get("estimated_credit_amount_before_campaign") or c1)
                        bc2 = int(j2.get("estimated_credit_amount_before_campaign") or c2)
                        fit = _fit_zcre_rate_curve(d1_num, c1, bc1, d2_num, c2, bc2, j1.get("applied_campaign_discount_rate"))
                        rates = {r: fit["rate"] for r in ("720p", "1080p", "4K")}
                        formulas = {r: fit["formula"] for r in ("720p", "1080p", "4K")}
                        entry: dict = {"rates": rates, "zcreFormula": formulas}
                        if fit["discPct"] > 0:
                            entry["beforeRates"] = {r: fit["beforeRate"] for r in ("720p", "1080p", "4K")}
                            entry["tag"] = f"{fit['discPct']}% 할인"
                        st_na1, j_na1 = _quote_once(opener, headers, workspace_id, wire_model, "", d1_str, {"generateAudio": False})
                        st_na2, j_na2 = _quote_once(opener, headers, workspace_id, wire_model, "", d2_str, {"generateAudio": False})
                        if st_na1 == 200 and st_na2 == 200 and j_na1 and j_na2:
                            nc1, nc2 = int(j_na1["estimated_credit_amount"]), int(j_na2["estimated_credit_amount"])
                            nbc1 = int(j_na1.get("estimated_credit_amount_before_campaign") or nc1)
                            nbc2 = int(j_na2.get("estimated_credit_amount_before_campaign") or nc2)
                            nfit = _fit_zcre_rate_curve(d1_num, nc1, nbc1, d2_num, nc2, nbc2, j_na1.get("applied_campaign_discount_rate"))
                            entry["noAudioRates"] = {r: nfit["rate"] for r in ("720p", "1080p", "4K")}
                            entry["zcreNoAudioFormula"] = {r: nfit["formula"] for r in ("720p", "1080p", "4K")}
                        return cid, entry, ["720p", "1080p", "4K"]

                    # Probe all 5 canonical resolutions (`480p`, `720p`, `1080p`, `2K`, `4K`) so backend-newly-enabled
                    # resolutions are caught immediately even before frontend chunks update
                    rates: dict[str, float] = {}
                    base_adds: dict[str, int] = {}
                    before_rates: dict[str, float] = {}
                    formulas: dict[str, dict] = {}
                    no_audio_rates: dict[str, float] = {}
                    no_audio_formulas: dict[str, dict] = {}
                    max_disc_pct = 0
                    supported_res: list[str] = []

                    check_no_audio = cid.startswith("veo-3.1")

                    for cres in RES_ORDER:
                        # If public catalog chunk explicitly listed resolutions for this model, still probe all 5
                        # on rate_card_version bumps so newly unlocked resolutions (like 480p or 4K) are never missed!
                        matched_wire = ""
                        j1 = j2 = None
                        for wres in _wire_res_candidates(cid, cres, known_wire_map):
                            st1, rj1 = _quote_once(opener, headers, workspace_id, wire_model, wres, d1_str)
                            if st1 == 200 and rj1:
                                st2, rj2 = _quote_once(opener, headers, workspace_id, wire_model, wres, d2_str)
                                if st2 == 200 and rj2:
                                    matched_wire = wres
                                    j1, j2 = rj1, rj2
                                    break
                            elif st1 in (401, 403):
                                return cid, None, []
                        if not j1 or not j2:
                            continue

                        supported_res.append(cres)
                        c1, c2 = int(j1["estimated_credit_amount"]), int(j2["estimated_credit_amount"])
                        bc1 = int(j1.get("estimated_credit_amount_before_campaign") or c1)
                        bc2 = int(j2.get("estimated_credit_amount_before_campaign") or c2)
                        fit = _fit_zcre_rate_curve(d1_num, c1, bc1, d2_num, c2, bc2, j1.get("applied_campaign_discount_rate"))
                        rates[cres] = fit["rate"]
                        if fit["baseAdd"] > 0:
                            base_adds[cres] = fit["baseAdd"]
                        formulas[cres] = fit["formula"]
                        if fit["discPct"] > 0:
                            before_rates[cres] = fit["beforeRate"]
                            max_disc_pct = max(max_disc_pct, fit["discPct"])

                        if check_no_audio and matched_wire:
                            sna1, jna1 = _quote_once(opener, headers, workspace_id, wire_model, matched_wire, d1_str, {"generateAudio": False})
                            sna2, jna2 = _quote_once(opener, headers, workspace_id, wire_model, matched_wire, d2_str, {"generateAudio": False})
                            if sna1 == 200 and sna2 == 200 and jna1 and jna2:
                                nc1, nc2 = int(jna1["estimated_credit_amount"]), int(jna2["estimated_credit_amount"])
                                nbc1 = int(jna1.get("estimated_credit_amount_before_campaign") or nc1)
                                nbc2 = int(jna2.get("estimated_credit_amount_before_campaign") or nc2)
                                nfit = _fit_zcre_rate_curve(d1_num, nc1, nbc1, d2_num, nc2, nbc2, jna1.get("applied_campaign_discount_rate"))
                                no_audio_rates[cres] = nfit["rate"]
                                no_audio_formulas[cres] = nfit["formula"]

                    if not rates:
                        return cid, None, []

                    prev_entry = zcre_models.get(cid) if isinstance(zcre_models.get(cid), dict) else {}
                    new_entry: dict = {}
                    # Preserve vref pricing metadata (`vrefFree` / `vrefSwitchRates` / `vrefAddRates`) from baseline
                    for keep_k in ("vrefFree", "vrefSwitchRates", "vrefAddRates", "vrefOutputRates", "ceilCredits"):
                        if keep_k in prev_entry:
                            new_entry[keep_k] = copy.deepcopy(prev_entry[keep_k])
                    # If a new resolution (e.g. 480p) was added to a model with `vrefSwitchRates`, scale proportionally if needed
                    if "vrefSwitchRates" in new_entry and isinstance(new_entry["vrefSwitchRates"], dict):
                        vsr = new_entry["vrefSwitchRates"]
                        if "720p" in vsr and "720p" in rates and rates["720p"] > 0:
                            ratio = vsr["720p"] / rates["720p"]
                            for cres, rval in rates.items():
                                if cres not in vsr:
                                    vsr[cres] = round(rval * ratio, 1)

                    new_entry["rates"] = rates
                    new_entry["zcreFormula"] = formulas
                    if base_adds:
                        new_entry["baseAdd"] = base_adds
                    if before_rates:
                        new_entry["beforeRates"] = before_rates
                    if no_audio_rates:
                        new_entry["noAudioRates"] = no_audio_rates
                        new_entry["zcreNoAudioFormula"] = no_audio_formulas
                    if max_disc_pct > 0:
                        new_entry["tag"] = f"{max_disc_pct}% 할인"
                    return cid, new_entry, supported_res

                with ThreadPoolExecutor(max_workers=8) as pool:
                    futs = {pool.submit(_probe_model, cid): cid for cid in candidate_cids}
                    for fut in as_completed(futs):
                        try:
                            cid, updated_entry, sup_res = fut.result()
                            if updated_entry and sup_res:
                                zcre_models[cid] = updated_entry
                                if cid in cat_by_id:
                                    merged = sort_res_list(set(cat_by_id[cid].get("res") or []) | set(sup_res))
                                    cat_by_id[cid]["res"] = merged
                                changed = True
                        except Exception:
                            pass

                pricing["zcreRateCardVersion"] = live_rc_ver
                if enabled_sig:
                    pricing["zcreEnabledSig"] = enabled_sig
                changed = True

        if changed:
            base_ver = str(pricing.get("version") or "2026.12.22.1").split("+")[0]
            rc_part = f"rc{pricing.get('zcreRateCardVersion', 'pub')}"
            digest = hashlib.sha1(
                json.dumps(
                    {"cat": [(m.get("id"), m.get("res")) for m in catalog], "zm": zcre_models},
                    sort_keys=True,
                    ensure_ascii=False,
                ).encode("utf-8")
            ).hexdigest()[:8]
            pricing["version"] = f"{base_ver}+zcre.{rc_part}.{digest}"
            pricing["updatedAt"] = dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")

        return changed, pricing


XBRUSH_TO_CANONICAL_ID: dict[str, str] = {
    "seedance-2.6": "seedance-2.6",
    "seedance-2.6-flash": "seedance-2.6-flash",
    "seedance-2.5": "seedance-2.5",
    "seedance-2.5-flash": "seedance-2.5-flash",
    "seedance-2.0": "seedance-2.0",
    "seedance-2.0-fast": "seedance-2.0-fast",
    "seedance-2.0-mini": "seedance-2.0-mini",
    "wan-3.0-video": "wan-3.0",
    "wan-3.0-video-ref": "wan-3.0",
    "wan-3.0-video-prime": "wan-3.0-prime",
    "wan-3.0-video-prime-ref": "wan-3.0-prime",
    "kling-v4-5-preview": "kling-4.5-preview",
    "kling-v4-5-preview-ref": "kling-4.5-preview",
    "kling-v4": "kling-4.0",
    "kling-v4-ref": "kling-4.0",
    "kling-v4-flash": "kling-4.0-omni",
    "kling-v4-flash-ref": "kling-4.0-omni",
    "kling-v3": "kling-3.0",
    "pixverse-v7": "pixverse-v7",
    "pixverse-v7-ref": "pixverse-v7",
    "muse-video-2": "muse-video-2",
    "muse-video-2-ref": "muse-video-2",
    "gemini-omni-1.1-flash": "gemini-omni-1.2-flash",
    "gemini-omni-1.2-flash": "gemini-omni-1.2-flash",
    "minimax-h3": "minimax-h3",
    "minimax-h3-ref": "minimax-h3",
    "minimax-h3-max": "minimax-h3-max",
    "minimax-h3-max-ref": "minimax-h3-max",
    "grok-imagine-video-1.5": "grok-video-1.5",
    "grok-imagine-video-1.5-ref": "grok-video-1.5",
}


def discover_live_xbrush_pricing(
    api_key: str,
    base_pricing: dict,
    force: bool = False,
) -> tuple[bool, dict]:
    """Queries https://api.xbrush.ai/v1/models to auto-sync live xBrush per-second video rates & resolutions."""
    clean_key = (api_key or "").strip()
    if not clean_key or not isinstance(base_pricing, dict):
        return False, base_pricing

    try:
        req = urllib.request.Request(
            "https://api.xbrush.ai/v1/models",
            headers={
                "Authorization": f"Bearer {clean_key}",
                "X-API-Key": clean_key,
                "Accept": "application/json",
                "User-Agent": UA_EDG,
            },
        )
        with urllib.request.urlopen(req, timeout=7.0) as resp:
            raw = resp.read(2_097_152).decode("utf-8", errors="replace")
        items = json.loads(raw)
    except Exception:
        return False, base_pricing

    if not isinstance(items, list):
        return False, base_pricing

    pricing = copy.deepcopy(base_pricing)
    catalog: list[dict] = pricing.setdefault("modelCatalog", [])
    cat_by_id: dict[str, dict] = {str(m["id"]): m for m in catalog if isinstance(m, dict) and m.get("id")}
    xb_plat = pricing.setdefault("platforms", {}).setdefault("xbrush", {})
    xb_models: dict[str, dict] = xb_plat.setdefault("models", {})

    discovered: dict[str, dict] = {}
    for m in items:
        if not isinstance(m, dict) or m.get("domain") != "video":
            continue
        raw_id = str(m.get("id") or "").strip().lower()
        cid = XBRUSH_TO_CANONICAL_ID.get(raw_id)
        if not cid:
            cand = raw_id[:-4] if raw_id.endswith("-ref") else raw_id
            if cand in cat_by_id:
                cid = cand
        if not cid or cid not in cat_by_id:
            continue

        p_obj = m.get("pricing") if isinstance(m.get("pricing"), dict) else {}
        if p_obj.get("calType") != "perSecond":
            continue
        pt_cfg = p_obj.get("pointConfig") if isinstance(p_obj.get("pointConfig"), dict) else {}
        rates: dict[str, float] = {}
        for rk, rv in pt_cfg.items():
            nr = normalize_res_token(str(rk))
            if nr and isinstance(rv, (int, float)) and rv > 0:
                rates[nr] = round(float(rv), 2)
        if not rates:
            continue

        vref_rates: dict[str, float] = {}
        ref_v = p_obj.get("referenceVideo") if isinstance(p_obj.get("referenceVideo"), dict) else {}
        ref_pt = ref_v.get("pointConfig") if isinstance(ref_v.get("pointConfig"), dict) else {}
        for rk, rv in ref_pt.items():
            nr = normalize_res_token(str(rk))
            if nr and isinstance(rv, (int, float)) and rv > 0:
                vref_rates[nr] = round(float(rv), 2)

        slot = discovered.setdefault(cid, {"rates": {}, "vrefAddRates": {}})
        # Non-ref entry takes precedence for base rates; ref entry enriches vrefAddRates
        if not raw_id.endswith("-ref") or not slot["rates"]:
            slot["rates"].update(rates)
        if vref_rates:
            slot["vrefAddRates"].update(vref_rates)

    if not discovered:
        return False, base_pricing

    sig = hashlib.sha1(json.dumps(discovered, sort_keys=True).encode("utf-8")).hexdigest()[:10]
    prev_sig = str(pricing.get("xbrushModelsSig") or "")
    if not force and sig == prev_sig:
        return False, pricing

    changed = False
    for cid, spec in discovered.items():
        prev_e = xb_models.get(cid) if isinstance(xb_models.get(cid), dict) else {}
        new_e = copy.deepcopy(prev_e)
        new_e["rates"] = {r: spec["rates"][r] for r in sort_res_list(spec["rates"].keys())}
        if spec["vrefAddRates"]:
            new_e["vrefAddRates"] = {r: spec["vrefAddRates"][r] for r in sort_res_list(spec["vrefAddRates"].keys())}
        if new_e != prev_e:
            xb_models[cid] = new_e
            changed = True
        if cid in cat_by_id:
            merged_res = sort_res_list(set(cat_by_id[cid].get("res") or []) | set(new_e["rates"].keys()))
            if merged_res != cat_by_id[cid].get("res"):
                cat_by_id[cid]["res"] = merged_res
                changed = True

    if changed or sig != prev_sig:
        pricing["xbrushModelsSig"] = sig
        base_ver = str(pricing.get("version") or "2026.12.31.1").split("+")[0]
        rc_part = f"rc{pricing.get('zcreRateCardVersion', 'pub')}"
        pricing["version"] = f"{base_ver}+live.{rc_part}.xb{sig[:6]}"
        pricing["updatedAt"] = dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")
        return True, pricing

    return False, pricing
