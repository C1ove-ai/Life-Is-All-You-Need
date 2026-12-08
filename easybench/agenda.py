"""Merge the interviewer's incremental agenda without losing unresolved questions."""
import re


def _number(value):
    if not isinstance(value, str) or not re.fullmatch(r"G[1-9][0-9]*", value):
        raise ValueError("计划编号须为 G 加正整数，例如 G1。")
    return int(value[1:])


def _entry(item):
    if not isinstance(item, dict) or not isinstance(item.get("goal"), str) or not item["goal"].strip():
        raise ValueError("每个计划项需要具体的目标文字。")
    if item.get("status") not in ("open", "covered", "unavailable"):
        raise ValueError("计划项状态应为 open、covered 或 unavailable。")
    sources = item.get("sources")
    if not isinstance(sources, list) or not all(isinstance(s, str) and s for s in sources):
        raise ValueError("计划项的 sources 须为回答编号列表。")
    if item["status"] != "open" and not sources:
        raise ValueError("结束计划项前，请给出支持这次处置的回答编号。")
    return dict(item, goal=item["goal"].strip(), sources=list(sources))


def normalize(previous):
    """Migrate legacy goal strings in chronological order, preserving issued identifiers."""
    if not isinstance(previous, list):
        raise ValueError("访谈计划应为列表。")
    entries = [_entry(item) for item in previous]
    reserved = set()
    for item in entries:
        if "id" not in item:
            continue
        # Older releases accepted arbitrary extra JSON fields, including "id".
        # Retain the first recognized owner and migrate duplicates or legacy metadata.
        try:
            _number(item["id"])
        except ValueError:
            item.pop("id")
            continue
        if item["id"] in reserved:
            item.pop("id")
        else:
            reserved.add(item["id"])
    next_number = 1
    for item in entries:
        if "id" not in item:
            while f"G{next_number}" in reserved:
                next_number += 1
            item["id"] = f"G{next_number}"
            reserved.add(item["id"])
    return entries


def merge(previous, updates):
    """Keep omitted entries, update identified ones and append new goals in proposal order."""
    if not isinstance(updates, list):
        raise ValueError("本轮的计划更新应为列表。")
    result = normalize(previous)
    positions = {item["id"]: i for i, item in enumerate(result)}
    names = {}
    for item in result:
        names.setdefault(item["goal"], set()).add(item["id"])
    updated = set()
    next_number = max((_number(i) for i in positions), default=0) + 1
    for candidate in updates:
        item = _entry(candidate)
        name = item["goal"]
        gid = item.get("id")
        matching = names.get(name, set())
        if "id" in item:
            _number(gid)
            if matching and gid not in matching:
                raise ValueError("该目标文字已经在计划内，请沿用它的编号。")
        elif len(matching) > 1:
            raise ValueError("多项计划使用相同目标文字，请用已有编号明确要更新哪一项。")
        elif matching:
            gid = next(iter(matching))

        if gid in updated:
            raise ValueError("同一次更新不能多次改写同一计划编号。")
        if gid in positions:
            i = positions[gid]
            old = result[i]
            if old["status"] != "open":
                if name != old["goal"]:
                    raise ValueError("已结束的计划编号不能改名为另一目标；请为新疑点另开计划项。")
                if item["status"] == "open" and not item["sources"]:
                    raise ValueError("重新打开已结束的目标时，请指出引起疑点的回答；新反馈也可以另开目标。")
            names[old["goal"]].discard(gid)
            result[i] = dict(item, id=gid)
        else:
            if gid is not None and gid != f"G{next_number}":
                raise ValueError(f"未知计划编号 {gid}。新目标可留空编号，下一可用编号为 G{next_number}。")
            gid = f"G{next_number}"
            next_number += 1
            positions[gid] = len(result)
            result.append(dict(item, id=gid))
        names.setdefault(name, set()).add(gid)
        updated.add(gid)
    return result


def require_ready(merged):
    remaining = [item for item in merged if item["status"] == "open"]
    if remaining:
        example = remaining[0]
        raise ValueError(f"仍有 {len(remaining)} 项待查明，例如 {example['id']} {example['goal']}。"
                         "请继续追问，或引用原话说明已经解决或本次无法取得依据。")
