"""Preserve Codex TOML and edit only Ferret's named stdio table."""

from dataclasses import dataclass
import json
import re
import shlex

from ..config_io import AgentError

try:
    import tomllib
except ModuleNotFoundError:  # macOS 13 ships Python 3.9
    tomllib = None


KEY = r"""[a-zA-Z0-9_-]+|"(?:[^"\\]|\\.)*"|'[^']*'"""
DOTTED = re.compile(rf"(?:{KEY})(?:\s*\.\s*(?:{KEY}))*\s*\Z")
KEY_TOKEN = re.compile(KEY)
FIELD = re.compile(rf"\s*(?P<key>{DOTTED.pattern[:-2]})=(?P<value>.*)\Z", re.S)
STRING = r"""(?:"(?:[^"\\]|\\.)*"|'[^']*')"""
ARGS = re.compile(rf"\s*\[\s*(?:{STRING}\s*,\s*)*(?:{STRING}\s*)?\]\s*\Z")
LEXEME = re.compile(
    r"""'{3}|"{3}|'[^'\r\n]*'|"(?:[^"\\\r\n]|\\.)*"|#[^\r\n]*|[\[\]{}'"]"""
)


def _invalid():
    return AgentError("INVALID_CONFIG", "无法按原格式安全编辑 Codex TOML 配置。")


def _conflict():
    return AgentError("CONFLICT", "Codex 配置已含无法确认归属的同名 MCP 表。")


def _decode(value):
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1]
    if value.startswith('"'):
        # TOML's long Unicode escape is valid where JSON expects a surrogate pair.
        value = re.sub(r"(?<!\\)(?:\\\\)*\\U([a-fA-F0-9]{8})",
                       lambda m: m.group()[:-10] + json.dumps(chr(int(m[1], 16)))[1:-1], value)
        return json.loads(value)
    return value


def _keys(text):
    if not DOTTED.fullmatch(text):
        raise _invalid()
    try:
        return tuple(_decode(token[0]) for token in KEY_TOKEN.finditer(text))
    except (UnicodeError, ValueError):
        raise _invalid() from None


def _newline_document(data):
    if data is None:
        return ""
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise _invalid() from None
    if tomllib is not None:
        try:
            tomllib.loads(text)
        except ValueError:
            raise _invalid() from None
    return text


def _multiline_end(line, start, quote):
    token = re.compile(rf"(?:{quote}{{3,5}})" + (r"|\\[^\r\n]" if quote == '"' else ""))
    for match in token.finditer(line, start):
        if match[0][0] == quote:
            return match.end()
    return None


def _statements(text):
    """Yield spans of TOML statements, skipping comments and multiline values."""
    start = 0
    stack = []
    multiline = None
    for line in text.splitlines(keepends=True):
        end = start + len(line)
        begins_statement = not stack and multiline is None
        if begins_statement:
            statement = start
        i = 0
        if multiline:
            i = _multiline_end(line, 0, multiline)
            if i is None:
                start = end
                continue
            multiline = None
        while i < len(line):
            match = LEXEME.search(line, i)
            if not match:
                break
            token = match[0]
            i = match.end()
            if token.startswith("#"):
                break
            if len(token) >= 3 and token[0] * 3 == token[:3]:
                quote = token[0]
                i = _multiline_end(line, i, quote)
                if i is None:
                    multiline = quote
                    break
            elif token in ("'", '"'):
                raise _invalid()
            elif token in ("[", "{"):
                stack.append(token)
            elif token in ("]", "}"):
                expected = "[" if token == "]" else "{"
                if not stack or stack.pop() != expected:
                    raise _invalid()
        if not stack and multiline is None:
            yield statement, end, text[statement:end]
        start = end
    if stack or multiline is not None:
        raise _invalid()


def _strip_comment(raw):
    for match in LEXEME.finditer(raw):
        if match[0].startswith("#"):
            return raw[:match.start()]
    return raw


def _strip_comments(raw):
    pieces = []
    start = 0
    for match in LEXEME.finditer(raw):
        if match[0].startswith("#"):
            pieces.append(raw[start:match.start()])
            start = match.end()
    pieces.append(raw[start:])
    return "".join(pieces)


def _mcp_statements_with_tools(text, name="ferret-remote"):
    table = ("mcp_servers", name)
    tools = table + ("tools",)
    section = ()
    header = None
    entries = []
    tool_spans = []
    for start, end, raw in _statements(text):
        clean = _strip_comments(raw).strip()
        if not clean:
            continue
        if clean.startswith("["):
            array = clean.startswith("[[")
            close = "]]" if array else "]"
            if not clean.endswith(close):
                raise _invalid()
            trim = 2 if array else 1
            section = _keys(clean[trim:-trim].strip())
            if section == table:
                if header is not None or array:
                    raise _conflict()
                header = (start, end, raw)
            elif not array and section[:3] == tools:
                tool_spans.append((start, end, raw))
            elif section[:2] == table:
                raise _conflict()
            continue
        # Only assignments whose key can refer to this server need parsing.
        match = FIELD.fullmatch(clean)
        if match is None:
            if section == table or section[:3] == tools:
                raise _invalid()
            continue
        keys = section + _keys(match["key"])
        if section[:3] == tools:
            tool_spans.append((start, end, raw))
            continue
        if keys[:2] == table:
            if section != table or len(keys) != 3:
                raise _conflict()
            entries.append((keys[2], match["value"].strip(), start, end, raw))
        elif keys == table[:1]:
            # An inline mcp_servers object cannot safely receive a sibling table.
            raise _conflict()
    return header, entries, tool_spans


