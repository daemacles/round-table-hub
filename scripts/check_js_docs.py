# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To leave files out of this check, name them in its ignore file,
#   .js-docs-ignore. To change this file for every project, report it: see
#   section 12 of docs/SOFTWARE-ENGINEERING.md.
"""Check that JavaScript and TypeScript declarations have doc comments. Fail on any finding.

docs/COMMENTING.md asks for a header comment on every file and a doc comment on every
non-trivial function and type. No linter this project installs requires doc comments in
these languages, so this script checks the mechanical part:

    - every file starts with a comment, which is the file's header and never counts as
      the doc comment of the declaration below it;
    - every function and class declared at the top level of a file, every function assigned
      to a top-level `const`, `let` or `var`, and every exported TypeScript `interface`,
      `type`, `enum` and `namespace`, has a `/** ... */` comment directly above it;
    - so has every method of a top-level class, except a private one, a setter, and a
      constructor without parameters;
    - the comment of a function or method names each plain parameter in a `@param` line.

A private method is one named with `#` or marked `private` or `protected`. A destructured
parameter and TypeScript's `this` parameter need no `@param` line. A comment that holds
`@inheritDoc` or `@override` needs none at all. Decorator lines may stand between the
comment and the declaration. Of TypeScript overloads, several declarations of one function
or method, only the first is checked. Functions declared inside other functions are not
checked.

Usage:
    python3 scripts/check_js_docs.py [DIRECTORY]      # default: the current directory

Files read: `.js`, `.mjs`, `.cjs`, `.jsx`, `.ts`, `.mts`, `.cts` and `.tsx` files that git
tracks or would add, below DIRECTORY; outside a git repository, every such file outside
dot-folders and `node_modules`. Left out: TypeScript declaration files (`.d.ts`) and
minified files (`.min.js`); the files the dexiotites installer owns (the paths in the
`files` table of `.dexiotites.json`), as every check script the installer ships leaves them
out; and files matching a pattern in `.js-docs-ignore`, one pattern per line. A pattern
ending in `/` names a folder; any other is a shell pattern matched against the whole
relative path.

Limit: text between JSX tags is read as code. A quote or `//` in such text can hide the
rest of its line from this check.

Prints one line per finding. A run with no findings prints how many files it read, or
`js docs: no files to check` when it read none, so a check that read nothing cannot be
taken for one that passed. Exit codes: 0 no findings; 1 findings; 2 the directory does not
exist. Requires Python 3.9 or newer.

Installed by the dexiotites installer and replaced on update: do not edit this copy. To report
a fault in it, see docs/SOFTWARE-ENGINEERING.md section 12.
"""

from __future__ import annotations

import fnmatch
import json
import re
import subprocess
import sys
from pathlib import Path

SUFFIXES = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
IGNORE_FILE = ".js-docs-ignore"
MANIFEST = ".dexiotites.json"
# Stands, in masked text, where a `/** ... */` comment ended.
DOC_END = "\x01"
_REGEX_AFTER = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw",
                "case", "do", "else", "yield", "await"}
_WORD = re.compile(r"[A-Za-z_$][\w$]*|\.?\d[\w.]*")
_NAME = r"[A-Za-z_$][\w$]*"
_FUNCTION = re.compile(rf"(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?function\b\s*\*?\s*({_NAME})?")
_CLASS = re.compile(rf"(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?class\s+({_NAME})")
_VARIABLE = re.compile(rf"(?:export\s+)?(?:declare\s+)?(?:const|let|var)\s+({_NAME})\s*(?::[^=;\n]+)?=\s*(?:async\s+)?")
_TS_TYPE = re.compile(rf"export\s+(?:declare\s+)?(?:interface|type|enum|namespace|const\s+enum)\s+({_NAME})")
_MEMBER = re.compile(rf"((?:(?:public|private|protected|static|async|override|readonly|abstract|get|set)\s+)*)"
                     rf"\*?\s*(#?{_NAME})\s*(?=[(<])")
_NOT_MEMBERS = {"if", "for", "while", "switch", "catch", "return", "function", "new", "super", "await", "typeof"}
_PARAM_TAG = re.compile(r"@param\b")
_PARAM_NAME = re.compile(rf"\s*\[?({_NAME})")


