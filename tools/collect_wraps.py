"""List the hooks a build's own sources define: every `__wrap_<symbol>` function.

CMakeLists.txt runs this at configure time over the sources of src/ that the
build being configured compiles, and wraps each symbol printed
(`-Wl,--wrap=<symbol>`; the preprocessor emulation on macOS). A hook is
therefore added by writing its function, in a source the build already has:

    void __wrap_func_800XXXXX(CPUState *cpu) { ... __real_func_800XXXXX(cpu); }

Prints one `symbol|file|line|plain` record per definition, in the order of the
sources given; the last field reads `conditional` when the definition sits
inside an #if block, which the caller must then vouch for (the script does
not evaluate the preprocessor).

Fails rather than guessing, naming the symbol and the file:
  - two of the sources define the same `__wrap_<symbol>`;
  - a `__wrap_<symbol>` is `static` (the linker cannot see it);
  - a source names `__wrap_<symbol>` in its code while nothing defines it:
    neither these sources nor --known (the wrappers the build generates);
  - `__wrap_` is pasted by a macro (`__wrap_##name`): the name cannot be read.

--check <file> compares the result with the records of an earlier run (the
configure step's) and fails when the hooks have changed since.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# The start of a line up to the name: the return type, or nothing when the
# type is on the line above.
HEAD = re.compile(r"^[ \t]*((?:[A-Za-z_][A-Za-z0-9_ \t\*]*?)?)\b__wrap_([A-Za-z0-9_]+)[ \t]*\(", re.M)
NAME = re.compile(r"\b__wrap_([A-Za-z0-9_]*)")
DIRECTIVE = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|endif)\b", re.M)
NOT_CODE = re.compile(
    r"//[^\n]*"                       # line comment
    r"|/\*.*?\*/"                     # block comment
    r'|"(?:\\.|[^"\\\n])*"'           # string literal
    r"|'(?:\\.|[^'\\\n])*'",          # character literal
    re.S)


def code_only(text: str) -> str:
    """The text with comments and literals blanked, every line kept in place."""
    return NOT_CODE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def line_of(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def scan(path: Path, label: str):
    """(definitions, names, problems) of one source: definitions are
    (symbol, line, conditional); names are (symbol, line) of every other
    mention in code."""
    code = code_only(path.read_text(encoding="utf-8", errors="replace"))
    depth_at = []                      # (offset, #if depth after it)
    depth = 0
    for m in DIRECTIVE.finditer(code):
        depth += -1 if m.group(1) == "endif" else 1
        depth_at.append((m.start(), depth))

    def conditional(at: int) -> bool:
        current = 0
        for offset, value in depth_at:
            if offset > at:
                break
            current = value
        return current > 0

    definitions, problems, defined_at = [], [], set()
    for m in HEAD.finditer(code):
        depth, i = 1, m.end()
        while i < len(code) and depth:
            depth += {"(": 1, ")": -1}.get(code[i], 0)
            i += 1
        rest = code[i:].lstrip()
        if not rest.startswith("{"):
            continue                   # a declaration, or a call
        sym, line = m.group(2), line_of(code, m.start())
        defined_at.add(m.start(2))
        if re.search(r"\bstatic\b", m.group(1)):
            problems.append(f"{label}:{line}: __wrap_{sym} is static: the linker cannot give it {sym}'s callers")
            continue
        definitions.append((sym, line, conditional(m.start())))
    names = []
    for m in NAME.finditer(code):
        line = line_of(code, m.start())
        if not m.group(1):
            problems.append(f"{label}:{line}: __wrap_ is pasted to a macro's argument here: the hook's name cannot "
                            f"be read, write the function's name out")
        elif m.start(1) not in defined_at:
            names.append((m.group(1), line))
    return definitions, names, problems


def collect(sources, known=(), label=str):
    """(records, problems) for the sources of one build: records are
    (symbol, path, line, conditional), problems are the messages that must
    stop it. *known* are the symbols a generated file wraps; *label* names a
    path in the messages."""
    records, problems, where, mentions = [], [], {}, []
    for path in sources:
        path = Path(path)
        if not path.is_file():
            problems.append(f"{label(path)}: no such source")
            continue
        definitions, names, found = scan(path, label(path))
        problems += found
        mentions += [(sym, label(path), line) for sym, line in names]
        seen_here = set()
        for sym, line, conditional in definitions:
            if sym in seen_here:
                continue               # the same file's #if / #else arms
            seen_here.add(sym)
            if sym in where:
                problems.append(f"__wrap_{sym} is defined twice in this build: {where[sym]} and {label(path)}:{line}")
                continue
            where[sym] = f"{label(path)}:{line}"
            records.append((sym, path, line, conditional))
    for sym, file, line in mentions:
        if sym not in where and sym not in known:
            problems.append(f"{file}:{line}: __wrap_{sym} is named here, but no source of this build defines it")
    return records, problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("sources", nargs="*", type=Path)
    ap.add_argument("--sources-file", type=Path, help="one source per line, added to the ones given")
    ap.add_argument("--root", type=Path, help="folder the messages name the sources from")
    ap.add_argument("--known", default="", help="comma or semicolon separated symbols wrapped by a generated file")
    ap.add_argument("--check", type=Path, help="records of an earlier run: fail when they no longer hold")
    args = ap.parse_args()

    sources = list(args.sources)
    if args.sources_file:
        sources += [Path(line) for line in args.sources_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    root = args.root.resolve() if args.root else None
    known = {s for s in re.split(r"[;,]", args.known) if s.strip()}

    def label(path: Path) -> str:
        if root:
            try:
                return path.resolve().relative_to(root).as_posix()
            except ValueError:
                pass
        return path.as_posix()

    found, problems = collect(sources, known, label)
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        return 1
    records = [f"{sym}|{path.as_posix()}|{line}|{'conditional' if conditional else 'plain'}"
               for sym, path, line, conditional in found]
    if args.check:
        def hooks(lines):
            return {tuple(r.split("|")[:2]) for r in lines if r.strip()}
        before = hooks(args.check.read_text(encoding="utf-8").splitlines())
        now = hooks(records)
        if before != now:
            for sym, file in sorted(now - before):
                print(f"{label(Path(file))}: __wrap_{sym} is new since the build was configured", file=sys.stderr)
            for sym, file in sorted(before - now):
                print(f"{label(Path(file))}: __wrap_{sym} is gone since the build was configured", file=sys.stderr)
            print("Run CMake again on this build folder: the hooks are read when it configures.", file=sys.stderr)
            return 2
        return 0
    sys.stdout.reconfigure(newline="\n")   # CMake splits the records on "\n"
    print("\n".join(records))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
