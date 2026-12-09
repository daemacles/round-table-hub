#!/usr/bin/env python3
# dexiotites:managed. The dexiotites installer owns this file and replaces it
#   on update. An edit made here is reported as a conflict and stops the update.
#   To change this skill for this project alone, copy its folder under another
#   name and edit the copy; the installer's --no-skill option leaves this one
#   out. To change this file for every project, report it: see section 12 of
#   docs/SOFTWARE-ENGINEERING.md.
"""Verify that a source change touched only comments.

Each changed source file is compared with its version at a git revision. Comments are
stripped from both versions first; for Python that includes docstrings. The code that is
left is tokenized, so whitespace and line wrapping around comments do not count as
differences. String and character literals are kept verbatim, except that comments inside
a Kotlin `${...}` template expression are stripped. Any remaining difference means code
changed.

Line breaks are ignored except where the language gives them meaning: in Kotlin, a
line break outside `(...)` and `[...]` can end a statement, so it is kept as a token
there and moving code across such a break counts as a code change. In C++ the end of a
preprocessor directive is kept in the same way, and in JavaScript and TypeScript a line
break outside `(...)` and `[...]`, where it can end a statement.

Usage:
    python3 comment_diff_check.py                         # all files changed vs HEAD
    python3 comment_diff_check.py --base main             # compare against another revision
    python3 comment_diff_check.py --strict path/to/A.kt   # fail on NEW or SKIP files too

Exit status: 0 if every checked file is comment-only, 1 if code changed, 2 on usage or
git errors. Under --strict a NEW or SKIP file also gives 1.

Supported file types: .kt and .kts for Kotlin, .rs for Rust, .py for Python, .lua for Lua,
and .cpp, .cc, .cxx, .hpp, .hh, .hxx, .ipp and .h for C++, .js, .mjs and .cjs for
JavaScript, and .ts, .mts and .cts for TypeScript. Files with JSX, .jsx and .tsx, are not
supported: text between JSX tags follows other rules, and reading it as code could pass a
change to it as a comment.
Other files report SKIP. A file that is untracked or newly added has no base version and
reports NEW.
Requires Python 3.9 or newer.
"""

from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from pathlib import Path

C_LIKE = {".kt", ".kts", ".rs"}
LUA = {".lua"}
CPP = {".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".ipp", ".h"}
JS = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}

# Separates identifiers/numbers from punctuation so wrapping `f(a, b)` across lines
# to comment individual parameters keeps the exact same token stream, while preserving
# multi-character operators (`==`, `->`, `?.`, `+=`, `..=`, `~=`, etc.).
TOKEN_RE = re.compile(
    r"\w+|===|!==|==|!=|~=|<=|>=|&&|\|\||->|=>|::|\.\.\.|\.\.=?|<<=?|>>=?|\?[.:]|!!|[+\-*/%&|^]=|\+\+|--|\S"
)

# Token standing for a meaningful (Kotlin statement-separating) line break. No code or
# literal token can equal it: TOKEN_RE never matches whitespace, and literals keep quotes.
NL = "\n"


def strip_c_like(src: str, rust: bool) -> list[str]:
    """Return the code of a Kotlin or Rust file as tokens with comments removed.

    Args:
        src: Full source text of the file.
        rust: True for Rust lexical rules (raw `r#""#`/`br#""#`/`cr#""#` strings,
            lifetimes); False for Kotlin rules (triple-quoted raw strings, `${...}` and
            multi-dollar string templates, meaningful line breaks).

    Returns:
        Ordered list of code and literal tokens. Block comments nest in both languages.
        For Kotlin, each run of meaningful line breaks becomes one `NL` token, so adding
        comment lines between statements does not change the stream.
    """
    tokens, _ = _scan_c_like(src, 0, rust=rust, stop_on_rbrace=False)
    if rust:
        return tokens
    collapsed: list[str] = []
    for tok in tokens:
        if tok == NL and (not collapsed or collapsed[-1] == NL):
            continue
        collapsed.append(tok)
    while collapsed and collapsed[-1] == NL:
        collapsed.pop()
    return collapsed


