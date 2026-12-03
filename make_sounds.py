"""Generate original, copyright-free WAV audio for DesktopCat:  python make_sounds.py"""
from pathlib import Path
import wave

import numpy as np

from brain import SPIN_PAUSE, SPIN_TIME

SR = 44100
ROOT = Path(__file__).resolve().parent
SOUNDS = ROOT / "sounds"
OUT = SOUNDS / "spin.wav"
HUH_OUT = SOUNDS / "huh.wav"

# Bright, toy-robot / chipmunk vowel formants: (F1, B1, F2, B2, F3, B3) in Hz
VOWELS = {
    "oo": (420, 95, 1020, 150, 2650, 280),
    "ih": (460, 95, 2250, 210, 3100, 290),
    "ee": (360, 90, 2650, 230, 3450, 310),
    "ah": (880, 130, 1380, 175, 2900, 290),
    "oh": (610, 110, 1000, 155, 2750, 280),
}


def midi_to_hz(note):
    return 440.0 * (2.0 ** ((note - 69.0) / 12.0))


def vocal_chop(n_samples, f0_hz, vowel, next_hz=None):
    """Crisp, dry, formant-shaped robotic vocal syllable."""
    t = np.arange(n_samples, dtype=np.float64) / SR
    dur = n_samples / SR

    # Fast snappy pitch attack (and tiny tail bend if sliding into next note)
    pitch = f0_hz * (1.0 - 0.09 * np.exp(-t / 0.006))
    if next_hz is not None and dur > 0.025:
        glide = np.clip((t - (dur - 0.014)) / 0.014, 0.0, 1.0)
        pitch = pitch * (1.0 - 0.25 * glide) + next_hz * (0.25 * glide)
    phase = 2 * np.pi * np.cumsum(pitch) / SR

    f1, b1, f2, b2, f3, b3 = VOWELS[vowel]
    sig = np.zeros(n_samples, dtype=np.float64)
    max_k = min(32, int(15500.0 / max(100.0, f0_hz)))
    for k in range(1, max_k + 1):
        fk = k * f0_hz
        w1 = np.exp(-0.5 * ((fk - f1) / b1) ** 2)
        w2 = 0.80 * np.exp(-0.5 * ((fk - f2) / b2) ** 2)
        w3 = 0.35 * np.exp(-0.5 * ((fk - f3) / b3) ** 2)
        # Buzzy glottal-pulse rolloff
        amp = (1.0 / (k ** 0.40)) * (0.10 + w1 + w2 + w3)
        sig += amp * np.sin(k * phase)

    # Tight bouncy gate: 5ms attack, 14ms release so each vowel reads clearly
    env = np.minimum(1.0, t / 0.005) * np.minimum(1.0, (dur - t) / 0.014)
    # Subtle soft-clip grit for vocal-chop character
    return np.tanh(sig * env * 0.50)


def subtle_pulse(n_samples, f0_hz):
    """Very light low thump so the dry vocal chatter keeps a tiny bounce."""
    t = np.arange(n_samples, dtype=np.float64) / SR
    freq = f0_hz + 55.0 * np.exp(-t / 0.014)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    return np.sin(phase) * np.exp(-t / 0.055) * np.minimum(1.0, t / 0.002)


def render_spin_segment(duration, second_spin=False):
    """Render one 3.5s vocal-chop spin segment in stereo (N, 2)."""
    n = round(duration * SR)
    voice = np.zeros(n, dtype=np.float64)
    thump = np.zeros(n, dtype=np.float64)

    # 24 steps in 3.5s -> ~145.8 ms/syllable (~103 BPM 16th-note groove)
    n_steps = 24
    step = duration / n_steps

    # 12-step bouncy phrase repeated twice: "oo-ih-ih-ah-ih _ oo-ih-ih-ih-ah-ih"
    cell = [
        ("oo", 64), ("ih", 69), ("ih", 69), ("ah", 67), ("ih", 69), None,
        ("oo", 64), ("ih", 69), ("ih", 71), ("ih", 69), ("ah", 67), ("ih", 69),
    ]
    seq = [cell[i % len(cell)] for i in range(n_steps)]

    for i, item in enumerate(seq):
        if item is None:
            continue
        vowel, midi = item
        if second_spin and i >= n_steps - 6:
            midi += 2
        nxt = seq[i + 1] if i + 1 < len(seq) else None
        next_hz = midi_to_hz(nxt[1] + (2 if second_spin and i + 1 >= n_steps - 6 else 0)) if nxt else None

        pos = round(i * step * SR)
        # Bouncy staccato gate (80% of step) so every syllable breathes cleanly
        dur = step * (0.90 if nxt is None else 0.80)
        end = min(n, pos + round(dur * SR))
        if end > pos:
            voice[pos:end] += vocal_chop(end - pos, midi_to_hz(midi), vowel, next_hz)

        # Light pulse every 4 steps
        if i % 4 == 0:
            p_end = min(n, pos + round(0.09 * SR))
            thump[pos:p_end] += subtle_pulse(p_end - pos, 62.0) * 0.18

    # Stereo spin pan synced to brain._do_spin's turn rate: turns = 2*u + 0.4*u^2
    u = np.arange(n, dtype=np.float64) / SR
    turns = 2.0 * u + 0.4 * u * u
    pan = 0.45 * np.sin(2 * np.pi * turns)
    left = thump + voice * np.sqrt(0.5 * (1.0 - pan))
    right = thump + voice * np.sqrt(0.5 * (1.0 + pan))
    stereo = np.stack((left, right), axis=1)

    # Dead-stop cut with 4ms micro-ramp so it stops abruptly without speaker click
    fade = round(0.004 * SR)
    stereo[:fade] *= np.linspace(0.0, 1.0, fade)[:, None]
    stereo[-fade:] *= np.linspace(1.0, 0.0, fade)[:, None]
    return stereo


