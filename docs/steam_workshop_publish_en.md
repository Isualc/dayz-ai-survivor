# Publishing the mod to the Steam Workshop

The mod has two halves — **@IsuSurvivor** (server-side bridge) and **@IsuVoice** (client-side menu / voice / nameplates). They are published as **two separate Workshop items** with the DayZ Tools **Publisher**.

> **Both halves are only the in-game layer.** Without the companion Python + Claude Code daemon (this repository) the mod does nothing useful for a subscriber, and it requires **DayZ-Expansion-AI**. The descriptions below say so explicitly, present the project as what it is for most readers, a *single-player* setup on their own PC (Setup ZIP + `INSTALL.bat` + `start_game.bat` + their own LLM account), treat *friends who join* as the second audience (subscribe and join), and link back here — keep that structure.

## Prerequisites

- **DayZ Tools** installed (Steam → Library → Tools → *DayZ Tools*, app 830640).
- **Steam running and logged in.**
- The publish-ready mod folders, each containing `addons\*.pbo`, `mod.cpp`, and `preview.jpg`:
  - `build\@IsuSurvivor`
  - `build\@IsuVoice`
  (These are prepared in the working project. The PBOs come from `tools\pack_mod.ps1`.)
- You must **accept the Steam Workshop Legal Agreement once**: <https://steamcommunity.com/sharedfiles/workshoplegalagreement> (the Publisher also prompts you on the first upload). This is a personal/legal step — only you can accept it.

## Steps (per mod)

1. Start **Steam** and log in.
2. Launch the **Publisher**: Steam → Library → Tools → *DayZ Tools* → **Launch** → *Publisher*; or run it directly:
   `…\DayZ Tools\Bin\Publisher\Publisher.exe`