def _scan_c_like(src: str, i: int, rust: bool, stop_on_rbrace: bool) -> tuple[list[str], int]:
    """Scan Kotlin/Rust code from index `i`, optionally stopping at a matching `}`.

    For Kotlin, open brackets are tracked so that a line break emits an `NL` token only
    where Kotlin treats it as a possible statement end. That is at top level and directly
    inside braces, which covers class, function and lambda bodies. It is not inside
    parentheses or square brackets.
    """
    tokens: list[str] = []
    buf: list[str] = []
    n = len(src)
    brace_depth = 1 if stop_on_rbrace else 0
    open_brackets: list[str] = []                          # Kotlin only

    def flush() -> None:
        if buf:
            tokens.extend(TOKEN_RE.findall("".join(buf)))
            buf.clear()

    def track(ch: str) -> None:
        if ch in "([{":
            open_brackets.append(ch)
        elif ch in ")]}" and open_brackets:
            open_brackets.pop()

    while i < n:
        c = src[i]
        two = src[i:i + 2]
        if two == "//":                                   # line comment (incl. ///, //!)
            j = src.find("\n", i)
            i = n if j < 0 else j
            buf.append(" ")
        elif two == "/*":                                 # nested block comment
            depth, i = 1, i + 2
            while i < n and depth:
                if src.startswith("/*", i):
                    depth, i = depth + 1, i + 2
                elif src.startswith("*/", i):
                    depth, i = depth - 1, i + 2
                else:
                    i += 1
            buf.append(" ")
        elif stop_on_rbrace and c == "{":
            brace_depth += 1
            track(c)
            buf.append(c)
            i += 1
        elif stop_on_rbrace and c == "}":
            brace_depth -= 1
            if brace_depth == 0:
                flush()
                return tokens, i + 1
            track(c)
            buf.append(c)
            i += 1
        elif not rust and c == "\n" and (not open_brackets or open_brackets[-1] == "{"):
            flush()                                       # Kotlin: possible statement end
            tokens.append(NL)
            i += 1
        elif not rust and c == "$":                       # Kotlin multi-dollar string `$$"..."`
            k = i
            while k < n and src[k] == "$":
                k += 1
            is_ident_tail = i > 0 and (src[i - 1].isalnum() or src[i - 1] == "_")
            if k < n and src[k] == '"' and not is_ident_tail:
                flush()
                str_tokens, i = _scan_kotlin_string(src, i, k, k - i)
                tokens.extend(str_tokens)
            else:
                buf.append(src[i:k])
                i = k
        elif not rust and c == '"':                       # Kotlin string or raw `"""` string
            flush()
            str_tokens, i = _scan_kotlin_string(src, i, i, 1)
            tokens.extend(str_tokens)
        elif rust and _rust_raw_prefix_len(src, i) > 0:   # Rust r#"..."#, br#"..."#, cr#"..."#
            j = _rust_raw_end(src, i)
            flush()
            tokens.append(src[i:j])
            i = j
        elif rust and c == '"':                           # Rust ordinary string
            j = i + 1
            while j < n and src[j] != '"':
                j += 2 if src[j] == "\\" else 1
            j = min(n, j + 1)
            flush()
            tokens.append(src[i:j])
            i = j
        elif c == "'":                                    # char literal or Rust lifetime
            j = _char_literal_end(src, i)
            if j > i:
                flush()
                tokens.append(src[i:j])
                i = j
            else:
                buf.append(c)
                i += 1
        else:
            if not rust:
                track(c)
            buf.append(c)
            i += 1

    flush()
    return tokens, i


