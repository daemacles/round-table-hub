"""Versioned request templates stored in Markdown files with frontmatter defaults.

A template defines a title, short help line, optional default parameter values, and a body with
named placeholders. Both the CLI `/request` command and the browser Requests drawer read the
same folder and expand templates through this module so validation and refusal messages stay
consistent.
"""

from __future__ import annotations

import re
import shlex
import string
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_DIR_NAME = "requests"

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_PARAM_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_-]*$")
_TOP_KEYS = frozenset({"title", "help", "defaults"})


class TemplateError(ValueError):
    """Raised when a request template or invocation fails validation.

    Carries a human-readable refusal message describing what failed and how to fix it.
    """


@dataclass(frozen=True)
class RequestTemplate:
    """One parsed request template loaded from disk or raw text.

    Attributes:
        name: Template identifier matching its file stem under `requests/`.
        title: Short human-readable heading displayed in pickers and listings.
        help: Single-line summary explaining what the template asks the table to do.
        params: Unique placeholder names in order of first appearance in `body`.
        defaults: Mapping from parameter name to default string value.
        body: Template Markdown body containing named `{param}` placeholders.
    """

    name: str
    title: str
    help: str
    params: tuple[str, ...]
    defaults: dict[str, str]
    body: str

    def to_json(self) -> dict[str, Any]:
        """Serializes the template metadata, parameter descriptors, and body for HTTP callers."""
        return {
            "name": self.name,
            "title": self.title,
            "help": self.help,
            "params": [
                {
                    "name": param,
                    "default": self.defaults.get(param),
                    "required": param not in self.defaults,
                }
                for param in self.params
            ],
            "body": self.body,
        }


def _strip_quotes(raw: str) -> str:
    """Unwraps matching single or double quotes around a scalar value."""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        inner = text[1:-1]
        if text[0] == '"':
            return inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner.replace("''", "'")
    return text


def _parse_frontmatter(name: str, raw: str) -> tuple[dict[str, Any], str]:
    """Splits strict YAML frontmatter from the body of a template file.

    Args:
        name: Template identifier used in error messages.
        raw: Complete Markdown file contents.

    Returns:
        Parsed metadata dictionary with `title`, `help`, and `defaults`, plus the raw body.

    Raises:
        TemplateError: Frontmatter markers, required keys, or indentation are invalid.
    """
    lines = raw.splitlines()
    if not lines or lines[0].strip() != "---":
        raise TemplateError(
            f"Template '{name}' must begin with '---' frontmatter markers."
        )
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise TemplateError(
            f"Template '{name}' is missing a closing '---' frontmatter line."
        )

    meta: dict[str, Any] = {}
    defaults: dict[str, str] = {}
    in_defaults = False
    for line_no, line in enumerate(lines[1:end_idx], start=2):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if "\t" in line[:indent]:
            raise TemplateError(
                f"Template '{name}' line {line_no}: use spaces, not tabs, in frontmatter."
            )
        if indent == 0:
            in_defaults = False
            key, sep, val = line.partition(":")
            key = key.strip()
            if not sep or key not in _TOP_KEYS:
                raise TemplateError(
                    f"Template '{name}' line {line_no}: unknown frontmatter key '{key}'."
                )
            if key in meta:
                raise TemplateError(
                    f"Template '{name}' line {line_no}: duplicate key '{key}'."
                )
            if key == "defaults":
                val_text = val.strip()
                if val_text == "{}":
                    meta["defaults"] = defaults
                elif val_text:
                    raise TemplateError(
                        f"Template '{name}' line {line_no}: 'defaults' expects indented key: value lines."
                    )
                else:
                    meta["defaults"] = defaults
                    in_defaults = True
                continue
            cleaned = _strip_quotes(val)
            if not cleaned:
                raise TemplateError(
                    f"Template '{name}' line {line_no}: '{key}' must be non-empty."
                )
            meta[key] = cleaned
            continue
        if not in_defaults:
            raise TemplateError(
                f"Template '{name}' line {line_no}: unexpected indented line outside defaults."
            )
        key, sep, val = stripped.partition(":")
        key = key.strip()
        if not sep or not _PARAM_RE.match(key):
            raise TemplateError(
                f"Template '{name}' line {line_no}: invalid default parameter entry."
            )
        if key in defaults:
            raise TemplateError(
                f"Template '{name}' line {line_no}: duplicate default for '{key}'."
            )
        cleaned = _strip_quotes(val)
        if not cleaned:
            raise TemplateError(
                f"Template '{name}' line {line_no}: default for '{key}' cannot be empty."
            )
        defaults[key] = cleaned

    if "title" not in meta or "help" not in meta:
        raise TemplateError(
            f"Template '{name}' frontmatter must define both 'title' and 'help'."
        )
    meta.setdefault("defaults", defaults)
    body = "\n".join(lines[end_idx + 1 :]).strip()
    if not body:
        raise TemplateError(f"Template '{name}' body cannot be empty.")
    return meta, body