def _write_wav(path, stereo, target_peak=0.84):
    peak = np.max(np.abs(stereo))
    if peak > 0:
        stereo = stereo * (target_peak / peak)
    pcm = np.clip(stereo * 32767.0, -32768, 32767).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return path, len(pcm) / SR


def build_spin_wav(path=OUT):
    part1 = render_spin_segment(SPIN_TIME, second_spin=False)
    # Dead silence during the 1.3s startled stare pause
    pause = np.zeros((round(SPIN_PAUSE * SR), 2), dtype=np.float64)
    part2 = render_spin_segment(SPIN_TIME, second_spin=True)
    return _write_wav(path, np.concatenate((part1, pause, part2), axis=0), target_peak=0.88)


def build_huh_wav(path=HUH_OUT):
    """Synthesize a deep, low-pitched, natural 'huh?' vocal sound."""
    rng = np.random.default_rng(7)
    dur = 0.36
    n = round(dur * SR)
    t = np.arange(n, dtype=np.float64) / SR

    # Deep baritone/bass questioning rise (98 Hz -> 142 Hz) with subtle organic drift
    u = np.clip((t - 0.03) / 0.25, 0.0, 1.0)
    smooth = u * u * (3.0 - 2.0 * u)
    drift = 1.0 + 0.008 * np.sin(2 * np.pi * 5.0 * t)
    pitch = (98.0 + 44.0 * (smooth ** 1.15)) * drift
    phase = 2 * np.pi * np.cumsum(pitch) / SR

    # Low, chesty vocal formants ("uh" -> soft "oh/ah") emphasizing fundamental warmth
    f1 = 420.0 + 110.0 * smooth
    f2 = 920.0 + 110.0 * smooth
    f3 = 2150.0 + 90.0 * smooth

    sig = np.zeros(n, dtype=np.float64)
    for k in range(1, 32):
        fk = k * pitch
        w1 = np.exp(-0.5 * ((fk - f1) / 135.0) ** 2)
        w2 = 0.30 * np.exp(-0.5 * ((fk - f2) / 180.0) ** 2)
        w3 = 0.08 * np.exp(-0.5 * ((fk - f3) / 250.0) ** 2)
        low_boost = 1.15 * (k == 1) + 0.55 * (k == 2)
        amp = (fk < 3500.0) * (1.0 / (k ** 1.5)) * (low_boost + w1 + w2 + w3)
        sig += amp * np.sin(k * phase)

    # Gentle attack and natural breathy decay
    voice_env = np.clip((t - 0.018) / 0.035, 0.0, 1.0) * np.clip((0.34 - t) / 0.10, 0.0, 1.0)

    # Dark, warm breathy "h" onset + subtle chesty breath texture
    noise = rng.standard_normal(n)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    spec = np.fft.rfft(noise) * np.exp(-0.5 * ((freqs - 550.0) / 340.0) ** 2)
    breath = np.fft.irfft(spec, n=n)
    breath_env = np.clip(t / 0.015, 0.0, 1.0) * (0.38 * np.exp(-t / 0.045) + 0.05 * voice_env)

    mono = np.tanh((sig * voice_env * 0.28 + breath * breath_env * 0.7) * 0.85)
    return _write_wav(path, np.stack((mono, mono), axis=1), target_peak=0.76)


if __name__ == "__main__":
    for builder in (build_spin_wav, build_huh_wav):
        out_path, secs = builder()
        print(f"wrote {out_path} ({secs:.3f}s, {SR} Hz stereo)")
