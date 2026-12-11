import math
import random

from p6_pipeline.event_dedup import (
    FP_HEIGHT,
    FP_WIDTH,
    EventCandidate,
    build_fingerprint_record,
    compare_fingerprints,
    select_event_winners,
)


def _synthetic_frame(seed: int) -> bytes:
    """Genera un fotograma 32x18 con patrón estructurado distinto por segundo."""
    pixels = bytearray(FP_WIDTH * FP_HEIGHT)
    for y in range(FP_HEIGHT):
        for x in range(FP_WIDTH):
            val = int(128 + 90 * math.sin(0.35 * x + 0.25 * seed) * math.cos(0.4 * y - 0.15 * seed))
            pixels[y * FP_WIDTH + x] = max(0, min(255, val))
    return bytes(pixels)


def _random_frame(seed: int) -> bytes:
    rng = random.Random(seed)
    return bytes(rng.randrange(20, 235) for _ in range(FP_WIDTH * FP_HEIGHT))


def _black_frame() -> bytes:
    return bytes([16] * (FP_WIDTH * FP_HEIGHT))


def test_compare_fingerprints_matches_with_shift_and_rejects_different():
    base_frames = [_synthetic_frame(i) for i in range(30)]
    # Vídeo B tiene 4 segundos extra de cartela al principio y brillo ligeramente distinto
    shifted_frames = [_black_frame() for _ in range(4)] + [
        bytes(min(255, int(p * 0.85 + 15)) for p in f) for f in base_frames[:28]
    ]
    unrelated_frames = [_random_frame(i + 500) for i in range(30)]

    fp_a = build_fingerprint_record("a", base_frames)
    fp_b = build_fingerprint_record("b", shifted_frames)
    fp_c = build_fingerprint_record("c", unrelated_frames)

    matched, sim, shift = compare_fingerprints(fp_a, fp_b)
    assert matched is True
    assert sim > 0.95
    assert shift == 4

    matched_other, _, _ = compare_fingerprints(fp_a, fp_c)
    assert matched_other is False


def test_compare_fingerprints_ignores_all_black_videos():
    fp_a = build_fingerprint_record("a", [_black_frame() for _ in range(20)])
    fp_b = build_fingerprint_record("b", [_black_frame() for _ in range(20)])
    matched, _, _ = compare_fingerprints(fp_a, fp_b)
    assert matched is False


def test_select_event_winners_prefers_bitrate_then_resolution():
    frames = [_synthetic_frame(i) for i in range(25)]
    fp = build_fingerprint_record("shared", frames)

    # Mismo bitrate: gana mayor resolución (4K sobre 1080p)
    c_1080 = EventCandidate("yt-1080__full", 0, 10_000_000, 1920, 1080, 60.0, fp)
    c_4k = EventCandidate("yt-4k__full", 1, 10_000_000, 3840, 2160, 60.0, fp)
    # Mayor bitrate gana aunque esté después
    c_high_br = EventCandidate("yt-highbr__full", 2, 18_000_000, 3840, 2160, 60.0, fp)

    decisions = select_event_winners([c_1080, c_4k, c_high_br])
    assert set(decisions.keys()) == {"yt-1080__full", "yt-4k__full"}
    assert decisions["yt-1080__full"].winner_key == "yt-highbr__full"
    assert decisions["yt-4k__full"].winner_key == "yt-highbr__full"

    # Empate exacto de bitrate -> gana resolución 4K
    decisions_tie = select_event_winners([c_1080, c_4k])
    assert set(decisions_tie.keys()) == {"yt-1080__full"}
    assert decisions_tie["yt-1080__full"].winner_key == "yt-4k__full"