def _scan_kotlin_string(
    src: str, prefix_start: int, quote_idx: int, interp_dollars: int
) -> tuple[list[str], int]:
    """Scan a Kotlin string literal, preserving literal text and tokenizing `${...}` blocks."""
    n = len(src)
    triple = src.startswith('"""', quote_idx)
    j = quote_idx + (3 if triple else 1)
    seg_start = prefix_start
    out: list[str] = []

    while j < n:
        if triple and src.startswith('"""', j):
            j += 3
            while j < n and src[j] == '"':                # trailing quotes in `"""foo""""`
                j += 1
            out.append(src[seg_start:j])
            return out, j
        if not triple and src[j] == '"':
            j += 1
            out.append(src[seg_start:j])
            return out, j
        if not triple and src[j] == "\\":
            j += 2
            continue
        if src[j] == "$":
            k = j
            while k < n and src[k] == "$":
                k += 1
            if k < n and src[k] == "{" and (k - j) >= interp_dollars:
                # Any extra leading `$` characters before the `interp_dollars` opener stay literal.
                out.append(src[seg_start:k + 1])
                expr_tokens, j = _scan_c_like(src, k + 1, rust=False, stop_on_rbrace=True)
                out.extend(expr_tokens)
                seg_start = j - 1                         # starts closing/next segment at `}`
                continue
            j = k
            continue
        j += 1

    out.append(src[seg_start:n])
    return out, n


def _char_literal_end(src: str, i: int) -> int:
    """Return index past closing `'` if `src[i:]` starts a char literal, else `i`."""
    n = len(src)
    if i + 2 >= n or src[i] != "'":
        return i
    if src[i + 1] == "\\":
        j = i + 3                                         # past opening `'`, `\`, and escaped char
        while j < n and src[j] not in ("'", "\n") and j - i <= 14:
            j += 1
        return j + 1 if j < n and src[j] == "'" else i
    if src[i + 1] not in ("'", "\n") and src[i + 2] == "'":
        return i + 3
    return i


def _rust_raw_prefix_len(src: str, i: int) -> int:
    """Length of a Rust raw string prefix (`r`, `br`, `cr`) at `i`, or 0 if not one."""
    if i > 0 and (src[i - 1].isalnum() or src[i - 1] == "_"):
        return 0
    plen = 2 if src.startswith(("br", "cr"), i) else (1 if src[i] == "r" else 0)
    if plen == 0:
        return 0
    j = i + plen
    while j < len(src) and src[j] == "#":
        j += 1
    return plen if j < len(src) and src[j] == '"' else 0


def _rust_raw_end(src: str, i: int) -> int:
    """Index just past the Rust raw string literal starting at `i`."""
    j = i + _rust_raw_prefix_len(src, i)
    hashes = 0
    while src[j] == "#":
        hashes, j = hashes + 1, j + 1
    end = src.find('"' + "#" * hashes, j + 1)
    return len(src) if end < 0 else end + 1 + hashes


def strip_lua(src: str) -> list[str]:
    r"""Return the code of a Lua file as tokens with comments removed.

    Follows the Lua 5.1 to 5.4 lexical rules:
    - `--` starts a line comment.
    - `--[[...]]` and `--[==[...]==]` are long comments, which do not nest.
    - Quoted strings use single or double quotes and backslash escapes. The `\z` escape
      skips the whitespace that follows it.
    - `[[...]]` and `[==[...]==]` are long strings.

    Strings are kept verbatim as single tokens. `//` is floor division, never a comment.
    Line breaks carry no meaning in Lua, so line wrapping does not count as a change.

    Args:
        src: Full source text of the file.

    Returns:
        Ordered list of code and literal tokens.
    """
    tokens: list[str] = []
    buf: list[str] = []
    i, n = 0, len(src)

    def flush() -> None:
        if buf:
            tokens.extend(TOKEN_RE.findall("".join(buf)))
            buf.clear()

    while i < n:
        c = src[i]
        if src.startswith("--", i):
            level = _lua_long_bracket_level(src, i + 2)
            if level >= 0:                                # long comment --[==[ ... ]==]
                close = "]" + "=" * level + "]"
                j = src.find(close, i + 4 + level)
                i = n if j < 0 else j + len(close)
            else:                                         # line comment
                j = src.find("\n", i)
                i = n if j < 0 else j
            buf.append(" ")
        elif c == "[" and _lua_long_bracket_level(src, i) >= 0:
            level = _lua_long_bracket_level(src, i)      # long string [==[ ... ]==]
            close = "]" + "=" * level + "]"
            j = src.find(close, i + 2 + level)
            j = n if j < 0 else j + len(close)
            flush()
            tokens.append(src[i:j])
            i = j
        elif c in ("'", '"'):                             # short string
            j = i + 1
            while j < n and src[j] != c and src[j] != "\n":
                if src[j] == "\\":
                    if src.startswith("\\z", j):
                        j += 2
                        while j < n and src[j].isspace():
                            j += 1
                        continue
                    j += 2
                    continue
                j += 1
            j = min(n, j + 1)
            flush()
            tokens.append(src[i:j])
            i = j
        else:
            buf.append(c)
            i += 1

    flush()
    return tokens