def _extract_params(name: str, body: str) -> tuple[str, ...]:
    """Collects validated placeholder names from a template body in first-seen order.

    Args:
        name: Template identifier used in error messages.
        body: Template Markdown body after stripping outer blank lines.

    Returns:
        Unique placeholder names referenced by `{name}` fields in `body`.

    Raises:
        TemplateError: Braces are unmatched, empty, formatted, or use invalid identifiers.
    """
    seen: list[str] = []
    formatter = string.Formatter()
    try:
        tokens = list(formatter.parse(body))
    except ValueError as exc:
        raise TemplateError(f"Template '{name}' has malformed braces: {exc}") from None
    for _, field_name, format_spec, conversion in tokens:
        if field_name is None:
            continue
        if not field_name or format_spec or conversion:
            raise TemplateError(
                f"Template '{name}': placeholders must be plain named braces like '{{topic}}'."
            )
        if not _PARAM_RE.match(field_name):
            raise TemplateError(
                f"Template '{name}': invalid placeholder name '{field_name}'."
            )
        if field_name not in seen:
            seen.append(field_name)
    return tuple(seen)


def parse_template(name: str, raw: str) -> RequestTemplate:
    """Builds a validated request template from its identifier and Markdown source.

    Args:
        name: Identifier matching `requests/<name>.md` without extension.
        raw: Full Markdown source including YAML frontmatter and body.

    Returns:
        Parsed and validated `RequestTemplate` ready for listing or rendering.

    Raises:
        TemplateError: Template name, frontmatter, placeholders, or defaults fail validation.
    """
    if not _NAME_RE.match(name):
        raise TemplateError(
            f"Invalid template name '{name}': use lowercase letters, digits, '-' or '_'."
        )
    meta, body = _parse_frontmatter(name, raw)
    params = _extract_params(name, body)
    defaults: dict[str, str] = meta["defaults"]
    unused = [key for key in defaults if key not in params]
    if unused:
        raise TemplateError(
            f"Template '{name}' defines unused defaults: {', '.join(unused)}."
        )
    return RequestTemplate(
        name=name,
        title=meta["title"],
        help=meta["help"],
        params=params,
        defaults=defaults,
        body=body,
    )


def render_template(template: RequestTemplate, values: Mapping[str, str]) -> str:
    """Expands a template body in one pass after checking unknown and missing parameters.

    Args:
        template: Loaded request template to fill in.
        values: Parameter overrides supplied by the caller.

    Returns:
        Expanded Markdown text with `{{` and `}}` unescaped and placeholders replaced once.

    Raises:
        TemplateError: An unknown parameter was passed, or a required parameter is blank.
    """
    unknown = [key for key in values if key not in template.params]
    if unknown:
        valid = ", ".join(template.params) if template.params else "none"
        raise TemplateError(
            f"Unknown parameter for '{template.name}': {', '.join(unknown)}. Valid: {valid}."
        )
    merged: dict[str, str] = dict(template.defaults)
    for key, val in values.items():
        merged[key] = str(val).strip()
    missing = [param for param in template.params if not merged.get(param, "").strip()]
    if missing:
        args_hint = " ".join(f"{param}=..." for param in missing)
        raise TemplateError(
            f"Missing parameter for '{template.name}': {', '.join(missing)}. "
            f"Use: /request {template.name} {args_hint}"
        )
    formatter = string.Formatter()
    parts: list[str] = []
    for literal, field_name, _, _ in formatter.parse(template.body):
        if literal:
            parts.append(literal)
        if field_name is not None:
            parts.append(merged[field_name])
    return "".join(parts)


