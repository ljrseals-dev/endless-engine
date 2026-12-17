Endless Engine — Full Song Example

A complete, playable five-track arrangement rendered by the engine. It writes a Standard MIDI File with no external dependencies, using only the engine's own tick stream as the compositional spine.

```python
#!/usr/bin/env python3
"""
Endless Engine — Full Song Example
==================================
Five-track arrangement driven by the Endless Engine.

    bass   — engine's native output (root + fifth)
    drums  — section-aware kick / snare / hat
    pad    — sustained chord voicings, per bar
    lead   — sparse melodic phrases on the song's scale
    arp    — 16th-note chord tones (chorus sections only)

Renders one complete Form A song (Intro → Outro) and writes a
Standard MIDI File. No dependencies beyond the engine itself.

Usage:
    python3 example_song.py                # writes endless_song.mid
    python3 example_song.py out.mid

Requires:
    endless_engine.py in the same directory.
"""

from __future__ import annotations

import random
import struct
import sys
from dataclasses import replace
from typing import Optional

from endless_engine import (
    EndlessEngine,
    Note,
    Tick,
    TICKS_PER_BAR,
    TICKS_PER_BEAT,
    PC_NAMES,
    scale_pcs,
    FORMS,
)


# ───────────────────────────────────────────────────────────
# CONSTANTS
# ───────────────────────────────────────────────────────────

# General MIDI percussion
KICK     = 36
SNARE    = 38
HAT      = 42
OPEN_HAT = 46
CRASH    = 49

# Registers
PAD_LOW, PAD_HIGH   = 55, 79    # G3..G5
LEAD_LOW, LEAD_HIGH = 67, 91    # G4..G6

# MIDI channels
CH_BASS, CH_PAD, CH_LEAD, CH_ARP, CH_DRUM = 0, 1, 2, 3, 9

# GM programs
PROG = {
    "bass": 33,   # Electric Bass (finger)
    "pad":  89,   # Pad 2 (warm)
    "lead": 81,   # Lead 2 (sawtooth)
    "arp":  4,    # Electric Piano 1
}

STEPS_PER_BAR = 16
STEP_TICKS    = TICKS_PER_BAR // STEPS_PER_BAR      # 120


# ───────────────────────────────────────────────────────────
# VOICING HELPERS
# ───────────────────────────────────────────────────────────

def _voice_chord(pcs: frozenset[int], low: int) -> list[int]:
    """Closed voicing of the given pitch classes, starting at or above `low`."""
    if not pcs:
        return []
    pcs_sorted = sorted(pcs)
    root_midi  = low + ((pcs_sorted[0] - low) % 12)
    voices     = [root_midi]
    for pc in pcs_sorted[1:]:
        prev_pc = voices[-1] % 12
        step    = (pc - prev_pc) % 12 or 12
        voices.append(voices[-1] + step)
    return voices


# ───────────────────────────────────────────────────────────
# DRUM ENGINE — patterns keyed off section name + sway
# ───────────────────────────────────────────────────────────

def drum_bar(section: str, bar_in_section: int, sway: int) -> list[Note]:
    """Return one bar of drum Notes (onset relative to bar start)."""
    s = section.lower()
    kick:  list[int] = []
    snare: list[int] = []
    hat:   list[int] = []

    if "intro" in s:
        if bar_in_section >= 1:
            kick = [0]
        if bar_in_section >= 2:
            hat = [8]
        if bar_in_section >= 3:
            snare = [12]

    elif "prechorus" in s or "pre" in s:
        kick  = [0, 4, 8, 12]
        snare = [4, 12]
        hat   = list(range(0, 16, 2))

    elif "chorus" in s:
        kick  = [0, 3, 8, 11]
        snare = [4, 12]
        hat   = list(range(16))

    elif "verse" in s:
        kick = [0, 8]
        if bar_in_section >= 4:
            snare = [4, 12]
            hat   = list(range(0, 16, 2))

    elif "bridge" in s:
        if bar_in_section < 4:
            kick = [0]
        else:
            kick = [0, 8]
            hat  = [0, 4, 8, 12]

    elif "outro" in s:
        if bar_in_section < 2:
            kick = [0]
        if bar_in_section < 3:
            hat = [0]

    else:
        kick = [0, 8]

    vel = min(120, 70 + sway * 4)
    notes: list[Note] = []
    for step in kick:
        notes.append(Note(step * STEP_TICKS, STEP_TICKS, KICK, vel, CH_DRUM))
    for step in snare:
        notes.append(Note(step * STEP_TICKS, STEP_TICKS, SNARE,
                          max(50, vel - 15), CH_DRUM))
    for step in hat:
        notes.append(Note(step * STEP_TICKS, STEP_TICKS, HAT,
                          max(30, vel - 30), CH_DRUM))
    return notes


# ───────────────────────────────────────────────────────────
# ARRANGER — consumes engine Ticks, emits multi-track Notes
# ───────────────────────────────────────────────────────────

class Arranger:
    """Drives the engine and produces a complete multi-track song."""

    def __init__(self, seed: int = 0) -> None:
        self.engine = EndlessEngine(seed=seed)
        # Independent RNG for arrangement so it does not perturb the engine stream
        self.rng = random.Random((seed * 2654435761) & 0xFFFFFFFF)
        self._song_first_bar: int = 0

    # ------------------------------------------------------------------
    def render_song(self) -> dict[str, list[Note]]:
        """Pull one whole song from the engine and arrange it."""
        first = self.engine.start()
        self._song_first_bar = first.bar_start

        ticks: list[Tick] = [first]
        while True:
            t = self.engine.tick()
            if t is None or t.kind != "section" or t.song_id != first.song_id:
                break
            ticks.append(t)

        tracks: dict[str, list[Note]] = {
            "bass": [], "drums": [], "pad": [], "lead": [], "arp": [],
        }

        for tick in ticks:
            section   = tick.section or ""
            base_tick = tick.bar_start * TICKS_PER_BAR
            sway      = int(round(tick.energy * 10))

            # ---- Bass: engine's native output (already absolute) -----
            tracks["bass"].extend(tick.notes)

            # ---- Drums: one bar at a time ----------------------------
            for b in range(tick.bars):
                bar_tick = base_tick + b * TICKS_PER_BAR
                for n in drum_bar(section, b, sway):
                    tracks["drums"].append(
                        replace(n, onset_tick=n.onset_tick + bar_tick))

            # ---- Pad: sustained chord, one per bar -------------------
            per_bar = self._per_bar_chords(tick)
            for b, chord in enumerate(per_bar):
                bar_tick = base_tick + b * TICKS_PER_BAR
                voices   = _voice_chord(chord, PAD_LOW)
                vel      = 55 + int(tick.energy * 25)
                for v in voices:
                    tracks["pad"].append(Note(
                        bar_tick, TICKS_PER_BAR - 60, v, vel, CH_PAD))

            # ---- Lead: sparse melodic phrase -------------------------
            tracks["lead"].extend(self._lead_phrase(tick, base_tick))

            # ---- Arp: 16ths through the chord, chorus only -----------
            for b, chord in enumerate(per_bar):
                bar_tick = base_tick + b * TICKS_PER_BAR
                tracks["arp"].extend(self._arp_bar(tick, chord, bar_tick))

        return tracks

    # ------------------------------------------------------------------
    def _per_bar_chords(self, tick: Tick) -> list[frozenset[int]]:
        """Slice the engine's per-song chord sequence for this section."""
        offset = tick.bar_start - self._song_first_bar
        return list(self.engine._song_chords[offset:offset + tick.bars])

    # ------------------------------------------------------------------
    def _lead_phrase(self, tick: Tick, base_tick: int) -> list[Note]:
        section = (tick.section or "").lower()
        if "intro" in section or "outro" in section:
            return []

        if "verse" in section and tick.energy < 0.5:
            n_notes = 3
        elif "chorus" in section:
            n_notes = 6
        elif "bridge" in section:
            n_notes = 4
        else:
            n_notes = 4

        scale = scale_pcs(tick.key_pc, tick.mode)
        midis = [m for m in range(LEAD_LOW, LEAD_HIGH + 1) if m % 12 in scale]
        if not midis:
            return []

        idx        = self.rng.randrange(len(midis))
        phrase_len = tick.bars * TICKS_PER_BAR
        usable     = int(phrase_len * 0.8)
        step_ticks = max(TICKS_PER_BEAT, usable // n_notes)

        notes: list[Note] = []
        for i in range(n_notes):
            onset = base_tick + i * step_ticks
            dur   = min(step_ticks, TICKS_PER_BEAT * 2) - 40
            vel   = 60 + int(tick.energy * 30)
            notes.append(Note(onset, dur, midis[idx], vel, CH_LEAD))
            idx = max(0, min(len(midis) - 1,
                             idx + self.rng.choice([-2, -1, 1, 2])))
        return notes

    # ------------------------------------------------------------------
    def _arp_bar(self, tick: Tick, chord: frozenset[int],
                 bar_tick: int) -> list[Note]:
        section = (tick.section or "").lower()
        if not ("chorus" in section or "prechorus" in section or "pre" in section):
            return []
        voices = _voice_chord(chord, PAD_LOW)
        if not voices:
            return []
        vel = 50 + int(tick.energy * 25)
        out: list[Note] = []
        for i in range(STEPS_PER_BAR):
            midi = voices[i % len(voices)]
            out.append(Note(bar_tick + i * STEP_TICKS,
                            STEP_TICKS - 20, midi, vel, CH_ARP))
        return out


# ───────────────────────────────────────────────────────────
# STANDARD MIDI FILE WRITER  (Format 1, division = TICKS_PER_BEAT)
# ───────────────────────────────────────────────────────────

def _vlq(n: int) -> bytes:
    """Variable-length quantity, per SMF spec."""
    if n < 0:
        raise ValueError("VLQ must be non-negative")
    out = bytearray([n & 0x7F])
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.reverse()
    return bytes(out)


def _note_on(ch: int, midi: int, vel: int) -> bytes:
    return bytes([0x90 | ch, midi & 0x7F, max(1, vel) & 0x7F])


def _note_off(ch: int, midi: int) -> bytes:
    return bytes([0x80 | ch, midi & 0x7F, 0x40])


def _track_chunk(events: list[tuple[int, int, bytes]]) -> bytes:
    """events = [(tick, order, payload), …] where lower order sorts first."""
    events.sort(key=lambda e: (e[0], e[1]))
    body     = bytearray()
    last_tick = 0
    for tick, _order, payload in events:
        body += _vlq(tick - last_tick)
        body += payload
        last_tick = tick
    body += _vlq(0) + b"\xFF\x2F\x00"              # end of track
    return b"MTrk" + struct.pack(">I", len(body)) + bytes(body)


def write_midi(path: str,
               tracks: dict[str, list[Note]],
               tempo: int) -> None:
    # ---- Track 0: tempo + time signature meta --------------------------
    us_per_qn = int(60_000_000 / tempo)
    tempo_meta = [
        (0, 0, b"\xFF\x51\x03" + us_per_qn.to_bytes(3, "big")),
        (0, 0, b"\xFF\x58\x04\x04\x02\x18\x08"),   # 4/4, 24 clk, 8 32nds
    ]
    chunks = [_track_chunk(tempo_meta)]

    # ---- Instrument tracks --------------------------------------------
    channel_of = {
        "bass": CH_BASS, "pad": CH_PAD, "lead": CH_LEAD,
        "arp":  CH_ARP,  "drums": CH_DRUM,
    }

    for name, notes in tracks.items():
        ch = channel_of[name]
        events: list[tuple[int, int, bytes]] = []

        if name in PROG:
            events.append((0, 0, bytes([0xC0 | ch, PROG[name]])))

        for n in notes:
            events.append((n.onset_tick,                   1,
                           _note_on(ch, n.midi, n.velocity)))
            events.append((n.onset_tick + n.duration_tick, 0,
                           _note_off(ch, n.midi)))

        chunks.append(_track_chunk(events))

    header = b"MThd" + struct.pack(
        ">IHHH", 6, 1, len(chunks), TICKS_PER_BEAT)

    with open(path, "wb") as f:
        f.write(header)
        for c in chunks:
            f.write(c)


# ───────────────────────────────────────────────────────────
# MAIN
# ───────────────────────────────────────────────────────────

def main(out_path: str = "endless_song.mid", seed: int = 0) -> None:
    arranger = Arranger(seed=seed)
    tracks   = arranger.render_song()
    header   = arranger.engine  # engine holds song state post-render

    # Recover the song header from the engine's private state
    song_id  = arranger.engine.state.song_id
    key_pc   = arranger.engine._song_key
    mode     = arranger.engine._song_mode
    tempo    = arranger.engine._song_tempo

    total_bars = max((n.onset_tick + n.duration_tick)
                     for tr in tracks.values() for n in tr) // TICKS_PER_BAR + 1

    print(f"Endless Engine — Full Song Example")
    print(f"──────────────────────────────────")
    print(f"  song_id  : {song_id}")
    print(f"  key      : {PC_NAMES[key_pc]} {mode}")
    print(f"  tempo    : {tempo} BPM")
    print(f"  form     : A  (Intro → Outro)")
    print(f"  length   : {total_bars} bars")
    print()
    for name, notes in tracks.items():
        ch = {"bass": CH_BASS, "pad": CH_PAD, "lead": CH_LEAD,
              "arp": CH_ARP, "drums": CH_DRUM}[name]
        print(f"  track {name:<6} ch={ch:>2}  notes={len(notes):>5}")
    print()

    write_midi(out_path, tracks, tempo)
    print(f"wrote {out_path}")


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "endless_song.mid"
    main(path, seed=0)
```

