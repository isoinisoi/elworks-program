---
name: el-fair-sync
description: Automatically updates the user's live EL fair desktop credit widget whenever video, image, or audio credits are spent or checked across Dreamina, ZCRE, Gentri, Dropshot, xbrush, Morphic, Higgsfield, Newtake, fal.ai, or custom platforms.
---

# EL fair Live Credit Reflection Skill

`EL fair` is installed at `{{EL_FAIR_DIR}}` and runs as an always-on translucent desktop widget watching its config file every 1.0 second.

## When to Trigger
Whenever you finish generating a video/image/audio clip (via CLI, MCP, API, or browser automation) or check a user's account balance on any connected platform:

1. **If the platform has a CLI / API / local MCP connector** (`dreamina`, `xbrush`, `gentri`, `newtake`, or custom connector):
   ```bash
   python "{{EL_FAIR_DIR}}/setup_agent.py" sync
   ```
2. **If you called a host-authenticated MCP tool and already know the new remaining balance**:
   ```bash
   python "{{EL_FAIR_DIR}}/setup_agent.py" set-balance <platform_id> <new_balance> --conn "MCP 실시간"
   ```
3. **If you spent `<N>` credits on a web/manual platform and know the exact deduction**:
   ```bash
   python "{{EL_FAIR_DIR}}/setup_agent.py" deduct <platform_id> <N>
   ```

The running `EL fair` desktop widget detects the update within **1 second** and refreshes the user's remaining credits, fiat valuation, and cut count live on screen.

## CPP Homework Checklist Commands (Hidden CPP Mode)
When the user asks you to add, check, or manage **CPP homework tasks** (`CPP 숙제`):
- Check current CPP status & tasks:
  ```bash
  python "{{EL_FAIR_DIR}}/setup_agent.py" cpp-status
  ```
- Mark a platform as CPP (or `--off` to uncheck):
  ```bash
  python "{{EL_FAIR_DIR}}/setup_agent.py" cpp-set <platform_id> --open
  ```
- Add a CPP homework item (appears live in the docked CPP side panel within 1 second):
  ```bash
  python "{{EL_FAIR_DIR}}/setup_agent.py" cpp-add --platform <platform_id> --title "<task>" --due "<optional due>" --open
  ```
- Check off or remove a homework item:
  ```bash
  python "{{EL_FAIR_DIR}}/setup_agent.py" cpp-done <homework_id>
  python "{{EL_FAIR_DIR}}/setup_agent.py" cpp-remove <homework_id>
  ```
