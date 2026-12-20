# waybar-ai-meters

Compact [Waybar](https://github.com/Alexays/Waybar) modules for your AI coding plan limits: **Claude Code**, **OpenAI Codex** and **Gemini (Antigravity)**.

![screenshot](docs/screenshot.png)

Each module shows the short window (5 hours) and the weekly window as `used% · time to reset`, colored green, amber or red as you get closer to the limit. The tooltip has the details.

- One Python file, no dependencies (Python 3.11+)
- No API keys and no browser cookies: it reads what the official CLIs already know
- No network requests of its own (the Codex and Antigravity CLIs it runs talk to their own services)
- Configurable colors, thresholds, icons and layout

## Setup

Install it (step 1 below), then run:

```sh
waybar-ai-meters setup
```

It finds the Claude Code, Codex and Antigravity CLIs you have, asks which ones to show, and asks before each change. It hooks into Claude Code's status line (keeping yours if you have one), saves the full CLI paths, adds the modules to your Waybar config and reloads Waybar. Every file it edits keeps a `.bak` copy, and running it again changes nothing.

The modules use your Waybar theme. Setup can also add a dark pill style, but only if you say yes.

The steps below do the same by hand.

### 1. Install

```sh
uv tool install git+https://github.com/webinadvance/waybar-ai-meters
# or
pipx install git+https://github.com/webinadvance/waybar-ai-meters
```

Or, from a clone of this repository, install the single file by hand (Python 3.11+, with `~/.local/bin` in your `PATH`):

```sh
install -Dm755 waybar_ai_meters.py ~/.local/bin/waybar-ai-meters
```

Check it with `waybar-ai-meters --version`. The default icons need a [Nerd Font](https://www.nerdfonts.com/).

### 2. Claude Code

Needs [Claude Code](https://code.claude.com/docs/en/setup), signed in with a Claude subscription (not an API key). Claude Code only shares your plan usage with its status line command, so the module needs a small hook there.

1. Open `~/.claude/settings.json` and add (or replace) the `statusLine` key:

   ```json
   "statusLine": { "type": "command", "command": "waybar-ai-meters claude-hook" }
   ```

   It saves the usage and prints a short status line (model and directory).

   If you already have a status line script, keep it and add this at its top instead. Then read the JSON from `$in` in the rest of the script, since stdin is already used up:

   ```sh
   in=$(cat)
   printf '%s' "$in" | waybar-ai-meters claude-hook --quiet
   ```

2. Restart Claude Code and send one message, while signed in with your Claude plan.
3. Check: `waybar-ai-meters claude` should print JSON with your percentages.

The numbers update whenever Claude Code redraws its status line. After 15 minutes without an update the module dims and shows `?`.

### 3. Codex

1. Install the [Codex CLI](https://github.com/openai/codex) and sign in with your ChatGPT plan: `codex login`.
2. Check: `waybar-ai-meters codex` should print JSON with your percentages.

The module asks `codex app-server` for your rate limits. If that fails, it reads the newest log in `~/.codex/sessions` (or `$CODEX_HOME/sessions`).

### 4. Gemini (Antigravity)

1. Install the Antigravity CLI and sign in by running `agy` once.
2. Check that `agy --output-format json -p /usage` prints your usage.
3. Check: `waybar-ai-meters gemini` should print JSON with your percentages.

It shows the usage groups whose name contains one of the `groups` entries in the config (`gemini` by default).

### 5. Add the modules to Waybar

1. Copy the modules you want from [`examples/waybar-config.jsonc`](examples/waybar-config.jsonc) into your Waybar config.
2. Add the modules you copied (`custom/claude`, `custom/codex`, `custom/gemini`) to a `modules-left`, `modules-center` or `modules-right` list.
3. Optional: the modules already follow your Waybar theme. For the dark pills in the screenshot, copy [`examples/style.css`](examples/style.css) into your Waybar `style.css`.
4. Restart Waybar: `pkill waybar && waybar &` (or `killall -SIGUSR2 waybar` to reload).

Codex and Antigravity are asked again after 60 seconds (`cache_ttl`); if that fails, the last result is kept. The cache is in `~/.cache/waybar-ai-meters/` (or `$XDG_CACHE_HOME/waybar-ai-meters/`).

### Troubleshooting

Hover a module: the tooltip says what is missing. Running the same command in a terminal shows the full output.

| Problem | Fix |
|---|---|
| Module shows `--` in Waybar but works in a terminal | Waybar often starts with a shorter `PATH` than your shell. Use full paths: `"exec": "~/.local/bin/waybar-ai-meters codex"`, and set `command` under `[codex]` or `[gemini]` in the config to the full path of `codex` or `agy` (find it with `command -v codex`). |
| Claude shows `--` | No usage saved yet: check the `statusLine` setting, then send a message in Claude Code. |
| Claude is dimmed with `?` | Claude Code hasn't redrawn its status line for 15 minutes. It comes back with your next message. |
| Codex or Gemini shows `--` | Run `codex login` or `agy` and sign in again. |
| Module shows `AI ⚠` | Something went wrong, usually a broken config. The tooltip has the error. |
| Old numbers | Delete `codex.json` or `gemini.json` from the cache folder to force a refresh. For Claude, send another message in Claude Code. |

## Configuration

Optional. Copy [`examples/config.toml`](examples/config.toml) to `~/.config/waybar-ai-meters/config.toml` and change what you need; anything you leave out keeps its default. For another location, use `waybar-ai-meters --config PATH claude`.

Each module shows the windows its provider reports. The module classes are `ok`, `warning`, `critical`, `stale` (Claude only), `idle` (no data yet) and `error` (for example, a broken config), for styling.

## License

MIT
