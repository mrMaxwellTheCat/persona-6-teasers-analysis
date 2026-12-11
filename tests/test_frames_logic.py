from p6_pipeline.frames import (
    compute_source_timestamps,
    format_hms,
    is_blank_or_fade,
    parse_packet_lines,
    plan_dedup_groups,
)


def test_plan_dedup_groups_matches_wizard_invariants():
    # Fotograma 2 se parece al 1 pero no al 0 (primero del grupo): empieza grupo nuevo
    assert plan_dedup_groups([[(1.0, 0.0), (9.0, 0.0)], [(1.0, 0.0)], []], fine=5.0) == [
        [0, 1],
        [2],
    ]
    # Fino dentro del límite pero grueso por encima (2 > 5 * 0.3): fundido, no fusiona
    assert plan_dedup_groups([[(1.0, 2.0)], []], fine=5.0) == [[0], [1]]


def test_compute_source_timestamps_handles_reset_and_absolute_pts():
    packets = parse_packet_lines("0.000000,K__\n0.017000,___\n1.000000,___\n")
    assert packets[0] == (0.0, True)
    assert packets[1] == (0.017, False)

    # PTS reiniciados cerca de 0 tras --download-sections con start=2:10 (130s)
    stamped = compute_source_timestamps(packets, section_start_seconds=130.0)
    assert stamped[0][1] == 130.0
    assert stamped[2][1] == 131.0
    assert format_hms(stamped[0][1]) == "02:10"
    assert format_hms(3665.0) == "1:01:05"

    # PTS ya absolutos no duplican el desplazamiento
    abs_packets = [(130.0, True), (131.0, False)]
    stamped_abs = compute_source_timestamps(abs_packets, section_start_seconds=130.0)
    assert stamped_abs[0][1] == 130.0


def test_is_blank_or_fade_preserves_small_logo_on_black():
    # Pantalla negra pura con ruido de compresión leve -> descartada como blank
    assert is_blank_or_fade(y_std=0.4, content_range=2.1, mean_luma=16.0) == "cleaned_blank"
    # Pantalla blanca pura -> descartada como blank
    assert is_blank_or_fade(y_std=0.3, content_range=1.5, mean_luma=235.0) == "cleaned_blank"
    # Fundido uniforme verde/gris -> descartado como fade
    assert is_blank_or_fade(y_std=0.6, content_range=3.5, mean_luma=95.0) == "cleaned_fade"
    # Pantalla negra con logo blanco pequeño (un bloque 8x8 brillante -> content_range alto) -> CONSERVADA
    assert is_blank_or_fade(y_std=2.0, content_range=84.0, mean_luma=17.0) is None