def _lua_long_bracket_level(src: str, i: int) -> int:
    """Return the level of a Lua opening long bracket (`[`, `=` * level, `[`) at `i`, else -1."""
    if i >= len(src) or src[i] != "[":
        return -1
    j = i + 1
    while j < len(src) and src[j] == "=":
        j += 1
    return j - i - 1 if j < len(src) and src[j] == "[" else -1


# A C++ preprocessing number: digits, letters, dots, digit separators (`1'000`) and signed
# exponents (`1e-5`, `0x1p+3`). Matching it whole keeps a digit separator from being read
# as the start of a character literal.
_CPP_NUMBER = re.compile(r"\.?\d(?:[eEpP][+-]|'[0-9A-Za-z_]|[0-9A-Za-z_.])*")
_CPP_IDENT = re.compile(r"[A-Za-z_]\w*")
# Identifiers that, directly before a quote, are part of the literal and not a name.
_CPP_RAW_PREFIXES = {"R", "LR", "uR", "UR", "u8R"}
_CPP_PREFIXES = {"L", "u", "U", "u8"}
# Directives that may be followed by a header name in angle brackets.
_CPP_INCLUDES = {"include", "include_next", "import", "embed"}


def strip_cpp(src: str) -> list[str]:
    """Return the code of a C++ file as tokens with comments removed.

    Args:
        src: Full source text of the file.

    Returns:
        The tokens of the code, in order. String and character literals are one token each,
        kept verbatim with their prefix. A line break that ends a preprocessor directive is
        kept as the token `NL`, because moving code into or out of a directive changes the
        program; every other line break is dropped.

    Lexical rules followed: a backslash at the end of a line joins it to the next, also
    inside a `//` comment, which then runs on; `/* */` comments do not nest; a raw string
    `R"delim(...)delim"` ends only at its own delimiter and holds no escapes; the header
    name of `#include <...>` is one token, so `//` inside it is not a comment. An
    unterminated string or character literal ends at the end of its line.
    """
    tokens: list[str] = []
    code: list[str] = []            # code text gathered since the last literal or comment
    i, n = 0, len(src)
    line_start = True               # only white space so far on this logical line
    directive = False               # inside a preprocessor directive
    include = False                 # the directive is `#include` and its name is still to come

    def flush() -> None:
        tokens.extend(TOKEN_RE.findall("".join(code)))
        code.clear()

    def quoted_end(start: int, quote: str) -> int:
        """Return the index after the literal whose opening quote is at `start`."""
        j = start + 1
        while j < n and src[j] != "\n":
            if src[j] == "\\" and j + 1 < n:
                j += 2
            elif src[j] == quote:
                return j + 1
            else:
                j += 1
        return j

    while i < n:
        ch = src[i]
        if ch == "\\" and src.startswith("\n", i + 1):          # line splice: the line goes on
            i += 2
            continue
        if ch == "\n":
            if directive:
                flush()
                tokens.append(NL)
            line_start, directive, include = True, False, False
            code.append(" ")
            i += 1
            continue
        if src.startswith("//", i):
            j = i
            while j < n and src[j] != "\n":
                j += 2 if src[j] == "\\" and src.startswith("\n", j + 1) else 1
            code.append(" ")
            i = j
            continue
        if src.startswith("/*", i):
            end = src.find("*/", i + 2)
            code.append(" ")
            i = n if end == -1 else end + 2
            continue
        if ch in " \t\r\f\v":
            code.append(ch)
            i += 1
            continue
        if ch == "#" and line_start:
            directive, line_start = True, False
            name = re.match(r"#[ \t]*(\w+)", src[i:])
            include = bool(name) and name.group(1) in _CPP_INCLUDES
            code.append(ch)
            i += 1
            continue
        line_start = False
        if include and ch == "<":                               # a header name, kept whole
            end = src.find(">", i)
            stop = src.find("\n", i)
            if end != -1 and (stop == -1 or end < stop):
                flush()
                tokens.append(src[i:end + 1])
                i, include = end + 1, False
                continue
        number = _CPP_NUMBER.match(src, i)
        if number:
            code.append(number.group(0))
            i = number.end()
            continue
        ident = _CPP_IDENT.match(src, i)
        if ident:
            word, after = ident.group(0), ident.end()
            if include and word not in _CPP_INCLUDES:           # `#include NAME`: no header name
                include = False
            if word in _CPP_RAW_PREFIXES and src.startswith('"', after):
                open_paren = src.find("(", after)
                delimiter = src[after + 1:open_paren] if open_paren != -1 else None
                if delimiter is not None and len(delimiter) <= 16 and not re.search(r'[\s\\")]', delimiter):
                    close = src.find(")" + delimiter + '"', open_paren)
                    end = n if close == -1 else close + len(delimiter) + 2
                    flush()
                    tokens.append(src[i:end])
                    i = end
                    continue
            if word in _CPP_PREFIXES and after < n and src[after] in "\"'":
                end = quoted_end(after, src[after])
                flush()
                tokens.append(src[i:end])
                i = end
                continue
            code.append(word)
            i = after
            continue
        if ch in "\"'":
            end = quoted_end(i, ch)
            flush()
            tokens.append(src[i:end])
            i = end
            include = False
            continue
        code.append(ch)
        i += 1
    flush()
    if directive:
        tokens.append(NL)
    return tokens


