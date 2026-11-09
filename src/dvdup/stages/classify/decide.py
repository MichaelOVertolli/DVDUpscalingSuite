"""Stage 4 decision procedure (Design -> Stage 4). Pure: evidence in, decision out.

Every number is in thresholds.py and unverified until M2. In order:

1. Early exits (pass 1 + the prior): interlaced_percent <= 1% and at most 5 s of interlaced
   segments -> soft_telecine when flag_rff_percent >= 45%; mixed (manual, D22) when it is
   between 1% and 45%; else the duplicate-period test: deinterlaced_telecine (decimate) when
   the score reaches the cut-off and the near-duplicates keep one phase per block (D21; a score
   without the phase is ambiguous); else progressive.
2. Guard: field_order_consistency < 0.85 -> ambiguous.
3. After pass 2 (VFM residual), NTSC: residual <= 1%, segments within the noise allowance and
   repeated fields 12-30% -> hard_telecine (ivtc); residual >= 20% -> interlaced (bob); residual
   <= 1% with segments, or 1% < residual < 20% with clustered runs -> mixed; else ambiguous.
   PAL rows (2:2, hybrid PAL) follow the sketch and are untested.
4. mixed and ambiguous are always `manual` (D19 = C): the classifier never writes hybrid or bob
   for a mixed title.
"""

from __future__ import annotations

from dataclasses import dataclass

from dvdup.errors import DvdupError
from dvdup.models import Evidence, Segment
from dvdup.thresholds import THRESHOLDS, Thresholds

FILM_FPS = {"ntsc": "24000/1001", "pal": "25/1"}
FIELD_FPS = {"ntsc": "60000/1001", "pal": "50/1"}


@dataclass(frozen=True)
class Decision:
    kind: str
    action: str
    field_order: str
    output_fps: str
    rff: bool
    confidence: float
    reason: str
    detected_pattern: str | None


def _seconds(segments: list[Segment]) -> float:
    return round(sum(s.end_s - s.start_s for s in segments), 3)


def _confidence(margins: list[float]) -> float:
    """The smallest normalized distance of a measured value from the edge of its accepted band,
    clamped to [0, 1]."""
    return round(max(0.0, min(1.0, *margins)) if margins else 0.0, 3)


def _rel(value: float, edge: float, above: bool) -> float:
    scale = abs(edge) or 1.0
    return (value - edge) / scale if above else (edge - value) / scale


def clustered(hist: dict[str, int], t: Thresholds) -> bool:
    """At least half of the combed frames sit in runs of >= 3 frames."""
    frames = {int(k): int(k) * v for k, v in hist.items()}
    total = sum(frames.values())
    return bool(total) and sum(v for k, v in frames.items()
                               if k >= t.clustered_run_min) / total >= t.clustered_mass_min


