# AutoZombie agent guide

[Project overview and quick start](../README.md)

## Golden Zombie hunt and rally modes

**The agent sends input to the live game.** The game terms prohibit automation. The decision to use the agent on an account is yours.

The start window (`dist\AutoZombie.exe` or `python -m autozombie`) runs the same agent with buttons. It has the same limits, and **Stop** replaces Ctrl+C. [Start window](user-guide.md#start-window) The command line is described below.

```powershell
.\.venv\Scripts\python.exe -m autozombie --agent --mode both --serial emulator-5554 --minutes 120 --max-attacks 10
```

Use `--mode goldies` to hunt Golden Zombies, `--mode rallies` to join rallies, or `--mode both` to prioritize rallies and hunt between them. All modes press the alliance help button (the handshake) when it appears.

Rally joins are unlimited by default. Use `--max-joins unlimited` for the same behavior or enter a positive integer to cap joins. The `rallies` and `both` modes default to 120 minutes and accept 120–360 minutes. The `goldies` mode accepts up to 360 minutes.

Attacks are also unlimited by default. Use `--max-attacks unlimited` to select that explicitly. Use `0` to disable the hunt or 1–100 to cap the number of March commands. The log counts confirmed attacks separately. Session time limits, stamina refill limits and interruption checks apply with unlimited attacks.

- **Rallies.** The agent clicks the red rally icon only when it has a number badge indicating a new rally. It joins Zombie Boss rallies via the **fourth slot** using a squad at base or one with a march time of at most 10 seconds (`configs/rally.json`).
- **Returning to the map.** The rally loop closes a leftover squad selection with Back. If it stays open, the agent can tap clear terrain above the panel. It uses the X on a recognized player profile and Back for the tile menu. An unrecognized view gets three seconds to clear before the first Back. The agent checks fresh screenshots and tries up to three times, at least three seconds apart. If the view stays blocked, it saves a screenshot and waits for the world map. Rally scanning resumes when the map is recognized, within the original session time limit.
- **Hunting.** See the squad selection and target search workflow. [MyStyle](../MY_STYLE.md)
- **Window.** Clicks adapt to the BlueStacks game area in normal, maximized and full-screen windows. With black bars, the game area is centered on the screen.
- **Input checks.** The agent checks for held mouse buttons and keys before sending input and during pacing delays. The agent skips the target if the tile menu (Teleport/Profession) stays open. If the base teleport screen opens, the agent tries Esc and then the panel's X, and stops. The hunt stops if the stamina screen has no permitted refill. Set action timing and breaks in `configs/pacing.json`.
- **Stamina.** When stamina runs low, the agent opens **Regain Stamina** and tries one permitted refill. It first tries the free 75 (**Claim**), then the **×N** button for 10-stamina items, then 50-stamina items. The agent never selects the 100-stamina diamond **Buy** offer. It checks the stamina bar for confirmation and avoids retrying an unconfirmed refill. The `--max-refills` limit defaults to 5. The first two distinct squads dispatched during a hunt get return-route search priority.
- **March clock.** Templates cover digits 0–9. The 9 came from a screenshot displaying 00:01:49. When some digits are unreadable, the agent still needs to establish that the time is within the limit before dispatching.
- **Logs.** Find logs and key screenshots in `runs/rally/<timestamp>/`.

March-line detection was calibrated using the player's own green line. Other players' line colors need more verification. Golden Zombie rally cards are currently unrecognized.

## Background mode

Open Last War and the world map in BlueStacks and enable Android Debug Bridge. Run the following from the AutoZombie directory in PowerShell. The working BlueStacks ADB address on this computer was `127.0.0.1:5556`. Adjust `--serial` for your instance.

```powershell
.\.venv\Scripts\python.exe -X utf8 -u -m autozombie --agent --background --mode both --serial 127.0.0.1:5556 --minutes 120 --max-attacks 10
```

You can work in other Windows windows while the agent runs. Keep Last War active inside BlueStacks. Press **Ctrl+C** in the terminal before taking over the game yourself.

Background mode requires a 720 × 1280 game screenshot. Zoom uses the BlueStacks virtual two-finger touch device. After a temporary ADB read error or a frame of the wrong size, the agent tries to capture a fresh frame from the same device. To continue, it needs the correct frame size and Last War must be active. A persistent error ends the session with a message.

## Agent pacing

`configs/pacing.json` controls reaction delays, action timing and breaks. Changes apply the next time you launch `--agent`.

| Setting (min / max, seconds) | Default | Effect |
| --- | --- | --- |
| `reaction_delay_min_seconds` / `reaction_delay_max_seconds` | 0.05 / 0.35 | Random added delay between actions before capturing the next fresh frame |
| `cycle_delay_min_seconds` / `cycle_delay_max_seconds` | 0.03 / 0.08 | Added delay at the start of the main decision cycle |
| `click_hold_min_seconds` / `click_hold_max_seconds` | 0.04 / 0.08 | Time to hold the mouse button |
| `break_interval_min_seconds` / `break_interval_max_seconds` | 3600 / 5400 | Break every 60–90 minutes |
| `break_duration_min_seconds` / `break_duration_max_seconds` | 5 / 15 | Break duration |

Use `enabled: false` to disable added pacing and breaks. The defaults typically give one or two short breaks over two to three hours. Sessions can last up to 360 minutes (`--minutes 360`). The default for `goldies` is 30 minutes.

Each duration is sampled from its range. Variable pacing alone provides no evidence of human play. Startup stops for invalid ranges, unknown settings or nonnumeric values. The added reaction delay supports 0–3 seconds. Screenshot capture, detection and waiting for game screens take additional time. The click hold has its own short configurable range.

Long breaks occur at the start of the main loop, outside joins and stamina refills. The agent captures a fresh frame after waiting. The session deadline applies during breaks. The foreground input check polls held keys or buttons in intervals of up to 50 ms. A very brief press between polls or mouse movement alone can go undetected.

Foreground input checks the window, process and focus and requires the correct window to have focus before sending input. The original modifier-key-only check was expanded to all held virtual keys.

The session saves its effective settings in `pacing.json` in the log directory and records breaks as `pacing_break` events. Specify a custom file with `--pacing-config C:\folder\pacing.json`.

### Random search directions

`configs/hunt.json` controls map searches.

| Setting | Default | Effect |
| --- | --- | --- |
| `randomize_search_direction` | `true` | Pick a starting direction from the four cardinal directions |
| `randomize_search_turns` | `true` | Set the turn direction of the short MyStyle search. Straight searches are unaffected. |
| `search_max_steps` | `12` | Map movements per cycle before continuing in the same direction from the next location. Use 0 to check only the current view. |
| `max_march_seconds` | `240` | Maximum permitted march time in seconds |

The straight search checks the current view first, then moves in one cardinal direction until it finds an unoccupied target. An empty cycle or rejected target preserves the direction and map position. The search continues between empty batches without returning to base or zooming in. A successful attack can start a search in a new direction. Session time limits and interruption checks apply throughout. MyStyle's short local search keeps its own chosen direction.

The session copies `hunt.json` to its log directory at startup. Search directions are recorded in `search_plan` events. Restart the agent to apply configuration changes.

## Alliance Dig Up Treasure

In **Rallies** and **Both**, a recognized Dig alert takes priority over opening a rally. The agent follows the coordinate link in Alliance chat, opens the linked excavation, and sends a squad under the same eligibility rules as a rally. It stays at the dig to watch for its reward, then resumes rallies. The log records `dig_joined` and `dig_claimed` when those actions are confirmed.

This workflow requires local crops from the supported 720 × 1280 game view. Place them in `assets/dig/` and restart the agent. The `dig_unavailable` event lists missing files.

| File | Crop |
| --- | --- |
| `alert.png` | Gold excavator alert above chat |
| `alliance_chat.png` | Alliance chat with its Alliance tab selected |
| `chat_link.png` | The fixed, clickable part of the Dig Up Treasure coordinates link |
| `site.png` | Map marker for the active excavation, with the timer digits outside the crop |
| `help.png` | Excavation help control that opens squad selection |
| `claim.png` | The reward control that appears at the finished excavation |
| `reward.png` | A distinctive part of the confirmation that the excavation reward was collected |

## Stamina refill rules

The user-approved rules are in `configs/stamina.json`, with decisions implemented in `autozombie/stamina.py`.

- Use 10- and 50-stamina items as needed, down to a reserve of zero. Use items before buying stamina with diamonds.
- One purchase may cost exactly **300 or 500 diamonds**. Other prices are outside the allowed set.
- Purchases require a known price, a verified offer type and a sufficient known diamond balance.
- Each decision uses one item or makes one purchase. Get a fresh observation and verify the result before the next action. A pending transaction blocks repeats.

Rally training can label screenshots of the stamina item inventory, diamond offer and refill result. Offer prices need a separate check.

The live agent supports the free **Claim** and 10- and 50-stamina items. Diamond purchases are currently unimplemented in the live agent. Use `--max-refills unlimited` to remove the refill count limit. The session deadline and refill rules still apply.

## Diagnostics

The agent caches detection templates in memory. Restart it after changing template files.

Map matching excludes bottom and side HUD controls and repeated zombie sprites. A distinct area with enough landmarks is eligible even if a target is reserved elsewhere. The earlier reservation is still available when the agent returns to that area. A view with few landmarks or heavy occlusion results in a conservative decision. The log distinguishes targets skipped because of a march line from targets skipped because of a reservation.
