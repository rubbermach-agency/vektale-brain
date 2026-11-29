import tempfile
import unittest
import wave
from pathlib import Path

from vektale_audio import AudioTrack, SoundEvent, mix_events, mix_wav


def make_wav(path, samples, rate=8, width=2):
    import struct
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        if width == 2:
            wav.writeframes(struct.pack("<" + "h" * len(samples), *samples))
        elif width == 1:
            wav.writeframes(bytes(samples))


def read_samples(path):
    import struct
    with wave.open(str(path), "rb") as wav:
        data = wav.readframes(wav.getnframes())
        if wav.getsampwidth() == 2:
            return list(struct.unpack("<" + "h" * (len(data) // 2), data))
        return list(data)


class TimelineMixerTests(unittest.TestCase):
    def test_offsets_gain_and_sample_clock_duration(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            output = Path(directory) / "mixed.wav"
            make_wav(source, [800, 800, 800, 800])
            result = mix_wav([AudioTrack(source, offset=0.5, gain=0.5)], output, chunk_frames=2)
            self.assertEqual(result["frames"], 8)
            self.assertEqual(result["duration"], 1.0)
            self.assertEqual(read_samples(output), [0, 0, 0, 0, 400, 400, 400, 400])

    def test_fades_and_deterministic_repeated_mix(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            one, two = Path(directory) / "one.wav", Path(directory) / "two.wav"
            make_wav(source, [1000] * 8)
            track = AudioTrack(source, fade_in=0.5, fade_out=0.5)
            mix_wav([track], one, chunk_frames=3)
            mix_wav([track], two, chunk_frames=8)
            self.assertEqual(one.read_bytes(), two.read_bytes())
            samples = read_samples(one)
            self.assertEqual(samples[0], 0)
            self.assertEqual(samples[-1], 0)
            self.assertGreater(samples[3], samples[0])

    def test_overload_saturates_and_reports_clipped_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            output = Path(directory) / "mixed.wav"
            make_wav(source, [30000, -30000])
            result = mix_wav([AudioTrack(source), AudioTrack(source)], output)
            self.assertEqual(read_samples(output), [32767, -32768])
            self.assertEqual(result["clipped_sample_count"], 2)

    def test_sound_events_share_timeline(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "cue.wav"
            output = Path(directory) / "events.wav"
            make_wav(source, [100, 200])
            mix_events([SoundEvent(0.25, source)], output)
            self.assertEqual(read_samples(output), [0, 0, 100, 200])

    def test_rejects_mismatched_formats_and_invalid_times(self):
        with tempfile.TemporaryDirectory() as directory:
            a, b = Path(directory) / "a.wav", Path(directory) / "b.wav"
            make_wav(a, [1, 2], rate=8)
            make_wav(b, [1, 2], rate=16)
            with self.assertRaises(ValueError):
                mix_wav([AudioTrack(a), AudioTrack(b)], Path(directory) / "out.wav")
            with self.assertRaises(ValueError):
                AudioTrack(a, gain=-1)


if __name__ == "__main__":
    unittest.main()