_JS_WORD = re.compile(r"[A-Za-z_$][\w$]*|\.?\d[\w.]*")
_JS_FLAGS = re.compile(r"[A-Za-z]*")
# Words after which a `/` starts a regular expression, not a division.
_JS_REGEX_AFTER = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw",
                   "case", "do", "else", "yield", "await"}


def strip_js(src: str) -> list[str]:
    """Return the code of a JavaScript or TypeScript file as tokens with comments removed.

    Args:
        src: Full source text of the file. It must not hold JSX.

    Returns:
        The tokens of the code, in order. A string, a regular expression and each text part
        of a template literal is one token, kept verbatim; the code inside a template's
        `${...}` is tokenized, and comments there are removed. Each run of line breaks
        outside `(...)` and `[...]` becomes one `NL` token, because a line break there can
        end a statement.
    """
    tokens, _ = _scan_js(src, 0, in_template=False)
    collapsed: list[str] = []
    for tok in tokens:
        if tok == NL and (not collapsed or collapsed[-1] == NL):
            continue
        collapsed.append(tok)
    while collapsed and collapsed[-1] == NL:
        collapsed.pop()
    return collapsed


def _scan_js(src: str, i: int, in_template: bool) -> tuple[list[str], int]:
    """Tokenize JavaScript from index `i`, to the end or to the `}` that closes a `${`.

    Args:
        src: Full source text.
        i: Index to start at.
        in_template: True when scanning the expression of a template literal's `${...}`.
            The scan then stops after the matching `}`, and line breaks are not kept.

    Returns:
        The tokens found, and the index after the last character read.

    A `/` starts a regular expression when what precedes it cannot end an expression: an
    operator, an opening bracket, `}`, a word from `_JS_REGEX_AFTER`, or the start of the
    file. If no closing `/` follows on the same line, it is read as a division.
    """
    tokens: list[str] = []
    code: list[str] = []            # code text gathered since the last literal or comment
    stack: list[str] = []           # open brackets, innermost last
    last = ""                       # what came before: "", "word", "keyword", "close", "literal", "punct"
    n = len(src)

    def flush() -> None:
        tokens.extend(TOKEN_RE.findall("".join(code)))
        code.clear()

    def line_break() -> None:
        if not in_template and (not stack or stack[-1] == "{"):
            flush()
            tokens.append(NL)

    if i == 0 and src.startswith("#!"):                         # an interpreter line
        end = src.find("\n")
        end = n if end == -1 else end
        tokens.append(src[:end])
        i = end
    while i < n:
        ch = src[i]
        if ch == "\n":
            line_break()
            code.append(" ")
            i += 1
        elif ch in " \t\r\f\v":
            code.append(ch)
            i += 1
        elif src.startswith("//", i):
            end = src.find("\n", i)
            i = n if end == -1 else end
            code.append(" ")
        elif src.startswith("/*", i):
            end = src.find("*/", i + 2)
            end = n if end == -1 else end + 2
            if "\n" in src[i:end]:
                line_break()                                    # such a comment counts as a line break
            code.append(" ")
            i = end
        elif ch in "\"'":
            j = i + 1
            while j < n and src[j] != "\n" and src[j] != ch:
                j += 2 if src[j] == "\\" and j + 1 < n else 1
            j = min(j + 1, n) if j < n and src[j] == ch else j
            flush()
            tokens.append(src[i:j])
            i, last = j, "literal"
        elif ch == "`":
            flush()
            j = start = i + 1
            while j < n and src[j] != "`":
                if src[j] == "\\" and j + 1 < n:
                    j += 2
                elif src.startswith("${", j):
                    tokens.append("`" + src[start:j] + "${")
                    inner, j = _scan_js(src, j + 2, in_template=True)
                    tokens.extend(inner)
                    start = j
                else:
                    j += 1
            tokens.append("`" + src[start:j] + "`")
            i, last = min(j + 1, n), "literal"
        elif ch == "/" and last in ("", "punct", "keyword"):
            j, in_class = i + 1, False
            while j < n and src[j] != "\n" and (in_class or src[j] != "/"):
                if src[j] == "\\" and j + 1 < n:
                    j += 1
                elif src[j] in "[]":
                    in_class = src[j] == "["
                j += 1
            if j < n and src[j] == "/":
                flags = _JS_FLAGS.match(src, j + 1)
                flush()
                tokens.append(src[i:flags.end()])
                i, last = flags.end(), "literal"
            else:
                code.append(ch)
                i, last = i + 1, "punct"
        else:
            word = _JS_WORD.match(src, i)
            if word:
                code.append(word.group(0))
                i, last = word.end(), ("keyword" if word.group(0) in _JS_REGEX_AFTER else "word")
                continue
            if ch in "([{":
                stack.append(ch)
            elif ch in ")]}":
                if ch == "}" and in_template and not stack:
                    flush()
                    return tokens, i + 1
                if stack:
                    stack.pop()
            code.append(ch)
            i, last = i + 1, ("close" if ch in ")]" else "punct")
    flush()
    return tokens, i


