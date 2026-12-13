"""The mic picker: a silent default (a USB-C headphone dongle) loses to a mic that hears the room."""

from __future__ import annotations

import time

import numpy as np

from jarvis.audio import listen
from jarvis.audio.listen import Mic


class FakeStream:
    def __init__(self, sd, device, callback, **_):
        self.sd, self.device, self.callback = sd, device, callback
        self.alive = False

    def start(self):
        self.alive = True
        self.sd.open.append(self.device)
        level = self.sd.levels[self.device]
        rng = np.random.default_rng(self.device)
        for _ in range(listen.PROBE_FRAMES + 2):  # deliver a probe's worth of frames right away
            if not self.alive:
                break
            self.callback((rng.standard_normal((320, 1)) * level).astype(np.float32), 320, None, None)

    def stop(self):
        self.alive = False

    def close(self):
        pass


class FakeSD:
    def __init__(self, names, levels, default):
        self.names, self.levels = names, levels
        self.default = type("D", (), {"device": [default, 0]})()
        self.open: list[int] = []

    def query_devices(self, i=None):
        devs = [{"name": n, "max_input_channels": 1, "hostapi": 0} for n in self.names]
        return devs if i is None else devs[i]

    def InputStream(self, **kw):  # noqa: N802
        return FakeStream(self, kw["device"], kw["callback"])


def run(names, levels, default):
    sd = FakeSD(names, levels, default)
    switched = []
    mic = Mic(lambda f, t: None, on_switch=lambda a, b: switched.append((a, b)))
    mic._sd = sd
    mic._start()
    for _ in range(50):  # the switch runs on its own thread
        time.sleep(0.02)
        if len(sd.open) > 1 and mic._probe == 0 and not mic._lock.locked():
            break
    time.sleep(0.1)
    return mic, switched


def test_silent_dongle_loses_to_the_built_in_array():
    mic, switched = run(["Microphone (AB13X USB Audio)", "Microphone Array (Intel)"], [0.00008, 0.003], default=0)
    assert mic.name == "Microphone Array (Intel)"
    assert switched == [("Microphone (AB13X USB Audio)", "Microphone Array (Intel)")]


def test_a_live_default_is_kept():
    mic, switched = run(["Headset mic", "Microphone Array (Intel)"], [0.01, 0.003], default=0)
    assert mic.name == "Headset mic" and switched == []


def test_quiet_room_keeps_the_loudest():
    mic, _ = run(["Microphone (AB13X USB Audio)", "Microphone Array (Intel)"], [0.00008, 0.0004], default=0)
    assert mic.name == "Microphone Array (Intel)"
