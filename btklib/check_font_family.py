#!/usr/bin/env python3
"""Check that generated pages and Plotly figures ask for Meiryo first.

    python -S -m btklib.check_font_family FILE_OR_DIR [...]    # .html .css .js .json (a directory is searched)
    python -S -m btklib.check_font_family artifact.tar          # 📦 a Pages artifact, read in place

It reads the text, not a browser: every CSS `font-family` / `font:` shorthand and every Plotly
`family` must start with Meiryo, `inherit`, `var(...)` or be a monospace stack (code, pre, kbd).
`system-ui`, `-apple-system`, `Segoe UI` and a bare `sans-serif` fail, and so does a Plotly figure that sets
no family (Plotly would use "Open Sans"). A bundled plotly.js is skipped. What a browser actually renders on a given
OS is recorded by platform_probe (`fonts.meiryo`, `fonts.body_family`); this checks what was asked for.
Output is bounded. Exit codes: 0 every declaration passes; 1 a problem found, or no font
declaration at all; 2 input error.
"""
from __future__ import annotations

import argparse, json, re, sys, tarfile
from html.parser import HTMLParser
from pathlib import Path

SUFFIXES = {".html", ".htm", ".css", ".js", ".json"}
MAX_BYTES = 32 * 1024 * 1024
MAX_SHOWN = 20
MEIRYO = {"meiryo", "メイリオ"}

# A value runs to `;` `}` or the end of the line. A quoted family name may contain spaces but never `<` `>` `;`,
# so the closing quote of style="..." is not mistaken for the start of one.
VALUE = r"""((?:"[^"<>;\n]*"|'[^'<>;\n]*'|[^;}"'\n])+)"""
CSS_FAMILY = re.compile(r"(?<![\w-])font-family\s*:\s*" + VALUE, re.I)
# font:16px/1.65 Meiryo,... — the families follow the size.
CSS_SHORTHAND = re.compile(r"(?<![\w-])font\s*:\s*[^;}\n]*?\d(?:px|pt|em|rem|%)(?:/[\w.]+)?\s+" + VALUE, re.I)
# JSON `"family": "..."` and JS `family:'...'` (Plotly font objects); not `font-family`.
PLOTLY_FAMILY = re.compile(r"""(?<![\w-])["']?family["']?\s*:\s*(["'])((?:\\.|(?!\1).)*)\1""")
PLOTLY_CALL = re.compile(r"\bPlotly\s*\.\s*(?:newPlot|react|plot)\s*\(")
SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S | re.I)


def reason(stack: str) -> str | None:
    """None when the stack is acceptable, otherwise why not."""
    value = re.sub(r"!important", "", stack, flags=re.I).strip().strip("\"'\\;").strip()
    if value.lower() == "inherit" or value.lower().startswith("var("):
        return None
    names = [n.strip().strip("\"'\\").strip().lower() for n in value.split(",")]
    if names[0] in MEIRYO or "monospace" in names:  # Meiryo is proportional, so code stacks stay monospace
        return None
    return f"starts with {names[0] or '(empty)'!r}, not Meiryo"


def strip_bundles(text: str) -> str:
    """Blank an inlined plotly.js (it carries its own Open Sans defaults), keeping line numbers."""
    def blank(m: re.Match) -> str:
        body = m.group(1)
        if "plotly.js" in body[:600].lower():
            return m.group(0)[:m.start(1) - m.start()] + "\n" * body.count("\n") + "</script>"
        return m.group(0)
    return SCRIPT.sub(blank, text) if "plotly.js" in text.lower() else text


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


# HTML attribute parsing gives the browser's actual decoded style value. A
# quoted CSS family can be serialized as &#x27;Meiryo&#x27; in an attribute;
# raw CSS matching must not stop at the entity's semicolon.
_ATTR = re.compile(r"""\s+([^\s"'<>/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+)))?""")


def inline_styles(text: str):
    """Return decoded real style attributes and blank their raw source spans.

    Keep the existing scanner for CSS/JS, text and declarations elsewhere.
    Only actual start tags are eligible; HTML examples and scripts retain
    their raw text. Masking preserves every original newline/line number.
    """
    offsets = [0]
    offsets.extend(m.end() for m in re.finditer("\n", text))
    spans, styles = [], []

    class Styles(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)

        def handle_starttag(self, tag, attrs):
            raw = self.get_starttag_text()
            decoded = [value for name, value in attrs if name == "style" and value is not None]
            if not decoded:
                return
            matches = [m for m in _ATTR.finditer(raw) if m.group(1).lower() == "style"
                       and any(m.group(i) is not None for i in (2, 3, 4))]
            if len(matches) != len(decoded):
                return  # Malformed input retains the ordinary, fail-closed scanner.
            line, col = self.getpos()
            for m, value in zip(matches, decoded):
                group = next(i for i in (2, 3, 4) if m.group(i) is not None)
                begin, end = m.span(group)
                start = offsets[line-1] + col
                spans.append((start + begin, start + end))
                styles.append((line + raw.count("\n", 0, begin), value))

        def handle_startendtag(self, tag, attrs):
            self.handle_starttag(tag, attrs)

    parser = Styles()
    parser.feed(text)
    parser.close()
    parts, start = [], 0
    for left, right in spans:
        parts.extend((text[start:left], "".join("\n" if c == "\n" else " " for c in text[left:right])))
        start = right
    parts.append(text[start:])
    return "".join(parts), styles


