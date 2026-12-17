Copyright © 2026 Lewis Seals and Sexyy Redd
All rights reserved.

Endless Engine

A deterministic, infinite generative music core for AI, mathematical, and scientific music-engineering.

Pure Python standard library. Zero dependencies. Zero licensing surface. One call → one self-contained event record. Forever.

---

Design principles

Principle Consequence
Determinism Given a seed, the stream is bit-identical across machines, runs, and versions.
Purity No I/O, no globals, no side effects. The engine produces records; you own the sink.
Self-contained records Every tick is a frozen dataclass of scalars, tuples, and frozensets — hashable, serialisable, tensor-ready.
Clean-room interface Any backend (MIDI, OSC, DAW, tensor pipeline, sonification bus) consumes the same Tick shape.
Mathematical grounding Pitch-class set theory, equal-temperament physics, discrete Markov harmony.
Scientific transparency Symbolic ground truth (pitch-class histograms, interval vectors) exposed alongside audio-ready note data.

---

Installation

No installation. No package. No build.

```bash
curl -O https://your.host/endless_engine.py
python3 endless_engine.py        # runs a 40-tick demo
```

Requires Python 3.9+ (uses from __future__ import annotations and PEP 585 generics in annotations).

---

Quick start

```python
from endless_engine import EndlessEngine

engine = EndlessEngine(seed=0)

# Begin the loop — returns the first section Tick.
first = engine.start()
print(first.song_id, first.key_name, first.mode, first.tempo)

# Advance the engine one section (or rest / fade bar) per call.
while engine.is_alive():
    tick = engine.tick()
    if tick is None:
        break
    # hand `tick` to your MIDI writer / audio callback / dataset sink

# Graceful stop
engine.stop(fade_bars=4)
while engine.is_alive():
    engine.tick()

# Later…
engine.resume()   # picks up a fresh song, same RNG stream
```

---

API

EndlessEngine(seed: int | None = None)

Constructs the engine. seed=None uses system entropy; any integer is reproducible.

Methods

Method Returns Notes
start() Tick Begins the endless loop, returns the first section.
tick() Tick \| None Advances one bar-group. None only when DORMANT.
stop(fade_bars=4) None Requests a graceful fade to DORMANT.
resume() None Wakes from DORMANT and continues.
is_alive() bool False only in DORMANT.

Tick — the universal output record

```python
@dataclass(frozen=True)
class Tick:
    song_id:          int
    kind:             str                    # "section" | "rest" | "fade"
    section:          str | None
    bar_start:        int
    bars:             int
    tempo:            int
    key_pc:           int                    # 0..11
    mode:             str
    chord_pcs:        frozenset[int]
    interval_vector:  tuple[int, ...]        # (ic1..ic6)
    pc_histogram:     tuple[int, ...]        # 12-dim 0/1 indicator
    energy:           float                  # 0..1
    density:          float                  # 0..1
    notes:            tuple[Note, ...]
    vector:           tuple[float, ...]      # fixed-length ML feature
    fade_scale:       float = 1.0
```

Derived properties: key_name, duration_ticks.

Note

```python
@dataclass(frozen=True)
class Note:
    onset_tick:    int
    duration_tick: int
    midi:          int
    velocity:      int
    channel:       int = 0

    @property
    def freq_hz(self) -> float: ...
```

---

Mathematical foundations

Equal temperament

```
f(midi) = 440 · 2^((midi − 69) / 12)
```

Pitch-class set theory

· pc_set(*pcs) — construct a frozenset of pitch classes
· transpose(s, n) — Tₙ operator
· invert(s) — inversion operator
· normal_form(s) — Allen Forte normal form
· interval_vector(s) — interval-class content (ic1..ic6)
· pc_histogram(s) — 12-dimensional indicator vector

Modes

```
major          (0, 2, 4, 5, 7, 9, 11)
natural_minor  (0, 2, 3, 5, 7, 8, 10)
dorian         (0, 2, 3, 5, 7, 9, 10)
mixolydian     (0, 2, 4, 5, 7, 9, 10)
```

