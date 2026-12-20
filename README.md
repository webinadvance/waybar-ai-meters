# waybar-ai-meters

Compact [Waybar](https://github.com/Alexays/Waybar) modules for your AI coding plan limits: **Claude Code**, **OpenAI Codex** and **Gemini (Antigravity)**.

![screenshot](docs/screenshot.png)

Each module shows the short window (5 hours) and the weekly window as `used% · time to reset`, colored green, amber or red as you get closer to the limit. The tooltip has the details.

- One Python file, no dependencies (Python 3.11+)
- No API keys and no browser cookies: it reads what the official CLIs already know
- No network requests of its own (the Codex and Antigravity CLIs it runs talk to their own services)
- Configurable colors, thresholds, icons and layout

## Install

```sh
uv tool install git+https://github.com/webinadvance/waybar-ai-meters
# or
pipx install git+https://github.com/webinadvance/waybar-ai-meters
```

Or install the single file by hand:

```sh
install -Dm755 waybar_ai_meters.py ~/.local/bin/waybar-ai-meters
```

The default icons need a [Nerd Font](https://www.nerdfonts.com/).

## Waybar

Add the modules from [`examples/waybar-config.jsonc`](examples/waybar-config.jsonc) to your Waybar config, put `custom/claude`, `custom/codex` and `custom/gemini` in a `modules-*` list, and take whatever you like from [`examples/style.css`](examples/style.css).

## Providers

### Claude Code

Claude Code only shares your plan usage with its status line command, so the module needs a small hook there. In `~/.claude/settings.json`:

```json
"statusLine": { "type": "command", "command": "waybar-ai-meters claude-hook" }
```

It saves the usage and prints a short status line (model and directory). If you already have a status line script, add this at its top instead, and read the JSON from `$in` in the rest of the script, since stdin is already used up:

```sh
in=$(cat)
printf '%s' "$in" | waybar-ai-meters claude-hook --quiet
```

The numbers update whenever Claude Code redraws its status line. After 15 minutes without an update the module dims and shows `?`.

### Codex

Needs the [Codex CLI](https://github.com/openai/codex), signed in. The module asks `codex app-server` for your rate limits and falls back to the newest Codex session log.

### Gemini (Antigravity)

Needs the Antigravity CLI (`agy`), signed in. The module runs `agy --output-format json -p /usage` and shows the usage groups that match `groups` in the config (`gemini` by default).

Codex and Antigravity results are cached for a minute in `~/.cache/waybar-ai-meters/`.

## Configuration

Optional. Copy [`examples/config.toml`](examples/config.toml) to `~/.config/waybar-ai-meters/config.toml` and change what you need; anything you leave out keeps its default. For another location, use `waybar-ai-meters --config PATH claude`.

Each module shows the windows its provider reports. The module classes are `ok`, `warning`, `critical`, `stale` (Claude only), `idle` (no data yet) and `error` (for example, a broken config), for styling.

## License

MIT
