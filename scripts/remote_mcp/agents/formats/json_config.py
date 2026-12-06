"""Targeted JSON object and hook-array updates."""

from dataclasses import dataclass

from ..config_io import AgentError, json_bytes, json_object


def object_at(root, path, *, create=False):
    current = root
    for key in path:
        if key not in current:
            if not create:
                return {}
            current[key] = {}
        current = current[key]
        if not isinstance(current, dict):
            raise AgentError("INVALID_CONFIG", "配置中的容器必须是 JSON 对象。")
    return current


@dataclass(frozen=True)
class JsonEntry:
    path: object
    parents: tuple
    key: str
    value: dict
    owns: object

    def active(self, transaction):
        values = object_at(json_object(transaction.read(self.path)), self.parents)
        if self.key in values and not self.owns(values[self.key]):
            raise AgentError("CONFLICT", "配置已含同名条目，无法确认归属 Ferret。")
        return self.key in values and values[self.key] == self.value

    def revise(self, transaction, enabled):
        data = transaction.read(self.path)
        root = json_object(data)
        values = object_at(root, self.parents)
        if self.key in values and not self.owns(values[self.key]):
            raise AgentError("CONFLICT", "配置已含同名条目，无法确认归属 Ferret。")
        if enabled:
            if self.key not in values or values[self.key] != self.value:
                object_at(root, self.parents, create=True)[self.key] = self.value
                transaction.write(self.path, json_bytes(root))
        elif self.key in values:
            del values[self.key]
            transaction.write(self.path, json_bytes(root))


def _hook_groups(events, event):
    groups = events.get(event, [])
    if not isinstance(groups, list) or any(not isinstance(group, dict) for group in groups):
        raise AgentError("INVALID_CONFIG", "Hook 事件必须是处理器分组数组。")
    return groups


def _remove_owned(groups, owns):
    filtered = []
    for group in groups:
        handlers = group.get("hooks")
        if not isinstance(handlers, list) or any(not isinstance(hook, dict) for hook in handlers):
            raise AgentError("INVALID_CONFIG", "Hook 分组中的处理器必须是对象数组。")
        kept = [hook for hook in handlers if not owns(hook)]
        if kept == handlers:
            filtered.append(group)
        elif kept:
            filtered.append({**group, "hooks": kept})
    return filtered


@dataclass(frozen=True)
class JsonHookGroups:
    path: object
    parents: tuple
    groups: dict
    owns: object

    def active(self, transaction):
        events = object_at(json_object(transaction.read(self.path)), self.parents)
        for event, desired in self.groups.items():
            groups = _hook_groups(events, event)
            if groups.count(desired) != 1:
                return False
            remaining = [group for group in groups if group != desired]
            if _remove_owned(remaining, self.owns) != remaining:
                return False
        return True

    def revise(self, transaction, enabled):
        if enabled and self.active(transaction):
            return
        data = transaction.read(self.path)
        root = json_object(data)
        events = object_at(root, self.parents, create=enabled)
        changed = False
        for event, desired in self.groups.items():
            groups = _hook_groups(events, event)
            updated = _remove_owned(groups, self.owns)
            if enabled:
                updated.append(desired)
            if groups == updated:
                continue
            if updated:
                events[event] = updated
            else:
                events.pop(event, None)
            changed = True
        if changed:
            transaction.write(self.path, json_bytes(root))
