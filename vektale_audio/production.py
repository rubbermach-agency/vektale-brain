"""Production floating point bus mixer. NumPy is loaded only when rendering."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import math
import wave
import json
from . import _decode, MAX_DURATION_SECONDS

@dataclass
class MixOptions:
    sample_rate: int = 24000
    channels: int = 2
    music: bool = True
    music_id: str | None = None
    mood: str | None = None
    intensity: float = 0.4
    volumes: dict = field(default_factory=lambda: {'narration': 1., 'dialogue': 1., 'sfx': .7, 'ambience': .3, 'music': .22})
    disabled_layers: tuple = ()
    duck_db: float = -14.
    peak_db: float = -1.


def _load(path, rate, channels):
    import numpy as np
    with wave.open(str(path), 'rb') as w:
        if w.getcomptype() != 'NONE' or w.getnchannels() not in (1, 2):
            raise ValueError('only mono/stereo PCM WAV supported')
        width, source_rate, source_ch = w.getsampwidth(), w.getframerate(), w.getnchannels()
        values = np.asarray(_decode(w.readframes(w.getnframes()), width), dtype=np.float64)
        values = values.reshape(-1, source_ch) / (2 ** (width * 8 - 1))
    if not len(values):
        raise ValueError(f'empty audio: {path}')
    if source_rate != rate:
        # Linear interpolation on a shared sample clock, no pitch/speed change.
        positions = np.arange(round(len(values) * rate / source_rate)) * source_rate / rate
        values = np.column_stack([np.interp(positions, np.arange(len(values)), values[:, c]) for c in range(source_ch)])
    if channels == 1 and source_ch == 2:
        values = values.mean(axis=1, keepdims=True)
    elif channels == 2 and source_ch == 1:
        values = np.repeat(values, 2, axis=1)
    return values


def _number(value, name, low=0., high=3600.):
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{name} must be finite and in [{low}, {high}]')
    return value


def render_scene_audio(scene, output, narration=None, sound_events=(), options=None):
    """Render scene + optional narration and resolved local sound events to final WAV.

    Scene audio accepts `dialogue`, `ambience`, `sound_events`, and `music_cues`
    lists. Each cue has path, time/offset, duration, gain, fades, loop and layer.
    Music cues can instead select music_id/mood/intensity. Returns measured levels,
    selected asset provenance and exact timeline. No network access during render.
    """
    import numpy as np
    from .music import select_music
    opts = options if isinstance(options, MixOptions) else MixOptions(**(options or {}))
    rate = int(_number(opts.sample_rate, 'sample_rate', 8000, 192000))
    if opts.channels not in (1, 2):
        raise ValueError('channels must be 1 or 2')
    _number(opts.peak_db, 'peak_db', -30, 0)
    _number(opts.duck_db, 'duck_db', -60, 0)
    audio = scene.get('audio', {})
    canvas = scene.get('canvas', {})
    duration = _number(canvas.get('duration', scene.get('duration', scene.get('duration_seconds', 0))), 'duration')
    rows = []
    def add(value, layer):
        if isinstance(value, (str, Path)):
            value = {'path': str(value)}
        elif hasattr(value, 'path'):
            value = dict(vars(value))
        else:
            value = dict(value)
        value.setdefault('layer', layer)
        rows.append(value)
    if narration:
        if isinstance(narration, (list, tuple)):
            for cue in narration: add(cue, 'narration')
        else: add(narration, 'narration')
    for layer, key in [('dialogue', 'dialogue'), ('ambience', 'ambience'), ('sfx', 'sound_events')]:
        for cue in audio.get(key, scene.get(key, [])): add(cue, layer)
    for cue in sound_events:
        cue_name = getattr(cue, 'name', '')
        add(cue, 'ambience' if isinstance(cue_name, str) and cue_name.startswith('ambience.') else 'sfx')
    provenance = []
    # Infer duration from voice/SFX if scene omitted it.
    for row in rows:
        clip = _load(row['path'], rate, opts.channels)
        row['_clip'] = clip
        offset = _number(row.get('time', row.get('offset', 0)), 'offset')
        length = _number(row.get('duration', len(clip) / rate), 'clip duration')
        duration = max(duration, offset + length)
    if duration <= 0: raise ValueError('scene needs a positive duration or audio')
    if duration > MAX_DURATION_SECONDS: raise ValueError('scene exceeds maximum duration')
    if opts.music and 'music' not in opts.disabled_layers:
        cues = audio.get('music_cues', scene.get('music_cues', [])) or [{'time': 0, 'duration': duration}]
        for cue in cues:
            cue = dict(cue)
            if 'path' not in cue:
                asset = select_music(cue.get('music_id', opts.music_id), cue.get('mood', opts.mood or scene.get('mood', 'calm')), cue.get('intensity', opts.intensity))
                cue['path'] = asset['path']
                provenance.append({k: v for k, v in asset.items() if k != 'path'} )
            cue.setdefault('duration', max(0, duration - cue.get('time', 0)))
            cue.setdefault('loop', True)
            cue.setdefault('fade_in', .35)
            cue.setdefault('fade_out', .6)
            add(cue, 'music')
    count = round(duration * rate)
    buses = {key: np.zeros((count, opts.channels)) for key in ('narration', 'dialogue', 'sfx', 'ambience', 'music')}
    timeline = []
    for row in rows:
        layer = row['layer']
        if layer not in buses: raise ValueError(f'unknown audio layer: {layer}')
        if layer in opts.disabled_layers: continue
        gain = _number(row.get('gain', 1), 'gain', 0, 16)
        volume = _number(opts.volumes.get(layer, 1), 'volume', 0, 4)
        clip = row.get('_clip')
        if clip is None: clip = _load(row['path'], rate, opts.channels)
        start = round(_number(row.get('time', row.get('offset', 0)), 'offset') * rate)
        length = round(_number(row.get('duration', len(clip) / rate), 'duration') * rate)
        length = min(length, max(0, count - start))
        if not row.get('loop'): length = min(length, len(clip))
        if not length: continue
        if row.get('loop'):
            # Short equal-power seam crossfade removes discontinuities at loop boundaries.
            seam = min(round(.015 * rate), len(clip) // 4)
            if seam:
                clip = clip.copy()
                ramp = np.linspace(0, 1, seam)[:, None]
                clip[:seam] = clip[-seam:] * (1-ramp) + clip[:seam] * ramp
            clip = clip[np.arange(length) % len(clip)]
        else: clip = clip[:length].copy()
        envelope = np.ones(length)
        for key, reverse in [('fade_in', False), ('fade_out', True)]:
            n = min(length, round(_number(row.get(key, .005), key) * rate))
            if n:
                ramp = np.linspace(0, 1, n)
                if reverse: envelope[-n:] *= ramp[::-1]
                else: envelope[:n] *= ramp
        buses[layer][start:start+length] += clip * (envelope * gain * volume)[:, None]
        timeline.append({'layer': layer, 'path': str(row['path']), 'time': start/rate, 'duration': length/rate, 'gain': gain * volume})
    voice = buses['narration'] + buses['dialogue']
    # Detect actual voiced windows, hold/release through phrase gaps, anticipate attack.
    block = max(1, round(.01 * rate))
    activity = np.array([np.max(np.abs(voice[i:i+block])) > .008 for i in range(0, count, block)])
    envelope = np.ones(len(activity))
    target = 10 ** (opts.duck_db / 20)
    hold = 0
    level = 1.
    for i in range(len(activity)):
        active = activity[i:min(len(activity), i+4)].any()
        if active: hold = 18
        elif hold: hold -= 1
        desired = target if active or hold else 1.
        level += (desired-level) * (.65 if desired < level else .025)
        envelope[i] = level
    duck = np.repeat(envelope, block)[:count, None]
    for layer in ('music', 'ambience', 'sfx'): buses[layer] *= duck
    mixed = sum(buses.values())
    before = float(np.max(np.abs(mixed)))
    ceiling = 10 ** (opts.peak_db / 20)
    master = min(1., ceiling / before) if before else 1.
    mixed *= master
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output), 'wb') as w:
        w.setparams((opts.channels, 2, rate, count, 'NONE', 'not compressed'))
        w.writeframes(np.rint(mixed * 32767).astype('<i2').tobytes())
    rms = float(np.sqrt(np.mean(mixed*mixed)))
    return {'path': str(output), 'duration': count/rate, 'frames': count, 'sample_rate': rate,
            'channels': opts.channels, 'peak': float(np.max(np.abs(mixed))), 'rms': rms,
            'peak_dbfs': 20*math.log10(max(1e-12, float(np.max(np.abs(mixed))))),
            'rms_dbfs': 20*math.log10(max(1e-12, rms)), 'master_gain': master,
            'clipped_sample_count': 0, 'timeline': timeline, 'music': provenance,
            'layer_rms': {k: float(np.sqrt(np.mean(v*v))) for k,v in buses.items()}}
