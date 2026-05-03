#!/home/void_q/coding/clock_py/.venv/bin/python
"""
tock — a keyboard-driven terminal timer
vim motions, multiple timers, notifications, sound
"""

import time
import threading
import subprocess
import math
import signal
import sys
from dataclasses import dataclass
from typing import Optional
from blessed import Terminal

def play_beep(frequency=880, duration_ms=300, reps=3):
    """Try various sound methods, fall back to terminal bell."""
    def _play():
        for i in range(reps):
            try:
                import struct, wave, io
                sr = 44100
                n = int(sr * duration_ms / 1000)
                samples = bytes()
                for s in range(n):
                    t_val = s / sr
                    amp = int(32767 * math.sin(2 * math.pi * frequency * t_val)
                              * max(0, 1 - t_val / (duration_ms / 1000)))
                    samples += struct.pack('<h', amp)
                buf = io.BytesIO()
                with wave.open(buf, 'wb') as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(sr)
                    w.writeframes(samples)
                buf.seek(0)
                proc = subprocess.Popen(
                    ['paplay', '--raw', '--rate=44100', '--channels=1',
                     '--format=s16le'],
                    stdin=subprocess.PIPE,
                    stderr=subprocess.DEVNULL
                )
                proc.terminate()
                raise Exception("use aplay")
            except Exception:
                pass
            try:
                import struct, io
                sr = 44100
                n = int(sr * duration_ms / 1000)
                raw = b''
                for s in range(n):
                    t_val = s / sr
                    amp = int(32767 * math.sin(2 * math.pi * frequency * t_val)
                              * max(0, 1 - t_val / (duration_ms / 1000)))
                    raw += struct.pack('<h', amp)
                proc = subprocess.Popen(
                    ['aplay', '-q', '-r', '44100', '-f', 'S16_LE', '-c', '1', '-'],
                    stdin=subprocess.PIPE, stderr=subprocess.DEVNULL
                )
                proc.communicate(input=raw)
                if proc.returncode == 0:
                    time.sleep(0.05)
                    continue
            except Exception:
                pass
            print('\a', end='', flush=True)
            time.sleep(duration_ms / 1000 + 0.05)
    t = threading.Thread(target=_play, daemon=True)
    t.start()

def send_notification(title: str, body: str):
    try:
        subprocess.Popen(['notify-send', '-u', 'critical', '-t', '5000', title, body],
                         stderr=subprocess.DEVNULL)
    except Exception:
        pass

TIMER_COLORS = ['green', 'cyan', 'yellow', 'magenta', 'blue', 'red']

@dataclass
class Timer:
    name: str
    duration: int
    remaining: float
    running: bool = False
    done: bool = False
    color_idx: int = 0
    id: int = 0

    @property
    def elapsed(self) -> float:
        return self.duration - self.remaining

    @property
    def progress(self) -> float:
        if self.duration == 0:
            return 1.0
        return max(0.0, min(1.0, self.elapsed / self.duration))

    def fmt_time(self, secs: float) -> str:
        s = max(0, int(secs))
        h, rem = divmod(s, 3600)
        m, sc = divmod(rem, 60)
        if h:
            return f"{h}:{m:02d}:{sc:02d}"
        return f"{m:02d}:{sc:02d}"

    @property
    def display_remaining(self) -> str:
        return self.fmt_time(self.remaining)

    @property
    def display_elapsed(self) -> str:
        return self.fmt_time(self.elapsed)

    @property
    def display_duration(self) -> str:
        return self.fmt_time(self.duration)


_timer_id_counter = 0

def new_timer(name: str, duration: int, color_idx: int = 0) -> Timer:
    global _timer_id_counter
    _timer_id_counter += 1
    return Timer(
        name=name,
        duration=duration,
        remaining=float(duration),
        color_idx=color_idx % len(TIMER_COLORS),
        id=_timer_id_counter,
    )

def parse_duration(s: str) -> Optional[int]:
    """
    Accept: 90  →  90s
            1:30 → 90s
            1:30:00 → 5400s
            5m  → 300s
            1h30m → 5400s
            1h30m20s → 5420s
    """
    s = s.strip().lower()
    import re
    m = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?', s)
    if m and any(m.groups()):
        h = int(m.group(1) or 0)
        mi = int(m.group(2) or 0)
        sc = int(m.group(3) or 0)
        return h * 3600 + mi * 60 + sc
    parts = s.split(':')
    if len(parts) == 2:
        try:
            return int(parts[0]) * 60 + int(parts[1])
        except ValueError:
            pass
    if len(parts) == 3:
        try:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        except ValueError:
            pass
    try:
        return int(s)
    except ValueError:
        return None