def mask(src: str) -> tuple[str, dict[int, str]]:
    """Blank out everything in a source text that is not code, keeping every position.

    Args:
        src: Full source text of a JavaScript or TypeScript file.

    Returns:
        A text of the same length with the same line breaks, in which comments and the
        contents of strings, template literals and regular expressions are spaces, and
        `DOC_END` stands at the last character of each `/** ... */` comment. Also a mapping
        from the position of each `DOC_END` to that comment's text.

    A `/` starts a regular expression when what precedes it cannot end an expression, and
    a closing `/` follows on the same line. Code inside a template literal's `${...}` is
    blanked with the rest of the template.
    """
    out = list(src)
    docs: dict[int, str] = {}
    i, n, last = 0, len(src), ""

    def blank(start: int, end: int) -> None:
        for k in range(start, min(end, n)):
            if out[k] != "\n":
                out[k] = " "

    def template_end(start: int) -> int:
        """Return the index after the template literal that opens at `start`."""
        j, depth = start + 1, 0
        while j < n:
            if src[j] == "\\":
                j += 2
            elif src.startswith("${", j):
                depth, j = depth + 1, j + 2
            elif src[j] == "{" and depth:
                depth, j = depth + 1, j + 1
            elif src[j] == "}" and depth:
                depth, j = depth - 1, j + 1
            elif src[j] == "`" and depth:
                j = template_end(j)
            elif src[j] == "`":
                return j + 1
            else:
                j += 1
        return n

    while i < n:
        ch = src[i]
        if src.startswith("//", i):
            end = src.find("\n", i)
            end = n if end == -1 else end
            blank(i, end)
            i = end
        elif src.startswith("/*", i):
            end = src.find("*/", i + 2)
            end = n if end == -1 else end + 2
            blank(i, end)
            if src.startswith("/**", i) and not src.startswith("/**/", i):
                out[end - 1] = DOC_END
                docs[end - 1] = src[i:end]
            i = end
        elif ch in "\"'":
            j = i + 1
            while j < n and src[j] != "\n" and src[j] != ch:
                j += 2 if src[j] == "\\" else 1
            blank(i + 1, j)
            i, last = min(j + 1, n), "literal"
        elif ch == "`":
            end = template_end(i)
            blank(i + 1, end - 1)
            i, last = end, "literal"
        elif ch == "/" and last in ("", "punct", "keyword"):
            j, in_class = i + 1, False
            while j < n and src[j] != "\n" and (in_class or src[j] != "/"):
                if src[j] == "\\":
                    j += 1
                elif src[j] in "[]":
                    in_class = src[j] == "["
                j += 1
            if j < n and src[j] == "/":
                blank(i + 1, j)
                i, last = j + 1, "literal"
            else:
                i, last = i + 1, "punct"
        elif ch.isspace():
            i += 1
        else:
            word = _WORD.match(src, i)
            if word:
                i, last = word.end(), ("keyword" if word.group(0) in _REGEX_AFTER else "word")
            else:
                i, last = i + 1, ("close" if ch in ")]" else "punct")
    return "".join(out), docs


def documented_parameters(doc: str) -> set[str]:
    """Collects the parameter names a doc comment has `@param` lines for.

    Args:
        doc: The text of one `/** ... */` comment.

    Returns:
        The name after each `@param`, read past a `{type}` when there is one. The type may
        hold braces of its own, as in `{Array<{ id: string }>}`. A name in `[name]` or
        `[name=default]` counts.
    """
    names: set[str] = set()
    for tag in _PARAM_TAG.finditer(doc):
        at = tag.end()
        while at < len(doc) and doc[at] in " \t":
            at += 1
        if at < len(doc) and doc[at] == "{":
            end = _closing(doc, at)
            if end == -1:
                continue
            at = end + 1
        name = _PARAM_NAME.match(doc, at)
        if name:
            names.add(name.group(1))
    return names


def _closing(text: str, start: int) -> int:
    """Return the index of the bracket that closes the one at `start`, or -1."""
    pairs = {"(": ")", "[": "]", "{": "}", "<": ">"}
    opener, closer, depth = text[start], pairs[text[start]], 0
    for k in range(start, len(text)):
        if text[k] == opener:
            depth += 1
        elif text[k] == closer and not (closer == ">" and text[k - 1] == "="):
            depth -= 1
            if not depth:
                return k
    return -1