def _mcp_statements(text, name="ferret-remote"):
    header, entries, _ = _mcp_statements_with_tools(text, name)
    return header, entries


def _values(entries):
    values = {}
    for key, value, *_ in entries:
        if key in values:
            raise _invalid()
        try:
            if key == "command" and re.fullmatch(STRING, value):
                values[key] = _decode(value)
            elif key == "args" and ARGS.fullmatch(value):
                values[key] = [_decode(match[0]) for match in re.finditer(STRING, value)]
            elif key == "enabled" and value in ("true", "false"):
                values[key] = value == "true"
            elif key == "env" and re.fullmatch(r"""\{\s*DO_NOT_TRACK\s*=\s*(?:"1"|'1')\s*\}""", value):
                values[key] = {"DO_NOT_TRACK": "1"}
            else:
                values[key] = None
        except (UnicodeError, ValueError):
            raise _invalid() from None
    return values


def _comment(raw):
    return "".join(line[len(_strip_comment(line)):] for line in raw.splitlines(keepends=True))


@dataclass(frozen=True)
class TomlMCP:
    path: object
    value: dict
    owns: object
    name: str = "ferret-remote"

    def active(self, transaction):
        text = _newline_document(transaction.read(self.path))
        header, entries, _ = _mcp_statements_with_tools(text, self.name)
        return header is not None and _values(entries) == self.value

    def revise(self, transaction, enabled):
        text = _newline_document(transaction.read(self.path))
        header, entries, tool_spans = _mcp_statements_with_tools(text, self.name)
        if tool_spans and self.name == "ferret-helpers":
            raise AgentError("CONFLICT", "ferret-helpers 含自定义工具配置，请先核对。")
        value = _values(entries)
        if header is not None and not self.owns(value):
            raise _conflict()
        if enabled and value == self.value:
            return
        if header is None and not enabled:
            return
        newline = "\r\n" if "\r\n" in text else "\n"
        removed = [entry[2:] for entry in entries] + ([header] if header else [])
        if not enabled:
            removed.extend(tool_spans)
        for start, end, raw in sorted(removed, reverse=True):
            text = text[:start] + _comment(raw) + text[end:]
        if enabled:
            if text and not text.endswith(newline):
                text += newline
            if text and not text.endswith(newline * 2):
                text += newline
            text += f"[mcp_servers.{self.name}]{newline}"
            for key, content in self.value.items():
                text += f"{key} = {json.dumps(content, ensure_ascii=False)}{newline}"
        data = text.encode()
        _newline_document(data)
        transaction.write(self.path, data)


def inline_guard_command(command, known_paths):
    if not isinstance(command, str) or any(char in command for char in "\r\n\0"):
        return False
    try:
        executable, *args = shlex.split(command)
    except ValueError:
        return False
    if executable != "/usr/bin/python3":
        return False
    if args[:1] == ["-u"]:
        args = args[1:]
    return bool(args and args[0] in known_paths and args[1:] in ([], ["--client", "codex"]))


_MEMBER_TOKEN = re.compile(LEXEME.pattern + r"|,")
_TRIVIA = re.compile(r"(?:\s|#[^\r\n]*)*")


def _member_tokens(text, offset=0):
    while token := _MEMBER_TOKEN.search(text, offset):
        offset = token.end()
        if token[0] in ("'''", '"""'):
            offset = _multiline_end(text, offset, token[0][0])
            if offset is None:
                raise _invalid()
        else:
            yield token


def _members(body):
    depth = start = 0
    for token in _member_tokens(body):
        if token[0] in ("[", "{"):
            depth += 1
        elif token[0] in ("]", "}"):
            depth -= 1
        elif token[0] == "," and depth == 0:
            yield body[start:token.start()]
            start = token.end()
    yield body[start:]


def _inline_fields(table):
    fields = {}
    offset = 1
    for member in _members(table[1:-1]):
        field = FIELD.fullmatch(member.strip())
        if field is None:
            return {}
        keys = _keys(field["key"])
        leading = len(member) - len(member.lstrip())
        start = offset + leading + field.start("value")
        if len(keys) != 1 or keys[0] in fields:
            return {}
        fields[keys[0]] = (field["value"], start, start + len(field["value"]))
        offset += len(member) + 1
    return fields


def _inline_string(field):
    value = field[0].strip() if field else ""
    try:
        return _decode(value) if re.fullmatch(STRING, value) else None
    except (ValueError, UnicodeError):
        raise _invalid() from None