def _is_str_expr(stmt: ast.stmt) -> bool:
    """True if `stmt` is a bare string literal statement (`Expr(Constant(str))`)."""
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(getattr(stmt, "value", None), ast.Constant)
        and isinstance(stmt.value.value, str)
    )


def strip_python(src: str) -> list[str]:
    """Return canonical indented AST lines with docstrings removed.

    Module, class and function docstrings are stripped. So are attribute docstrings: a
    bare string literal directly after an assignment in a module or class body, as PEP 257
    and dataclasses use them. Comments never enter the AST.
    """
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            orig = node.body
            allow_attr_docs = isinstance(node, (ast.Module, ast.ClassDef))
            cleaned: list[ast.stmt] = []
            for idx, stmt in enumerate(orig):
                if idx == 0 and _is_str_expr(stmt):
                    continue
                if (
                    allow_attr_docs
                    and idx > 0
                    and _is_str_expr(stmt)
                    and isinstance(orig[idx - 1], (ast.Assign, ast.AnnAssign))
                ):
                    continue
                cleaned.append(stmt)
            node.body = cleaned or [ast.Pass()]
    return ast.dump(tree, include_attributes=False, indent=2).splitlines()


def code_only(path: str, src: str) -> tuple[str, list[str]] | None:
    """Reduce a file to its code, in the form suited to its language.

    Returns:
        A pair of kind and items, or None for an unsupported file type. The kind is
        `tokens` for Kotlin, Rust, Lua, C++, JavaScript and TypeScript, and `ast` for Python;
        two versions of a file hold the same code exactly when their items are equal.
    """
    ext = Path(path).suffix
    if ext in C_LIKE:
        return ("tokens", strip_c_like(src, rust=(ext == ".rs")))
    if ext in LUA:
        return ("tokens", strip_lua(src))
    if ext in CPP:
        return ("tokens", strip_cpp(src))
    if ext in JS:
        return ("tokens", strip_js(src))
    if ext == ".py":
        return ("ast", strip_python(src))
    return None


