"""Every classifier and QC number, in one frozen dataclass (Design -> Stage 4, Stage 8).

**Every value here is unverified until M2** (plan Unit 5's corpus). The two duplicate-test numbers
were fitted on two captured fixtures in Unit 2; the rest come from the sketch or from M0. The
recipe's `cadence.evidence.thresholds_version` records `version`, so a recipe says which set
produced it.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Thresholds:
    version: str = "2026-11-09.u6"

    # ---- Stage 4: the early exits (pass 1 + the ffprobe prior) --------------------------------
    early_exit_interlaced_max: float = 1.0
    """`interlaced_percent` (pass-1 multi-frame tff+bff share, %) at or below which a title is
    progressive-content. Sketch value; unverified until M2."""

    early_exit_interlaced_segment_s_max: float = 5.0
    """Total seconds of pass-1 `interlaced_segments` an early-exit title may carry. The plan says
    "no interlaced segments"; every captured early-exit fixture has isolated 1-s buckets
    (progressive-a 2 s, deinterlaced_telecine-a 3 s, soft_telecine-a 3 s). Unit 2; unverified
    until M2."""

    rff_soft_min: float = 45.0
    """`flag_rff_percent` (%) at or above which a progressive-content title is soft telecine
    (pure 3:2 soft telecine flags 50% of coded frames). D22, replacing the sketch's 30;
    soft_telecine-a measures 49.999. Re-checked in Unit 5; unverified until M2."""

    rff_partial_min: float = 1.0
    """`flag_rff_percent` (%) from which, below `rff_soft_min`, a progressive-content title is
    partly soft-telecined: class mixed, action manual (D22). Every non-soft fixture measures 0.
    Re-checked in Unit 5; unverified until M2."""

    near_dup_ratio: float = 0.3
    """Frame n is a near-duplicate when VDecimateTotalDiff[n] <= ratio x max(neighbours)
    (user, 2026-11-06). Fitted on 2 fixtures in Unit 2 together with
    `duplicate_period_min`; equal to the fixture summaries' rule. Unverified until M2."""

    duplicate_period_min: float = 0.30
    """`duplicate_period_score` at or above which a progressive-content, non-soft title is
    deinterlaced_telecine (one duplicate in five). Fitted on 2 fixtures in Unit 2 at
    near_dup_ratio 0.3: deinterlaced_telecine-a 0.607, progressive-a 0.013. Replaces the sketch's
    0.8. Unverified until M2."""

    phase_block_frames: int = 100
    phase_share_min: float = 0.55
    """The phase test (D21): in blocks of `phase_block_frames` frames from frame 0 (100 = 3.3 s,
    short enough for edits that move the phase), the share of near-duplicates that sit on their
    block's most common position mod 5, over all blocks. A title that passes the duplicate-period
    score needs at least `phase_share_min`, else it is ambiguous. Calibrated in Unit 6:
    deinterlaced_telecine-a 0.861 (+0.311); seeded aperiodic near-duplicates that pass the score
    (9-36% density) at most 0.386 (-0.164), 20% density about 0.32; a true 1-in-5 pattern whose
    phase moves every 2 s 0.675 (+0.125). Unverified until M2."""

    doubled_rate_min: float = 40.0
    """`near_duplicate_percent` (%) at or above which a `progressive` title's reason names the
    doubled-rate shape (14.985p content doubled to 29.97). progressive-a measures 50.0. Evidence
    only; it never changes the class. Unverified until M2."""

    # ---- Stage 4: guards ---------------------------------------------------------------------
    field_order_consistency_min: float = 0.85
    """Below this the field order flips: ambiguous. Sketch value; unverified until M2."""

    # ---- Stage 4: after pass 2 (VFM residual) ------------------------------------------------
    hard_telecine_residual_max: float = 1.0
    """`residual_percent` (%) at or below which field matching fixed the title. Unverified."""

    residual_segment_s_ignore: float = 10.0
    """Total seconds of `residual_segments` that a residual <= 1% title may carry and still class
    hard_telecine: hard_telecine-b has 3 isolated 2-s segments (6 s); mixed-a has 374 s. The plan
    says "no residual segments". Unit 2; unverified until M2."""

    hard_telecine_repeated_min: float = 12.0
    hard_telecine_repeated_max: float = 30.0
    """`repeated_percent` band for 3:2 hard telecine (%). Sketch; unverified until M2."""

    interlaced_residual_min: float = 20.0
    """`residual_percent` (%) at or above which a title is true interlaced video. Unverified."""

    clustered_run_min: int = 3
    clustered_mass_min: float = 0.5
    """Mixed when 1% < residual < 20% and the share of combed frames that sit in runs of at least
    `clustered_run_min` frames is at least `clustered_mass_min`. Unverified until M2."""

    # ---- Stage 4: segment rules (as the fixture summaries use them) ---------------------------
    interlaced_bucket_min: float = 0.50
    residual_bucket_min: float = 0.20
    residual_gap_s: int = 1
    residual_pad_s: float = 0.5

    # ---- Stage 8: QC -------------------------------------------------------------------------
    qc_duration_tolerance_ms: float = 100.0
    output_comb_tolerance: float = 0.5
    """% of output frames combed allowed for progressive / soft_telecine / decimate outputs."""
    output_comb_margin_points: float = 1.0
    """For ivtc / hybrid outputs: the allowed combing is `residual_percent` + this many points."""
    audio_lag_max_ms: float = 20.0
    audio_drift_max_ms: float = 10.0
    video_start_offset_max_ms: float = 1.0
    demux_duration_tolerance_s: float = 0.5
    """Stage 2: source.mkv vs the probe's NTSC-corrected duration_s; beyond it, retry -trim 0."""
    too_short_s: float = 60.0
    """Stage 1: titles shorter than this are rejected as `too_short` (configurable)."""

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


THRESHOLDS = Thresholds()
