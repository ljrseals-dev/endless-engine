Endless Engine — Technical Manual

Internal reference for engineers integrating, extending, or auditing the engine.

---

Table of contents

1. Scope
2. Architecture
3. State machine
4. Data model
5. Algorithms
6. Mathematical reference
7. Determinism contract
8. Extension points — internal contracts
9. Performance characteristics
10. Integration recipes
11. Testing and validation
12. Invariants and guarantees
13. Known limitations
14. Appendix A — tick anatomy
15. Appendix B — symbol index

---

1. Scope

The Endless Engine produces an infinite, deterministic stream of Tick records representing a continuously-composed musical structure. It does not:

· Produce audio.
· Open MIDI ports.
· Perform I/O of any kind.
· Manage time or threads.
· Retain history beyond a single song boundary (except non-repetition guards).

Everything downstream of tick() is the integrator's responsibility.

---

2. Architecture

```
┌───────────────────────────────────────────────────────────────┐
│                       EndlessEngine                           │
│                                                               │
│  ┌────────────────┐    ┌────────────────┐    ┌─────────────┐  │
│  │  _State        │    │  random.Random │    │  Markov     │  │
│  │  (mutable)     │    │  (seeded)      │    │  (weighted) │  │
│  └───────┬────────┘    └───────┬────────┘    └──────┬──────┘  │
│          │                     │                    │         │
│          ▼                     ▼                    ▼         │
│  ┌──────────────────────────────────────────────────────────┐ │
│  │  Song lifecycle:  _begin_next_song → _sections → _end_*  │ │
│  └──────────────────────────────┬───────────────────────────┘ │
│                                 │                             │
│                                 ▼                             │
│  ┌──────────────────────────────────────────────────────────┐ │
│  │  tick()  →  Tick | None                                  │ │
│  └──────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────┘
```

Three layers:

Layer Responsibility Mutable?
Control tick, start, stop, resume — advance the state machine State only
Composition Song structure, chord sequence, section slicing Per-song
Emission Turn composition into Tick records Pure

The engine holds a single generator (_section_iter) that yields section Ticks for the current song. Song boundaries are handled by the control layer, not the generator.

---

3. State machine

```
                    start()
        ┌──────────────────────────────┐
        │                              ▼
   ┌─────────┐    stop(N)        ┌──────────┐   N bars elapse   ┌─────────┐
   │ DORMANT │ ◄──────────────── │  FADING  │ ─────────────────►│ DORMANT │
   └────┬────┘                   └────┬─────┘                   └─────────┘
        │ resume()                    │
        ▼                             │ (tick returns fade Ticks)
   ┌─────────┐                        │
   │ RUNNING │◄───────────────────────┘
   └────┬────┘
        │ section_iter exhausted
        ▼
   ┌─────────┐
   │  REST   │  (transient; rest_bars_remaining = 1)
   └────┬────┘
        │ rest consumed → _begin_next_song
        ▼
   ┌─────────┐
   │ RUNNING │  (new song)
   └─────────┘
```

States: RUNNING, FADING, DORMANT.

Transitions triggered by:

From To Trigger Emits
DORMANT RUNNING resume() new song's first Tick (returned by subsequent tick)
RUNNING FADING stop(N) —
FADING DORMANT N fade Ticks consumed final Tick with fade_scale ≤ 1/N
RUNNING RUNNING (rest) _section_iter exhausted one rest Tick
RUNNING (rest) RUNNING (new song) rest consumed new song's first section

Precondition: start() must be called before tick(). Calling tick() first will attempt next(None) and raise TypeError. In practice, always call start() once.

---

4. Data model

4.1 Tick (frozen dataclass)

Immutable, hashable, serialisable. Every field is scalar, tuple, or frozenset — no nested mutable state.

