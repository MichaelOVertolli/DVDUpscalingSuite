"""Frame-prop dump of bs.VideoSource (rff True/False) and vivtc.VFM / VDecimate output.

Plan dvd-pipeline_3f9c2e71, Unit 0 step 4. Run inside the runtime image (see dump.sh):
    python props_dump.py <soft_telecine.mkv> <hard_telecine_mixed.mkv> <header>
Prints the dump to stdout. The clips come from make_clips.sh (synthetic; plumbing facts only).
"""

from __future__ import annotations

import sys

import vapoursynth as vs

core = vs.core


def fmt_props(frame: vs.VideoFrame) -> str:
    props = dict(frame.props)
    keys = sorted(props)
    return ", ".join(f"{k}={props[k]!r}" for k in keys)


def describe(label: str, clip: vs.VideoNode, frames: range) -> list[str]:
    out = [f"### {label}", f"num_frames={clip.num_frames} fps={clip.fps} format={clip.format.name}"]
    for n in frames:
        if n < clip.num_frames:
            out.append(f"  frame {n}: {fmt_props(clip.get_frame(n))}")
    return out


def main() -> None:
    soft, hard, header = sys.argv[1], sys.argv[2], sys.argv[3].replace("\\n", "\n")
    out = [header, "# command: python props_dump.py soft_telecine.mkv hard_telecine_mixed.mkv", ""]
    out.append("## Clips (made by make_clips.sh)")
    out.append("soft_telecine.mkv: 72 coded progressive frames at 24000/1001, 3:2 RFF flags from")
    out.append("  mjpegtools `mpeg2enc -f 8 -F 1 -a 2 -p` (ffprobe: 36 frames repeat_pict=1, 36 =0).")
    out.append("hard_telecine_mixed.mkv: 90 frames at 30000/1001, TFF interlaced MPEG-2: 1.5 s of")
    out.append("  `telecine=pattern=23` film, then 1.5 s of `tinterlace=interleave_top` true interlace.")
    out.append("")
    out.append("## bs.VideoSource on the soft-telecined clip")
    for rff in (True, False):
        src = core.bs.VideoSource(soft, rff=rff)
        out += describe(f"bs.VideoSource(soft_telecine.mkv, rff={rff})", src, range(6))
    out.append("")
    out.append("## bs.VideoSource on the hard-telecined clip")
    for rff in (True, False):
        src = core.bs.VideoSource(hard, rff=rff)
        out += describe(f"bs.VideoSource(hard_telecine_mixed.mkv, rff={rff})", src, range(3))
    out.append("")
    out.append("## vivtc.VFM output (does VFM rewrite _FieldBased?)")
    src = core.std.SetFieldBased(core.bs.VideoSource(hard, rff=True), 2)
    out += describe("SetFieldBased(bs.VideoSource(hard, rff=True), 2)", src, range(2))
    matched = core.vivtc.VFM(src, order=1, field=2)
    out += describe("vivtc.VFM(src, order=1, field=2)", matched, range(10))
    combed = [n for n in range(matched.num_frames) if matched.get_frame(n).props["_Combed"] > 0]
    out.append(f"  frames with _Combed > 0: {len(combed)} of {matched.num_frames}: {combed}")
    soft_src = core.std.SetFieldBased(core.bs.VideoSource(soft, rff=True), 2)
    soft_matched = core.vivtc.VFM(soft_src, order=1, field=2)
    out += describe("vivtc.VFM on SetFieldBased(bs.VideoSource(soft, rff=True), 2)", soft_matched,
                    range(3))
    out.append("")
    out.append("## vivtc.VDecimate output")
    dry = core.vivtc.VDecimate(matched, dryrun=True)
    out += describe("vivtc.VDecimate(matched, dryrun=True)", dry, range(5))
    dec = core.vivtc.VDecimate(matched)
    out += describe("vivtc.VDecimate(matched)", dec, range(3))
    print("\n".join(out))


if __name__ == "__main__":
    main()