def parse_request_args(rest: str) -> tuple[str, dict[str, str]]:
    """Splits `/request` arguments into template name and `key=value` overrides.

    Args:
        rest: Everything typed after `/request` on the human command line.

    Returns:
        Pair of template name and validated parameter override dictionary.

    Raises:
        TemplateError: Arguments are missing, unquoted, missing `=`, or repeat a key.
    """
    try:
        tokens = shlex.split(rest)
    except ValueError:
        raise TemplateError(
            "Unclosed quote in /request arguments; wrap multi-word values in quotes."
        ) from None
    if not tokens:
        raise TemplateError(
            "Usage: /request <name> [key=value ...]. /requests lists templates."
        )
    name = tokens[0]
    if not _NAME_RE.match(name):
        raise TemplateError(
            f"Invalid template name '{name}': use lowercase letters, digits, '-' or '_'."
        )
    values: dict[str, str] = {}
    for token in tokens[1:]:
        if "=" not in token:
            raise TemplateError(
                f"Expected key=value near '{token}'; quote values containing spaces."
            )
        key, _, val = token.partition("=")
        if not _PARAM_RE.match(key):
            raise TemplateError(f"Invalid parameter name '{key}' in /request.")
        if key in values:
            raise TemplateError(f"Duplicate parameter '{key}' in /request.")
        values[key] = val
    return name, values


def default_requests_dir() -> Path:
    """Returns the standard templates folder relative to the current working directory."""
    return Path.cwd() / DEFAULT_DIR_NAME


def list_templates(requests_dir: Path) -> tuple[list[RequestTemplate], list[str]]:
    """Loads every Markdown template file in a folder, keeping parse errors separate.

    Args:
        requests_dir: Directory holding `<name>.md` template files.

    Returns:
        Sorted list of valid templates and a list of diagnostic strings for invalid files.
    """
    if not requests_dir.is_dir():
        return [], []
    templates: list[RequestTemplate] = []
    errors: list[str] = []
    for path in sorted(requests_dir.glob("*.md")):
        try:
            raw = path.read_text(encoding="utf-8")
            templates.append(parse_template(path.stem, raw))
        except (OSError, TemplateError) as exc:
            errors.append(f"{path.name}: {exc}")
    return templates, errors


def load_template(requests_dir: Path, name: str) -> RequestTemplate:
    """Reads and parses one named template from disk after validating its identifier.

    Args:
        requests_dir: Directory holding `<name>.md` template files.
        name: Bare template identifier without extension or path separators.

    Returns:
        Parsed `RequestTemplate` from `<requests_dir>/<name>.md`.

    Raises:
        TemplateError: Template name is invalid, file is missing, or contents are malformed.
    """
    if not _NAME_RE.match(name):
        raise TemplateError(
            f"Invalid template name '{name}': use lowercase letters, digits, '-' or '_'."
        )
    target = requests_dir / f"{name}.md"
    if not target.is_file():
        available, _ = list_templates(requests_dir)
        names = ", ".join(tpl.name for tpl in available) if available else "none"
        raise TemplateError(
            f"Unknown request template '{name}'. Available templates: {names}."
        )
    try:
        raw = target.read_text(encoding="utf-8")
    except OSError as exc:
        raise TemplateError(f"Cannot read template '{name}': {exc}") from None
    return parse_template(name, raw)


def format_template_list(
    templates: Sequence[RequestTemplate], errors: Sequence[str] = ()
) -> str:
    """Formats available templates and any load diagnostics for `/requests` output.

    Args:
        templates: Valid request templates to list.
        errors: Load errors reported alongside the template listing.

    Returns:
        Multi-line summary string showing parameters, defaults, help text, and errors.
    """
    lines: list[str] = []
    if not templates:
        lines.append(f"No request templates found in {DEFAULT_DIR_NAME}/.")
    else:
        lines.append("Request templates:")
        for tpl in templates:
            param_parts = [
                f"[{p}={tpl.defaults[p]}]" if p in tpl.defaults else f"<{p}>"
                for p in tpl.params
            ]
            sig = f"{tpl.name} {' '.join(param_parts)}".rstrip()
            lines.append(f"  {sig} — {tpl.help}")
    for err in errors:
        lines.append(f"  [error] {err}")
    return "\n".join(lines)
