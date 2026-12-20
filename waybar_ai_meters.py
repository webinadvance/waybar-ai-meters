#!/usr/bin/env python3
"""Waybar modules that show Claude, Codex and Gemini (Antigravity) plan usage."""

import argparse
import html
import json
import os
import re
import select
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from datetime import datetime
from pathlib import Path

__version__ = "0.1.0"

CONFIG_FILE = (
    Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "waybar-ai-meters" / "config.toml"
)
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "waybar-ai-meters"
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")

# draw icons with a Nerd Font even when the bar uses a font without them
ICON_FONT = "Symbols Nerd Font, JetBrainsMono Nerd Font, monospace"

DEFAULTS = {
    "warning": 70,
    "critical": 90,
    "cache_ttl": 60,
    # an empty color keeps the theme's text color
    "colors": {"ok": "", "warning": "#ffb000", "critical": "#ff3b30"},
    # {color} is the usage color; the reset time keeps the theme's text color, faded
    "window": '<span foreground="{color}">{used}%</span><span alpha="65%">·{resets}</span>',
    "claude": {"icon": f'<span foreground="#D97757" face="{ICON_FONT}">\uec82</span>', "stale_after": 900},
    "codex": {"icon": f'<span face="{ICON_FONT}">\uec81</span>', "command": "codex"},
    "gemini": {
        "icon": f'<span foreground="#4285F4" face="{ICON_FONT}">\uf1a0</span>',
        "command": "agy",
        "groups": ["gemini"],
        "group_icon": '<span foreground="#8ab4f8">\u2726</span>',
    },
}


def merge(base, extra):
    out = dict(base)
    for key, value in extra.items():
        out[key] = merge(base[key], value) if isinstance(value, dict) and isinstance(base.get(key), dict) else value
    return out


def load_config(path):
    try:
        with open(path, "rb") as f:
            return merge(DEFAULTS, tomllib.load(f))
    except FileNotFoundError:
        return DEFAULTS


def compact(reset, now):
    if not reset:
        return "–"
    s = max(0, reset - now)
    if s >= 86400:
        return f"{s / 86400:.1f}d"
    if s >= 5400:
        return f"{round(s / 3600)}h"
    return f"{int(s // 60)}m"


