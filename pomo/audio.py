"""Sound: synthesized alert tones and ambient loops, mixed live through winmm.

No audio files ship with the app. Everything is generated once with plain Python DSP and
cached as .wav. A small mixer thread streams the ambient loop and any alerts to the sound
card at the same time, each with its own volume, and closes the device when idle so the
PC can still go to sleep.
"""
import array
import ctypes
import math
import os
import random
import threading
import time
import wave
import winsound
from ctypes import wintypes as wt

SR = 32000
VERSION = 1

# -- alert tones -------------------------------------------------------------
GLASS = ((1, 1.0), (2, 0.25), (3, 0.08))
BELL = ((0.5, 0.35), (1, 1.0), (1.2, 0.45), (1.5, 0.3), (2, 0.4), (2.5, 0.2), (3, 0.15))
WOOD = ((1, 1.0), (4, 0.12), (10, 0.02))
SOFT = ((1, 1.0), (2, 0.12))
BEEP = ((1, 1.0), (3, 0.22), (5, 0.08))
# name -> (length s, [(start s, freq Hz, partials, decay per s, hold s, attack s)]) | Windows alias | None
TONES = {
    "Chime": (1.7, [(0, 1046.5, GLASS, 3, 1.4, .003), (.16, 1318.5, GLASS, 3, 1.4, .003),
                    (.32, 1568.0, GLASS, 3, 1.35, .003)]),
    "Bell": (3.2, [(0, 587.3, BELL, 1.6, 2.2, .002), (1.0, 587.3, BELL, 1.6, 2.2, .002)]),
    "Ding-dong": (1.8, [(0, 659.3, WOOD, 4, 1.0, .003), (.42, 523.3, WOOD, 3.5, 1.35, .003)]),
    "Marimba": (1.6, [(i * .12, f, WOOD, 6, .9, .002) for i, f in enumerate((523.3, 659.3, 784.0, 1046.5))]),
    "Rise": (2.2, [(0, 440.0, SOFT, 1.4, 2.1, .12), (.3, 554.4, SOFT, 1.4, 1.85, .12), (.6, 659.3, SOFT, 1.4, 1.6, .12)]),
    "Digital": (1.3, [(g + d, 1760, BEEP, 0, .08, .003) for g in (0, .5, 1.0) for d in (0, .14)]),
    "Alarm": (1.9, [(i * .14, (988, 1319)[i % 2], BEEP, 0, .12, .003) for i in range(13)]),
    "Windows": "Notification.Default",
    "Silent": None,
}


def synth_tone(length, notes):
    n = int(SR * length)
    buf = [0.0] * n
    for start, freq, partials, decay, hold, attack in notes:
        i0 = int(start * SR)
        m = min(n - i0, int(hold * SR))
        rise, fall = max(1, int(attack * SR)), SR // 400
        for mult, amp in partials:
            w = 2 * math.pi * freq * mult / SR
            k = math.exp(-decay * math.sqrt(mult) / SR)  # higher partials fade sooner
            env = amp
            for i in range(m):
                buf[i0 + i] += env * min(1.0, i / rise, (m - i) / fall) * math.sin(w * i)
                env *= k
    return _norm_peak(buf, .7)


# -- ambient loops -----------------------------------------------------------
LOOP, FADE = 20.0, 1.5  # seconds; the tail is crossfaded into the head so the loop has no seam


def _norm_peak(x, peak):
    g = peak / (max(map(abs, x)) or 1.0)
    return [v * g for v in x]


def _norm_rms(x, rms, peak=.92):
    r = math.sqrt(sum(v * v for v in x) / len(x)) or 1.0
    g = min(rms / r, peak / (max(map(abs, x)) or 1.0))
    return [v * g for v in x]


def _white(n, rng):
    g = rng.random
    return [g() * 2 - 1 for _ in range(n)]


def _brown(n, rng):
    out, b, g = [0.0] * n, 0.0, rng.random
    for i in range(n):
        b = b * .996 + (g() - .5) * .1
        out[i] = b
    return out


def _pink(n, rng):
    out, b0, b1, b2, g = [0.0] * n, 0.0, 0.0, 0.0, rng.random
    for i in range(n):
        w = g() * 2 - 1
        b0 = .99765 * b0 + w * .099046
        b1 = .963 * b1 + w * .2965164
        b2 = .57 * b2 + w * 1.0526913
        out[i] = b0 + b1 + b2 + w * .1848
    return out


