"""Apply explicit, net-bound pin edits to a copy of an existing manifest."""
from .topology import build
from .review import review


def revise(spec, snapshots, changes):
    if not isinstance(changes, list) or not changes:
        raise ValueError("请先修改至少一个端子")
    records = {tuple(r["endpoint"]): r for r in spec.get("declarations", [])}
    seen = {}
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"endpoint", "net", "fields"}:
            raise ValueError("修改项需要端点、当前网络和属性")
        endpoint = change["endpoint"]
        if (not isinstance(endpoint, list) or len(endpoint) != 3 or
                not all(isinstance(part, str) for part in endpoint)):
            raise ValueError("端点需要板卡、连接器和针号三个字符串")
        key = tuple(endpoint)
        if key in seen:
            raise ValueError(f"重复修改端子 {'/'.join(key)}")
        seen[key] = change["net"]
        fields = change["fields"]
        if fields is None:
            if key not in records:
                raise ValueError("该端子没有可移除的声明")
            del records[key]
        else:
            if not isinstance(fields, dict) or {"endpoint", "net"} & fields.keys():
                raise ValueError("属性不可覆盖端点或网络")
            records[key] = dict(fields, endpoint=endpoint, net=change["net"])

    draft = dict(spec, declarations=list(records.values()))
    graph = build(draft, snapshots)
    pins = {(p["board"], p["ref"], p["number"]): p for p in graph["pins"]}
    for key, net in seen.items():
        if key not in pins or pins[key]["net"] != net:
            raise ValueError(f"{'/'.join(key)} 网络已变化，请重新核对端子")
    graph["review"] = review(graph)
    return draft, graph
