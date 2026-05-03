#!/home/void_q/coding/clock_py/.venv/bin/python
"""
tock — keyboard-driven terminal timer
countdown timers, stopwatch, pomodoro, vim motions, notifications, persistence
"""

import time
import threading
import subprocess
import math
import signal
import sys
import os
import json
import argparse
import re
from dataclasses import dataclass, field
from typing import Optional
from pathlib import Path

try:
    from blessed import Terminal
except ImportError:
    print("error: pip install blessed", file=sys.stderr)
    sys.exit(1)


# ─── sound & notifications ────────────────────────────────────────────────────

def play_beep(frequency: int = 880, duration_ms: int = 300, reps: int = 3):
    def _play():
        import struct
        sr = 44100
        n = int(sr * duration_ms / 1000)
        raw = bytearray()
        for s in range(n):
            t_val = s / sr
            envelope = max(0.0, 1 - t_val / (duration_ms / 1000))
            amp = int(32767 * math.sin(2 * math.pi * frequency * t_val) * envelope)
            raw += struct.pack('<h', amp)
        raw = bytes(raw)
        for _ in range(reps):
            played = False
            for cmd in (
                ['aplay', '-q', '-r', '44100', '-f', 'S16_LE', '-c', '1', '-'],
                ['paplay', '--raw', '--rate=44100', '--channels=1', '--format=s16le'],
            ):
                try:
                    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL)
                    proc.communicate(input=raw, timeout=duration_ms / 1000 + 1)
                    if proc.returncode == 0:
                        played = True
                        break
                except Exception:
                    pass
            if not played:
                print('\a', end='', flush=True)
                time.sleep(duration_ms / 1000)
            time.sleep(0.05)
    threading.Thread(target=_play, daemon=True).start()


def send_notification(title: str, body: str):
    try:
        subprocess.Popen(['notify-send', '-u', 'critical', '-t', '5000', title, body],
                         stderr=subprocess.DEVNULL)
    except Exception:
        pass


# ─── formatting ───────────────────────────────────────────────────────────────

def parse_duration(s: str) -> Optional[int]:
    s = s.strip().lower()
    m = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?', s)
    if m and any(m.groups()):
        total = (int(m.group(1) or 0) * 3600
                 + int(m.group(2) or 0) * 60
                 + int(m.group(3) or 0))
        if total > 0:
            return total
    parts = s.split(':')
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        pass
    try:
        v = int(s)
        return v if v > 0 else None
    except ValueError:
        return None


def fmt_time(secs: float) -> str:
    s = max(0, int(secs))
    h, rem = divmod(s, 3600)
    m, sc = divmod(rem, 60)
    return f"{h}:{m:02d}:{sc:02d}" if h else f"{m:02d}:{sc:02d}"


def fmt_cs(secs: float) -> str:
    """mm:ss.cc  centisecond display for stopwatch."""
    s = max(0.0, secs)
    h = int(s) // 3600
    m = (int(s) % 3600) // 60
    sc = int(s) % 60
    cc = int(round((s % 1) * 100)) % 100
    return (f"{h}:{m:02d}:{sc:02d}.{cc:02d}" if h
            else f"{m:02d}:{sc:02d}.{cc:02d}")


# ─── model ────────────────────────────────────────────────────────────────────

COLORS = ['green', 'cyan', 'yellow', 'magenta', 'blue', 'red']

_id_counter = 0

def _next_id() -> int:
    global _id_counter
    _id_counter += 1
    return _id_counter