def _lp(x, fc):
    a, y, out = 1 - math.exp(-2 * math.pi * fc / SR), 0.0, [0.0] * len(x)
    for i, v in enumerate(x):
        y += a * (v - y)
        out[i] = y
    return out


def _hp(x, fc):
    return [v - w for v, w in zip(x, _lp(x, fc))]


def _wander(n, rng, period):
    """Slowly wandering 0..1 control signal: random points `period` seconds apart, smoothly joined."""
    step = max(1, int(period * SR))
    pts = [rng.random() for _ in range(n // step + 2)]
    out = [0.0] * n
    for i in range(n):
        k, f = divmod(i, step)
        t = (1 - math.cos(math.pi * f / step)) / 2
        out[i] = pts[k] + (pts[k + 1] - pts[k]) * t
    return out


def _bandpass_sweep(x, center, q=.35, every=32):
    """Chamberlin state-variable band-pass whose center (Hz, per sample) can move."""
    out, low, band, f = [0.0] * len(x), 0.0, 0.0, 0.0
    for i, v in enumerate(x):
        if i % every == 0:
            f = 2 * math.sin(math.pi * center[i] / SR)
        high = v - low - q * band
        band += f * high
        low += f * band
        out[i] = band
    return out


def _add_events(out, rng, rate, make):
    """Sprinkle short sounds at random times (Poisson, `rate` per second)."""
    n, t = len(out), 0
    while True:
        t += int(rng.expovariate(rate) * SR) + 1
        if t >= n:
            return
        for j, v in enumerate(make()):
            if t + j >= n:
                break
            out[t + j] += v


def _ping(rng, freq, tau, amp):
    w, k, e = 2 * math.pi * freq / SR, math.exp(-1 / (tau * SR)), amp
    out = []
    for j in range(int(tau * 7 * SR)):
        out.append(e * math.sin(w * j))
        e *= k
    return out


def _crack(rng, tau, amp):
    k, e, prev, g, out = math.exp(-1 / (tau * SR)), amp, 0.0, rng.random, []
    for _ in range(int(tau * 8 * SR)):
        w = g() * 2 - 1
        out.append(e * (w - prev * .85))
        prev = w
        e *= k
    return out


def amb_rain(n, rng):
    hiss = _norm_peak(_lp(_hp(_pink(n, rng), 500), 7000), .35)
    swell = _wander(n, rng, 3.0)
    out = [h * (.75 + .25 * s) for h, s in zip(hiss, swell)]
    rumble = _norm_peak(_lp(_brown(n, rng), 300), .22)
    out = [a + b for a, b in zip(out, rumble)]
    _add_events(out, rng, 45, lambda: _ping(rng, rng.uniform(1800, 5200), rng.uniform(.002, .006),
                                            .25 * rng.random() ** 3 + .01))
    return out


def amb_ocean(n, rng):
    src = [a * .6 + b * .4 for a, b in zip(_norm_peak(_brown(n, rng), 1), _norm_peak(_pink(n, rng), 1))]
    env, pos = [0.0] * n, 0
    while pos < n:  # one swell every 6-10 s
        length, peak, rise = int(rng.uniform(6, 10) * SR), rng.uniform(.6, 1.0), rng.uniform(.35, .5)
        for j in range(min(length, n - pos)):
            u = j / length
            e = u / rise if u < rise else (1 - u) / (1 - rise)
            env[pos + j] = .15 + peak * e * e * (3 - 2 * e)
        pos += length
    out, y, a = [0.0] * n, 0.0, 0.0
    for i in range(n):  # the wave gets brighter as it breaks
        if i % 64 == 0:
            a = 1 - math.exp(-2 * math.pi * (250 + 2200 * env[i] ** 2) / SR)
        y += a * (src[i] - y)
        out[i] = y * env[i]
    return out


def amb_wind(n, rng):
    gust, tone = _wander(n, rng, 2.5), _wander(n, rng, 4.0)
    band = _bandpass_sweep(_pink(n, rng), [250 + 700 * t for t in tone])
    low = _norm_peak(_lp(_brown(n, rng), 200), .3)
    band = _norm_peak(band, 1)
    return [b * (.2 + .8 * g ** 1.5) + l for b, g, l in zip(band, gust, low)]


def amb_fire(n, rng):
    roar = _norm_peak(_lp(_brown(n, rng), 180), .35)
    flicker = _wander(n, rng, .7)
    hiss = _norm_peak(_lp(_hp(_pink(n, rng), 2000), 6000), .025)
    out = [r * (.7 + .3 * f) + h for r, f, h in zip(roar, flicker, hiss)]

    def cluster():
        burst = []
        for _ in range(rng.randint(1, 4)):  # crackles come in little clusters
            burst.extend([0.0] * int(rng.uniform(.004, .03) * SR))
            burst.extend(_crack(rng, rng.uniform(.0008, .004), .5 * rng.random() ** 2 + .05))
        return burst

    _add_events(out, rng, 6, cluster)
    _add_events(out, rng, .4, lambda: _lp(_crack(rng, rng.uniform(.006, .012), rng.uniform(.4, .8)), 900))
    return out


def amb_cafe(n, rng):
    out = _norm_peak(_lp(_pink(n, rng), 1200), .18)
    for _ in range(6):  # a few distant voices: formant-filtered noise spoken in syllables and phrases
        wobble = _wander(n, rng, .25)
        center = rng.uniform(350, 900)
        voice = _norm_peak(_bandpass_sweep(_white(n, rng), [center * (.85 + .3 * w) for w in wobble], q=.5), 1)
        env, pos, rate, phase = [0.0] * n, int(rng.uniform(0, 2) * SR), rng.uniform(3.5, 6), rng.random() * 6
        while pos < n:
            talk = int(rng.uniform(1, 4) * SR)
            for j in range(min(talk, n - pos)):
                t = j / SR
                ramp = min(1.0, t / .15, (talk / SR - t) / .2)
                env[pos + j] = ramp * math.sin(math.pi * (rate * t + phase)) ** 2
            pos += talk + int(rng.uniform(.5, 3) * SR)
        gain = rng.uniform(.05, .1)
        out = [o + v * e * gain for o, v, e in zip(out, voice, env)]

    def clink():
        parts = [_ping(rng, f * rng.uniform(.97, 1.03), rng.uniform(.15, .35), a)
                 for f, a in ((2800, .05), (4100, .035), (5600, .02))]
        m = max(map(len, parts))
        return [sum(p[i] for p in parts if i < len(p)) * rng.uniform(.6, 1.4) for i in range(m)]

    _add_events(out, rng, .35, clink)
    return out


def amb_brown(n, rng):
    return _lp(_brown(n, rng), 900)


def amb_pink(n, rng):
    return _lp(_pink(n, rng), 8000)


def amb_clock(_n, rng):
    n, out, g = 2 * SR, [0.0] * (2 * SR), rng.random
    for k, f in ((0, 3100), (SR, 2500)):  # tick ... tock
        for j in range(int(.04 * SR)):
            t = j / SR
            out[k + j] += (.6 * math.exp(-t / .0025) * math.sin(2 * math.pi * f * t)
                           + .35 * math.exp(-t / .009) * math.sin(2 * math.pi * 1150 * t)
                           + .3 * math.exp(-t / .0008) * (g() * 2 - 1))
    return out


AMBIENT = {
    "Rain": amb_rain, "Ocean": amb_ocean, "Wind": amb_wind, "Fireplace": amb_fire, "Café": amb_cafe,
    "Brown noise": amb_brown, "Pink noise": amb_pink, "Clock": amb_clock,
}


def synth_ambient(name):
    rng = random.Random(name)
    if name == "Clock":  # exactly periodic, loops as-is
        return _norm_peak(amb_clock(0, rng), .7)
    n, fade = int(LOOP * SR), int(FADE * SR)
    x = AMBIENT[name](n + fade, rng)
    out = x[:n]
    for i in range(fade):  # equal-power crossfade of the tail into the head
        t = i / fade * math.pi / 2
        out[i] = x[n + i] * math.cos(t) + x[i] * math.sin(t)
    return _norm_rms(out, .14)


def _to_pcm(samples):
    return array.array("h", (max(-32767, min(32767, int(v * 32767))) for v in samples))


# -- winmm output ------------------------------------------------------------
winmm = ctypes.WinDLL("winmm")
_k32 = ctypes.WinDLL("kernel32")


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wt.WORD), ("nChannels", wt.WORD), ("nSamplesPerSec", wt.DWORD),
                ("nAvgBytesPerSec", wt.DWORD), ("nBlockAlign", wt.WORD), ("wBitsPerSample", wt.WORD),
                ("cbSize", wt.WORD)]


class WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wt.DWORD), ("dwBytesRecorded", wt.DWORD),
                ("dwUser", ctypes.c_size_t), ("dwFlags", wt.DWORD), ("dwLoops", wt.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


winmm.waveOutOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wt.UINT, ctypes.POINTER(WAVEFORMATEX),
                              ctypes.c_size_t, ctypes.c_size_t, wt.DWORD]
for _fn in (winmm.waveOutPrepareHeader, winmm.waveOutUnprepareHeader, winmm.waveOutWrite):
    _fn.argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wt.UINT]
winmm.waveOutReset.argtypes = winmm.waveOutClose.argtypes = [ctypes.c_void_p]
_k32.CreateEventW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.BOOL, wt.LPCWSTR]
_k32.CreateEventW.restype = wt.HANDLE
_k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
WHDR_INQUEUE = 0x10


class Mixer:
    """Streams one looping ambient bed plus any number of one-shot sounds."""
    BUF, NBUF, IDLE_CLOSE = 1600, 4, 3.0  # 50 ms buffers

    def __init__(self):
        self._lock = threading.Lock()
        self._voices = []  # [pcm, position, gain]
        self._amb, self._amb_pos, self._amb_gain = None, 0, 0.0
        self._amb_want, self._amb_vol = None, 0.0
        self._wake = threading.Event()
        self._event = _k32.CreateEventW(None, False, False, None)
        self.ok = True
        threading.Thread(target=self._run, daemon=True, name="mixer").start()

    def play(self, pcm, gain):
        with self._lock:
            self._voices.append([pcm, 0, gain])
        self._wake.set()

    def ambient(self, pcm, gain):
        """Crossfade to a new loop (None = fade to silence) or just change its volume."""
        with self._lock:
            self._amb_want, self._amb_vol = pcm, gain
        self._wake.set()

    def _busy(self):
        return bool(self._voices) or self._amb is not None or self._amb_want is not None

    def _mix(self):
        n = self.BUF
        with self._lock:
            out = [0.0] * n
            target = self._amb_vol if self._amb is not None and self._amb is self._amb_want else 0.0
            g0 = self._amb_gain
            g1 = min(target, g0 + .04) if target > g0 else max(target, g0 - .04)  # ~1.2 s fades
            if self._amb is not None and (g0 > 0 or g1 > 0):
                pcm, p = self._amb, self._amb_pos
                seg = pcm[p:p + n]
                while len(seg) < n:
                    seg += pcm[:n - len(seg)]
                self._amb_pos = (p + n) % len(pcm)
                d = (g1 - g0) / n
                out = [v * (g0 + d * i) for i, v in enumerate(seg)]
            self._amb_gain = g1
            if g1 <= .0005 and self._amb is not self._amb_want:  # silent now: safe to swap loops
                self._amb, self._amb_pos, self._amb_gain = self._amb_want, 0, 0.0
            alive = []
            for v in self._voices:
                pcm, p, g = v
                for i, x in enumerate(pcm[p:p + n]):
                    out[i] += x * g
                v[1] = p + n
                if v[1] < len(pcm):
                    alive.append(v)
            self._voices = alive
        return array.array("h", (32767 if x > 32767 else -32767 if x < -32767 else int(x) for x in out))

    def _run(self):
        while True:
            self._wake.wait()
            self._wake.clear()
            if not self._busy():
                continue
            hwo = self._open()
            if hwo is None:
                self.ok = False
                with self._lock:
                    self._voices.clear()
                continue
            bufs = [ctypes.create_string_buffer(self.BUF * 2) for _ in range(self.NBUF)]
            hdrs = [WAVEHDR(ctypes.cast(b, ctypes.c_void_p), self.BUF * 2) for b in bufs]
            for h in hdrs:
                winmm.waveOutPrepareHeader(hwo, ctypes.byref(h), ctypes.sizeof(h))
            idle = None
            try:
                while True:
                    for b, h in zip(bufs, hdrs):
                        if not h.dwFlags & WHDR_INQUEUE:
                            data = self._mix()
                            ctypes.memmove(b, data.buffer_info()[0], self.BUF * 2)
                            winmm.waveOutWrite(hwo, ctypes.byref(h), ctypes.sizeof(h))
                    if self._busy():
                        idle = None
                    elif idle is None:
                        idle = time.monotonic()
                    elif time.monotonic() - idle > self.IDLE_CLOSE:
                        break
                    _k32.WaitForSingleObject(self._event, 100)
            finally:
                winmm.waveOutReset(hwo)
                for h in hdrs:
                    winmm.waveOutUnprepareHeader(hwo, ctypes.byref(h), ctypes.sizeof(h))
                winmm.waveOutClose(hwo)

    def _open(self):
        fmt = WAVEFORMATEX(1, 1, SR, SR * 2, 2, 16, 0)
        hwo = ctypes.c_void_p()
        r = winmm.waveOutOpen(ctypes.byref(hwo), 0xFFFFFFFF, ctypes.byref(fmt), self._event or 0, 0, 0x50000)
        return hwo if r == 0 else None