def _owned_inline_handler(fields, matches):
    if not matches(_inline_string(fields.get("command"))):
        return False
    if (_inline_string(fields.get("type")) != "command"
            or set(fields) - {"type", "command", "timeout", "timeout_ms"}):
        raise AgentError("LEGACY_CONFLICT", "无法确认 Codex TOML 内联 Hook 的归属。")
    return True


def _inline_table_end(member, start):
    if member[start:start + 1] != "{":
        return None
    depth = 0
    for token in _member_tokens(member, start):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
            if not depth and _TRIVIA.fullmatch(member[token.end():]):
                return token.end()
    return None


def _prune_inline_array(raw, matches):
    raw = raw.strip()
    if not raw.startswith("[") or not raw.endswith("]"):
        return raw, False, False
    kept, comments = [], ""
    changed = False
    for member in _members(raw[1:-1]):
        leading = _TRIVIA.match(member).end()
        if leading == len(member):
            if not changed:
                kept.append(member)
            else:
                comments += member
            continue
        end = _inline_table_end(member, leading)
        if end is None:
            kept.append(comments + member)
            comments = ""
            continue
        fields = _inline_fields(member[leading:end])
        if _owned_inline_handler(fields, matches):
            comments += member[:leading] + member[end:]
            changed = True
            continue
        nested = fields.get("hooks")
        if nested:
            value, nested_changed, empty = _prune_inline_array(nested[0], matches)
            if nested_changed:
                changed = True
                if empty and set(fields) <= {"hooks", "matcher"} and not _comment(value):
                    comments += member[:leading] + member[end:]
                    continue
                space = nested[0][:len(nested[0]) - len(nested[0].lstrip())]
                member = member[:leading + nested[1]] + space + value + member[leading + nested[2]:]
        kept.append(comments + member)
        comments = ""
    return ("[" + ",".join(kept) + comments + "]", changed, not kept) if changed else (raw, False, False)


def _prune_inline_events(raw, matches):
    edits = []
    if raw.startswith("{") and raw.endswith("}"):
        for value, start, end in _inline_fields(raw).values():
            updated, changed, _ = _prune_inline_array(value, matches)
            if changed:
                space = value[:len(value) - len(value.lstrip())]
                edits.append((start, end, space + updated))
    for start, end, replacement in reversed(edits):
        raw = raw[:start] + replacement + raw[end:]
    return raw, bool(edits)


def rewrite_inline_hooks(data, matches):
    """Remove owned command handlers from Codex's inline TOML arrays."""
    text = _newline_document(data)
    section = ()
    edits = []
    header = None
    fields = {}

    def remove_handler(next_section=()):
        if header and _owned_inline_handler(fields, matches):
            if next_section[:len(section)] == section and len(next_section) > len(section):
                raise AgentError("LEGACY_CONFLICT", "Codex TOML Hook 含需要保留的子表。")
            edits.append((*header[:2], _comment(header[2])))
            edits.extend((start, end, _comment(raw)) for _, start, end, raw in fields.values())

    for offset, stop, raw in _statements(text):
        clean = _strip_comment(raw).strip()
        if not clean:
            continue
        if clean.startswith("["):
            array = clean.startswith("[[")
            trim = 2 if array else 1
            next_section = _keys(clean[trim:-trim].strip())
            remove_handler(next_section)
            section = next_section
            header = ((offset, stop, raw) if array and section[:1] == ("hooks",)
                      and (len(section) == 2 or (len(section) == 3 and section[2] == "hooks")) else None)
            fields = {}
            continue
        match = FIELD.fullmatch(raw)
        if match is None:
            continue
        keys = section + _keys(match["key"])
        if keys[:1] != ("hooks",):
            continue
        field = match["value"]
        start = len(field) - len(field.lstrip())
        # The last closing bracket before a trailing comment ends this assignment.
        preceding, separator, last = field.rstrip("\r\n").rpartition("\n")
        end = len(preceding) + len(separator) + len(_strip_comment(last).rstrip())
        if header:
            relative = keys[len(section):]
            name = relative[0] if len(relative) == 1 else relative
            if name in fields:
                raise _invalid()
            fields[name] = (field[start:end], offset, stop, raw)
        if len(keys) == 1:
            value, changed = _prune_inline_events(field[start:end], matches)
        elif len(keys) == 2 or (len(keys) == 3 and keys[2] == "hooks"):
            value, changed, _ = _prune_inline_array(field[start:end], matches)
        else:
            continue
        if changed:
            position = offset + match.start("value")
            edits.append((position + start, position + end, value))
    remove_handler()
    if not edits:
        return data
    for start, end, replacement in sorted(edits, reverse=True):
        text = text[:start] + replacement + text[end:]
    updated = text.encode("utf-8")
    _newline_document(updated)
    return updated


def contains_inline_hook(data, known_paths):
    return rewrite_inline_hooks(data, lambda command: inline_guard_command(command, known_paths)) != data
