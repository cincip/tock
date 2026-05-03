## tock

![tock screenshot](assets/screenshot.png)

**tock** is a small, keyboard-first terminal timer.

I got a little tired of using the GNOME clock app. It works, but using it with only the keyboard is kind of annoying, and I did not want to waste time searching for some other tool that does the same thing. So I just vibecoded this instead, and it is nice.

## Features

- Multiple Timers: Run countdowns, stopwatches, and Pomodoros simultaneously.
- Keyboard Navigation: Vim-style (`j`/`k`) movement and intuitive shortcuts.
- Persistence: Automatically saves your timers to disk so they survive a restart.
- Notifications: Integration with `notify-send` and audio alerts (`aplay`/`paplay`).

## Install

### Requirements

- Python 3.10+
- Linux (for notifications and sound)
- `pip install blessed`

### Setup

1. Fix the Path: The shebang at the top of `main.py` might point to a specific virtual environment. Change it to `#!/usr/bin/env python3` or your specific local path.
2. State Location: By default, tock saves state to `~/.config/tock/state.json`. You can override this using the `--save` flag:
    ```bash
    tock.py --save ~/path/to/your/timers.json
    ```
3. Execution:
    ```bash
    chmod +x tock.py## tock
    ```

## Usage

| Key | Action |
| :--- | :--- |
| `n` / `N` / `p` | New Timer / Stopwatch / Pomodoro |
| `space` | Start / Pause |
| `j` / `k` | Navigate list |
| `+` / `-` | Add/Subtract 1 minute |
| `l` | Lap (Stopwatch mode) |
| `r` | Reset timer |
| `d` | Delete timer |
| `?` | Show help menu |
| `q` | Quit |

## Todo

- [x] Stopwatch
- [x] Pomodoro
- [x] Persistence
- [ ] Daemon mode
