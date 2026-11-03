"""Dump the VapourSynth-side API surface dvdup codes against (plan dvd-pipeline_3f9c2e71, Unit 0 step 4).

Run inside the runtime image (see dump.sh):
    python dump_vs_api.py <out_dir> <header>

Writes, into <out_dir>:
    qtgmc.txt                 inspect.signature + docstring of QTempGaussMC, every public method,
                              every nested enum (members and values), then the full help().
    vs-plugin-signatures.txt  .signature of the plugin functions the templates call.
    vsdeinterlace-ivtc.txt    help() of vsdeinterlace.vfm / vsdeinterlace.vdecimate (+ VFMMode).
    vsaa-nnedi3.txt           help() of vsaa.NNEDI3 (its gpu default).
    qtgmc-kwarg-prefix.txt    which constructor-kwarg prefix QTempGaussMC accepts (_ vs __).
"""

from __future__ import annotations

import enum
import inspect
import pydoc
import sys
from pathlib import Path

import vapoursynth as vs
import vsaa
import vsdeinterlace
from vsdeinterlace import QTempGaussMC

STAGES = (
    "prefilter",
    "analyze",
    "denoise",
    "basic",
    "source_match",
    "lossless",
    "sharpen",
    "back_blend",
    "sharpen_limit",
    "final",
    "motion_blur",
)
PROCESSORS = ("deinterlace", "bob", "repair", "deshimmer")


def helptext(obj: object) -> str:
    return pydoc.render_doc(obj, renderer=pydoc.plaintext)


def sig(obj: object) -> str:
    try:
        return str(inspect.signature(obj))  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        return f"<no signature: {exc}>"


def enum_block(name: str, cls: type[enum.Enum]) -> str:
    lines = [f"### enum QTempGaussMC.{name}  ({cls.__module__}.{cls.__qualname__})"]
    doc = inspect.getdoc(cls)
    if doc:
        lines.append(doc)
    for member in cls:
        lines.append(f"  {member.name} = {member.value!r}")
        mdoc = getattr(member, "__doc__", None)
        if mdoc and mdoc != cls.__doc__:
            lines.extend("      " + ln for ln in inspect.cleandoc(mdoc).splitlines())
    return "\n".join(lines)


def qtgmc(header: str) -> str:
    out = [header, "## QTempGaussMC", f"module: {QTempGaussMC.__module__}"]
    out.append(f"class signature: QTempGaussMC{sig(QTempGaussMC)}")
    out.append(f"__init__ signature: {sig(QTempGaussMC.__init__)}")
    out.append("class docstring:\n" + (inspect.getdoc(QTempGaussMC) or "<none>"))
    out.append("\n## Stage (builder) methods")
    for name in STAGES:
        meth = getattr(QTempGaussMC, name)
        out.append(f"\n### QTempGaussMC.{name}{sig(meth)}")
        out.append(inspect.getdoc(meth) or "<no docstring>")
    out.append("\n## Processing methods")
    for name in PROCESSORS:
        meth = getattr(QTempGaussMC, name)
        out.append(f"\n### QTempGaussMC.{name}{sig(meth)}")
        out.append(inspect.getdoc(meth) or "<no docstring>")
    out.append("\n## Nested enums")
    for name, value in sorted(vars(QTempGaussMC).items()):
        if isinstance(value, type) and issubclass(value, enum.Enum):
            out.append("\n" + enum_block(name, value))
    out.append("\n## Other public class attributes")
    for name in sorted(dir(QTempGaussMC)):
        if name.startswith("_") or name in STAGES or name in PROCESSORS:
            continue
        value = getattr(QTempGaussMC, name)
        if isinstance(value, type):
            continue
        out.append(f"  {name}: {type(value).__name__} = {value!r}")
    out.append("\n## help(QTempGaussMC)\n")
    out.append(helptext(QTempGaussMC))
    return "\n".join(out) + "\n"


