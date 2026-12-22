# EL fair

**[English](#english) · [한국어](#한국어)**

---

<a id="english"></a>

## EL fair — 9:16 Translucent AI Video Credit & Fair Rate Widget (Windows 11 & macOS · Free / No Commercial Sale)

`EL fair` is a lightweight Windows 11 & macOS translucent glass desktop widget that compares **real per-clip costs across 34+ AI video models** (`Seedance 2.6`, `Kling 4.5 Preview`, `HappyWAN Prime`, `PixVerse V7`, `Runway Gen-4`, `Luma Ray 2`, `Vidu Q3`, `Sora 2`, `Veo 3.1`, plus unlimited custom models) and values your remaining credits using **undiscounted monthly regular 1-credit rates** — showing **only the platforms you actually use**.

- **1-Click `한/EN` Toggle (`L` shortcut)**: Switch the entire interface, model catalog, plan tiers, and native sign-in dialogs between **English** and **Korean** at any time (auto-detects OS locale on first launch).

### 1-Line Setup — Just Tell Your AI Agent: *"Install and set up EL fair"*

Open this folder in **Claude Code**, **OpenAI Codex**, **Google Antigravity (Carbon / Neon)**, or **Cursor** and say:

> **"Install and set up EL fair"** *(or in Korean: **"이거 설치해줘"**)*

Following [`AGENTS.md`](./AGENTS.md) / [`CLAUDE.md`](./CLAUDE.md), your agent automatically:
1. Probes local API keys, CLIs (`dreamina-canvas`), and MCP servers (`xbrush`, `gentri`, `newtake`, `fal-ai`, etc.),
2. Asks which platforms you actually have accounts on (unjoined platforms stay 100% hidden),
3. Wires live balance sync + installs the `el-fair-sync` skill so spent credits update on screen within **1 second**, and launches `EL fair` on your desktop.

### Core Features

- **Fair Regular-Monthly Valuation (Exact to the Last Cent / Won)**:
  - Defaults to **undiscounted monthly regular plans** (annual/promo tiers are separated under `Ref:` at the bottom of plan selectors). Displayed `1C unit rate × balance (or clip deduction)` always matches `$0.01` / `₩1` to the exact last digit.
- **Interactive Live Ranking Flip**:
  - Change model, resolution (`480p` / `720p` / `1080p` / `2K` / `4K`), duration, audio toggle, or `+6s` video reference surcharge and watch your joined platforms dynamically re-rank from lowest real cost upward.
- **Joined-Sites-Only Display + 26+ Built-in Platforms + Custom Site Builder**:
  - Includes 26 global & Korean platforms (`fal.ai`, `Replicate`, `WaveSpeed`, `Together`, `SiliconFlow`, `Runway`, `Kling`, `Luma`, `Hailuo MiniMax`, `PixVerse`, `Pika`, `Vidu`, `Sora`, `Google Flow (Veo)`, `Pollo AI`, `Freepik`, `Krea`, `SeaArt`, `ZCRE`, `Gentri`, `Dropshot`, `xbrush`, `Morphic`, `Dreamina`, `Higgsfield`, `Newtake`) + **`+ Add Custom Site`** for any unlisted service (`$ USD` / `₩ KRW`, REST API, MCP, or built-in 1-time sign-in).
- **Zero Browser Extension Dependency**:
  - Uses Windows native `WebView2` for 1-time sign-in on web-only platforms, silently keeping sessions alive in the background and alerting only if a session genuinely expires.
- **Windows 11 Translucent Glass & Proportional Scaling**:
  - Continuous `15%–96%` background translucency slider while keeping foreground text **100% solid opaque**, plus 8-direction proportional resize (`414×736 = 100%`).

### Standalone App Quick Start (No Python Required)

- **Windows 11**: Download and run **`EL_fair_v1.2.exe`** from **Releases** (if Windows SmartScreen appears on unsigned open-source binaries, click **`More info` → `Run anyway`**).
- **macOS (Apple Silicon & Intel)**: Download **`EL_fair_v1.2_macOS.dmg`** from **Releases**, drag **`EL fair.app`** to **`Applications`**, and on first launch **Right-Click → Open** (or run `xattr -cr "/Applications/EL fair.app"` if macOS Gatekeeper blocks unsigned open-source apps).
- **Live Rate-Card & New Resolution Auto-Discovery (`F5` / `↻`)**: Automatically detects newly unlocked resolutions (e.g. `480p` / `4K`), new models, and live discount rate cards directly from ZCRE on `F5` / Refresh (`↻`) & every 30m, plus syncs `el-fair/pricing.json` across all 26 platforms without reinstalling.
- Click **`[+ Add / Manage Sites]`** to toggle the platforms you use or register a custom site.

---

<a id="한국어"></a>

## EL fair — 9:16 반투명 AI 영상 생성 공정 단가 & 실시간 크레딧 현황판 (Windows 11 · macOS · 무료 / 상업적 판매 금지)

`EL fair`는 연간 선결제·얼리버드·한시 특가로 왜곡된 단가가 아니라 **할인 없는 월간 정가 1크레딧 단가**를 기준으로, **내가 실제 가입한 영상 생성 사이트들끼리만** **34종+ 최신 영상 모델**의 1컷 실비용과 보유 크레딧 가치를 실시간 비교해 주는 데스크톱 반투명 위젯입니다.

- **실시간 `한/EN` 전환 (`L` 단축키)**: 상단 타이틀바의 **`한/EN`** 버튼(또는 키보드 `L`)으로 한국어·영어를 즉시 전환할 수 있으며, 첫 실행 시 OS 언어를 자동 감지합니다.

### 1줄 설치 — AI 에이전트에게 `"이거 설치해줘"`라고 말하세요

**Carbon · Neon (Google Antigravity)**, **Claude Code**, **OpenAI Codex**, **Cursor** 어느 에이전트든 이 폴더를 열고 아래 한 마디만 입력하면 됩니다.

> **"이거 설치해줘"**

에이전트가 [`AGENTS.md`](./AGENTS.md) / [`CLAUDE.md`](./CLAUDE.md) 프로토콜에 따라 자동으로:
1. 내 PC의 **API 키 · CLI(`dreamina-canvas`) · MCP 서버**를 자동 탐색(`probe`)하고,
2. **현재 본인이 실제 가입·사용 중인 사이트**만 물어 활성화한 뒤(미가입 사이트는 어디에도 뜨지 않음),
3. `el-fair-sync` 스킬을 등록해 **영상을 생성해 크레딧을 쓸 때마다 1초 안에 잔액이 자동 차감·갱신**되도록 연결하고 바탕화면에 `EL fair`를 실행해 줍니다.

### 주요 기능 요약

- **월간 원정가 기준 공정 계산**: 표시된 `1C 정가 단가 × 잔액(또는 차감량)`이 달러(`$0.01`)·원화(`₩1`) 끝자리까지 100% 일치합니다.
- **실시간 인터랙티브 등수 변동**: 모델·화질·초수·사운드·참조비디오 조건을 바꿀 때마다 내 가입 사이트 최저가 순위가 실시간으로 재정렬됩니다.
- **26개 주요 사이트 내장 + 무제한 직접 등록**: 목록에 없는 사이트나 신규 전용 모델도 `[+ 사이트 추가·관리]` → `[+ 새 사이트 직접 등록]`에서 바로 추가할 수 있습니다.
- **외부 브라우저 무의존 내장 1회 로그인**: 앱 내장 `WebView2` 창에서 최초 1회만 로그인하면 백그라운드에서 무음 세션을 유지하고, 세션이 실제로 끊겼을 때만 알려줍니다.
- **바탕 반투명 슬라이더(`15%~96%`) & 창 크기 비례 스케일링(`414×736 = 100%`)**: 바탕만 반투명하게 비치고 글씨는 100% 선명한 불투명을 유지합니다.

### CLI 명령어 레퍼런스 (`setup_agent.py` 또는 `EL_fair_v1.2.exe`)

```bash
python setup_agent.py probe
python setup_agent.py configure --owned zcre,dreamina,xbrush --import-detected --install-skill --create-shortcut --launch
python setup_agent.py sync
python setup_agent.py sync-pricing
python setup_agent.py set-balance gentri 15000 --conn "Gentri MCP"
python setup_agent.py deduct zcre 295
python setup_agent.py add-platform --id fal --name "fal.ai" --url "https://fal.ai/dashboard" --paid-usd 50 --credits 50 --balance 34.5 --rate-720p 0.12
```

### 단독 실행 파일 빠른 시작 (Python 설치 불필요)

- **Windows 11**: **Releases**에서 **`EL_fair_v1.2.exe`** 다운로드 후 실행 (미서명 오픈소스 SmartScreen 경고 시 **`추가 정보` → `실행`**).
- **macOS (Apple Silicon & Intel)**: **Releases**에서 **`EL_fair_v1.2_macOS.dmg`** 다운로드 → **`EL fair.app`**을 **`응용 프로그램(Applications)`** 폴더로 드래그 → 최초 실행 시 **우클릭 → 열기** (또는 터미널에서 `xattr -cr "/Applications/EL fair.app"`).
- **실시간 신규 화질·단가 자동 감지 (`F5` / `↻` + `pricing.json`)**: `F5` 또는 상단 `↻` 새로고침 시(및 30분 주기로) 지크(ZCRE)에 새로 열린 해상도·신규 모델·실시간 할인 요금표를 서버에서 직접 자동 감지하며, 26개 전체 플랫폼 단가표(`el-fair/pricing.json`)도 앱 재설치 없이 무음 동기화합니다.

### 프라이버시 & 자동 업데이트 안내

- 모든 잔액·설정·암호화 세션은 사용자 PC 로컬(Windows `%LOCALAPPDATA%\EL_fair\` · macOS `~/Library/Application Support/EL_fair/`)에만 보관되며 외부 수집 서버로 전송되지 않습니다.
- 배포 저장소(`githubRepo` 또는 `updateSourceUrl`)가 지정된 경우 릴리즈 파일명 변경을 감지해 업데이트 창을 띄우며, 사용자가 승인했을 때만 교체합니다.

## License — Free for Personal Use · NO COMMERCIAL SALE (상업적 판매 금지)

Released under the [EL works Free Non-Commercial Software License](./LICENSE).

- **Allowed**: Free download, personal/creator use, modification, and free redistribution with attribution.
- **Strictly Prohibited**: **Commercial sale, resale, paid bundling (paid courses/packages/subscriptions), or commercial redistribution** of this software (original or modified, source or binaries) is strictly prohibited without prior written permission from EL works / ISOI.
- **상업적 판매·유료 재배포 금지**: 본 프로그램(원본·수정본·소스·실행 파일 일체)을 유료로 판매·재판매하거나, 유료 강의·패키지·구독 상품에 끼워 파는 행위는 엄격히 금지합니다.