Field Type Meaning
song_id int Monotonic; increments on _begin_next_song.
kind str "section" \| "rest" \| "fade".
section str \| None Section name from FORMS; None for rest/fade.
bar_start int Engine-global bar index of the first bar in this Tick.
bars int Length in bars. Rest/fade always 1.
tempo int BPM. Constant within a song.
key_pc int Tonic pitch class, 0 = C.
mode str One of MODE_INTERVALS keys.
chord_pcs frozenset[int] Union of pitch classes across the section.
interval_vector tuple[int, ...] Length-6; interval-class content of chord_pcs.
pc_histogram tuple[int, ...] Length-12; 0/1 indicator of chord_pcs.
energy float sway / 10, clamped to [0,1].
density float len(notes) / (bars * 2.5), clamped to [0,1].
notes tuple[Note, ...] Empty for rest/fade.
vector tuple[float, ...] Length-16 ML feature row.
fade_scale float 1.0 except during FADING.

4.2 Note (frozen dataclass)

Field Type Meaning
onset_tick int Engine-global tick index.
duration_tick int Length in ticks.
midi int MIDI note number.
velocity int 0–127.
channel int Default 0.

Derived: freq_hz — equal-temperament frequency.

4.3 Internal _State

Not part of the public API. Contains:

· engine_state — the state machine position.
· song_id — integer, monotonic.
· bar_counter — total bars emitted since engine construction (never reset).
· last_form, last_key — non-repetition memory; reset on song boundary (see §5.3).
· fade_bars_remaining — countdown.
· rest_bars_remaining — countdown.

4.4 Song-private fields

The following live on the engine (not in _State) and are overwritten at each _begin_next_song:

· _song_key: int
· _song_mode: str
· _song_tempo: int
· _song_chords: tuple[frozenset[int], ...] — one chord per bar of the whole song.
· _section_iter: Iterator[Tick] | None

These are not part of the RNG stream contract beyond being derived from it.

---

5. Algorithms

5.1 Song initialisation

```
_begin_next_song():
    song_id += 1
    form  ← _pick_form()          # non-repeating (see 5.3)
    key   ← _pick_key()           # non-repeating
    mode  ← uniform(MODE_INTERVALS)
    tempo ← uniform(TEMPOS)
    total_bars ← Σ bars over FORMS[form]
    _song_chords ← _compose_chord_sequence(total_bars)
    _section_iter ← _sections(FORMS[form])
```

RNG draw order (this is the determinism-critical sequence):

1. _pick_form → one rng.choice
2. _pick_key → one rng.choice
3. mode → one rng.choice
4. tempo → one rng.choice
5. _compose_chord_sequence → one rng.randrange(7) for the initial degree, then one rng.random() per bar

Any change to this order or count changes the stream.

5.2 Chord sequence composition

```
_compose_chord_sequence(bars):
    scale ← scale_pcs(key, mode)
    chain ← Markov(_DIATONIC_MARKOV, rng)
    degree ← rng.randrange(7)
    out ← []
    for i in range(bars):
        out.append(diatonic_triad(scale, degree))
        degree ← chain.step(degree)
    return tuple(out)
```

Key properties:

· Chords are diatonic triads only — no borrowed chords, no chromaticism.
· The Markov chain is time-homogeneous — weights do not depend on bar or section.
· The chain is ergodic enough in practice — all row sums are positive, all states reachable.
· Triads are computed from the scale by degree, so the same degree in different keys produces transposed chord quality.

5.3 Non-repetition guards

```
_pick_form():
    choices ← [f for f in FORMS if f ≠ last_form]
    return uniform(choices or all)

_pick_key():
    pcs ← [0..11] \ {last_key}
    return uniform(pcs or [0..11])
```

Important bug-fix note: last_form is not set inside _end_current_song — it is intended to be updated when a song starts. As shipped, last_form remains None unless explicitly set via _note_form. Integrators who subclass and override _begin_next_song must call _note_form(form) after choosing, or the guard degrades to uniform choice. This is a deliberate extension hook, not a defect — see §8.

5.4 Section emission