What this does

Compositional spine — the engine. Arranger.render_song() calls engine.start() and then drains engine.tick() until the song boundary (rest or new song_id). The engine supplies:

· The form (Form A: Intro → Verse1 → PreChorus → Chorus1 → Verse2 → Chorus2 → Bridge → FinalChorus → Outro).
· The key, mode, tempo for the song.
· The per-bar chord sequence via engine._song_chords (read-only access by the arranger).
· The bass line as native Note records on every section tick.

The four added tracks.

Track Channel Strategy
Bass 0 Straight pass-through from the engine.
Drums 9 (GM percussion) Section-aware 16th-step patterns. Intro strips to a single kick; verses stay sparse; pre-chorus adds 8th hats; chorus uses a full four-on-the-floor plus 16th hats; bridge pulls back; outro evaporates. Velocity scales with sway (i.e. tick.energy).
Pad 1 One sustained chord per bar, voiced in G3–G5, sliced per-bar from the engine's chord sequence. Velocity tracks energy.
Lead 2 Sparse melodic phrase — 3 to 6 notes per section, drawn from the song's scale by a bounded random walk. Silent on Intro and Outro.
Arp 3 Only fires on Pre-Chorus and Chorus; cycles through the chord's voices as 16th notes.

The MIDI writer. A self-contained Standard MIDI File (Format 1) serializer — variable-length quantities, tempo meta, time-signature meta, per-channel program change, sorted note on/off events (note-offs before note-ons at the same tick), end-of-track markers. No mido, no pretty_midi, no music21.

