"""Edit one Cordis patch list item while preserving all other YAML."""

from dataclasses import dataclass
import json
import re

from ..config_io import AgentError

ITEM = re.compile(r"(?m)^-[ \t]+")
ID = re.compile(r"""(?m)^(?:-[ \t]+|[ \t]+)id\s*:\s*(['"]?)([a-zA-Z0-9._-]+)\1[ \t]*(?:#.*)?\r?$""")
SERVER = re.compile(r"""(?m)^\s+serverName\s*:\s*(['"]?)([a-zA-Z0-9._-]+)\1[ \t]*(?:#.*)?\r?$""")
YAML_NAME = "'@deepseek-ai/dsh-mcp-client'"


def _text(data):
    if data is None:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeError:
        raise AgentError("INVALID_CONFIG", "DSH 补丁必须为 UTF-8。") from None


def _blocks(data):
    text = _text(data)
    heads = list(ITEM.finditer(text))
    if re.search(r"(?m)^(?:---|\.\.\.)(?:[ \t]|$)", text):
        raise AgentError("INVALID_CONFIG", "含显式文档边界的 DSH 补丁无法安全编辑。")
    if not heads:
        content = "".join(line for line in text.splitlines() if not line.lstrip().startswith("#")).strip()
        if content not in ("", "[]"):
            raise AgentError("INVALID_CONFIG", "DSH 补丁必须使用受支持的 YAML 列表布局。")
    result = []
    for head, after in zip(heads, [*(head.start() for head in heads[1:]), len(text)]):
        lines = text[head.start():after].splitlines(keepends=True)
        # Standalone comments and blank lines after an item are independent.
        while len(lines) > 1 and (not lines[-1].strip() or lines[-1].lstrip().startswith("#")):
            lines.pop()
        block = "".join(lines)
        result.append((head.start(), head.start() + len(block), block))
    return text, result


def _yaml_item(data, name):
    text, blocks = _blocks(data)
    matches = []
    for start, end, item in blocks:
        ids = [m[2] for m in ID.finditer(item)]
        if name in ids or any(match[2] == name for match in SERVER.finditer(item)):
            matches.append((start, end, item))
    if len(matches) > 1:
        raise AgentError("CONFLICT", "DSH 补丁重复声明 Ferret MCP。")
    return text, matches[0] if matches else None


def _owned(item, owns, name):
    pattern = re.compile(r"^[ \t]*(?:-[ \t]+)?([A-Za-z]+):[ \t]*(.*)$")
    values = {}
    for line in item.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = pattern.fullmatch(line)
        if match is None or match[1] in values:
            return False
        values[match[1]] = match[2]
    if set(values) != {"insert", "id", "name", "config", "serverName", "transport", "command", "args"}:
        return False
    try:
        args = json.loads(values["args"])
    except ValueError:
        return False
    return (not values["insert"] and values["id"] == name and values["name"] == YAML_NAME
            and not values["config"] and values["serverName"] == name
            and values["transport"] == "stdio"
            and owns({"command": values["command"], "args": args}))


@dataclass(frozen=True)
class YamlMCP:
    path: object
    value: dict
    owns: object
    name: str = "ferret-remote"

    def _encoded(self, newline):
        return newline.join([
            "- insert:", f"    - id: {self.name}", f"      name: {YAML_NAME}", "      config:",
            f"        serverName: {self.name}", "        transport: stdio",
            f"        command: {self.value['command']}",
            "        args: " + json.dumps(self.value["args"], ensure_ascii=False), "",
        ])

    def active(self, transaction):
        text, current = _yaml_item(transaction.read(self.path), self.name)
        newline = "\r\n" if "\r\n" in text else "\n"
        return bool(current and current[2] == self._encoded(newline))

    def revise(self, transaction, enabled):
        text, current = _yaml_item(transaction.read(self.path), self.name)
        newline = "\r\n" if "\r\n" in text else "\n"
        desired = self._encoded(newline) if enabled else ""
        if current is not None:
            start, end, value = current
            if value == desired:
                return
            if not _owned(value, self.owns, self.name):
                raise AgentError("CONFLICT", "DSH 补丁已有同名服务器，无法确认归属 Ferret。")
            comments = "".join(line for line in value.splitlines(keepends=True)
                               if line.lstrip().startswith("#"))
            updated = text[:start] + comments + desired + text[end:]
        elif enabled:
            text = re.sub(r"(?m)^\[\][ \t]*(?:\r?\n|$)", "", text)
            if text and not text.endswith(newline):
                text += newline
            updated = text + desired
        else:
            return
        transaction.write(self.path, updated.encode())