@dataclass
class Timer:
    kind: str = 'timer'          # 'timer' | 'stopwatch' | 'pomodoro'
    name: str = ''
    duration: int = 300
    remaining: float = 300.0
    running: bool = False
    done: bool = False
    color_idx: int = 0
    id: int = field(default_factory=_next_id)
    # stopwatch
    elapsed: float = 0.0
    laps: list = field(default_factory=list)
    # wall-clock anchors
    _tick_ref: float = field(default=0.0, repr=False)
    _tick_val: float = field(default=0.0, repr=False)
    # pomodoro
    pomo_work: int = 25 * 60
    pomo_short: int = 5 * 60
    pomo_long: int = 15 * 60
    pomo_sessions: int = 4
    pomo_count: int = 0
    pomo_phase: str = 'work'
    pomo_total_work: float = 0.0

    def start(self):
        now = time.monotonic()
        self._tick_ref = now
        self._tick_val = self.elapsed if self.kind == 'stopwatch' else self.remaining
        self.running = True

    def tick(self):
        if not self.running:
            return
        delta = time.monotonic() - self._tick_ref
        if self.kind == 'stopwatch':
            self.elapsed = self._tick_val + delta
        else:
            self.remaining = max(0.0, self._tick_val - delta)

    @property
    def progress(self) -> float:
        if self.kind == 'stopwatch':
            return 0.0
        dur = self._pomo_phase_dur() if self.kind == 'pomodoro' else self.duration
        if dur == 0:
            return 1.0
        return max(0.0, min(1.0, (dur - self.remaining) / dur))

    def _pomo_phase_dur(self) -> int:
        return {'work': self.pomo_work, 'short': self.pomo_short,
                'long': self.pomo_long}[self.pomo_phase]

    def to_dict(self) -> dict:
        return {
            'kind': self.kind, 'name': self.name,
            'duration': self.duration, 'remaining': self.remaining,
            'running': False, 'done': self.done,
            'color_idx': self.color_idx, 'id': self.id,
            'elapsed': self.elapsed, 'laps': self.laps,
            'pomo_work': self.pomo_work, 'pomo_short': self.pomo_short,
            'pomo_long': self.pomo_long, 'pomo_sessions': self.pomo_sessions,
            'pomo_count': self.pomo_count, 'pomo_phase': self.pomo_phase,
            'pomo_total_work': self.pomo_total_work,
        }

    @classmethod
    def from_dict(cls, d: dict) -> 'Timer':
        t = cls()
        for k, v in d.items():
            if hasattr(t, k) and not k.startswith('_'):
                setattr(t, k, v)
        return t


def make_timer(name: str, duration: int, color_idx: int) -> 'Timer':
    return Timer(kind='timer', name=name, duration=duration,
                 remaining=float(duration), color_idx=color_idx % len(COLORS))


def make_stopwatch(name: str, color_idx: int) -> 'Timer':
    return Timer(kind='stopwatch', name=name, elapsed=0.0,
                 color_idx=color_idx % len(COLORS))


def make_pomodoro(name: str, color_idx: int,
                  work: int = 25 * 60, short: int = 5 * 60,
                  long_: int = 15 * 60, sessions: int = 4) -> 'Timer':
    return Timer(kind='pomodoro', name=name,
                 pomo_work=work, pomo_short=short, pomo_long=long_,
                 pomo_sessions=sessions, pomo_phase='work',
                 remaining=float(work), duration=work,
                 color_idx=color_idx % len(COLORS))


# ─── persistence ──────────────────────────────────────────────────────────────

DEFAULT_SAVE = Path.home() / '.config' / 'tock' / 'state.json'


def save_state(timers: list, path: Path):
    if str(path) == os.devnull:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    try:
        with open(tmp, 'w') as f:
            json.dump({'version': 3, 'timers': [t.to_dict() for t in timers]},
                      f, indent=2)
        tmp.replace(path)
    except Exception:
        tmp.unlink(missing_ok=True)


def load_state(path: Path) -> list:
    try:
        with open(path) as f:
            data = json.load(f)
        timers = [Timer.from_dict(d) for d in data.get('timers', [])]
        global _id_counter
        if timers:
            _id_counter = max(t.id for t in timers)
        return timers
    except FileNotFoundError:
        return []
    except Exception:
        return []


# ─── app ──────────────────────────────────────────────────────────────────────

