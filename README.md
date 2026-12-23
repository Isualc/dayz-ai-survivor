# ISU Survivor for DayZ

Take up to ten AI survivors across Chernarus, Livonia, Sakhal or Nasdara. Give each a role, equipment, a voice and a model. Travel together in co-op, scatter the group in free survival or pit them against each other in battle royale.

**[Download the Setup ZIP](https://github.com/Isualc/dayz-ai-survivor/releases/latest/download/dayz-ai-survivor-Setup.zip)** · [Watch the menu clip](https://github.com/Isualc/dayz-ai-survivor/releases/download/v1.5.0/ISU-Survivor-v1.5.0.mp4) · [Deutsch](README.de.md)

![Three survivors in the new squad setup menu on Nasdara](docs/images/arena_team.jpg)

## What's new in v1.5.0

- Survivors eat and drink between travel legs and share spare supplies with nearby allies. Partly used supplies, water and energy carry over after a restart.
- Press **Insert** to see active survivors and API users. Use keys 1–6 or the mouse in the command wheel. The squad HUD fits ten survivors.
- Model selection now includes Sonnet and Opus 5.6, DeepSeek API, GPT-6.1 Terra through the OpenAI router and Gemini Helium through Antigravity. Access depends on your account.

Extract the Setup ZIP and run `INSTALL.bat`, then `start_game.bat`. Join the local server from the LAN tab, press **Insert** and start co-op with one survivor. Cloud models use your own plan quota or paid API key. Local Gemma shares GPU memory with DayZ.

**▶ On the Steam Workshop:** [ISU Survivor — AI Companions](https://steamcommunity.com/sharedfiles/filedetails/?id=3751378445) (core) · [ISU Survivor — Voice & Menu](https://steamcommunity.com/sharedfiles/filedetails/?id=3751379952) — the in-game half of the project. You still need the companion daemon (this repo) and DayZ-Expansion-AI.

> **This is the public, sanitized copy.** All keys, tokens, personal data and machine-specific settings have been removed — you supply your own (see the guides below). Large/derived assets are **not** in the repo and are fetched on first run: the LLM model weights (`models/`), the llama.cpp binaries (`tools/llama-bin/`), the third-party DayZ/Expansion reference sources (`reference/`), and the packed mods (`build/`).
>
> Deutsche Fassung mit voller Phasen-Historie: **[README.de.md](README.de.md)**.

---

## Documentation

| Guide | What it covers |
|---|---|
| **[docs/api_keys_en.md](docs/api_keys_en.md)** | Every API key — which ones, where to get them, how to set them |
| **[docs/discord_bot_setup_en.md](docs/discord_bot_setup_en.md)** | Creating the Discord voice bots step by step (one per NPC) |
| **[docs/claude_cli_setup_en.md](docs/claude_cli_setup_en.md)** | Installing the Claude Code CLI, authenticating, and how model selection routes |
| [docs/steam_workshop_publish_en.md](docs/steam_workshop_publish_en.md) | Publishing the two mod halves to the Steam Workshop |
| [docs/protocol.md](docs/protocol.md) | The JSON file-bridge protocol between the daemon and the mod |
| [.env.example](.env.example) | The complete catalog of environment variables |

---

## Quick install (recommended)

> Use the attached Setup ZIP. The automatic source archives omit the packed mods.

Grab the **`dayz-ai-survivor-Setup.zip`** from the [latest release](https://github.com/Isualc/dayz-ai-survivor/releases), unzip it anywhere, and **double-click `INSTALL.bat`**. A guided wizard then does, in order, everything the individual scripts below do — with live progress and full path auto-detection:

1. **Tools** — detects Python, Node.js and the Claude Code CLI; installs missing ones via `winget`.
2. **Paths** — finds your Steam library, DayZ and DayZ Server automatically (no hard-coded `D:\...`) and stores the `DAYZ_*` variables for you.
3. **Workshop mods** — opens a helper page with all eight dependencies and waits, with a live checklist, until Steam has downloaded them.
4. **Server** — links the mods into the server and **deploys the pre-packed `IsuSurvivor` + `IsuVoice` PBOs that ship inside the ZIP**, so you do **not** need DayZ Tools.
5. **Python packages** — installs everything from [`requirements.txt`](requirements.txt).
6. **Claude + extras** — walks you through the Claude login, and (optional) the ElevenLabs, Discord and cloud-model keys, with the right links.

The only things that stay manual are the **API keys** and the **Discord bot** — and the wizard opens the right pages and prompts for each. When it finishes it offers to launch `start_game.bat`. Re-running it is safe: every step skips work that is already done.

*Building the ZIP yourself (maintainers): `powershell -ExecutionPolicy Bypass -File tools\make_release.ps1` bundles the freshly packed PBOs into `dist\dayz-ai-survivor-Setup.zip`.*

If you instead **clone this repo** (rather than using the Setup ZIP), the `build\` PBOs are not included — follow the manual one-time setup below, which packs them with DayZ Tools.

---

## Prerequisites

- **Windows** with PowerShell (the tooling is PowerShell/`.bat`; the daemon is Python).
- **DayZ** + **DayZ Server** (from Steam). **DayZ Tools** is only needed if you clone the repo and pack the mods yourself — the Setup ZIP ships the packed PBOs.
- The **DayZ-Expansion** mod chain (CF → Dabs Framework → Expansion-Core → Expansion-AI) — subscribed via Steam Workshop. See setup below.
- **Python 3.11+** with the `mcp` package (`python -m pip install mcp`).
- **Node.js 18+** and the **Claude Code CLI** (`npm install -g @anthropic-ai/claude-code`) — see [the CLI guide](docs/claude_cli_setup_en.md).
- **Claude** access: a Max/Pro plan login *or* an `ANTHROPIC_API_KEY`.
- *(For voice)* an **ElevenLabs** key and one or more **Discord bot** tokens.
- *(Optional)* OpenAI / Gemini / xAI keys to run other models in the arena.

## Project layout

```
mod\IsuSurvivor\           EnforceScript server mod (bridge, motor, sensing, chat hook)
mod\IsuVoice\              In-game menu, command wheel, nameplates, voice SoundSets
daemon\bridge.py           File-bridge client + situation formatter
daemon\dayz_mcp.py         MCP server: the brain's tools (observe, move_to, loot_area, say, ...)
daemon\run_agent.py        Agent runner: Claude Code headless as the survivor brain
daemon\arena_supervisor.py Starts/stops the arena agents on a menu command
daemon\orchestrator.py     Referee / situation center over the squad (menu toggle)
daemon\persona_de.md       System prompt: who Viktor is and how he thinks
daemon\test_driver.py      Manual control + acceptance tests (demo, demo2)
agent_home\                The brain's working dir (CLAUDE.md = long-term memory; journal\ at runtime)
tools\                     Pack / install / start scripts (PowerShell, ASCII-only)
voice\                     Voice-line catalog + ElevenLabs generator
docs\                      Setup guides + the bridge protocol
```

## Configuration — paths via environment variables

The scripts locate your DayZ install through environment variables, with the standard Steam library as the default. Set them (via `setx`, or in a `.env` file you keep local) if your install is elsewhere — e.g. a custom Steam library on another drive.

| Variable | Default (standard Steam library) |
|---|---|
| `DAYZ_SERVER_DIR` | `C:\Program Files (x86)\Steam\steamapps\common\DayZServer` |
| `DAYZ_DIR` | `C:\Program Files (x86)\Steam\steamapps\common\DayZ` |
| `DAYZ_WORKSHOP_DIR` | `C:\Program Files (x86)\Steam\steamapps\workshop\content\221100` |
| `DAYZ_TOOLS_DIR` | `C:\Program Files (x86)\Steam\steamapps\common\DayZ Tools` |

All other variables (API keys, Discord tokens, player name, mic) are documented in [.env.example](.env.example).

## One-time setup

### 1. Subscribe to DayZ-Expansion-AI

The dependency chain is CF → Dabs Framework (DF) → Expansion-Core → Expansion-AI. Subscribe to all of them on the Steam Workshop (DayZ-Expansion-AI: <https://steamcommunity.com/sharedfiles/filedetails/?id=2792982069>). Let Steam finish downloading (~1 GB for AI).

### 2. Link the workshop mods into the server

```powershell
powershell -ExecutionPolicy Bypass -File tools\install_mods_to_server.ps1
```

Creates junctions for the Expansion mods in the server directory, copies the bikeys, and drops the dev-server config (`serverDZ-isu.cfg`: BattlEye off, signature checks off — **local development only**).

### 3. Pack the mod

```powershell
powershell -ExecutionPolicy Bypass -File tools\pack_mod.ps1
```

Packs `mod\IsuSurvivor` with the Addon Builder CLI and copies the PBO to `%DAYZ_SERVER_DIR%\@IsuSurvivor\addons`. Re-run after every code change, then restart the server. For the in-game menu / wheel / nameplates (in `mod\IsuVoice`), use `tools\pack_mod.ps1 -ModName IsuVoice`.

### 4. Start the server

```powershell
powershell -ExecutionPolicy Bypass -File tools\start_server.ps1
```

The first start takes 1–3 minutes while Expansion generates its settings and loadouts. Once `profiles\IsuSurvivor\state.json` appears and ticks every second, the bridge is alive.

## Authenticate Claude and (optionally) set keys

- **Claude brain:** either run `claude` and `/login` (Max/Pro plan), or set `ANTHROPIC_API_KEY`. Details: [docs/claude_cli_setup_en.md](docs/claude_cli_setup_en.md).
- **Voice:** set `ELEVENLABS_API_KEY` and create the Discord bots — [docs/discord_bot_setup_en.md](docs/discord_bot_setup_en.md).
- **Other models (optional):** `tools\set_api_keys.ps1` stores `OPENAI_API_KEY` / `GEMINI_API_KEY` / `XAI_API_KEY`. Full reference: [docs/api_keys_en.md](docs/api_keys_en.md).

## Running it

**Play — just two double-clicks:**

```
start_game.bat     start the dev server + supervisor + DayZ client (pick the map; add NPCs in-game)
close_game.bat     shut everything down gracefully (preserves server persistence)
```

`start_game.bat` brings up server, supervisor and client. Once you're in, open the **setup menu** (Insert key) to add up to ten NPCs and configure everything: model, role, idle cadence, turn limit, hotkeys, disposition (co-op vs. battle-royale), spawn mode, and per-NPC name/voice. Each NPC runs its own model, voice and memory.

**UI language (English / German):** `start_game.bat` and `start_server.ps1` ask once at launch (`1) English  2) Deutsch`, Enter keeps the last choice). The answer switches the launcher output **and** the whole in-game UI - setup menu, radial menu, squad HUD - and is stored in `<server>\profiles\IsuSurvivor\ui_language.txt`. Delete that file (or pass `-UiLanguage en|de`) to change it. It only affects the menus; every NPC still speaks and thinks in its own per-NPC language.

**The brain on its own (headless, no client):**

```powershell
python daemon\run_agent.py --once "Do a situation assessment, then act on priorities."
python daemon\run_agent.py            (continuous; Ctrl+C exits cleanly)
```

Power users can also drive individual pieces from `tools\` directly (e.g. `tools\start_server.ps1`, `tools\start_arena.ps1` for the CLI arena menu).

### Model selection (the prefix system)

You pick a model per NPC; the prefix decides the backend (`run_agent.resolve_backend`):

| Model string | Backend |
|---|---|
| `sonnet`, `opus`, `haiku` | Claude via your Max/Pro plan login |
| `api/sonnet`, `api/opus`, `api/haiku` | Claude via the real Anthropic API (billed per token) |
| `openai/...`, `google/...`, `xai/...` | claude-code-router (port 3456) + provider key |
| `local/gemma-4-E4B-it` | local llama-server (port 8080, free/offline) |

Claude Code is always the engine; only `ANTHROPIC_BASE_URL` is redirected. The supervisor starts the router or llama-server automatically when a turn needs one. See [the CLI guide](docs/claude_cli_setup_en.md).

## The acceptance test

```powershell
python daemon\test_driver.py demo
```

Spawns an NPC and walks it ~80 m. If it ends with `ERFOLG`, the bridge to the server mod is healthy. Other single commands: `state`, `watch`, `spawn`, `move`, `despawn` (coordinates are map coordinates, x = west-east, z = south-north; `y` is auto-derived).

## Features at a glance

- **Multi-agent arena** — four NPCs, four models, four voices, one server; they hear each other within 60 m and recognise each other by name.
- **Audible voice** — catalog phrases as pre-rendered `.ogg`, free text via ElevenLabs live TTS, delivered both in-game (3D) and over Discord.
- **Microphone input** — your mic is transcribed (ElevenLabs Scribe) and routed to the addressed NPC, or the nearest one if you don't name anyone.
- **Long-term memory** — each NPC keeps and curates its own `CLAUDE.md`; it remembers tactics and tips across sessions.
- **Autonomous looting** — a tactics layer ranks weapons/ammo/medical/food and runs the scan-prioritise-walk-pick-equip loop.
- **Inventory persistence** — inventory is restored after death/restart; agents respawn at the camp.
- **Orchestrator** (optional) — a referee that builds a shared situation picture and radios it to the squad without commanding them, preserving the model-vs-model benchmark.
- **Battle-royale mode** — free-for-all including the player, one life, equal loadouts, radio silence, showdown at the rally point.

The full phase-by-phase history (v0.4 through v1.0) is documented in **[README.de.md](README.de.md)**.

## Screenshots

<table>
<tr>
<td width="50%"><img src="docs/images/townsweep.jpg" alt="The squad sweeping a built-up town, NPCs spread out to cover ground"><br><sub><b>Town sweep</b> — the squad spreads out to search a built-up area, each NPC scouting on its own.</sub></td>
<td width="50%"><img src="docs/images/combat.jpg" alt="NPCs looting and providing covering fire in the field"><br><sub><b>In the field</b> — autonomous looting, ammo runs and covering fire, all decided by the agents.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/images/command_wheel.jpg" alt="The in-game radial command wheel with Follow, Attack, Hold, Loot and Regroup"><br><sub><b>Command wheel</b> — direct orders to the targeted NPC: Follow / Attack / Hold / Loot / Regroup.</sub></td>
<td width="50%"><img src="docs/images/arena_models.jpg" alt="The in-game arena setup menu showing per-NPC model, role, voice and language"><br><sub><b>Arena setup menu</b> (Insert key) — per-NPC provider, model, role, voice and language, all configured in-game.</sub></td>
</tr>
<tr>
<td width="50%"><img src="docs/images/coop.jpg" alt="Two NPCs trading ammo while another searches nearby"><br><sub><b>They cooperate</b> — an NPC hands off ammo it can't use (&ldquo;wrong caliber for me, but useful for someone&rdquo;) while the squad searches the area.</sub></td>
<td width="50%"><img src="docs/images/camp.jpg" alt="The squad at its home camp with a tent, the orchestrator radioing a situation report"><br><sub><b>Home base &amp; orchestrator</b> — agents regroup at the camp; the optional orchestrator radios a squad-wide situation picture.</sub></td>
</tr>
</table>

> NPCs think and speak in a **per-NPC configurable language** (set in the menu — note Viktor=Filipino, Birgit=Polski, Igor=Chinese, Konrad=Deutsch above). The German speech in these shots is just the language those slots were set to.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `state.json` never appears | Compile error — search `profiles\*.RPT` for `IsuSurvivor` / `Compile error`. |
| `commands.json` stays put | Mod not loaded — check `-servermod=@IsuSurvivor` and that the PBO is in `addons`. |
| `spawn` → "CreateObject returned no eAIBase" | Expansion-AI missing from `-mod`, or an incomplete workshop download. |
| NPC spawns naked | Normal on the very first start, before the loadout JSON is generated. Restart the server once. |
| `move_to` → "45s without progress" | Target unreachable (water, building, fence) — try another target. |
| Client crashes on join | Validate the install (`steam://validate/221100`), reset `Documents\DayZ\DayZ.cfg`, or join via Direct Connect. |

More detailed tables (including voice/Discord and model-routing issues) are in the three guides and in [README.de.md](README.de.md).

## License

[MIT](LICENSE) — © 2026 isualc AI. Applies to the original code in this repo (the IsuSurvivor / IsuVoice mod sources, the Python daemon, and the tooling).

Third-party note: this is a **mod for DayZ** and builds on the **DayZ-Expansion** framework. DayZ, its Tools, and the Expansion scripts belong to their respective owners and are **not** included here — obtain them through their official channels. DayZ-Expansion is licensed **CC BY-NC-ND 4.0**: using it as a workshop dependency is fine; copying or repackaging its code is not.