def spelled(reset, now):
    if not reset:
        return "n/a"
    m = max(0, int((reset - now) // 60))
    if m >= 1440:
        return f"{m // 1440}d {m % 1440 // 60}h"
    if m >= 60:
        return f"{m // 60}h {m % 60}m"
    return f"{m}m"


def ago(ts, now):
    s = max(0, int(now - ts))
    return f"{s // 60}m ago" if s < 3600 else f"{s // 3600}h ago" if s < 86400 else f"{s // 86400}d ago"


def window(name, used, reset, now):
    """A usage window, or None without usage. A window whose reset time has passed starts again from zero."""
    if not isinstance(used, (int, float)):
        return None
    if reset and reset < now:
        used, reset = 0, None
    return {"name": name, "used": int(max(0, min(100, used))), "resets": reset}


def level(used, cfg):
    return "critical" if used >= cfg["critical"] else "warning" if used >= cfg["warning"] else "ok"


def render(title, icon, segments, cfg, now, updated=None, plan=None, stale=False, note=None):
    """Waybar JSON for a list of (label, name, windows) segments."""
    colors = cfg["colors"]
    text, lines = [icon], []
    worst = 0
    for label, name, windows in segments:
        parts = [label] if label else []
        if name:
            lines.append(f"\n{html.escape(name)}")
        for w in windows:
            worst = max(worst, w["used"])
            parts.append(cfg["window"].format(color=colors[level(w["used"], cfg)],
                                              used=w["used"], resets=compact(w["resets"], now)).replace(' foreground=""', ""))
            lines.append(f"{html.escape(str(w['name']))}: {w['used']}% used, {100 - w['used']}% left (resets in {spelled(w['resets'], now)})")
        text.append(" ".join(parts))
    head = f"{title} usage" + (f", updated {ago(updated, now)}" if updated else "")
    if plan:
        head += f"\nPlan: {html.escape(str(plan))}"
    if note:
        head = html.escape(note) + "\n" + head
    out = " ".join(text)
    if stale:
        out = f'<span alpha="55%">{out} ?</span>'
    return {"text": out, "tooltip": "\n".join([head] + lines), "class": "stale" if stale else level(worst, cfg)}


def idle(icon, hint):
    return {"text": f'{icon} <span alpha="60%">--</span>', "tooltip": hint, "class": "idle"}


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def cached(name, ttl, fetch):
    """Return (data, mtime), refreshing the cache with fetch() when it is older than ttl."""
    path = CACHE_DIR / f"{name}.json"
    try:
        if time.time() - path.stat().st_mtime < ttl:
            return json.loads(path.read_text()), path.stat().st_mtime
    except (OSError, ValueError):
        pass
    try:
        save(path, fetch())
    except Exception:
        if not path.exists():
            raise
    return json.loads(path.read_text()), path.stat().st_mtime


# Claude: Claude Code passes rate_limits to its status line command, which saves them with `claude-hook`.

def claude_hook(quiet):
    data = json.load(sys.stdin)
    limits = data.get("rate_limits") or {}
    if limits.get("five_hour") or limits.get("seven_day"):
        save(CACHE_DIR / "claude.json",
             {"five_hour": limits.get("five_hour"), "seven_day": limits.get("seven_day"), "updated": int(time.time())})
    if not quiet:
        cwd = (data.get("workspace") or {}).get("current_dir", "")
        home = str(Path.home())
        print(f"{(data.get('model') or {}).get('display_name', '')}  {cwd.replace(home, '~', 1)}")


def claude(cfg, now):
    c = cfg["claude"]
    try:
        d = json.loads((CACHE_DIR / "claude.json").read_text())
    except (OSError, ValueError):
        return idle(c["icon"], "Send a message in Claude Code to load your usage")
    windows = [w for name, key in (("5-hour", "five_hour"), ("Weekly", "seven_day"))
               if (w := window(name, (d.get(key) or {}).get("used_percentage"), (d.get(key) or {}).get("resets_at"), now))]
    if not windows:
        return idle(c["icon"], "Send a message in Claude Code to load your usage")
    updated = d.get("updated") or 0
    stale = now - updated > c["stale_after"]
    return render("Claude", c["icon"], [("", "", windows)], cfg, now, updated=updated, stale=stale,
                  note="No fresh data: send a message in Claude Code" if stale else None)


# Codex: ask `codex app-server` for the account rate limits, or read the newest session log.

def codex_server(command):
    requests = ({"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "waybar-ai-meters", "version": __version__}}},
                {"method": "initialized"}, {"id": 2, "method": "account/rateLimits/read"})
    with subprocess.Popen([command, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as p:
        try:
            p.stdin.write("".join(json.dumps(m) + "\n" for m in requests).encode())
            p.stdin.flush()
            buf, end = b"", time.monotonic() + 15
            while time.monotonic() < end:
                if not select.select([p.stdout], [], [], 1)[0]:
                    continue
                chunk = os.read(p.stdout.fileno(), 65536)
                if not chunk:
                    break
                *lines, buf = (buf + chunk).split(b"\n")
                for line in lines:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if d.get("id") == 2:
                        r = d["result"]["rateLimits"]
                        return {"plan": r.get("planType"), "windows": [
                            {"minutes": w.get("windowDurationMins"), "used": w.get("usedPercent"), "resets": w.get("resetsAt")}
                            for w in (r.get("primary"), r.get("secondary")) if w]}
        finally:
            p.kill()
    raise RuntimeError("codex app-server did not answer")


def codex_logs():
    def mtime(path):
        try:
            return path.stat().st_mtime
        except OSError:
            return 0

    for log in sorted((CODEX_HOME / "sessions").rglob("*.jsonl"), key=mtime, reverse=True)[:8]:
        try:
            lines = log.read_text(errors="ignore").splitlines()
            updated = log.stat().st_mtime
        except OSError:
            continue
        for line in reversed(lines):
            if '"rate_limits"' not in line:
                continue
            try:
                r = (json.loads(line).get("payload") or {}).get("rate_limits") or {}
            except ValueError:
                continue
            if r.get("primary"):
                return {"plan": r.get("plan_type"), "updated": updated, "windows": [
                    {"minutes": w.get("window_minutes"), "used": w.get("used_percent"), "resets": w.get("resets_at")}
                    for w in (r.get("primary"), r.get("secondary")) if w]}
    raise RuntimeError("no rate limits in Codex session logs")


def codex(cfg, now):
    c = cfg["codex"]

    def fetch():
        try:
            return codex_server(c["command"])
        except Exception:
            return codex_logs()

    try:
        d, mtime = cached("codex", cfg["cache_ttl"], fetch)
    except Exception:
        return idle(c["icon"], "Use Codex once to load your usage")
    ws = sorted(d.get("windows") or [], key=lambda w: w.get("minutes") or 0)
    windows = [w for x in ws if (w := window(wname(x.get("minutes")), x.get("used"), x.get("resets"), now))]
    if not windows:
        return idle(c["icon"], "Use Codex once to load your usage")
    return render("Codex", c["icon"], [("", "", windows)], cfg, now, updated=d.get("updated", mtime), plan=d.get("plan"))


def wname(minutes):
    if not minutes:
        return "Window"
    if minutes % 10080 == 0:
        return "Weekly"
    return f"{minutes // 60}-hour" if minutes % 60 == 0 else f"{minutes}-minute"


# Gemini: `agy --output-format json -p /usage` from the Antigravity CLI.

def gemini_fetch(command):
    res = subprocess.run([command, "--output-format", "json", "-p", "/usage"], capture_output=True, text=True, timeout=12)
    if res.returncode:
        raise RuntimeError(f"{command} exited with {res.returncode}")
    groups = json.loads(res.stdout).get("command", {}).get("data", {}).get("groups") or []
    if not groups:
        raise RuntimeError("no usage groups")
    return groups


def iso(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
    except ValueError:
        return None


def gemini(cfg, now):
    c = cfg["gemini"]
    try:
        groups, mtime = cached("gemini", cfg["cache_ttl"], lambda: gemini_fetch(c["command"]))
    except Exception:
        return idle(c["icon"], "Antigravity usage is not available (is `agy` installed and signed in?)")
    names = {"5h": "5-hour", "weekly": "Weekly"}
    order = {"5h": 0, "weekly": 1}
    wanted = [c["groups"]] if isinstance(c["groups"], str) else c["groups"]
    segments = []
    for g in groups:
        if not any(s.lower() in g.get("name", "").lower() for s in wanted):
            continue
        windows = []
        for b in sorted(g.get("buckets", []), key=lambda b: order.get(b.get("window"), 9)):
            left = b.get("remaining_fraction")
            if isinstance(left, (int, float)):
                windows.append(window(names.get(b.get("window"), b.get("window", "?")),
                                      round((1 - left) * 100), iso(b.get("reset_time")), now))
        if windows:
            segments.append((c["group_icon"], g.get("name", ""), windows))
    if not segments:
        return idle(c["icon"], "No matching Antigravity usage groups")
    return render("Gemini (Antigravity)", c["icon"], segments, cfg, now, updated=mtime)


# Setup: wire Claude Code, the module config and Waybar together, asking before each change.

SPACING = """
/* waybar-ai-meters */
#custom-claude, #custom-codex, #custom-gemini { padding: 0 8px; }
"""
LINKS = {"claude": "https://claude.ai/settings/usage", "codex": "https://chatgpt.com/settings/usage",
         "gemini": "https://gemini.google.com/usage"}
PILLS = """
/* waybar-ai-meters */
#custom-claude, #custom-codex, #custom-gemini {
  color: #f2f2f2;
  background: rgba(10, 10, 10, 0.85);
  border: 1px solid rgba(163, 255, 18, 0.35);
  border-radius: 12px;
  padding: 0 10px;
  margin: 0 3px;
}
#custom-claude.idle, #custom-codex.idle, #custom-gemini.idle, #custom-claude.stale { color: #777777; }
"""


def ask(question, choices=("y", "n"), default="y"):
    while True:
        try:
            answer = input(f"{question} ({'/'.join(choices)}) [{default}] ").strip().lower() or default
        except EOFError:
            sys.exit("\nSetup stopped.")
        if answer in choices:
            return answer


def edit(path, text):
    """Replace path with text in one step, keeping the old file as path.bak."""
    path = path.resolve()  # keep symlinked dotfiles linked
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text)
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
        shutil.copymode(path, tmp)
    tmp.replace(path)
    print(f"  updated {tilde(path)}")


def tilde(path):
    home = str(Path.home())
    return "~" + str(path)[len(home):] if str(path).startswith(home + "/") else str(path)


def setup_claude(me):
    path = Path.home() / ".claude" / "settings.json"
    try:
        settings = json.loads(path.read_text()) if path.exists() else {}
    except ValueError:
        return print(f"  {path} is not valid JSON, skipped")
    line = settings.get("statusLine") or {}
    old = line.get("command", "")
    if "waybar-ai-meters" in old or "waybar_ai_meters" in old:
        return print("  Claude Code is already set up")
    hook = f"{me} claude-hook"
    if old:
        print(f"  Claude Code already runs a status line: {old}")
        if ask("  Keep it, and save the usage before it runs? (n replaces it)") == "y":
            script = CONFIG_FILE.parent / "statusline.sh"
            edit(script, "#!/bin/bash\n"
                         "in=$(cat; echo .); in=${in%.}\n"
                         f'printf "%s" "$in" | {me} claude-hook --quiet\n'
                         f'printf "%s" "$in" | bash -c {shlex.quote(old)}\n')
            script.chmod(0o700)
            hook = shlex.quote(str(script))
    edit(path, json.dumps(settings | {"statusLine": line | {"type": "command", "command": hook}}, indent=2) + "\n")


def uncomment(text):
    """text with its // and /* */ comments blanked out, so positions stay the same."""
    out, i, quote = list(text), 0, False
    while i < len(text):
        if quote:
            quote = text[i] != '"'
            i += 2 if text[i] == "\\" else 1
        elif text[i] == '"':
            quote, i = True, i + 1
        elif text.startswith("//", i) or text.startswith("/*", i):
            end = text.find("\n" if text[i + 1] == "/" else "*/", i)
            end = len(text) if end < 0 else end + (0 if text[i + 1] == "/" else 2)
            out[i:end] = " " * (end - i)
            i = end
        else:
            i += 1
    return "".join(out)


def setup_waybar(names, me):
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "waybar"
    config = next((p for p in (base / "config.jsonc", base / "config") if p.exists()), None)
    manual = "  add the modules by hand, see examples/waybar-config.jsonc"
    if not config:
        return print(f"  no Waybar config in {base}\n{manual}")
    text = config.read_text()
    code = uncomment(text)
    defined = [n for n in names if re.search(rf'"custom/{n}"\s*:', code)]
    new = [n for n in names if code.count(f'"custom/{n}"') <= (n in defined)]
    if not new:
        print("  Waybar already has the modules")
    elif code.lstrip().startswith("["):
        return print(f"  {config} has several bars\n{manual}")
    else:
        side = ask("  Where on the bar?", ("left", "center", "right"), "right")
        lists = list(re.finditer(rf'"modules-{side}"\s*:\s*\[', code))
        if len(lists) != 1:
            return print(f'  no single "modules-{side}" list in {config}\n{manual}')
        key, start = lists[0].start(), lists[0].end()
        end = code.index("]", start) + 1
        indent = text[text.rfind("\n", 0, key) + 1:key]
        indent = indent if indent.isspace() else "  "
        # module definitions go right after the list, at the list's indentation
        modules = "".join(f',\n{indent}"custom/{n}": ' + json.dumps({"exec": f"{me} {n}", "return-type": "json",
                                                                     "interval": 30, "on-click": f"xdg-open {LINKS[n]}"})
                          for n in new if n not in defined)
        items = ", ".join(f'"custom/{n}"' for n in new)
        items += "" if code[start:].lstrip().startswith("]") else ", "
        edit(config, text[:start] + items + text[start:end] + modules + text[end:])
    pills = False
    css = base / "style.css"
    if css.exists() and "waybar-ai-meters" not in css.read_text():
        pills = ask("  The modules follow your Waybar theme. Use our dark pills with lime instead?", default="n") == "y"
        edit(css, css.read_text() + (PILLS if pills else SPACING))
    return pills


def setup():
    me = shutil.which("waybar-ai-meters")
    me = shlex.quote(me) if me else f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))}"
    print("waybar-ai-meters setup. Nothing changes without asking; edited files keep a .bak copy.\n")
    found = {}
    for name, cli in (("claude", "claude"), ("codex", "codex"), ("gemini", "agy")):
        path = shutil.which(cli)
        if not path:
            print(f"{cli} not found, skipping {name}")
        elif ask(f"Show {name} usage ({tilde(path)})?") == "y":
            found[name] = path
    if not found:
        return print("Nothing to set up.")
    if "claude" in found:
        print("\nClaude Code")
        setup_claude(me)
    print("\nWaybar")
    pills = setup_waybar(list(found), me)
    # Waybar may start with a shorter PATH than your shell, so the config keeps full paths.
    sections = {n: f"command = {json.dumps(found[n])}\n" for n in ("codex", "gemini") if n in found}
    if pills:
        sections["colors"] = 'ok = "#a3ff12"\n'
    text = CONFIG_FILE.read_text() if CONFIG_FILE.exists() else ""
    try:
        have = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        have = sections = {}
        print(f"\n  {CONFIG_FILE} is not valid TOML, left as it is")
    missing = "".join(f"\n[{n}]\n{body}" for n, body in sections.items() if n not in have)
    if missing:
        print("\nModule config")
        edit(CONFIG_FILE, text + missing.lstrip("\n") if not text else text.rstrip("\n") + "\n" + missing)
    if ask("\nReload Waybar now?") == "y":
        try:
            if subprocess.run(["pkill", "-USR2", "-x", "waybar"]).returncode:
                print("  Waybar is not running; start it to see the modules")
        except FileNotFoundError:
            print("  pkill not found; restart Waybar yourself")
    print("\nCheck")
    try:
        cfg = load_config(CONFIG_FILE)
    except tomllib.TOMLDecodeError as e:
        return print(f"  {CONFIG_FILE}: {e}")
    for name in found:
        out = {"claude": claude, "codex": codex, "gemini": gemini}[name](cfg, time.time())
        print(f"  {name}: {out['class']}: {out['tooltip'].splitlines()[0]}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="waybar-ai-meters", description=__doc__)
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--config", type=Path, default=CONFIG_FILE, help="config file (default: %(default)s)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("claude", "codex", "gemini"):
        sub.add_parser(name, help=f"print the {name} module as Waybar JSON")
    sub.add_parser("setup", help="set up Claude Code and Waybar, asking before each change")
    hook = sub.add_parser("claude-hook", help="Claude Code status line: save usage, print a short status line")
    hook.add_argument("--quiet", action="store_true", help="save only, print nothing")
    args = ap.parse_args(argv)
    if args.cmd == "claude-hook":
        return claude_hook(args.quiet)
    if args.cmd == "setup":
        return setup()
    try:
        out = {"claude": claude, "codex": codex, "gemini": gemini}[args.cmd](load_config(args.config), time.time())
    except Exception as e:  # a bad config must not leave a blank module
        out = {"text": "AI ⚠", "tooltip": html.escape(f"waybar-ai-meters: {type(e).__name__}: {e}"), "class": "error"}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
