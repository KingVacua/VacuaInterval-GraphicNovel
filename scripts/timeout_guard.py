#!/usr/bin/env python3
"""Shared wall-clock time limit for in-process helper calls.

The guard keeps a stack of active deadlines. A nested call can only shorten
its own limit, not reset or cancel an outer deadline. A timeout raises
BaseException so an ordinary "except Exception" in a helper cannot swallow
it. A timeout is delivered again if a helper catches it and keeps running;
after a few swallowed alarms the guard writes the failure line and exits 124
so a stuck helper cannot hang the whole suite.
"""
import builtins
import math
import os
import signal
import threading
import time
from contextlib import contextmanager

_STATE_KEY = "_vacua_timeout_guard_state"
_RETRY_SECONDS = 0.05
_MAX_SWALLOWED = 4
_DEFAULT_MESSAGE = "Error: helper timed out and did not stop"


class TimeoutUnavailable(Exception):
    """The process cannot enforce a wall-clock time limit."""


class TimeoutExpired(BaseException):
    """Raised by the alarm for one specific time limit."""

    def __init__(self, seconds, guard):
        self.seconds = seconds
        self.guard = guard
        super().__init__("helper timed out")


class _Guard:
    def __init__(self, seconds, message):
        self.seconds = float(seconds)
        self.deadline = time.monotonic() + self.seconds
        self.active = True
        self.expired = False
        self.swallowed = 0
        self.message = message or _DEFAULT_MESSAGE
        self.exception_type = TimeoutExpired


def _state():
    state = getattr(builtins, _STATE_KEY, None)
    if state is None:
        state = {"guards": [], "installed": False, "old_handler": None}
        setattr(builtins, _STATE_KEY, state)
    return state


def _restore(state):
    try:
        signal.setitimer(signal.ITIMER_REAL, 0)
    except OSError:
        pass
    if state["installed"]:
        old = state["old_handler"]
        if old is not None:
            signal.signal(signal.SIGALRM, old)
        state["installed"] = False
        state["old_handler"] = None


def _arm(state):
    guards = [g for g in state["guards"] if g.active]
    if not guards:
        _restore(state)
        return
    now = time.monotonic()
    nearest = min(g.deadline for g in guards)
    delay = nearest - now
    if delay <= 0:
        delay = 0.001
    signal.setitimer(signal.ITIMER_REAL, delay)


def _hard_exit(guard):
    line = str(guard.message).replace("\r", " ").replace("\n", " ")
    data = (line + "\n").encode("utf-8", errors="replace")
    try:
        os.write(1, data)
    except OSError:
        pass
    os._exit(124)


def _handler(_signum, _frame):
    state = _state()
    guards = [g for g in state["guards"] if g.active]
    if not guards:
        _restore(state)
        return
    now = time.monotonic()
    expired = [g for g in guards if g.deadline <= now]
    if not expired:
        _arm(state)
        return
    guard = min(expired, key=lambda item: item.deadline)
    guard.expired = True
    guard.swallowed += 1
    if guard.swallowed > _MAX_SWALLOWED:
        _hard_exit(guard)
    try:
        signal.setitimer(signal.ITIMER_REAL, _RETRY_SECONDS)
    except OSError:
        pass
    raise guard.exception_type(guard.seconds, guard)


def _enter(seconds, message):
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        raise TimeoutUnavailable("time limit must be a positive number")
    value = float(seconds)
    if not math.isfinite(value) or value <= 0:
        raise TimeoutUnavailable("time limit must be a positive number")
    if not hasattr(signal, "SIGALRM") or not hasattr(signal, "setitimer"):
        raise TimeoutUnavailable("SIGALRM is not available")
    if threading.current_thread() is not threading.main_thread():
        raise TimeoutUnavailable("time limit needs the main thread")
    state = _state()
    if not state["installed"]:
        state["old_handler"] = signal.getsignal(signal.SIGALRM)
        signal.signal(signal.SIGALRM, _handler)
        state["installed"] = True
    guard = _Guard(value, message)
    state["guards"].append(guard)
    _arm(state)
    return guard


def _leave(guard):
    state = _state()
    guard.active = False
    state["guards"] = [g for g in state["guards"] if g is not guard]
    _arm(state)


@contextmanager
def time_limit(seconds, message=None):
    """Run a block under a wall-clock deadline shared with outer calls."""
    guard = _enter(seconds, message)
    try:
        yield guard
    except BaseException as exc:
        if getattr(exc, "guard", None) is guard:
            guard.expired = True
        else:
            raise
    finally:
        _leave(guard)
