# tock

![tock screenshot](assets/screenshot.png)

**tock** is a small keyboard-first terminal timer.

I got a little tired of using the GNOME clock app. It works, but using it with only the keyboard is kind of annoying, and I did not want to waste time searching for some other tool that does the same thing. So I just vibecoded this instead, and it is nice.

## What it does

- multiple timers
- keyboard navigation
- notifications
- sound when a timer ends
- that's it, though I am planning on adding a few more features

## Install

Requirements:

- Python 3.10+
- Linux (uses notify-send, aplay/paplay for sound)

The shebang points to my local Python path from the virtual environment. You should change that and ->

Install dependency:

```
pip install blessed
```

Run:

```
chmod +x tock.py
./tock.py
```

## Todo

- pomodoro thing
- stopwatch
