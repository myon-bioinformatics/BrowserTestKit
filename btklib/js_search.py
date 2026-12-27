"""Inventory JavaScript files and locate literal imports in JS and HTML."""
from __future__ import annotations

import argparse, json, os, re
from html.parser import HTMLParser
from pathlib import Path

__all__ = ["js_search", "js_search_cli", "shared_js"]


_JS_ESCAPE = r"\\(?:\r\n|[\s\S])"
_JS_QUOTE = rf"""(?:"(?:{_JS_ESCAPE}|[^"\\\n])*"|'(?:{_JS_ESCAPE}|[^'\\\n])*')"""
_JS_GAP = r"(?:\s|/\*[\s\S]*?\*/|//[^\n]*(?:\n|$))*"
_JS_TOKENS = re.compile(
    r"//[^\n]*|/\*[\s\S]*?\*/|" + _JS_QUOTE + r"|`(?:\\.|[^`\\])*`|"
    r"(?<![\w$.])(?:import|export|require)\b"
)
_JS_DYNAMIC = re.compile(_JS_GAP + r"\(" + _JS_GAP + "(" + _JS_QUOTE + ")" + _JS_GAP + r"(?=[,)])")
_JS_STATIC = re.compile(
    _JS_GAP + r"(?:(?:[\w$]+" + _JS_GAP + r"(?:," + _JS_GAP + r")?)?"
    r"(?:\{[^{};]*\}|\*(?:" + _JS_GAP + r"as\s+[\w$]+)?)?" + _JS_GAP + r"\bfrom\b" + _JS_GAP + r")?"
    + "(" + _JS_QUOTE + ")"
)


def _js_references(source, first_line=1):
    from bisect import bisect_left
    newlines = [m.start() for m in re.finditer("\n", source)]
    for token in _JS_TOKENS.finditer(source):
        if token.group() not in ("import", "export", "require"):
            continue
        if token.group() == "require":
            match = _JS_DYNAMIC.match(source, token.end())
            kind = "require"
        else:
            match = _JS_DYNAMIC.match(source, token.end()) if token.group() == "import" else None
            kind = "dynamic-import" if match else "static-import"
            match = match or _JS_STATIC.match(source, token.end())
        if match:
            yield first_line + bisect_left(newlines, token.start()), kind, match[1][1:-1]


class _ScriptTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.inline = False

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "link" and "modulepreload" in (attr.get("rel") or "").lower().split() and attr.get("href"):
            self.refs.append((self.getpos()[0], "modulepreload", attr["href"]))
        if tag == "script":
            mime = (attr.get("type") or "").lower().split(";")[0].strip()
            executable = mime in ("", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript")
            self.inline = executable and "src" not in attr
            if executable and attr.get("src"):
                self.refs.append((self.getpos()[0], "script-src", attr["src"]))

    def handle_data(self, data):
        if self.inline:
            self.refs.extend(_js_references(data, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag == "script":
            self.inline = False


def _js_rows(root, needle, *, inventory):
    def raise_error(error):
        raise error

    for directory, dirs, names in os.walk(root, onerror=raise_error):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", "__pycache__"))
        for name in sorted(names):
            path = Path(directory, name)
            ext = path.suffix.lower()
            if ext not in (".js", ".mjs", ".cjs", ".html", ".htm") or path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            data = path.read_bytes()
            source = data.decode("utf-8-sig", errors="replace")
            if ext in (".html", ".htm"):
                parser = _ScriptTags()
                parser.feed(source)
                parser.close()
                refs = parser.refs
            else:
                if inventory and needle in rel.casefold():
                    yield "files", {"path": rel, "bytes": len(data)}
                if inventory and needle:
                    for line, value in enumerate(source.splitlines(), 1):
                        if needle in value.casefold():
                            yield "matches", {"path": rel, "line": line}
                refs = _js_references(source)
            for line, kind, target in refs:
                if needle in rel.casefold() or needle in target.casefold():
                    yield "references", {"path": rel, "line": line, "kind": kind, "target": target}


def js_search(root, query="", *, limit=100):
    """Inventory local JS files and literal loading references. The search is case-insensitive."""
    root = Path(root)
    if not root.is_dir() or limit < 1:
        raise ValueError("root must be a directory and limit must be positive")
    groups = {"files": [], "references": [], "matches": []}
    counts = dict.fromkeys(groups, 0)
    for group, row in _js_rows(root, query.casefold(), inventory=True):
        counts[group] += 1
        if len(groups[group]) < limit:
            groups[group].append(row)
    return {"counts": counts, "limit": limit, **groups}


def shared_js(roots, query="", *, limit=100):
    """Find identical literal external browser script URLs in distinct project directories."""
    projects = [Path(entry) for entry in roots]
    resolved = [project.resolve() for project in projects]
    if len(projects) < 2 or limit < 1:
        raise ValueError("provide at least two project directories and a positive limit")
    for index, path in enumerate(resolved):
        if not path.is_dir():
            raise ValueError(f"not a directory: {projects[index]}")
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in resolved[:index]):
            raise ValueError("project directories must be distinct and must not overlap")

    urls = {}
    for project in projects:
        for _, ref in _js_rows(project, query.casefold(), inventory=False):
            url = ref["target"]
            if ref["kind"] == "require" or not re.match(r"^(?:https?:)?//[^/?#\s]+", url, re.I):
                continue
            uses = urls.setdefault(url, {})
            entry = uses.setdefault(str(project), {"count": 0, "locations": []})
            entry["count"] += 1
            if len(entry["locations"]) < limit:
                entry["locations"].append({k: ref[k] for k in ("path", "line", "kind")})

    shared = [{"url": url, "projects": uses} for url, uses in urls.items() if len(uses) > 1]
    shared.sort(key=lambda row: (-len(row["projects"]), row["url"]))
    return {"shared_count": len(shared), "shared": shared[:limit], "limit": limit}


def js_search_cli(argv):
    parser = argparse.ArgumentParser(prog="python -m btklib.js_search", description=js_search.__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("query", nargs="?", default="")
    parser.add_argument("--limit", type=int, default=100, help="maximum returned rows per category")
    parser.add_argument("--shared-with", type=Path, action="append", metavar="PROJECT",
                        help="compare literal external script URLs with another project (repeatable)")
    args = parser.parse_args(argv)
    try:
        if args.shared_with:
            report = shared_js([args.root, *args.shared_with], args.query, limit=args.limit)
        else:
            report = js_search(args.root, args.query, limit=args.limit)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0



def main(argv=None) -> int:
    return js_search_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