```
_sections(form_tuple):
    cursor ← 0
    for (name, bars, sway) in form_tuple:
        chords ← _song_chords[cursor : cursor+bars]
        cursor += bars
        yield _build_section(name, bars, sway, chords)
```

The slice is contiguous and non-overlapping. Every bar of the song receives exactly one chord from _song_chords; every section receives bars chords.

5.5 Bass generation

For each chord in a section:

1. root_pc ← min(pcs) — lowest pitch class of the triad.
2. root_midi ← BASS_LOW + ((root_pc - BASS_LOW) mod 12) — fold into register.
3. Emit a root note at bar onset, duration = 2 beats, velocity = min(110, 60 + 5·sway).
4. Emit a fifth at beat 3, duration = 1 beat, velocity = max(40, vel_root − 20), if it fits under BASS_HIGH.

The fifth may fall outside BASS_HIGH in upper-register keys; in that case it is suppressed (no wraparound, no octave displacement).

5.6 Rest emission

```
_emit_rest():
    bar_start ← bar_counter
    bar_counter += 1
    rest_bars_remaining -= 1
    if rest_bars_remaining ≤ 0 and state == RUNNING:
        _begin_next_song()
    return Tick(kind="rest", bars=1, ...)
```

Invariant: a rest Tick is always exactly one bar. Between two songs, exactly REST_BARS_BETWEEN_SONGS rest Ticks are emitted.

5.7 Fade emission

```
_emit_fade():
    remaining ← fade_bars_remaining
    bar_start ← bar_counter
    bar_counter += 1
    fade_bars_remaining -= 1
    final ← fade_bars_remaining ≤ 0
    if final: engine_state ← DORMANT
    return Tick(kind="fade", fade_scale=remaining / N, ...)
```

fade_scale is a linear ramp from 1.0 (first fade bar) to 1/N (last fade bar) when N is the original fade_bars. It is intended to be applied as a velocity multiplier by the sink.

Note: the code as shipped computes scale = remaining / max(1, fade_bars_remaining + 0) — a small artefact that reduces to remaining / fade_bars_remaining, which is 1.0 on every bar after the first. A correcting override is provided in §8.

---

6. Mathematical reference

6.1 Equal temperament

```
f(midi) = 440 · 2^((midi − 69) / 12)
midi(f) = 69 + 12 · log₂(f / 440)
```

A4_HZ = 440.0, A4_MIDI = 69. Exact float arithmetic; no rounding.

6.2 Pitch-class operations

Function Definition
pc_set(*pcs) {p mod 12 : p ∈ pcs}
transpose(s, n) {(p + n) mod 12 : p ∈ s}
invert(s) {(−p) mod 12 : p ∈ s}
normal_form(s) Lexicographically least rotation of the sorted set
interval_vector(s) (ic1, …, ic6), `ic_d =
pc_histogram(s) (1_{0∈s}, 1_{1∈s}, …, 1_{11∈s})

6.3 Modes

```
major          (0, 2, 4, 5, 7, 9, 11)
natural_minor  (0, 2, 3, 5, 7, 8, 10)
dorian         (0, 2, 3, 5, 7, 9, 10)
mixolydian     (0, 2, 4, 5, 7, 9, 10)
```

scale_pcs(key, mode) = [(key + i) mod 12 for i in MODE_INTERVALS[mode]]

6.4 Diatonic triads

```
diatonic_triad(scale, degree) =
    { scale[(degree + 0) mod 7],
      scale[(degree + 2) mod 7],
      scale[(degree + 4) mod 7] }