Markov harmony

Diatonic functional harmony is modelled as a discrete Markov chain over the seven scale degrees (I … vii). Transition weights are stored as _DIATONIC_WEIGHTS and row-normalised at import into _DIATONIC_MARKOV. Each song's chord sequence is generated once, then sliced per section — no re-rolling mid-piece.

---

Music generation model

Layer Responsibility
Forms Six built-in song architectures (A–F), each a tuple of (name, bars, sway). sway ∈ [0,10] drives energy and velocity.
Keys / modes / tempo Chosen per song, with non-repetition guards on form and key.
Harmony Markov walk over diatonic triads in the song's scale.
Bass Root + fifth per bar, register constrained to MIDI 28–43 (E1–G2).
Rest bars Exactly one bar of silence between songs.
Fade Linear velocity ramp over fade_bars, then DORMANT.

Every Tick also carries a fixed-length numeric vector suitable as an ML feature row:

```
[key_pc/11, tempo/200, energy, density, pc0..pc11]   →  16 floats
```

---

Integration patterns

MIDI output

```python
import mido

engine = EndlessEngine(seed=1)
out = mido.open_output("IAC Driver Bus 1")
engine.start()

while engine.is_alive():
    tick = engine.tick()
    if tick is None or not tick.notes:
        continue
    for n in tick.notes:
        out.send(mido.Message("note_on",  note=n.midi,
                              velocity=n.velocity, channel=n.channel))
        # schedule note_off via your own clock / thread
```

ML / tensor pipeline

```python
import numpy as np

def stream(engine, batch=64):
    buf = []
    for tick in iter(engine.tick, None):
        buf.append(tick.vector)
        if len(buf) == batch:
            yield np.asarray(buf, dtype=np.float32)
            buf.clear()
```

Audio callback (sample-accurate)

The engine emits ticks; convert Note records to sample offsets using tempo:

```
samples_per_tick = (60 / tempo) * sample_rate / TICKS_PER_BEAT
```

TICKS_PER_BEAT = 480, so one bar is 1920 ticks at 4/4.

Scientific sonification

Feed pc_histogram and interval_vector directly into your analysis pipeline — they are the symbolic ground truth for whatever audio the Note stream produces.

---

Determinism guarantees

· Same seed ⇒ identical infinite stream.
· random.Random is used throughout — never the global RNG.
· No floating-point ordering hazards in the control path (probabilistic choices use a single uniform draw against cumulative weights).
· Frozen dataclasses mean downstream mutation cannot corrupt engine state.

---

Public symbols

```
Constants    A4_HZ, A4_MIDI, TICKS_PER_BEAT, BEATS_PER_BAR,
             TICKS_PER_BAR, PC_NAMES, MODE_INTERVALS,
             TEMPOS, REST_BARS_BETWEEN_SONGS,
             BASS_LOW, BASS_HIGH, FORMS

Functions    midi_to_hz, hz_to_midi,
             pc_set, transpose, invert, normal_form,
             interval_vector, pc_histogram,
             scale_pcs, diatonic_triad

Classes      EndlessEngine, Markov, Tick, Note,
             EngineState, Displacement

Records      _DIATONIC_WEIGHTS, _DIATONIC_MARKOV
```

Anything prefixed with _ is internal.

---

Extension points

Override these in a subclass — no other wiring required:

Hook Purpose
_build_section(name, bars, sway, chords) Replace the bass generator.
_compose_chord_sequence(bars) Replace the Markov harmony.
_pick_form / _pick_key Replace the non-repetition policy.
_emit_fade / _emit_rest Replace fade and silence behaviour.

FORMS, TEMPOS, and MODE_INTERVALS are module-level dicts — extend them in place to add architectures, tempos, or modes.

---

License

Public domain / CC0. Use it, fork it, ship it, no attribution required.