# -- facade ------------------------------------------------------------------
def volume_gain(v):
    return (max(0, min(100, v)) / 100) ** 2  # perceptual curve


class Sounds:
    def __init__(self, folder):
        self.folder = folder
        self.mixer = Mixer()
        self._pcm = {}
        self._gen_lock = threading.Lock()
        self._amb_name, self._amb_vol = None, 0
        self.on_ready = None  # called (from a worker thread) when an ambient loop finishes generating

    def _path(self, kind, name):
        safe = "".join(c if c.isalnum() else "-" for c in name.lower())
        return os.path.join(self.folder, f"{kind}-{safe}-v{VERSION}.wav")

    def _load(self, kind, name):
        """PCM for a tone/ambient: memory, then disk cache, then synthesize (and cache)."""
        key = (kind, name)
        if key in self._pcm:
            return self._pcm[key]
        with self._gen_lock:
            if key in self._pcm:
                return self._pcm[key]
            path = self._path(kind, name)
            pcm = None
            try:
                with wave.open(path, "rb") as f:
                    pcm = array.array("h", f.readframes(f.getnframes()))
            except Exception:
                pass
            if pcm is None:
                pcm = _to_pcm(synth_tone(*TONES[name]) if kind == "tone" else synth_ambient(name))
                try:
                    os.makedirs(self.folder, exist_ok=True)
                    tmp = f"{path}.{os.getpid()}.tmp"
                    with wave.open(tmp, "wb") as f:
                        f.setnchannels(1)
                        f.setsampwidth(2)
                        f.setframerate(SR)
                        f.writeframes(pcm.tobytes())
                    os.replace(tmp, path)
                except Exception:
                    pass
            self._pcm[key] = pcm
            return pcm

    def is_ready(self, name):
        return ("amb", name) in self._pcm

    def tone(self, name, volume):
        spec = TONES.get(name)
        if spec is None or volume <= 0:
            return
        if isinstance(spec, str):
            winsound.PlaySound(spec, winsound.SND_ALIAS | winsound.SND_ASYNC)
            return
        pcm = self._load("tone", name)
        if self.mixer.ok:
            self.mixer.play(pcm, volume_gain(volume))
        else:
            winsound.PlaySound(self._path("tone", name), winsound.SND_FILENAME | winsound.SND_ASYNC)

    def ambient(self, name, volume):
        """Play an ambient loop (None/'Off' = silence). Generates it in the background on first use."""
        name = name if name in AMBIENT else None
        self._amb_name, self._amb_vol = name, volume
        if name is None:
            self.mixer.ambient(None, 0)
            return
        if self.is_ready(name):
            self.mixer.ambient(self._pcm[("amb", name)], volume_gain(volume) * .9)
            return

        def work():
            self._load("amb", name)
            if self._amb_name == name:
                self.mixer.ambient(self._pcm[("amb", name)], volume_gain(self._amb_vol) * .9)
            if self.on_ready:
                self.on_ready(name)

        threading.Thread(target=work, daemon=True).start()

    def prefetch(self, names):
        def work():
            for n in names:
                if n in TONES and isinstance(TONES[n], tuple):
                    self._load("tone", n)
                elif n in AMBIENT:
                    self._load("amb", n)
        threading.Thread(target=work, daemon=True).start()