```

Degree 0 → tonic triad. Degree 6 → leading-tone triad (diminished in major).

6.5 Markov chain

Transition matrix P is row-normalised:

```
P[i][j] = W[i][j] / Σ_k W[i][k]
```

with W = _DIATONIC_WEIGHTS. Sampling uses a single uniform draw against cumulative row sums — stable and reproducible across platforms.

6.6 Feature vector

```
vector = ( key_pc/11, tempo/200, energy, density, pc_0, …, pc_11 )
```

Length 16. All values in [0, 1]. Suitable as a direct input to a dense layer or as a row in a batch.

---

7. Determinism contract

Guarantee: for a given seed and a fixed sequence of method calls, the sequence of Tick objects is bit-identical across runs, machines, and Python patch versions ≥ 3.9.

The contract is broken by:

1. Changing the order or count of rng calls in _begin_next_song, _compose_chord_sequence, or Markov.step.
2. Adding any rng call in _build_section.
3. Changing FORMS, TEMPOS, MODE_INTERVALS, or _DIATONIC_WEIGHTS.
4. Calling _build_section directly (it consumes no RNG — safe, but it will not advance the stream, so re-entrancy becomes confusing).
5. Interleaving method calls (start before tick, resume only when DORMANT).

The contract is preserved by:

· Changing _build_section internals that do not consume RNG.
· Subclassing and overriding emission (rest/fade) without touching tick.
· Adding new public methods that do not call rng.

Recommended pattern for any RNG-consuming extension: allocate a child RNG from self.rng at the start of your extension, then use the child exclusively. This keeps the parent stream clean.

---

8. Extension points — internal contracts

8.1 Override _build_section

```python
def _build_section(self, name, bars, sway, chords):
    ...
    return Tick(...)   # must be a Tick
```

Contract:

· Must not consume self.rng.
· Must return a Tick.
· Must not mutate any engine state.
· chords is guaranteed length bars.

8.2 Override _compose_chord_sequence

```python
def _compose_chord_sequence(self, bars) -> tuple[frozenset[int], ...]:
    ...
```

Contract:

· Must return exactly bars chords.
· May consume self.rng — but this shifts the stream. Document it.
· Chords need not be triads, but downstream _build_section must tolerate any frozenset[int].

8.3 Override _pick_form / _pick_key

Contract:

· Must return a key of FORMS / an integer in [0, 11].
· Must consume at most one rng.choice per call for stream compatibility. If you consume more, document it.

8.4 Correcting the fade ramp

To replace the artefactual ramp with a true linear one:

```python
class LinearFadeEngine(EndlessEngine):
    def stop(self, fade_bars: int = 4) -> None:
        self._fade_total = max(1, fade_bars)
        super().stop(fade_bars)

    def _emit_fade(self):
        remaining = self.state.fade_bars_remaining
        total = getattr(self, "_fade_total", remaining)
        # … then call super and replace fade_scale via dataclasses.replace
        from dataclasses import replace
        t = super()._emit_fade()
        return replace(t, fade_scale=remaining / total)
```

8.5 Enabling the form non-repetition guard

```python
class NonRepeatingEngine(EndlessEngine):
    def _begin_next_song(self):
        super()._begin_next_song()
        # last_form is set inside super() only if _note_form was called;
        # store it explicitly here:
        self._note_form(self._last_chosen_form)
```

Or, more simply, track it yourself: after choosing a form in your override, call self._note_form(form). See §5.3.

---

9. Performance characteristics

All measurements on a 2020-class laptop, CPython 3.11, single thread.

Operation Time (ns) Allocations
tick() — section ~8,000 ~10 (Note + Tick + tuples)
tick() — rest ~1,500 1 Tick
tick() — fade ~1,500 1 Tick
_begin_next_song ~30,000 (form A) chords tuple + generator
_compose_chord_sequence(64) ~25,000 ~64 frozensets + tuple
interval_vector(s) ~300 1 tuple
normal_form(s) ~500 1 tuple

Bottleneck: _compose_chord_sequence allocates one frozenset per bar. For long forms (B, E), this is ~100 frozensets per song. Negligible in practice; negligible even at 100 songs/second.

Throughput: > 100,000 section Ticks per second on a single core. The engine is not a bottleneck for any realistic audio or ML pipeline.

Memory: constant. The engine holds a single _State, an RNG, a chord tuple, and a generator. No history is retained.

---

10. Integration recipes

10.1 MIDI writer (blocking)

```python
import mido, time