def decide(ev: Evidence, *, dominant_order: str, standard: str, stream_fps: str,
           t: Thresholds = THRESHOLDS) -> Decision:
    ip = ev.interlaced_percent if ev.interlaced_percent is not None else 0.0
    iseg_s = _seconds(ev.interlaced_segments)
    film = FILM_FPS[standard]

    # 1. early exits
    if ip <= t.early_exit_interlaced_max and iseg_s <= t.early_exit_interlaced_segment_s_max:
        gate = [_rel(ip, t.early_exit_interlaced_max, above=False),
                _rel(iseg_s, t.early_exit_interlaced_segment_s_max, above=False)]
        rff = ev.flag_rff_percent or 0.0
        if rff >= t.rff_soft_min:
            return Decision(
                "soft_telecine", "ignore_rff", "progressive", film, False,
                _confidence([*gate, _rel(rff, t.rff_soft_min, above=True)]),
                f"Soft telecine: {rff:.1f}% of coded frames carry repeat_pict (>= "
                f"{t.rff_soft_min:g}%) and pass 1 finds {ip:.3f}% interlaced frames; "
                f"the coded progressive frames are kept at {film}.", "rff 3:2 (soft)")
        if rff >= t.rff_partial_min:
            return Decision(
                "mixed", "manual", "progressive", stream_fps, True, 0.0,
                f"Mixed: {rff:.1f}% of coded frames carry repeat_pict (between "
                f"{t.rff_partial_min:g}% and {t.rff_soft_min:g}%): partly soft-telecined film, "
                "partly video; ignore_rff would stretch the video and none would comb the film. "
                "v1 stops here: v2's per-range VFR is the intended route, or a human may set "
                "plan.action with cadence.override true.", "partial rff")
        score = ev.duplicate_period_score
        if score is None:
            raise DvdupError("the duplicate-period test needs a pass-2 table (match.csv.gz)")
        nd = ev.near_duplicate_percent or 0.0
        phase = ev.duplicate_phase_share
        if score >= t.duplicate_period_min and phase is not None and phase < t.phase_share_min:
            return Decision(
                "ambiguous", "manual", "progressive", stream_fps, True, 0.0,
                f"Ambiguous: {score:.1%} of 5-frame windows hold exactly one near-duplicate (>= "
                f"{t.duplicate_period_min:g}), but only {phase:.1%} of the near-duplicates keep "
                f"one phase (position mod 5) within {t.phase_block_frames}-frame blocks (< "
                f"{t.phase_share_min:g}): not a 1-in-5 pattern, maybe noisy or static 29.97p "
                "content; decimating would drop real frames. Set the recipe by hand.", None)
        if score >= t.duplicate_period_min:
            phase_m = ([] if phase is None
                       else [_rel(phase, t.phase_share_min, above=True)])
            return Decision(
                "deinterlaced_telecine", "decimate", "progressive", film, True,
                _confidence([*gate, _rel(score, t.duplicate_period_min, above=True), *phase_m]),
                f"Deinterlaced telecine: progressive frames with exactly one near-duplicate in "
                f"{score:.1%} of 5-frame windows (>= {t.duplicate_period_min:g})"
                + (f", {phase:.1%} of them on one phase per block (>= {t.phase_share_min:g})"
                   if phase is not None else "")
                + f"; VDecimate drops one frame in five to {film}.", "1-in-5 duplicates")
        doubled = nd >= t.doubled_rate_min
        shape = (f"{nd:.1f}% of frames repeat their predecessor: content at half the stream "
                 "rate, doubled (the doubled-rate shape), passed through and never decimated"
                 if doubled else "no repeat pattern")
        return Decision(
            "progressive", "none", "progressive", stream_fps, True,
            _confidence([*gate, _rel(score, t.duplicate_period_min, above=False)]),
            f"Progressive: {ip:.3f}% interlaced frames and a duplicate-period score of "
            f"{score:.3f} (< {t.duplicate_period_min:g}); {shape}; output at the stream rate "
            f"{stream_fps}.", "1-in-2 repeats (doubled rate)" if doubled else "none")

    order = dominant_order
    foc = ev.field_order_consistency
    if foc is None:  # combing is pass 1's tff + bff, so a real table always has an order
        raise DvdupError("pass 1 counts combed frames but no tff or bff frame; the idet table "
                         "is inconsistent (no field order)")
    # 2. guard
    if foc < t.field_order_consistency_min:
        return Decision("ambiguous", "manual", order, stream_fps, True, 0.0,
                        f"Ambiguous: the field order flips (consistency {foc:.3f} < "
                        f"{t.field_order_consistency_min:g}); set the recipe by hand.", None)
    r = ev.residual_percent
    if r is None:
        raise DvdupError("a combed title needs the field-matched pass-2 table (match.csv.gz)")
    rseg_s = _seconds(ev.residual_segments)
    rep = ev.repeated_percent or 0.0
    foc_m = _rel(foc, t.field_order_consistency_min, above=True) / (
        (1 - t.field_order_consistency_min) / t.field_order_consistency_min)

    # 3. after pass 2
    quiet = r <= t.hard_telecine_residual_max and rseg_s <= t.residual_segment_s_ignore
    if quiet and standard == "pal":
        return Decision("hard_telecine", "ivtc", order, film, True,
                        _confidence([foc_m, _rel(r, t.hard_telecine_residual_max, above=False)]),
                        f"PAL 2:2 (untested): field matching leaves {r:.3f}% residual combing; "
                        f"output at {film}.", "2:2")
    band = (t.hard_telecine_repeated_max - t.hard_telecine_repeated_min) / 2
    if quiet and t.hard_telecine_repeated_min <= rep <= t.hard_telecine_repeated_max:
        return Decision(
            "hard_telecine", "ivtc", order, film, True,
            _confidence([foc_m, _rel(r, t.hard_telecine_residual_max, above=False),
                         _rel(rseg_s, t.residual_segment_s_ignore, above=False),
                         min(rep - t.hard_telecine_repeated_min,
                             t.hard_telecine_repeated_max - rep) / band]),
            f"Hard telecine: {rep:.1f}% repeated fields and field matching leaves {r:.3f}% "
            f"residual combing ({rseg_s:g} s in segments); IVTC to {film}.", "3:2")
    if r >= t.interlaced_residual_min:
        fields = FIELD_FPS[standard]
        return Decision("interlaced", "bob", order, fields, True,
                        _confidence([foc_m, _rel(r, t.interlaced_residual_min, above=True)]),
                        f"Interlaced: {r:.1f}% of frames stay combed after field matching "
                        f"(>= {t.interlaced_residual_min:g}%); QTempGaussMC bob to {fields}.",
                        "60i" if standard == "ntsc" else "50i")
    if (r <= t.hard_telecine_residual_max and rseg_s > t.residual_segment_s_ignore) or (
            t.hard_telecine_residual_max < r < t.interlaced_residual_min
            and clustered(ev.combed_run_length_histogram, t)):
        share = ev.video_sourced_percent
        return Decision(
            "mixed", "manual", order, stream_fps, True, 0.0,
            f"Mixed: film with {len(ev.residual_segments)} video-sourced segments ({rseg_s:g} s"
            f"{f', {share:.1f}% of frames' if share is not None else ''}, {r:.2f}% residual "
            "combing); v1 stops here: v2's per-range VFR is the intended route, or a human may "
            "set plan.action hybrid or bob with cadence.override true.", "film + video segments")
    return Decision("ambiguous", "manual", order, stream_fps, True, 0.0,
                    f"Ambiguous: {r:.2f}% residual combing, {rep:.1f}% repeated fields and "
                    f"{rseg_s:g} s of residual segments fit no class; set the recipe by hand.",
                    None)


def pass2_mode(ev: Evidence, t: Thresholds = THRESHOLDS) -> str | None:
    """Which pass 2 the pass-1 evidence calls for: None (soft or partial RFF exits on the prior),
    'nofm' (the duplicate-period test without field matching) or 'vfm' (VFM + VDecimate)."""
    ip = ev.interlaced_percent if ev.interlaced_percent is not None else 0.0
    if ip <= t.early_exit_interlaced_max and (
            _seconds(ev.interlaced_segments) <= t.early_exit_interlaced_segment_s_max):
        return None if (ev.flag_rff_percent or 0.0) >= t.rff_partial_min else "nofm"
    return "vfm"