def git(*args: str) -> str:
    """Run a read-only git command and return stdout."""
    return subprocess.run(
        ["git", "--no-optional-locks", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def first_divergence(kind: str, a: list[str], b: list[str]) -> str:
    """Format a short snippet around the first differing token or AST line."""
    def show(toks: list[str]) -> str:
        return " ".join("<line break>" if t == NL else t for t in toks)

    for k, (x, y) in enumerate(zip(a, b)):
        if x != y:
            if kind == "ast":
                return f"  base AST:    {x.strip()}\n  current AST: {y.strip()}"
            return (
                f"  base:    ...{show(a[max(0, k - 6):k + 6])}...\n"
                f"  current: ...{show(b[max(0, k - 6):k + 6])}..."
            )
    unit = "AST lines" if kind == "ast" else "tokens"
    return f"  {unit} differ in length ({len(a)} vs {len(b)}): code added or removed at the end"


def main() -> int:
    """Check each path (default: files changed vs `--base`); return the exit status in the module doc."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*", help="files to check (default: all changed vs base)")
    ap.add_argument("--base", default="HEAD", help="git revision to compare against")
    ap.add_argument(
        "--strict",
        action="store_true",
        help="fail if any checked path is NEW (no base version) or SKIP (unsupported file type)",
    )
    args = ap.parse_args()

    try:
        root = git("rev-parse", "--show-toplevel").strip()
        paths = args.paths or [p for p in git("diff", "--name-only", args.base).splitlines() if p]
    except subprocess.CalledProcessError as e:
        print(f"git error: {e.stderr.strip()}", file=sys.stderr)
        return 2

    if not paths:
        print("No changed files.")
        return 0

    failed = False
    for p in paths:
        rel = str(Path(p).resolve().relative_to(root)) if Path(p).exists() else p
        cur_path = Path(root) / rel
        if not cur_path.exists():
            print(f"DELETED  {rel}  (deleting a file is not comment-only)")
            failed = True
            continue
        current = cur_path.read_text(encoding="utf-8")
        try:
            base = git("show", f"{args.base}:{rel}")
        except subprocess.CalledProcessError:
            suffix = "  [FAIL under --strict]" if args.strict else ""
            print(f"NEW      {rel}  (no base version; not checked){suffix}")
            if args.strict:
                failed = True
            continue
        try:
            parsed_a, parsed_b = code_only(rel, base), code_only(rel, current)
        except SyntaxError as e:
            print(f"FAIL     {rel}  (does not parse: {e})")
            failed = True
            continue
        if parsed_a is None or parsed_b is None:
            suffix = "  [FAIL under --strict]" if args.strict else ""
            print(f"SKIP     {rel}  (unsupported file type){suffix}")
            if args.strict:
                failed = True
        elif parsed_a == parsed_b:
            print(f"OK       {rel}  (comment-only)")
        else:
            kind, a = parsed_a
            _, b = parsed_b
            print(f"FAIL     {rel}  (code changed)")
            print(first_divergence(kind, a, b))
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