def parameter_names(params: str) -> list[str]:
    """Lists the plain parameter names in the text between a function's parentheses.

    Args:
        params: Masked source text of a parameter list, without the outer parentheses.

    Returns:
        The name of each parameter that is a single identifier, in order. A destructured
        parameter and TypeScript's `this` are left out. Modifiers such as `public` and the
        rest marker `...` are dropped.
    """
    parts, depth, current = [], 0, ""
    for ch in params:
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>" and depth:
            depth -= 1
        if ch == "," and not depth:
            parts.append(current)
            current = ""
        else:
            current += ch
    names = []
    for part in [*parts, current]:
        words = re.match(rf"\s*(?:@{_NAME}(?:\([^)]*\))?\s*)*(?:\.\.\.)?\s*((?:(?:public|private|protected|readonly|override)\s+)*)({_NAME})", part)
        if words and words.group(2) != "this":
            names.append(words.group(2))
    return names


def _documented(text: str, docs: dict[int, str], start: int, header: int) -> str | None:
    """Return the doc comment directly above the declaration at `start`, or None.

    Decorator lines between the comment and the declaration are skipped. The comment that
    ends at `header` is the file's header and is not returned.
    """
    k = start
    while True:
        k -= 1
        while k >= 0 and text[k].isspace():
            k -= 1
        if k < 0:
            return None
        if text[k] == DOC_END:
            return docs[k] if k != header else None
        line_start = text.rfind("\n", 0, k) + 1
        if not text[line_start:k + 1].lstrip().startswith("@"):
            return None
        k = line_start


def check_text(src: str, label: str) -> list[str]:
    """Checks one file's text against the rules in the file header.

    Args:
        src: Full source text of the file.
        label: The file's path as it should appear in the messages.

    Returns:
        One message per finding, `label:line: text`, in file order.
    """
    text, docs = mask(src)
    findings: list[tuple[int, str]] = []
    body = src[src.find("\n") + 1:] if src.startswith("#!") else src
    if not body.lstrip().startswith(("/*", "//")):
        findings.append((1, "the file must start with a header comment"))
    first = len(src) - len(body.lstrip())
    header = min((end for end, doc in docs.items() if end - len(doc) + 1 == first), default=-1)

    depth_at = []                   # brace depth before each character
    depth = 0
    for ch in text:
        depth_at.append(depth)
        depth += {"{": 1, "}": -1}.get(ch, 0)

    def line_of(pos: int) -> int:
        return text.count("\n", 0, pos) + 1

    seen: set[str] = set()          # functions and methods already checked: see overloads

    def require(start: int, what: str, params: list[str] | None) -> None:
        if what in seen:
            return
        if what.startswith(("function", "method")):
            seen.add(what)
        doc = _documented(text, docs, start, header)
        if doc is None:
            findings.append((line_of(start), f"{what} has no `/** */` doc comment"))
        elif params and not re.search(r"@inheritDoc|@override", doc):
            named = documented_parameters(doc)
            for name in params:
                if name not in named:
                    findings.append((line_of(start), f"{what} has no `@param {name}` line"))

    def params_after(pos: int) -> tuple[list[str] | None, int]:
        """Read the parameter list that starts at or after `pos`; return names and its end."""
        k = pos
        while k < len(text) and text[k].isspace():
            k += 1
        if k < len(text) and text[k] == "<":
            k = _closing(text, k) + 1
        if k >= len(text) or text[k] != "(":
            return None, pos
        end = _closing(text, k)
        return (parameter_names(text[k + 1:end]), end + 1) if end != -1 else (None, pos)

    for match in re.finditer(r"^[ \t]*(?=\S)", text, re.MULTILINE):
        start = match.end()
        if depth_at[start] == 0:
            found = _FUNCTION.match(text, start)
            if found:
                params, _ = params_after(found.end())
                require(start, f"function `{found.group(1) or 'default'}`", params)
                continue
            found = _CLASS.match(text, start)
            if found:
                require(start, f"class `{found.group(1)}`", None)
                brace = text.find("{", found.end())
                close = _closing(text, brace) if brace != -1 else -1
                if close != -1:
                    for member in re.finditer(r"^[ \t]*(?=\S)", text[:close], re.MULTILINE):
                        at = member.end()
                        if at > brace and depth_at[at] == 1:
                            _check_member(text, at, found.group(1), require, params_after)
                continue
            found = _TS_TYPE.match(text, start)
            if found:
                require(start, f"type `{found.group(1)}`", None)
                continue
            found = _VARIABLE.match(text, start)
            if found:
                rest = found.end()
                if text.startswith("function", rest):
                    params, _ = params_after(text.find("(", rest))
                    require(start, f"function `{found.group(1)}`", params)
                    continue
                params, end = params_after(rest)
                arrow = re.match(r"\s*(?::[^=;{]+)?=>", text[end:]) if params is not None else None
                single = re.match(rf"({_NAME})\s*=>", text[rest:])
                if arrow:
                    require(start, f"function `{found.group(1)}`", params)
                elif single:
                    require(start, f"function `{found.group(1)}`", [single.group(1)])
    return [f"{label}:{line}: {message}" for line, message in sorted(findings, key=lambda found: found[0])]


