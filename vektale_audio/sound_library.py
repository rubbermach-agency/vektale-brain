"""Offline, deterministic Foley sketches and explicit Scene IR event selection.

These are original procedural *approximations*, not field recordings or Kenney
assets. No network access occurs at import, selection, or rendering time.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import struct
import tempfile
import wave
from typing import Mapping

from . import SoundEvent

ROOT = Path(__file__).resolve().parents[1] / 'assets' / 'audio' / 'sfx'
RECORDED_ROOT = Path(__file__).resolve().parents[1] / 'assets' / 'audio' / 'recorded'
MAX_EVENTS = 96
MAX_DURATION = 12.0
VERSION = 1


def _recorded_asset(effect_id: str) -> Path | None:
    """Return a SHA-256 verified licensed recorded WAV for effect_id if available."""
    manifest_path = RECORDED_ROOT / 'manifest.json'
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        entry = manifest.get('items', {}).get(effect_id)
        if not isinstance(entry, dict) or not entry.get('file') or not entry.get('sha256'):
            return None
        candidate = (RECORDED_ROOT / entry['file']).resolve()
        if candidate.parent != RECORDED_ROOT.resolve() or not candidate.is_file() or candidate.is_symlink():
            return None
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != entry['sha256']:
            return None
        return candidate
    except (OSError, ValueError, KeyError, TypeError):
        return None


@dataclass(frozen=True)
class Effect:
    id: str
    category: str
    duration: float
    recipe: str
    frequency: float
    texture: float
    tags: tuple[str, ...]
    intended_usage: str
    source: str = 'Original procedural synthesis in vektale_audio/sound_library.py'
    license: str = 'project-license-unassigned'
    origin: str = 'procedural-original'


def _build_catalog():
    result = {}
    def add(category, names, recipe, duration, frequency, texture, usage):
        for i, name in enumerate(names.split()):
            ident = category + '.' + name
            result[ident] = Effect(ident, category, duration * (1 + i * .07), recipe,
                                  frequency * (1 + i * .23), min(.95, texture + i * .025),
                                  (category, name), usage)
    add('footstep', 'concrete wood gravel grass sand snow metal tile mud puddle', 'contact', .18, 85, .35, 'One grounded foot contact, never a free-running step loop')
    add('movement', 'cloth rustle jump land slide crawl', 'friction', .35, 160, .65, 'Explicit body or cloth movement')
    add('water', 'drop splash pour stream bubbles wave', 'water', .8, 440, .55, 'Visible water action or actual world water')
    add('weather', 'rain wind thunder', 'weather', 3, 48, .85, 'Actual world weather only, not educational mention')
    add('animal', 'bird cricket frog dog cat owl bee', 'animal', .65, 620, .15, 'Stylized animal cue, not a realistic field recording')
    add('door', 'open close creak latch slam sliding', 'door', .65, 90, .35, 'Door movement or latch contact')
    add('furniture', 'chair drawer cabinet table', 'friction', .5, 125, .5, 'Furniture motion or contact')
    add('mechanic', 'gear ratchet lever switch spring clock', 'mechanic', .45, 220, .25, 'Visible mechanical action')
    add('vehicle', 'engine brake horn bicycle train', 'engine', 1.2, 65, .25, 'Stylized vehicle sound at explicit cue')
    add('tech', 'beep confirm error scan power spark', 'digital', .35, 520, .05, 'Explicit device operation')
    add('impact', 'wood metal glass stone soft crash bounce', 'impact', .4, 140, .4, 'Collision or object contact')
    add('whoosh', 'short long sweep', 'whoosh', .45, 350, .85, 'Actual fast motion, not arbitrary visual appearance')
    add('transition', 'rise fall shimmer', 'digital', .8, 760, .1, 'Explicit requested editorial transition')
    add('ambience', 'room forest seaside river city machine', 'ambience', 4, 75, .7, 'Actual scene location ambience, quiet background layer')
    result['ambience.wind'] = Effect('ambience.wind', 'ambience', 8, 'weather', 58, .82,
                                     ('ambience', 'wind'),
                                     'Outdoor wind ambience when the scene setting supports it')
    return result


EFFECTS = _build_catalog()


def catalog() -> list[dict]:
    """Return honest metadata without generating samples or counting variants."""
    return [asdict(effect) for effect in EFFECTS.values()]


class SoundLibrary:
    def __init__(self, cache_dir=None, sample_rate=24000):
        if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or not 8000 <= sample_rate <= 48000:
            raise ValueError('sample_rate must be an integer between 8000 and 48000')
        self.sample_rate = sample_rate
        self.cache_dir = Path(cache_dir) if cache_dir is not None else Path(tempfile.gettempdir()) / 'vektale-sfx-v1'

    def catalog(self):
        return catalog()

    def render(self, effect_id: str, *, duration: float | None = None) -> Path:
        """Return verified licensed recorded WAV if available, else deterministic procedural PCM16 WAV."""
        effect = EFFECTS[effect_id]
        if duration is None and self.sample_rate == 24000:
            recorded = _recorded_asset(effect_id)
            if recorded is not None:
                return recorded
        length = effect.duration if duration is None else float(duration)
        if not math.isfinite(length) or not 0.02 <= length <= MAX_DURATION:
            raise ValueError('duration must be finite and between .02 and 12 seconds')
        key = hashlib.sha256(json.dumps([asdict(effect), self.sample_rate, length, VERSION], sort_keys=True).encode()).hexdigest()[:24]
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_dir / (effect_id + '-' + key + '.wav')
        count = round(length * self.sample_rate)
        if path.exists():
            try:
                with wave.open(str(path), 'rb') as reader:
                    if (reader.getframerate(), reader.getnframes(), reader.getsampwidth(), reader.getnchannels()) == (self.sample_rate, count, 2, 1):
                        return path
            except (wave.Error, EOFError):
                pass
        rng = random.Random(key)
        pcm = bytearray()
        low = 0.0
        for i in range(count):
            t = i / self.sample_rate
            u = i / max(1, count - 1)
            noise = rng.uniform(-1, 1)
            low = .94 * low + .06 * noise
            f = effect.frequency
            tone = math.sin(2 * math.pi * f * t)
            env = min(1, t / .003) * min(1, (length - t) / .015)
            recipe = effect.recipe
            if recipe in ('contact', 'impact'):
                value = (tone * (1 - effect.texture) + noise * effect.texture) * math.exp(-u * (15 if recipe == 'contact' else 8))
                value += .2 * math.sin(2 * math.pi * f * 2.73 * t) * math.exp(-u * 12)
            elif recipe in ('friction', 'whoosh'):
                value = (noise - low) * math.sin(math.pi * u) ** (2 if recipe == 'whoosh' else .7)
            elif recipe == 'water':
                value = .55 * low + .25 * math.sin(2 * math.pi * (f * t + 45 * t * t)) * max(0, math.sin(t * 25)) ** 8
            elif recipe == 'weather':
                value = low * 2 if effect.id.endswith('thunder') else noise * .25 + low
                if effect.id.endswith('thunder'):
                    value *= math.exp(-u * 3)
                else:
                    value *= .65 + .25 * math.sin(t * 2)
            elif recipe == 'animal':
                pulses = max(0, math.sin(t * (18 + f / 100))) ** 3
                value = math.sin(2 * math.pi * (f * t + 80 * math.sin(t * 11) / 11)) * pulses * .6 + noise * effect.texture * .1
            elif recipe == 'door':
                value = .35 * math.sin(2 * math.pi * (f * t + 25 * t * t)) * math.sin(t * 31) + noise * .16
                value *= math.sin(math.pi * u)
                value += noise * .6 * math.exp(-abs(u - .88) * 90)
            elif recipe == 'mechanic':
                value = (tone * .3 + noise * .5) * math.exp(-((t * 12) % 1) * 12)
            elif recipe == 'engine':
                value = .4 * tone + .15 * math.sin(2 * math.pi * f * 2 * t) + low * .8
                value *= .8 + .2 * math.sin(t * 23)
            elif recipe == 'digital':
                value = math.sin(2 * math.pi * (f * t + f * .3 * t * t)) * .55 * (1 if int(t * 12) % 2 == 0 else .1)
            else:
                value = low * .8 + noise * .04 + tone * .025
            value *= env * .55
            pcm.extend(struct.pack('<h', round(max(-.95, min(.95, value)) * 32767)))
        with tempfile.NamedTemporaryFile(dir=self.cache_dir, suffix='.wav', delete=False) as tmp:
            temp = Path(tmp.name)
        try:
            with wave.open(str(temp), 'wb') as writer:
                writer.setparams((1, 2, self.sample_rate, 0, 'NONE', 'not compressed'))
                writer.writeframes(pcm)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        return path

    def select_events(self, scene: Mapping) -> list[SoundEvent]:
        """Consume explicit IR cues, never infer audio from narration keywords.

        Sources: audio_events, metadata.audio_events, characters[].actions[].events,
        and metadata.world.ambience. Cues use time, kind, material, effect,
        duration, gain. Unknown cues are ignored. Invalid times are rejected.
        """
        metadata = scene.get('metadata', {})
        duration = scene.get('canvas', {}).get('duration', 3600)
        if not isinstance(duration, (int, float)) or not math.isfinite(duration) or not 0 <= duration <= 3600:
            raise ValueError('invalid scene duration')
        cues = []
        for parent in (scene, metadata):
            cues.extend(parent.get('audio_events', []))
        for character in metadata.get('characters', []):
            for action in character.get('actions', []):
                cues.extend(action.get('events', []))
        world = metadata.get('world', scene.get('world', {}))
        cues.extend(world.get('audio_events', []))
        cues.extend(world.get('ambience', []))
        if len(cues) > 4096:
            raise ValueError('too many scene sound cues')
        events, seen = [], set()
        for cue in cues:
            if not isinstance(cue, Mapping):
                continue
            time = cue.get('time', cue.get('start', 0))
            if not isinstance(time, (int, float)) or not math.isfinite(time) or time < 0:
                raise ValueError('sound cue time must be finite and nonnegative')
            if time >= duration:
                continue
            kind = cue.get('kind', '')
            effect = cue.get('effect')
            if effect is None:
                if kind in ('footstep', 'contact'):
                    effect = 'footstep.' + cue.get('material', 'concrete')
                elif kind == 'collision':
                    effect = 'impact.' + cue.get('material', 'soft')
                elif kind == 'door':
                    effect = 'door.' + cue.get('action', 'open')
                elif kind in ('movement', 'weather', 'animal', 'water', 'ambience', 'tech', 'vehicle'):
                    effect = kind + '.' + cue.get('action', cue.get('name', ''))
            if effect not in EFFECTS:
                continue
            gain = cue.get('gain', .18 if EFFECTS[effect].category == 'ambience' else .55)
            if not isinstance(gain, (int, float)) or not math.isfinite(gain) or not 0 <= gain <= 2:
                raise ValueError('sound gain must be finite and between 0 and 2')
            signature = (round(time, 6), effect, cue.get('character'), cue.get('foot'))
            if signature in seen:
                continue
            seen.add(signature)
            length = min(float(cue.get('duration', EFFECTS[effect].duration)), duration - time, MAX_DURATION)
            if length < .02:
                continue
            events.append(SoundEvent(time, self.render(effect, duration=length), gain, effect))
            if len(events) >= MAX_EVENTS:
                break
        return sorted(events, key=lambda event: event.time)


def select_events(scene: Mapping, *, cache_dir=None, sample_rate=24000):
    return SoundLibrary(cache_dir, sample_rate).select_events(scene)
