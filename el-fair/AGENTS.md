# AGENTS.md — EL fair Agent Auto-Installer Protocol

> Compatible with **Google Antigravity (Carbon / Neon)**, **OpenAI Codex**, **Claude Code**, and **Cursor**.

When a user says **"이거 설치해줘"**, **"EL fair 연결해줘"**, or **"Install and connect EL fair"**, follow this exact 4-step workflow. Do **not** skip asking which platforms the user owns.

---

## Step 1. Auto-Probe Local APIs, CLIs, and MCPs

Run the built-in environment scanner (uses pure Python stdlib, or the standalone `.exe` if Python is not installed):

```bash
python setup_agent.py probe
# Or on Windows without Python:
# .\EL_fair_v1.0.exe probe
```

Also check your own active session MCP tools (for example: `gentri` -> `account_get`, `newtake` -> `account_user`, `xbrush` -> `xbrush_get_balance` / `get_balance`, `dropshot`, `fal-ai`).

---

## Step 2. Ask the User ONLY Which Sites They Are Actually Signed Up For

> **Strict Rule (`가입 안 된 것은 뜨지 않아야 함`)**: Never leave unjoined sites enabled. Only enable the exact platforms the user confirms they have accounts on. Unjoined sites stay 100% hidden across all tabs (portfolio total, credit grid, price rankings, model catalog, and wallet list).

Present any detected connectors briefly and ask the user:

1. **가입·사용 중인 사이트**:
   - **내장 26개 주요 사이트 카탈로그 ID**:
     - 멀티모델 통합(12): `zcre`(지크), `gentri`(젠트리), `dropshot`(드롭샷), `xbrush`, `morphic`, `dreamina`(드리미나), `higgsfield`(힉스필드), `newtake`(뉴테이크), `pollo`(Pollo AI), `freepik`(Freepik AI), `krea`(Krea AI), `seaart`(SeaArt AI)
     - API · 클라우드(5): `fal`(fal.ai), `replicate`(Replicate), `wavespeed`(WaveSpeed AI), `together`(Together AI), `siliconflow`(SiliconFlow)
     - 공식 원천 단독(9): `runway`, `kling`, `luma`, `hailuo`, `pixverse`, `pika`, `vidu`, `sora`, `veo`
   - **목록 외 모든 사이트 무제한 추가 가능**: 위 26곳에 없는 사이트나 사내 API, 신규 서비스라도 이름만 알려주면 바로 등록해 줄 수 있다고 안내합니다.
2. **구독 요금제 등급**(선택): 사용 중인 정가 요금제 등급(예: `Ultra`, `Max`, `Pro`, `Plus`, `Starter`)이 기본값(`0`)과 다르면 `--plan <id>=<idx>`로 반영합니다.
3. 웹 전용 사이트는 외부 브라우저 확장 없이 **위젯 `[잔액 · 요금제]` 탭의 `[1회 로그인]` 버튼으로 최초 1번만 로그인하면 내장 WebView2 세션으로 이후 무음 자동 동기화**되며, 원하면 현재 보유 크레딧 숫자를 초기값으로 먼저 넣어 줄 수도 있다고 안내합니다.

---

## Step 3. Configure, Wire Connectors, Install Live-Spend Skill, and Launch

Once the user replies with their owned sites:

```bash
python setup_agent.py configure \
  --owned <comma_separated_ids> \
  --import-detected \
  --install-skill \
  --create-shortcut \
  --launch
```

- Pass `--plan zcre=0,higgsfield=2` if the user specified plan tiers.
- Pass `--balance zcre=4200,higgsfield=270` if the user gave manual starting balances.
- For web-only platforms without an API/CLI/MCP, tell the user they can click **`1회 로그인`** once in `EL fair`'s `[잔액 · 요금제]` tab to enable automatic 3-minute silent background balance refresh (once connected, the login button disappears unless the session expires).
- Pass ONLY the platforms the user actually signed up for in `--owned` (e.g. `--owned fal,runway,zcre,dreamina`). Every unjoined platform stays completely hidden.
- If the user owns ANY site outside the 26 built-in catalog platforms, register it immediately (supports `$ USD` or `₩ KRW`, exact per-model rates, custom exclusive models, and live REST/CLI/MCP auto-polling):
  ```bash
  python setup_agent.py add-platform \
    --id hedra \
    --name "Hedra" \
    --url "https://www.hedra.com/app" \
    --currency USD --paid-usd 32 --credits 3000 --balance 2400 --rate-720p 10 \
    --new-model-name "Hedra Character-3" --new-model-max-dur 30
  ```
- To hide or delete an unjoined site later: `python setup_agent.py remove-platform <id>`.
  You can also attach an automatic background polling connector via `--connector-json`:
  - REST JSON API: `'{"type":"rest","url":"https://api.example.com/balance","headers":{"Authorization":"Bearer ${API_KEY}"},"jsonPath":"data.balance","label":"API 실시간"}'`
  - Local CLI: `'{"type":"cli","command":["my-cli","balance","--json"],"jsonPath":"credits","label":"CLI 실시간"}'`
  - Local MCP: `'{"type":"mcp","serverName":"my-mcp","toolName":"get_balance","jsonPath":"balance","label":"MCP 실시간"}'`

---

## Step 4. Push Host-Authenticated MCP Balances & Live Spend Updates

If your own IDE/Agent host holds OAuth MCP sessions (such as `gentri:account_get`, `newtake:account_user`, `xbrush:xbrush_get_balance`), call those MCP tools directly and push the live numbers into `EL fair`:

```bash
python setup_agent.py set-balance gentri 18500 --conn "Gentri MCP"
python setup_agent.py set-balance newtake 36000 --conn "Newtake MCP"
```

Because `EL fair` watches `%LOCALAPPDATA%\EL_fair\1_widget_config.json` every **1.0 second** (and polls configured API/CLI/MCP connectors every **3 minutes**), the translucent desktop widget updates live on screen immediately without restarting.

Whenever you generate media or spend credits for the user in subsequent tasks, run:

```bash
python setup_agent.py sync
# Or for platforms without auto-pull API:
python setup_agent.py deduct <platform_id> <credits_spent>
```