3. **New** → choose **Mod**.
4. **Directory**: point it at the mod folder (the one with `addons\` and `mod.cpp`):
   - `…\dayz-ai-survivor\build\@IsuSurvivor`
5. **Title**: `ISU Survivor — AI Companions`.
6. **Preview image**: select `build\@IsuSurvivor\preview.jpg`.
7. **Visibility**: **Hidden / Unlisted** (or Private) for the first upload — verify the page before going Public.
8. **Description**: paste the prepared text below.
9. **Tags**: tick **Mod** (plus any that apply).
10. **Publish**. Accept the Workshop Legal Agreement if prompted (you do this), then wait for the upload to finish.
11. Repeat 3–10 for **@IsuVoice**: directory `build\@IsuVoice`, title `ISU Survivor — Voice & Menu`, preview `build\@IsuVoice\preview.jpg`.

## After publishing

- The Publisher writes a **`meta.cpp`** into each mod folder (it holds the `publishedid`). **Keep it** — future updates reuse it to update the *same* Workshop item instead of creating a duplicate.
- The items start Hidden/Unlisted. Open each Workshop page, check the preview, description and required-items note, then flip to **Public** (Workshop page → *Edit* → *Change Visibility*) when you're happy.
- **Updating later**: rebuild the PBO (`tools\pack_mod.ps1` / `pack_mod.ps1 -ModName IsuVoice`), open the Publisher, select the existing item, **Publish** — it updates via the `meta.cpp` `publishedid`.
- Optional: the DayZ Launcher prefers a `.paa` logo. To show a logo in the launcher, convert `preview.jpg` with **ImageToPAA** to `logo.paa` and point `mod.cpp` `picture`/`logo` at it. Not needed for the Workshop itself.

---

## Ready-to-paste Workshop descriptions

Both descriptions use Steam BBCode. Update the version and the feature summary after each GitHub release. Check the client and server pages separately.

Reminder of the actual mod split (from `tools\start_server.ps1` / `tools\start_client.ps1`): **@IsuSurvivor is a `-servermod`**, clients never load it. Friends who join need **@IsuVoice** plus the server's Expansion chain (`@CF;@DF;@DayZ-Expansion-Bundle;@DayZ-Expansion-Licensed;@DayZ-Expansion-Animations;@VPPAdminTools`). The installer checks these six plus Expansion-Core and Expansion-AI (eight items); the Workshop "required items" box currently lists only Voice & Menu and Expansion-AI. Consider adding the Bundle, Licensed, Animations and VPPAdminTools there too so the page matches the installer. `start_game.bat` starts the client without auto-connect; the player joins `127.0.0.1:2302` from the in-game server browser (LAN tab). NPCs exist only after the player configures them in the Insert menu and presses START CO-OP / START SURVIVAL / START BATTLE ROYALE (spawn toggle Together / Separate), so never write that the player "spawns next to the squad". Audio is described as optional, verified in the code: 33 `.ogg` voice lines ship inside `mod\IsuVoice\sounds`, speech bubbles and chat work without Discord (`_discord_active()` in `daemon\dayz_mcp.py` gates only the Discord path), and without `ELEVENLABS_API_KEY` the runner just logs "Mikrofon-Hören AUS". The UI language switch (`start_game.bat`, `ui_language.txt`) and the 27 per-NPC languages (`s_LangCodes` in `IsuArenaMenu.c`) are mentioned in both texts.

**@IsuSurvivor — "ISU Survivor — AI Companions"** (Workshop id 3751378445)

```
Build a squad of up to ten survivors or scatter them across the map and see who makes it home. Give each survivor a role, a voice and a model. Play co-op, battle royale or free survival on Chernarus, Livonia, Sakhal or Nasdara. Some maps require DLC.

[h2]What happens on the road[/h2]
Survivors search for supplies, eat and drink between travel legs and share spare food with nearby allies. Partly used supplies, energy and water carry over after a restart. When the squad regroups, survivors check the actual tents and fires at the meeting point.

[b]This is the server component.[/b] Hosts also need [url=https://steamcommunity.com/sharedfiles/filedetails/?id=3751379952]Voice & Menu[/url] and the companion app. Friends joining your server need the client mod and the server's Workshop dependencies. Only the host runs the AI.

[h2]Play on your own PC[/h2]
Download [url=https://github.com/Isualc/dayz-ai-survivor/releases/latest]dayz-ai-survivor-Setup.zip[/url], extract it and run INSTALL.bat. The wizard guides you through the free DayZ Server tool, Workshop dependencies and model setup. You need Windows, DayZ and the Expansion mods. A Workshop subscription alone cannot run the AI.

Run start_game.bat, choose English or German and join your local server. Press Insert to build your squad. Start with one survivor in co-op. Add more once you know how much model time each turn uses.

[b]Model access[/b] Cloud models use your own subscription quota or paid API key. Local Gemma uses your GPU. Voice services are optional. You can play with text, hotkeys and the command wheel.

[h2]Updating to v1.5.0[/h2]
Use the matching companion app and packed mods from the Setup ZIP. Back up your settings and saves before updating, then run INSTALL.bat again. Steam does not update the companion app.

The v1.5.0 setup adds DeepSeek API, Claude Sonnet and Opus 5.6, GPT-6.1 Terra in the OpenAI router and Gemini Helium through Antigravity CLI. Availability depends on your account.

[url=https://github.com/Isualc/dayz-ai-survivor]Source, setup guides and issue tracker[/url] - MIT license
```

**@IsuVoice — "ISU Survivor — Voice & Menu"** (Workshop id 3751379952)

```
Press Insert to choose who joins your squad. Set each survivor's name, role, equipment, voice, language and model. The setup menu counts active survivors and shows how many use an API.

[h2]Give orders in the field[/h2]
Open the command wheel and use the mouse or keys 1-6. The squad HUD has room for ten survivors. The menu, wheel and HUD support English and German. Each survivor can speak a different language.

[b]Joining a friend?[/b] Install this client mod and the Workshop dependencies requested by their server. Your host runs the models. You need no account or API key to join.

[b]Hosting or playing solo?[/b] You also need [url=https://steamcommunity.com/sharedfiles/filedetails/?id=3751378445]AI Companions[/url] and the companion app.

[h2]Play on your own PC[/h2]
Download [url=https://github.com/Isualc/dayz-ai-survivor/releases/latest]dayz-ai-survivor-Setup.zip[/url], extract it and run INSTALL.bat. The wizard guides you through the free DayZ Server tool, Workshop dependencies and model setup. You need Windows, DayZ and the Expansion mods. A Workshop subscription alone cannot run the AI.

Run start_game.bat, choose English or German and join your local server. Press Insert to build your squad. Start with one survivor in co-op. Add more once you know how much model time each turn uses.

[b]Model access[/b] Cloud models use your own subscription quota or paid API key. Local Gemma uses your GPU. Voice services are optional. You can play with text, hotkeys and the command wheel.

[h2]Updating to v1.5.0[/h2]
Use the matching companion app and packed mods from the Setup ZIP. Back up your settings and saves before updating, then run INSTALL.bat again. Steam does not update the companion app.

[url=https://github.com/Isualc/dayz-ai-survivor]Source, screenshots and setup guides[/url] - MIT license
```

## Canned reply: "isn't there an easier way?"

For comments like *"This is crazy, isn't there an easier way to get AI survivors"* (26 Oct 2026) or *"a difficult installation for non-professionals"* (26 Jun 2026). Keep it under 1000 characters so it fits a Steam comment without trimming.

```
Fair point, and thanks for saying it out loud. Short version: this is single-player on your own PC, and there is an installer. Grab dayz-ai-survivor-Setup.zip from the GitHub releases and double-click INSTALL.bat. The wizard installs Python and the Claude CLI, sends you to the free DayZ Server tool on Steam (DayZ has no built-in single-player, a local offline server is how that works), links the mods and walks you through the Claude login. Then start_game.bat, pick a map, join the local game, press Insert, set up your squad and hit Start; that is when the NPCs appear.

The one thing no installer can give you is a free AI: the NPCs are real language models and think on your own Claude (or GPT/Gemini/Grok) account, so there is a subscription or API cost. Friends who join your game need nothing but the Workshop mods. I've rewritten the description above to make that clear.
```