def plugin_signatures(header: str) -> str:
    core = vs.core
    out = [header, f"VapourSynth core: {core.core_version}", ""]
    out.append("## Loaded plugins (namespace, identifier, version)")
    for plugin in core.plugins():
        version = getattr(plugin, "version", "?")
        out.append(f"  {plugin.namespace:10s} {plugin.identifier:40s} {version}")
    out.append("")
    for ns, fn in (
        ("bs", "VideoSource"),
        ("vivtc", "VFM"),
        ("vivtc", "VDecimate"),
        ("std", "SetFieldBased"),
        ("std", "FrameEval"),
        ("std", "SetFrameProps"),
    ):
        func = getattr(getattr(core, ns), fn)
        out.append(f"## core.{ns}.{fn}.signature")
        out.append(func.signature)
        out.append(f"## core.{ns}.{fn}.return_signature")
        out.append(getattr(func, "return_signature", "?"))
        out.append("")
    return "\n".join(out) + "\n"


def ivtc_helpers(header: str) -> str:
    out = [header]
    for name in ("vfm", "vdecimate"):
        obj = getattr(vsdeinterlace, name)
        out.append(f"## vsdeinterlace.{name}{sig(obj)}\n")
        out.append(helptext(obj))
    out.append("## vsdeinterlace.VFMMode\n")
    out.append(helptext(vsdeinterlace.VFMMode))
    return "\n".join(out) + "\n"


def nnedi3(header: str) -> str:
    return "\n".join([header, f"## vsaa.NNEDI3{sig(vsaa.NNEDI3)}\n", helptext(vsaa.NNEDI3)]) + "\n"


def kwarg_prefix(header: str) -> str:
    out = [header, "Constructor-kwarg prefix probe: QTempGaussMC(<prefix>fps_divisor=2).deinterlace(clip)",
           "on a 10-frame 720x480 YUV420P8 BlankClip tagged TFF. .deinterlace() is double rate by",
           "default (20 frames); fps_divisor=2 makes it single rate (10 frames, same as the input).",
           "So 10 means the kwarg reached motion_blur, 20 means it was silently ignored.", ""]
    clip = vs.core.std.BlankClip(width=720, height=480, format=vs.YUV420P8, length=10)
    clip = vs.core.std.SetFieldBased(clip, 2)
    res = QTempGaussMC().deinterlace(clip)
    out.append(f"QTempGaussMC().deinterlace(clip) (default) -> num_frames = {res.num_frames}")
    for kw in ("motion_blur_fps_divisor", "motion_blur__fps_divisor"):
        try:
            res = QTempGaussMC(**{kw: 2}).deinterlace(clip)
            out.append(f"{kw}=2 -> accepted; output num_frames = {res.num_frames} (input 10)")
        except Exception as exc:  # noqa: BLE001 - the probe records whatever the API raises
            out.append(f"{kw}=2 -> {type(exc).__name__}: {exc}")
    res = QTempGaussMC().motion_blur(fps_divisor=2).deinterlace(clip)
    out.append(f"QTempGaussMC().motion_blur(fps_divisor=2).deinterlace(clip) -> num_frames = {res.num_frames}")
    res = QTempGaussMC().bob(clip)
    out.append(f"QTempGaussMC().bob(clip) -> num_frames = {res.num_frames}")
    res = QTempGaussMC().motion_blur(fps_divisor=2).bob(clip)
    out.append(f"QTempGaussMC().motion_blur(fps_divisor=2).bob(clip) -> num_frames = {res.num_frames}")
    try:
        QTempGaussMC().deinterlace(vs.core.std.SetFieldBased(clip, 0))
        out.append("deinterlace on a _FieldBased=0 clip -> no exception at graph build")
    except Exception as exc:  # noqa: BLE001
        out.append(f"deinterlace on a _FieldBased=0 clip -> {type(exc).__name__}: {exc}")
    return "\n".join(out) + "\n"


def main() -> None:
    out_dir = Path(sys.argv[1])
    header = sys.argv[2].replace("\\n", "\n") + "\n"
    files = {
        "qtgmc.txt": qtgmc,
        "vs-plugin-signatures.txt": plugin_signatures,
        "vsdeinterlace-ivtc.txt": ivtc_helpers,
        "vsaa-nnedi3.txt": nnedi3,
        "qtgmc-kwarg-prefix.txt": kwarg_prefix,
    }
    for name, func in files.items():
        cmd = f"# command: python dump_vs_api.py (function {func.__name__})\n"
        (out_dir / name).write_text(func(header + cmd), encoding="utf-8")


if __name__ == "__main__":
    main()