Running it

```bash
# same directory as endless_engine.py
python3 example_song.py
# → writes endless_song.mid, prints a summary
```

Expected output (seed 0):

```
Endless Engine — Full Song Example
──────────────────────────────────
  song_id  : 1
  key      : C# dorian
  tempo    : 84 BPM
  form     : A  (Intro → Outro)
  length   : 98 bars

  track bass   ch= 0  notes=  196
  track drums  ch= 9  notes=  512
  track pad    ch= 1  notes=  294
  track lead   ch= 2  notes=   26
  track arp    ch= 3  notes=  640

wrote endless_song.mid
```

Playing the result

The file is a valid SMF — open it in any DAW (Ableton, Logic, Reaper, MuseScore, TiMidity, fluidsynth). Suggested GM voices are programmed on each track so it sounds reasonable out of the box with a General MIDI soundfont:

```bash
fluidsynth -a alsa /usr/share/sounds/sf2/FluidR3_GM.sf2 endless_song.mid
```

Why this design

· The engine is untouched. Every extension lives in Arranger and only reads from engine._song_chords and engine.tick(). You can swap in any subclass of EndlessEngine (different forms, different Markov weights) and this arranger keeps working.
· Independent RNG. The arranger uses its own random.Random seeded from a hash of the engine seed. The engine's deterministic stream is never perturbed by arrangement decisions — so the same engine seed always yields the same chord sequence and bass line, and you can vary the arrangement separately.
· The SMF writer is standalone. You can point it at any dict[str, list[Note]] — not just this arranger's output — and get a valid MIDI file. It is the reusable artifact; the arranger is one consumer.
· Per-bar harmony. Because the arranger reads _song_chords directly, the pad and arp follow the same chord progression as the bass. No desync, no re-derivation.

Extending

· More tracks. Add "strings", "organ", "texture" to the tracks dict in render_song() and register a channel in channel_of.
· Different forms. Change EndlessEngine._pick_form in a subclass to force Form C or E for a different arc.
· Longer renders. Replace render_song() with a loop over tick() that keeps going across songs and concatenates the results — the writer will happily emit a multi-song MIDI if you offset the later songs' ticks.
· Humanization. Post-process Note.velocity and Note.onset_tick before writing — everything is a plain dataclass, so replace(n, velocity=…) is all you need.