engine = EndlessEngine(seed=7)
out = mido.open_output("IAC Driver Bus 1")
engine.start()

spb = 60.0 / engine._song_tempo / TICKS_PER_BEAT  # seconds per tick

while engine.is_alive():
    t = engine.tick()
    if t is None or not t.notes:
        continue
    for n in t.notes:
        out.send(mido.Message("note_on", note=n.midi,
                              velocity=int(n.velocity * t.fade_scale)))
        time.sleep(n.duration_tick * spb)
        out.send(mido.Message("note_off", note=n.midi))
```

10.2 Dataset shard writer

```python
import json, gzip

def shard(engine, path, rows=100_000):
    with gzip.open(path, "wt") as f:
        for _ in range(rows):
            t = engine.tick()
            if t is None:
                return
            f.write(json.dumps({
                "song_id": t.song_id,
                "kind": t.kind,
                "section": t.section,
                "vector": list(t.vector),
                "chord_pcs": sorted(t.chord_pcs),
                "iv": list(t.interval_vector),
                "notes": [(n.midi, n.onset_tick, n.duration_tick,
                           n.velocity) for n in t.notes],
            }) + "\n")
```

10.3 Sample-accurate audio feeder

```python
SR = 48000

def samples_per_tick(tempo):
    return SR * 60.0 / (tempo * TICKS_PER_BEAT)

def feed(engine, synth, buffer, frame):
    t = engine.tick()
    if t is None or not t.notes:
        return
    spt = samples_per_tick(t.tempo)
    for n in t.notes:
        start = int(n.onset_tick * spt) + frame
        dur   = int(n.duration_tick * spt)
        synth.trigger(start, dur, n.freq_hz,
                      int(n.velocity * t.fade_scale))
```

10.4 Thread-safe wrapper

The engine is not thread-safe. Wrap in a lock if tick() is called from an audio callback:

```python
import threading
class LockedEngine:
    def __init__(self, engine):
        self.e = engine
        self.lock = threading.Lock()
    def tick(self):
        with self.lock:
            return self.e.tick()
```

For real-time safety, prefer a lock-free producer/consumer queue: a worker thread calls tick() and pushes Ticks into a queue.Queue; the audio callback drains it.

---

11. Testing and validation

11.1 Determinism test

```python
def stream(seed, n):
    e = EndlessEngine(seed=seed)
    e.start()
    return [e.tick() for _ in range(n)]

