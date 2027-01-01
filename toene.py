"""Signaltoene von Deep Work: kurze, weiche Klaenge, die die App selbst berechnet."""
import array
import math
import os
import sys
import wave
import winsound

RATE = 44100
# Je Ton: (Frequenz in Hz, Beginn in s, Dauer in s), dazu die Lautstaerke
TONES = {
    "blocked": ([(294, 0, .16), (220, .11, .28)], .22),               # kurz und tief: hier geht es nicht weiter
    "break": ([(523, 0, .7), (659, .18, .7), (784, .36, 1.1)], .3),   # aufsteigend: durchatmen
    "resume": ([(784, 0, .35), (523, .22, .35), (784, .6, .35), (523, .82, .8)], .3),  # zweimal absteigend: zurueck
}
written = set()


def render(kind):
    """Tondaten (16 Bit, mono); jeder Klang schwingt wie eine kleine Glocke aus."""
    notes, volume = TONES[kind]
    data = [0.0] * int(RATE * max(begin + length for _, begin, length in notes))
    for frequency, begin, length in notes:
        offset, count = int(begin * RATE), int(length * RATE)
        for index in range(min(count, len(data) - offset)):
            seconds, left = index / RATE, 1 - index / count
            envelope = min(1, seconds / .008) * left * math.exp(-3 * index / count)
            angle = 2 * math.pi * frequency * seconds
            data[offset + index] += envelope * (math.sin(angle) + .25 * math.sin(2 * angle))
    scale = volume * 32767 / max(map(abs, data))
    samples = array.array("h", (round(value * scale) for value in data))
    if sys.byteorder == "big":
        samples.byteswap()
    return samples.tobytes()


def sound_file(kind, folder):
    if kind == "done":
        return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Media", "Alarm03.wav")
    path = os.path.join(folder, kind + ".wav")
    if kind not in written:  # einmal je Programmstart, damit ein Update neue Klaenge mitbringt
        os.makedirs(folder, exist_ok=True)
        with wave.open(path, "wb") as fh:
            fh.setparams((1, 2, RATE, 0, "NONE", ""))
            fh.writeframes(render(kind))
        written.add(kind)
    return path


def play(kind, folder):
    """Spielt "blocked", "break", "resume" oder "done"; blockiert nicht."""
    try:
        path = sound_file(kind, folder)
        if not os.path.exists(path):
            raise RuntimeError
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
    except (OSError, RuntimeError):
        winsound.MessageBeep(winsound.MB_ICONASTERISK)