class App:
    def __init__(self, save_path: Path):
        self.term = Terminal()
        self.save_path = save_path
        self.timers: list = load_state(save_path)
        self.cursor = 0
        self.mode = 'normal'
        self.input_buf = ''
        self.input_prompt = ''
        self.wizard: dict = {}
        self.message = ''
        self.message_ts = 0.0
        self.running = True
        self.color_counter = len(self.timers)
        self._last_frame = ''
        self._dirty = False

    # ── phases ────────────────────────────────────────────────────────────────

    def _phase_done(self, t: Timer):
        if t.kind == 'timer':
            t.running = False
            t.done = True
            play_beep()
            send_notification(t.name, f"done ({fmt_time(t.duration)})")
            self._flash(f"{t.name}: done")

        elif t.kind == 'pomodoro':
            if t.pomo_phase == 'work':
                t.pomo_count += 1
                if t.pomo_count % t.pomo_sessions == 0:
                    t.pomo_phase = 'long'
                    t.remaining = float(t.pomo_long)
                    play_beep(660, 400, 2)
                    send_notification(t.name, "long break")
                    self._flash(f"{t.name}: long break")
                else:
                    t.pomo_phase = 'short'
                    t.remaining = float(t.pomo_short)
                    play_beep(660, 300, 1)
                    send_notification(t.name, "short break")
                    self._flash(f"{t.name}: short break")
            else:
                t.pomo_phase = 'work'
                t.remaining = float(t.pomo_work)
                play_beep(880, 200, 1)
                send_notification(t.name, "back to work")
                self._flash(f"{t.name}: work")
            t.start()  # re-anchor for next phase

    def _flash(self, msg: str):
        self.message = msg
        self.message_ts = time.time()

    # ── color helpers ─────────────────────────────────────────────────────────

    def cf(self, color: str, text: str) -> str:
        seq = {'green': self.term.green, 'cyan': self.term.cyan,
               'yellow': self.term.yellow, 'magenta': self.term.magenta,
               'blue': self.term.bright_blue, 'red': self.term.red,
               }.get(color, self.term.white)
        return seq + text + self.term.normal

    def dim(self, text: str) -> str:
        return self.term.dim + text + self.term.normal

    # ── draw ──────────────────────────────────────────────────────────────────

    def draw(self):
        term = self.term
        W = max(term.width or 80, 40)
        H = max(term.height or 24, 8)
        lines: list = []

        # header - safely sized to avoid auto-wrap bugs on exact terminal width
        title = "  tock "
        hint = " n=timer  N=stopwatch  p=pomodoro  ?=help "
        if W > len(title) + len(hint) + 1:
            pad = W - len(title) - len(hint) - 1 # Leave 1 empty column
            header_str = title + " " * pad + hint + " "
        else:
            header_str = title
            
        lines.append(term.bold + term.black_on_green + header_str + term.normal)
        lines.append('')

        if not self.timers:
            lines.append(self.dim("  no timers.  n = timer   N = stopwatch   p = pomodoro"))
        else:
            bar_w = max(10, W - 4)
            for i, t in enumerate(self.timers):
                sel = (i == self.cursor)
                color = COLORS[t.color_idx]
                marker = ">" if sel else " "
                bold = term.bold if sel else ''

                tag = {'timer': 'timer', 'stopwatch': 'sw', 'pomodoro': 'pomo'}[t.kind]
                name_str = bold + self.cf(color, f"{marker} {t.name}") + "  " + self.dim(f"[{tag}]")

                # status
                if t.kind == 'stopwatch':
                    status = self.cf('green', 'run') if t.running else self.dim('---')
                elif t.done:
                    status = self.cf('red', 'done')
                elif t.running:
                    status = self.cf('green', 'run')
                else:
                    status = self.dim('---')

                # time
                if t.kind == 'stopwatch':
                    time_str = self.cf(color, fmt_cs(t.elapsed))
                    of_str = ''
                elif t.kind == 'pomodoro':
                    phase_label = {'work': 'work', 'short': 'brk', 'long': 'lng'}[t.pomo_phase]
                    time_str = self.cf(color, fmt_time(t.remaining))
                    of_str = self.dim(f"/{fmt_time(t._pomo_phase_dur())}  #{t.pomo_count+1} {phase_label}")
                else:
                    c = color if not t.done else 'red'
                    time_str = self.cf(c, fmt_time(t.remaining))
                    of_str = self.dim(f"/{fmt_time(t.duration)}")

                # bar
                if t.kind == 'stopwatch':
                    bar = self.dim("─" * bar_w)
                elif t.done:
                    bar = self.cf(color, "█" * bar_w)
                else:
                    filled = int(t.progress * bar_w)
                    bar = self.cf(color, "█" * filled) + self.dim("░" * (bar_w - filled))

                lines.append(f"  {name_str}  {status}  {time_str}{of_str}")
                lines.append(f"  {bar}")

                if t.kind == 'stopwatch' and t.laps:
                    last = t.laps[-3:]
                    base = len(t.laps) - len(last)
                    lap_parts = [self.dim(f"L{base+j+1} {fmt_cs(v)}")
                                 for j, v in enumerate(last)]
                    lines.append("    " + "   ".join(lap_parts))

                lines.append('')

        # flash message
        if self.message and time.time() - self.message_ts < 3:
            lines.append(self.cf('yellow', '  ' + self.message))
        else:
            lines.append('')

        # status bar
        if self.mode == 'input':
            prompt = term.bold + self.cf('cyan', f"  {self.input_prompt}: ")
            inp = self.input_buf + term.blink + '_' + term.normal
            status_line = prompt + inp
        else:
            status_line = self.dim(
                "  spc=start/stop  r=reset  d=del  l=lap  +/-=time  j/k=move  q=quit"
            )

        while len(lines) < H - 1:
            lines.append('')
        lines = lines[:H - 1]
        lines.append(status_line)

        # Build frame carefully without a trailing newline on the bottom-most row
        frame = term.home
        for i, ln in enumerate(lines):
            frame += ln + term.clear_eol
            if i < len(lines) - 1:
                frame += '\n'

        if frame != self._last_frame:
            sys.stdout.write(frame)
            sys.stdout.flush()
            self._last_frame = frame

    # ── help ──────────────────────────────────────────────────────────────────

    def show_help(self):
        term = self.term
        C = term.cyan
        B = term.bold
        N = term.normal
        D = term.dim
        lines = [
            '',
            B + '  tock' + N,
            '',
            B + '  create' + N,
            C('  n') + '              new countdown timer',
            C('  N') + '              new stopwatch',
            C('  p') + '              new pomodoro',
            '',
            B + '  actions' + N,
            C('  space') + '          start / pause',
            C('  r') + '              reset',
            C('  d') + '              delete',
            C('  l') + '              lap  (stopwatch)',
            C('  + =') + '            +1 min',
            C('  - _') + '            -1 min',
            '',
            B + '  navigation' + N,
            C('  j / k') + '          down / up',
            C('  g / G') + '          first / last',
            '',
            B + '  other' + N,
            C('  q') + '              quit',
            C('  ?') + '              this screen',
            '',
            D + f'  state: {self.save_path}' + N,
            '',
            D + '  duration formats:  25m  |  1:30  |  90  |  1h30m' + N,
            '',
            D + '  any key to return...' + N,
        ]
        sys.stdout.write(term.clear)
        for ln in lines:
            sys.stdout.write(ln + '\n')
        sys.stdout.flush()
        with term.cbreak():
            term.inkey()
        self._last_frame = ''

    # ── input wizard ──────────────────────────────────────────────────────────

    def _start_input(self, kind: str):
        self.mode = 'input'
        self.input_buf = ''
        self.wizard = {
            'kind': kind,
            'step': 'name',
            'color': self.color_counter % len(COLORS),
        }
        self.color_counter += 1
        label = {'timer': 'timer', 'stopwatch': 'stopwatch', 'pomodoro': 'pomodoro'}[kind]
        self.input_prompt = f'{label} name'

    def _wizard_advance(self, value: str):
        w = self.wizard
        step = w['step']
        kind = w['kind']

        if step == 'name':
            w['name'] = value.strip() or f"timer {len(self.timers)+1}"
            if kind == 'stopwatch':
                self._wizard_finish()
            elif kind == 'timer':
                w['step'] = 'duration'
                self.input_prompt = 'duration  (e.g. 25m, 1:30, 90)'
            else:
                w['step'] = 'pomo_work'
                self.input_prompt = 'work duration  (enter = 25m)'
            return

        if step == 'duration':
            secs = parse_duration(value)
            if not secs:
                self._flash("bad duration — try: 5m  1:30  90")
                return
            w['duration'] = secs
            self._wizard_finish()
            return

        if step == 'pomo_work':
            secs = parse_duration(value) if value.strip() else 25 * 60
            if not secs:
                self._flash("bad duration")
                return
            w['pomo_work'] = secs
            w['step'] = 'pomo_short'
            self.input_prompt = 'short break  (enter = 5m)'
            return

        if step == 'pomo_short':
            secs = parse_duration(value) if value.strip() else 5 * 60
            if not secs:
                self._flash("bad duration")
                return
            w['pomo_short'] = secs
            w['step'] = 'pomo_long'
            self.input_prompt = 'long break  (enter = 15m)'
            return

        if step == 'pomo_long':
            secs = parse_duration(value) if value.strip() else 15 * 60
            if not secs:
                self._flash("bad duration")
                return
            w['pomo_long'] = secs
            w['step'] = 'pomo_sessions'
            self.input_prompt = 'sessions before long break  (enter = 4)'
            return

        if step == 'pomo_sessions':
            try:
                n = int(value.strip()) if value.strip() else 4
                if n < 1:
                    raise ValueError
            except ValueError:
                self._flash("enter a number")
                return
            w['pomo_sessions'] = n
            self._wizard_finish()
            return

    def _wizard_finish(self):
        w = self.wizard
        color = w['color']
        name = w['name']
        kind = w['kind']
        if kind == 'timer':
            t = make_timer(name, w['duration'], color)
        elif kind == 'stopwatch':
            t = make_stopwatch(name, color)
        else:
            t = make_pomodoro(name, color,
                              w.get('pomo_work', 25 * 60),
                              w.get('pomo_short', 5 * 60),
                              w.get('pomo_long', 15 * 60),
                              w.get('pomo_sessions', 4))
        self.timers.append(t)
        self.cursor = len(self.timers) - 1
        self._dirty = True
        self.mode = 'normal'
        self.input_buf = ''
        self.wizard = {}

    # ── key handling ──────────────────────────────────────────────────────────

    def handle_normal(self, key):
        n = len(self.timers)
        k = str(key)

        if k in ('q', 'Q'):
            self.running = False

        elif k == '?':
            self.show_help()

        elif k == 'n':
            self._start_input('timer')

        elif k == 'N':
            self._start_input('stopwatch')

        elif k == 'p':
            self._start_input('pomodoro')

        elif k == 'j' or key.name == 'KEY_DOWN':
            if n:
                self.cursor = min(self.cursor + 1, n - 1)

        elif k == 'k' or key.name == 'KEY_UP':
            if n:
                self.cursor = max(self.cursor - 1, 0)

        elif k == 'g':
            self.cursor = 0

        elif k == 'G':
            self.cursor = max(0, n - 1)

        elif k == ' ':
            if self.timers and 0 <= self.cursor < n:
                t = self.timers[self.cursor]
                if t.done:
                    if t.kind == 'pomodoro':
                        t.pomo_phase = 'work'
                        t.remaining = float(t.pomo_work)
                        t.pomo_count = 0
                        t.pomo_total_work = 0.0
                    else:
                        t.remaining = float(t.duration)
                    t.done = False
                    t.start()
                elif t.running:
                    t.tick()
                    t.running = False
                else:
                    t.start()
                self._dirty = True

        elif k == 'r':
            if self.timers and 0 <= self.cursor < n:
                t = self.timers[self.cursor]
                t.running = False
                t.done = False
                if t.kind == 'stopwatch':
                    t.elapsed = 0.0
                    t.laps = []
                elif t.kind == 'pomodoro':
                    t.pomo_phase = 'work'
                    t.remaining = float(t.pomo_work)
                    t.pomo_count = 0
                    t.pomo_total_work = 0.0
                else:
                    t.remaining = float(t.duration)
                self._dirty = True

        elif k == 'd':
            if self.timers and 0 <= self.cursor < n:
                self.timers.pop(self.cursor)
                self.cursor = max(0, min(self.cursor, len(self.timers) - 1))
                self._dirty = True

        elif k == 'l':
            if self.timers and 0 <= self.cursor < n:
                t = self.timers[self.cursor]
                if t.kind == 'stopwatch':
                    t.tick()
                    split = t.elapsed - sum(t.laps)
                    t.laps.append(split)
                    self._flash(f"L{len(t.laps)}: {fmt_cs(split)}")
                    self._dirty = True

        elif k in ('+', '=', '-', '_'):
            if self.timers and 0 <= self.cursor < n:
                t = self.timers[self.cursor]
                if t.kind in ('timer', 'pomodoro'):
                    delta = 60 if k in ('+', '=') else -60
                    
                    if delta < 0 and t.remaining <= 60:
                        return
                        
                    t.remaining += delta
                    t._tick_val += delta
                    
                    if t.kind == 'timer':
                        t.duration += delta
                    elif t.kind == 'pomodoro':
                        attr = {'work': 'pomo_work', 'short': 'pomo_short', 'long': 'pomo_long'}[t.pomo_phase]
                        setattr(t, attr, getattr(t, attr) + delta)
                    self._dirty = True

    def handle_input(self, key):
        if key.name == 'KEY_ESCAPE':
            self.mode = 'normal'
            self.input_buf = ''
            self.wizard = {}
            return
        if key.name in ('KEY_BACKSPACE', 'KEY_DELETE') or str(key) == '\x7f':
            self.input_buf = self.input_buf[:-1]
            return
        if key.name == 'KEY_ENTER' or str(key) == '\n':
            val = self.input_buf
            self.input_buf = ''
            self._wizard_advance(val)
            return
        if key.is_sequence:
            return
        self.input_buf += str(key)

    # ── run ───────────────────────────────────────────────────────────────────

    def run(self):
        term = self.term

        def _sigwinch(*_):
            self._last_frame = ''
        signal.signal(signal.SIGWINCH, _sigwinch)

        last_save_ts = time.time()

        with term.fullscreen(), term.cbreak(), term.hidden_cursor():
            sys.stdout.write(term.clear)
            while self.running:
                for t in self.timers:
                    if t.running:
                        t.tick()
                        if t.kind in ('timer', 'pomodoro') and t.remaining <= 0 and not t.done:
                            self._phase_done(t)
                            self._dirty = True

                self.draw()

                key = term.inkey(timeout=0.033)
                if key:
                    if self.mode == 'normal':
                        self.handle_normal(key)
                    else:
                        self.handle_input(key)

                if self._dirty and (time.time() - last_save_ts > 5):
                    save_state(self.timers, self.save_path)
                    self._dirty = False
                    last_save_ts = time.time()

        save_state(self.timers, self.save_path)
        print(term.normal + f"bye  (saved {self.save_path})")


# ─── entry point ──────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(prog='tock',
                                     description='keyboard-driven terminal timer')
    parser.add_argument('--save', '-s', metavar='PATH', default=str(DEFAULT_SAVE),
                        help=f'state file  (default: {DEFAULT_SAVE})')
    parser.add_argument('--no-save', action='store_true', help='disable persistence')
    args = parser.parse_args()

    save_path = (Path(os.devnull) if args.no_save
                 else Path(args.save).expanduser().resolve())

    app = App(save_path=save_path)
    try:
        app.run()
    except KeyboardInterrupt:
        save_state(app.timers, app.save_path)
        print(app.term.normal + "interrupted  (saved)")


if __name__ == '__main__':
    main()
