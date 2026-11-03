# Hand-written `ivtc` graph from plan dvd-pipeline_3f9c2e71, Design -> Stage 5 (Unit 0 step 4).
# Not the template (that is Unit 2's templates/script.vpy.j2); it exists to check the tier-2
# property: the y4m stream hash is identical at core.num_threads = 1 and 4.
#
#   vspipe -c y4m -a src=<clip.mkv> -a threads=<N> [-a part=deint] tier2_ivtc.vpy - | sha256sum
#
# part=out (default): the full ivtc output (VFM -> FrameEval(_Combed -> QTGMC) -> VDecimate clip2).
# part=deint: the single-rate QTempGaussMC clip alone, so every frame goes through QTGMC.
import functools

import vapoursynth as vs
from vsaa import NNEDI3
from vsdeinterlace import QTempGaussMC

core = vs.core
core.num_threads = int(threads)  # type: ignore[name-defined]  # noqa: F821 - set by vspipe -a
part = globals().get("part", "out")

src = core.bs.VideoSource(src, rff=True)  # type: ignore[name-defined]  # noqa: F821
src = core.std.SetFieldBased(src, 2)  # cadence.field_order = tff -> 2

matched = core.vivtc.VFM(src, order=1, field=2)  # tff -> order=1
deint = (
    QTempGaussMC()
    .basic(bobber=NNEDI3(gpu=False), noise_restore=0)
    .source_match(mode=QTempGaussMC.SourceMatchMode.TWICE_REFINED, bobber=NNEDI3(gpu=False))
    .lossless(mode=QTempGaussMC.LosslessMode.PRESHARPEN)
    .final(noise_restore=0)
    .motion_blur(fps_divisor=2)
    .deinterlace(src)
)
assert deint.num_frames == matched.num_frames and deint.format == matched.format, (
    deint.num_frames, matched.num_frames, deint.format, matched.format)


def pick(n: int, f: vs.VideoFrame, clip: vs.VideoNode, deinterlaced: vs.VideoNode) -> vs.VideoNode:
    return deinterlaced if f.props["_Combed"] > 0 else clip


fixed = core.std.FrameEval(
    matched, functools.partial(pick, clip=matched, deinterlaced=deint), prop_src=matched
)
out = core.vivtc.VDecimate(matched, clip2=fixed)
out = core.std.SetFieldBased(out, 0)

(core.std.SetFieldBased(deint, 0) if part == "deint" else out).set_output()