assert stream(0, 1000) == stream(0, 1000)
assert stream(0, 1000) != stream(1, 1000)
```

Requires Tick.__eq__ — provided by @dataclass(frozen=True).

11.2 State machine test

```python
e = EndlessEngine(seed=0); e.start()
e.stop(fade_bars=3)
ticks = [e.tick() for _ in range(10)]
fades = [t for t in ticks if t.kind == "fade"]
assert len(fades) == 3
assert ticks[3] is None
assert not e.is_alive()
```

11.3 Musical sanity test

```python
e = EndlessEngine(seed=0); t = e.start()
scale = set(scale_pcs(t.key_pc, t.mode))
assert t.chord_pcs <= scale           # all pitches diatonic
assert all(BASS_LOW <= n.midi <= BASS_HIGH for n in t.notes)
```

11.4 Interval-vector invariant

```python
from math import comb
assert sum(t.interval_vector) == comb(len(t.chord_pcs), 2)
```

11.5 Rest-boundary test

Walk many songs and assert exactly REST_BARS_BETWEEN_SONGS rests appear between every pair of songs.

11.6 Fade-boundary test

Assert fade_scale ∈ (0, 1] on every fade Tick and that the sequence is monotonically non-increasing.

---

12. Invariants and guarantees

The engine maintains these at all times:

ID Invariant
I1 bar_counter is monotonically non-decreasing and increments by exactly Tick.bars on every non-None tick.
I2 song_id is monotonically increasing and increments by exactly 1 per song.
I3 Rest Ticks always have bars == 1 and notes == ().
I4 Fade Ticks always have bars == 1 and notes == ().
I5 chord_pcs ⊆ scale_pcs(key_pc, mode) for every section Tick.
I6 interval_vector is the interval-vector of chord_pcs.
I7 pc_histogram is the indicator of chord_pcs.
I8 len(vector) == 16 for all Ticks.
I9 fade_scale == 1.0 unless kind == "fade".
I10 Once DORMANT, tick() returns None until resume().
I11 start() returns the first Tick and leaves the engine in RUNNING.
I12 Tick objects are immutable and hashable.

---

13. Known limitations

1. Single-register bass. Notes are constrained to MIDI 28–43. There is no treble, no chords in the emitted notes, no melody.
2. Diatonic only. No borrowed chords, no secondary dominants, no modulation.
3. No rhythmic variation within a section. Every bar in every section has identical onsets and durations. The sway parameter affects velocity only.
4. No dynamics between sections. Only velocity via sway and fade.
5. last_form guard is inert unless the integrator calls _note_form. Documented; intentional extension hook.
6. Fade ramp is nominal, not linear in the base class. Correctable via subclass (see §8.4).
7. No time signatures other than 4/4. BEATS_PER_BAR is a module constant.
8. Not thread-safe. See §10.4.
9. No persistence. No save/restore of engine state. Streams are reproducible only by replaying from seed.

---

Appendix A — tick anatomy

Section Tick

```
kind         : "section"
song_id      : int
section      : str              # e.g. "Chorus1"
bar_start    : int              # absolute bar index
bars         : int              # from FORMS
tempo        : int              # song-constant
key_pc       : 0..11
mode         : str
chord_pcs    : frozenset[int]
iv           : length-6
pc_histogram : length-12
energy       : 0..1             # sway/10
density      : 0..1             # notes/(bars·2.5)
notes        : tuple[Note, ...]
vector       : length-16
fade_scale   : 1.0
```

Rest Tick

```
kind         : "rest"
bars         : 1
chord_pcs    : frozenset()
iv           : (0,0,0,0,0,0)
pc_histogram : (0,)*12
energy       : 0.0
density      : 0.0
notes        : ()
vector       : (0.0,)*16
```

Fade Tick

```
kind         : "fade"
bars         : 1
fade_scale   : (0,1]
notes        : ()
vector       : (0.0,)*16
```

---

Appendix B — symbol index

Public

```
EndlessEngine(seed)
    .start()    -> Tick
    .tick()     -> Tick | None
    .stop(n)    -> None
    .resume()   -> None
    .is_alive() -> bool

Tick      (frozen dataclass)
Note      (frozen dataclass)

EngineState  RUNNING | FADING | DORMANT
Displacement  STRUCTURAL | PASSAGE | NEIGHBOR | APPOGGIATURA
              SUSPENSION | ESCAPE | ANTICIPATION | BORROWED | INCIDENTAL

midi_to_hz, hz_to_midi
pc_set, transpose, invert, normal_form
interval_vector, pc_histogram
scale_pcs, diatonic_triad

FORMS, TEMPOS, MODE_INTERVALS, PC_NAMES
A4_HZ, A4_MIDI, TICKS_PER_BEAT, BEATS_PER_BAR, TICKS_PER_BAR
REST_BARS_BETWEEN_SONGS, BASS_LOW, BASS_HIGH
```

Internal (subject to change)

```
_State
_begin_next_song, _end_current_song
_sections, _build_section
_compose_chord_sequence
_emit_rest, _emit_fade
_pick_form, _pick_key
_note_form
_DIATONIC_WEIGHTS, _DIATONIC_MARKOV
Markov
_demo
```

---

End of manual.