def _check_member(text: str, at: int, owner: str, require, params_after) -> None:
    """Checks one line of a class body, if it declares a method that needs a doc comment.

    Args:
        text: The masked file text.
        at: Index of the first character of the line's code.
        owner: Name of the class, for messages.
        require: The callback of `check_text` that records a finding.
        params_after: The callback of `check_text` that reads a parameter list.
    """
    found = _MEMBER.match(text, at)
    if not found:
        return
    modifiers, name = found.group(1).split(), found.group(2)
    if name in _NOT_MEMBERS or name.startswith("#") or {"private", "protected", "set"} & set(modifiers):
        return
    params, end = params_after(found.end())
    if params is None:
        return
    after = re.match(r"\s*(?::[^{;=]+)?\s*([{;])", text[end:])
    if not after or (name == "constructor" and not params):
        return
    require(at, f"method `{owner}.{name}`", params)


def ignore_patterns(root: Path) -> list[str]:
    """Reads the patterns of files this check leaves out.

    Args:
        root: The checked directory, which may hold a `.js-docs-ignore` file.

    Returns:
        The file's patterns, without comments and blank lines. Empty when there is no file.
    """
    try:
        lines = (root / IGNORE_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def installed_files(root: Path) -> set[str]:
    """Lists the files the dexiotites installer owns in a project.

    Args:
        root: The checked directory, which may hold a `.dexiotites.json` manifest.

    Returns:
        The paths in the manifest's `files` table, relative to `root`. Empty when there is no
        manifest or it cannot be read.
    """
    try:
        manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    files = manifest.get("files") if isinstance(manifest, dict) else None
    return set(files) if isinstance(files, dict) else set()


def js_files(root: Path) -> list[Path]:
    """Lists the JavaScript and TypeScript files to check below a directory, in a stable order.

    Args:
        root: The directory to search.

    Returns:
        Paths relative to `root`: the files with a suffix in `SUFFIXES` that git tracks or
        would add, or every such file outside dot-folders and `node_modules` when `root` is
        not in a git repository. Declaration files, minified files, files from
        `installed_files` and files matching a pattern from `ignore_patterns` are left out.
    """
    try:
        listed = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, check=False)
        tracked = listed.returncode == 0
    except OSError:
        tracked = False
    if tracked:
        paths = [Path(line) for line in listed.stdout.splitlines() if line]
    else:
        paths = [p.relative_to(root) for p in root.rglob("*")
                 if not any(part.startswith(".") or part == "node_modules"
                            for part in p.relative_to(root).parts[:-1])]
    skip, owned = ignore_patterns(root), installed_files(root)

    def wanted(path: Path) -> bool:
        name = path.as_posix()
        if path.suffix not in SUFFIXES or name.endswith((".d.ts", ".d.mts", ".d.cts", ".min.js")):
            return False
        if name in owned or not (root / path).is_file():
            return False
        for pattern in skip:
            if pattern.endswith("/") and name.startswith(pattern):
                return False
            if fnmatch.fnmatchcase(name, pattern):
                return False
        return True

    return sorted(p for p in paths if wanted(p))


def main(argv: list[str]) -> int:
    """Checks every JavaScript and TypeScript file below the directory named on the command line.

    Args:
        argv: The command-line arguments after the script name: at most one directory.

    Returns:
        The process exit status described in the file header.
    """
    root = Path(argv[0] if argv else ".")
    if not root.is_dir():
        print(f"check_js_docs: not a directory: {root}", file=sys.stderr)
        return 2
    files = js_files(root)
    findings: list[str] = []
    for rel in files:
        text = (root / rel).read_text(encoding="utf-8", errors="replace")
        findings += check_text(text, rel.as_posix())
    if findings:
        print("\n".join(findings))
        print(f"\n{len(findings)} finding(s). Write the missing documentation; see docs/COMMENTING.md "
              "section 6. Never silence a finding with placeholder text.")
        return 1
    if not files:
        print("js docs: no files to check")
    else:
        print(f"js docs: no findings ({len(files)} file{'' if len(files) == 1 else 's'})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
