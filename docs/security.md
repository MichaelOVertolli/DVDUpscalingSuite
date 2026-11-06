# Security model

`dvdup` reads files from a disc, runs several large programs on them, and writes files. This page
says what it treats as untrusted, and what it does about each risk. These are rules the code is
written to, with tests for the central ones; it is a description of the design, not an audit.

## What is untrusted

**Everything that comes from the disc.** A disc is data from a stranger. Its volume label, its title
and chapter structure, its track names and its file contents can all be strange or hostile. The
disc's data flows into commands and paths, which is the risk that is easy to miss:

- the volume label becomes the name passed to `dvdbackup -n`;
- the output name, once you type it, becomes a file name;
- `lsdvd`'s and `ffprobe`'s output is read into the pipeline's own data.

## What the code does about it

### Names go through `safe_name`

Any name that came from the disc, or that you type, is reduced by `safe_name` before it is used in a
path or a `dvdbackup` argument. It keeps only `A-Z a-z 0-9 space . _ ' ( ) & , -`, turns every other
character into a space, collapses runs of spaces, strips leading dashes, dots and spaces (so a name
never looks like an option and never starts a hidden file), and cuts the result to 200 characters.
A name with nothing usable left is refused. It is a whitelist, not a blacklist: anything not
listed is gone.

The raw volume label is kept in `disc.json` for humans to read; it is never used as a path.

### Paths are checked before anything is written

Every path built from a disc id, a title number or a name is resolved (symbolic links included) and
asserted to lie inside the work or output directory before the write. A disc id must be exactly 16
lowercase hexadecimal digits. A title number must be 1 or more. Output files are checked against
`--out`, and `prune` checks each path against the disc's own directory before it deletes anything.
A path that escapes stops the run with an error.

### Commands are argument lists, never shell strings

Every external program is started with an argument list and no shell (`shell=False`; a search for
`shell=True` in `src/` finds nothing). A disc-derived string is one argument and nothing else, so a
name with a quote or a semicolon in it is just a name. A string that starts with `-` cannot become an
option, because `safe_name` removed the dash. The command lines that appear in logs are joined with
`shlex.join` for display only. The programs' standard input is closed unless the stage supplies it.

### Structured output is parsed into typed values

`lsdvd`'s output is read with a safe YAML loader into typed models. `ffprobe` and `mkvmerge` are asked
for JSON. The `idet` measurements come from its per-frame lines, not from scraping its human-readable
summary, because that summary is printed twice with the first block all zeros, and a parser that
reads the first block sees an all-zero result. Where a tool only gives text, the text is parsed once
into a typed structure and the parser is tested on saved real output. Nothing is interpolated into a
command string.

Values from `recipe.json` reach the VapourSynth script as Python literals, and the QTempGaussMC
settings are checked against a list of known stage and setting names, with enum values checked by
name. The recipe is yours, not the disc's, but it is validated all the same.

### The decrypt step fails loudly

`dvdbackup` can exit with status 0 and still leave scrambled data behind. After decrypting,
`ingest` scans every VOB for sectors that are still scrambled and fails if it finds any. It also
fails on any `Error cracking` line in libdvdcss's log. The ISO is read directly by `dvdbackup`, so
no loop mount and no extra privileges are needed.

### The container has no network

The wrapper script runs the image with `--network none`. `dvdup` processes local files and needs no
connection, so a program that tried to connect would fail where you can see it. All network access
happens when the image is built.

### Pins

The base image is pinned by digest. The VapourSynth packages are pinned by version and hash. The
image is rebuilt on purpose, not on a schedule: a reproducible old version beats an unreviewed new
one. See [reproducibility.md](reproducibility.md#the-pins).

## How this was written: no third-party application code

No third-party application code was read or copied while `dvdup` was written. The tool was built
from facts and methods: what the vendor documents say, what each tool's own `--help` prints, and
what was measured on real discs. The vendor documents and the dumps of tool and library interfaces in
`docs/reference/tool-dumps/` are the only references the implementation used; a name that appeared in
neither was treated as unknown, not guessed.

The reason is partly legal, but mostly about untrusted text: a README or comment in someone else's
repository can carry instructions aimed at whoever, or whatever, is writing code from it. Keeping
that text out of the place where code is written is the control. The survey of existing projects
that came first was done separately, produced only prose findings, and is kept as provenance at the
end of [design.md](design.md). Contributors should follow the same rule
([CONTRIBUTING.md](../CONTRIBUTING.md)).

## Known limits

- The container runs as root, and the wrapper does not change that. On a Linux host, files in the
  work and output directories are owned by root.
- The security checks above cover what `dvdup` does. They do not cover bugs in ffmpeg, x265,
  mkvtoolnix or libdvdcss when they read a hostile disc. The container and the closed network limit
  what such a bug could reach; they do not remove it.
- The CSS key cache you give `--css-keys` is copied into the work directory and read by libdvdcss;
  it is data you made yourself.
