# CLAUDE.md — EL fair Automatic Setup & Live MCP/CLI/API Sync

Read and follow [AGENTS.md](./AGENTS.md) in full whenever the user asks to install, set up, connect, or update **EL fair** (e.g. `"이거 설치해줘" / "Install and set up EL fair"`, `"내 플랫폼 연결해줘"`).

Quick summary for Claude Code:
1. Run `python setup_agent.py probe` (or `.\EL_fair_v1.0.exe probe`) and check your active MCP tools.
2. Ask the user ONLY which video AI platforms they are actually signed up for (26 built-in catalog sites + unlimited custom sites). Unjoined sites MUST NOT appear on screen.
3. Run `python setup_agent.py configure --owned <joined_ids_only> --import-detected --install-skill --create-shortcut --launch` (and `python setup_agent.py add-platform ...` for any site outside the 26-site catalog).
4. Call any active balance MCP tools and push live balances via `python setup_agent.py set-balance <id> <balance> --conn "MCP 실시간"`. The open desktop widget hot-reloads on screen within 1 second.