def scan(text: str, suffix: str) -> tuple[int, list[tuple[int, str]]]:
    """(declarations seen, [(line, problem)])."""
    if suffix == ".json":
        try:
            spec = json.loads(text)
        except ValueError:
            pass  # Preserve the text scanner for non-JSON script fragments.
        else:
            seen, problems = 0, []

            def visit(value, parent=""):
                # Plotly keeps a family only inside a font object (font, textfont, tickfont, hoverlabel.font, …);
                # a "family" anywhere else is ordinary data (a word class, a taxonomy) and not a typeface.
                nonlocal seen
                if isinstance(value, dict):
                    for key, child in value.items():
                        if key == "family" and isinstance(child, str) and parent.lower().endswith("font"):
                            seen += 1
                            why = reason(child)
                            if why:
                                problems.append((1, f"plotly family: {child.strip()[:80]} ({why})"))
                        visit(child, key)
                elif isinstance(value, list):
                    for child in value:
                        visit(child, parent)

            visit(spec)
            if isinstance(spec, dict) and isinstance(spec.get("data"), list):
                layout = spec.get("layout")
                font = layout.get("font") if isinstance(layout, dict) else None
                family = font.get("family") if isinstance(font, dict) else None
                if not isinstance(family, str) or not family.strip():
                    problems.append((1, "Plotly spec has no layout.font.family (Plotly's default is Open Sans)"))
            return seen, problems
    text = strip_bundles(text)
    text, styles = inline_styles(text) if suffix in (".html", ".htm") else (text, [])
    seen, problems = 0, []
    for line, style in styles:
        for pattern, kind in ((CSS_FAMILY, "font-family"), (CSS_SHORTHAND, "font")):
            for m in pattern.finditer(style):
                seen += 1
                why = reason(m.group(1))
                if why:
                    problems.append((line + line_of(style, m.start()) - 1,
                                     f"{kind}: {m.group(1).strip()[:80]} ({why})"))
    for pattern, kind in ((CSS_FAMILY, "font-family"), (CSS_SHORTHAND, "font"), (PLOTLY_FAMILY, "plotly family")):
        for m in pattern.finditer(text):
            value = m.group(2) if pattern is PLOTLY_FAMILY else m.group(1)
            if pattern is PLOTLY_FAMILY and value.strip().startswith("+"):
                continue  # "… family: "+name+"…": a closing quote then concatenation, not a family value
            seen += 1
            why = reason(value)
            if why:
                problems.append((line_of(text, m.start()), f"{kind}: {value.strip()[:80]} ({why})"))
    plotly_families = sum(1 for m in PLOTLY_FAMILY.finditer(text) if not m.group(2).strip().startswith("+"))
    if suffix in {".html", ".htm", ".js"} and PLOTLY_CALL.search(text) and not plotly_families:
        problems.append((1, "Plotly is used but no figure font family is set (Plotly's default is Open Sans)"))
    return seen, problems


def _read(path: Path) -> str:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError(f"{path}: larger than {MAX_BYTES // 1024 // 1024} MB")
    return path.read_text(encoding="utf-8", errors="replace")


def files(args: list[str]) -> list[tuple[str, str, object]]:
    """(label, suffix, read) for every file to check: a directory is searched, and a .tar (a Pages artifact as
    upload-pages-artifact makes it) is read in place, member by member, without extracting."""
    out = []
    for raw in args:
        path = Path(raw)
        if path.is_dir():
            out += [(str(p), p.suffix.lower(), lambda p=p: _read(p))
                    for p in sorted(path.rglob("*")) if p.is_file() and p.suffix.lower() in SUFFIXES]
        elif path.is_file() and path.suffix.lower() == ".tar":
            with tarfile.open(path) as archive:
                for member in archive.getmembers():
                    suffix = Path(member.name).suffix.lower()
                    if not member.isfile() or suffix not in SUFFIXES:
                        continue
                    if member.size > MAX_BYTES:
                        raise ValueError(f"{raw}:{member.name}: larger than {MAX_BYTES // 1024 // 1024} MB")
                    text = archive.extractfile(member).read().decode("utf-8", errors="replace")
                    out.append((f"{raw}:{member.name}", suffix, lambda text=text: text))
        elif path.is_file():
            out.append((str(path), path.suffix.lower(), lambda path=path: _read(path)))
        else:
            raise ValueError(f"{raw}: no such file or directory")
    if not out:
        raise ValueError("no files to check")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check_font_family.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="+", metavar="FILE_OR_DIR", help=".html .css .js .json, a directory to search, or a .tar Pages artifact")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:          # keep "return the exit code": 0 for --help, 2 for no input
        return int(stop.code or 0)
    try:
        paths = files(args.paths)
        total, found = 0, []
        for label, suffix, read in paths:
            seen, problems = scan(read(), suffix)
            total += seen
            found += [(label, line, why) for line, why in problems]
    except (OSError, ValueError, tarfile.TarError) as error:
        print(f"check_font_family: {error}", file=sys.stderr)
        return 2
    for path, line, why in found[:MAX_SHOWN]:
        print(f"{path}:{line}: {why}")
    if len(found) > MAX_SHOWN:
        print(f"... {len(found) - MAX_SHOWN} more")
    if not total and not found:
        print(f"no font declarations in {len(paths)} files: nothing asks for Meiryo")
        return 1
    print(f"{'fail' if found else 'pass'} {len(paths)} files, {total} font declarations, {len(found)} problems")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