class App:
    def __init__(self):
        self.term = Terminal()
        self.timers: list[Timer] = []
        self.cursor = 0
        self.mode = 'normal'
        self.input_buf = ''
        self.input_prompt = ''
        self.input_step = 0
        self.pending_name = ''
        self.pending_color = 0
        self.message = ''
        self.message_ts = 0.0
        self.running = True
        self.lock = threading.Lock()
        self.color_counter = 0
        self._last_frame = ''

    def tick_loop(self):
        while self.running:
            time.sleep(0.1)
            with self.lock:
                for t in self.timers:
                    if t.running and not t.done:
                        t.remaining -= 0.1
                        if t.remaining <= 0:
                            t.remaining = 0
                            t.running = False
                            t.done = True
                            self._on_done(t)

    def _on_done(self, t: Timer):
        play_beep()
        send_notification(f"⏰ {t.name}", f"Timer finished! ({t.display_duration})")
        self.message = f"Timer '{t.name}' done!"
        self.message_ts = time.time()

    def cf(self, color_name: str, text: str) -> str:
        """Wrap text in a color escape + normal."""
        mapping = {
            'green':   self.term.green,
            'cyan':    self.term.cyan,
            'yellow':  self.term.yellow,
            'magenta': self.term.magenta,
            'blue':    self.term.bright_blue,
            'red':     self.term.red,
        }
        seq = mapping.get(color_name, self.term.white)
        return seq + text + self.term.normal

    def dim(self, text: str) -> str:
        return self.term.dim + text + self.term.normal

    def draw(self):
        term = self.term
        W = term.width or 80
        H = term.height or 24

        lines = []

        title = "  ◷ TOCK "
        hint = " [n]ew  [?]help "
        pad = W - len(title) - len(hint)
        header = (term.bold + term.black_on_green + title
                  + " " * max(0, pad)
                  + hint + term.normal)
        lines.append(header)
        lines.append('')

        if not self.timers:
            lines.append(self.dim("  No timers yet.  Press  n  to create one."))
        else:
            for i, t in enumerate(self.timers):
                selected = (i == self.cursor)
                color = TIMER_COLORS[t.color_idx]

                marker = "▶ " if selected else "  "
                bold_pre = term.bold if selected else ''
                name_line = bold_pre + self.cf(color, marker + t.name)

                if t.done:
                    badge = term.bold + self.cf('red', '✓ DONE')
                elif t.running:
                    badge = term.bold + self.cf('green', '● RUN ')
                else:
                    badge = self.dim('  PAUSED')

                if t.done:
                    time_str = self.dim(t.display_remaining)
                else:
                    time_str = self.cf(color, t.display_remaining)
                of_str = self.dim(f" / {t.display_duration}")

                bar_w = max(10, W - 4)
                filled = int(t.progress * bar_w)
                if t.done:
                    bar = self.cf(color, "█" * bar_w)
                else:
                    bar = self.cf(color, "█" * filled) + self.dim("░" * (bar_w - filled))

                row1 = f"  {name_line}  {badge}  {time_str}{of_str}"
                row2 = f"  {bar}"

                lines.append(row1)
                lines.append(row2)
                lines.append('')

        if self.message and time.time() - self.message_ts < 3:
            lines.append(term.bold + self.cf('yellow', '  ⚡ ' + self.message))
        else:
            lines.append('')

        if self.mode == 'input':
            prompt = term.bold + self.cf('cyan', f"  {self.input_prompt}: ")
            inp = self.input_buf + term.blink + '█' + term.normal
            status = prompt + inp
        else:
            keys = ("  [space] start/stop  [r]eset  [d]elete  [n]ew  "
                    "[j/k] move  [g/G] top/bot  [q]uit  [?]help")
            status = self.dim(keys)

        while len(lines) < H - 1:
            lines.append('')
        lines = lines[:H - 1]
        lines.append(status)

        frame = term.home
        for ln in lines:
            frame += ln + term.clear_eol + '\n'

        if frame != self._last_frame:
            sys.stdout.write(frame)
            sys.stdout.flush()
            self._last_frame = frame

    def show_help(self):
        term = self.term
        help_lines = [
            "",
            term.bold + "  TOCK — keyboard shortcuts" + term.normal,
            "",
            term.cyan("  n") + "          new timer",
            term.cyan("  space") + "      start / pause selected timer",
            term.cyan("  r") + "          reset selected timer",
            term.cyan("  d") + "          delete selected timer",
            term.cyan("  + / =") + "     +1 min to selected timer (when paused)",
            term.cyan("  - / _") + "     −1 min to selected timer (when paused)",
            term.cyan("  j / ↓") + "     move cursor down",
            term.cyan("  k / ↑") + "     move cursor up",
            term.cyan("  g") + "          jump to first",
            term.cyan("  G") + "          jump to last",
            term.cyan("  q") + "          quit",
            "",
            "  Duration formats when creating:  1:30  |  90  |  5m  |  1h30m",
            "",
            term.dim("  Press any key to return...") + term.normal,
        ]
        sys.stdout.write(term.clear)
        for ln in help_lines:
            sys.stdout.write(ln + '\n')
        sys.stdout.flush()
        with term.cbreak():
            term.inkey()
        self._last_frame = ''

    def handle_normal(self, key):
        with self.lock:
            n = len(self.timers)

        k = str(key)

        if k in ('q', 'Q'):
            self.running = False

        elif k == '?':
            self.show_help()

        elif k == 'n':
            self.mode = 'input'
            self.input_step = 0
            self.input_buf = ''
            self.input_prompt = 'Timer name'
            self.pending_color = self.color_counter % len(TIMER_COLORS)
            self.color_counter += 1

        elif k in ('j', ) or key.name == 'KEY_DOWN':
            with self.lock:
                if n:
                    self.cursor = min(self.cursor + 1, n - 1)

        elif k in ('k', ) or key.name == 'KEY_UP':
            with self.lock:
                if n:
                    self.cursor = max(self.cursor - 1, 0)

        elif k == 'g':
            self.cursor = 0

        elif k == 'G':
            with self.lock:
                self.cursor = max(0, n - 1)

        elif k == ' ':
            with self.lock:
                if self.timers and 0 <= self.cursor < n:
                    t = self.timers[self.cursor]
                    if t.done:
                        t.remaining = float(t.duration)
                        t.done = False
                        t.running = True
                    else:
                        t.running = not t.running

        elif k == 'r':
            with self.lock:
                if self.timers and 0 <= self.cursor < n:
                    t = self.timers[self.cursor]
                    t.remaining = float(t.duration)
                    t.running = False
                    t.done = False

        elif k == 'd':
            with self.lock:
                if self.timers and 0 <= self.cursor < n:
                    self.timers.pop(self.cursor)
                    self.cursor = max(0, min(self.cursor, len(self.timers) - 1))

        elif k in ('+', '='):
            with self.lock:
                if self.timers and 0 <= self.cursor < n:
                    t = self.timers[self.cursor]
                    if not t.running:
                        t.duration += 60
                        t.remaining += 60

        elif k in ('-', '_'):
            with self.lock:
                if self.timers and 0 <= self.cursor < n:
                    t = self.timers[self.cursor]
                    if not t.running:
                        t.duration = max(60, t.duration - 60)
                        t.remaining = max(1, t.remaining - 60)

    def handle_input(self, key):
        if key.name == 'KEY_ESCAPE':
            self.mode = 'normal'
            self.input_buf = ''
            return

        if key.name in ('KEY_BACKSPACE', 'KEY_DELETE') or str(key) == '\x7f':
            self.input_buf = self.input_buf[:-1]
            return

        if key.name == 'KEY_ENTER' or str(key) == '\n':
            if self.input_step == 0:
                name = self.input_buf.strip() or f"Timer {len(self.timers)+1}"
                self.pending_name = name
                self.input_buf = ''
                self.input_prompt = 'Duration (e.g. 5m, 1:30)'
                self.input_step = 1
            else:
                secs = parse_duration(self.input_buf)
                if secs is None or secs <= 0:
                    self.message = "Invalid duration. Try: 5m, 1:30, 90"
                    self.message_ts = time.time()
                    self.input_buf = ''
                    return
                with self.lock:
                    t = new_timer(self.pending_name, secs, self.pending_color)
                    self.timers.append(t)
                    self.cursor = len(self.timers) - 1
                self.mode = 'normal'
                self.input_buf = ''
            return

        if key.is_sequence:
            return
        self.input_buf += str(key)

    def run(self):
        term = self.term

        tick_thread = threading.Thread(target=self.tick_loop, daemon=True)
        tick_thread.start()

        def _sigwinch(*_):
            self._last_frame = ''

        signal.signal(signal.SIGWINCH, _sigwinch)

        with term.fullscreen(), term.cbreak(), term.hidden_cursor():
            sys.stdout.write(term.clear)
            while self.running:
                self.draw()

                key = term.inkey(timeout=0.05)
                if key:
                    if self.mode == 'normal':
                        self.handle_normal(key)
                    else:
                        self.handle_input(key)

        print(term.normal + "Bye!")


if __name__ == '__main__':
    app = App()
    try:
        app.run()
    except KeyboardInterrupt:
        pass
