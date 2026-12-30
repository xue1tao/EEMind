"""Portable, offline-only solver inputs. Never reuse a stored wiring as a result."""
import json
import re

from .contracts import check_replay, input_digest, parse_json, replay_source


def _text(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def outcome_digest(result):
    # Include diagnostics and actual wire order, excluding search effort and input metadata.
    return input_digest({k: v for k, v in result.items() if k not in ("stats", "constraints")})


def pack(spec, snapshots, result):
    config = dict(result["constraints"], replay=replay_source(spec, snapshots))
    body = dict(format="eemind-replay/1", system=spec, snapshots=snapshots, constraints=config,
                expected=outcome_digest(result))
    file = _text(dict(body, checksum=input_digest(body)))
    if len(_text({"file": file}).encode("utf8")) > 12 * 1024 * 1024:
        raise ValueError("完整复现文件超过工作台请求上限，请单独下载约束并保留原始输入。")
    return file


def unpack(text):
    if not isinstance(text, str):
        raise ValueError("请选择复现文件")
    data = parse_json(text)
    if not isinstance(data, dict) or data.get("format") != "eemind-replay/1":
        raise ValueError("请选择 EEMind 复现文件 v1，普通清单请通过导入工程打开。")
    checksum = data.pop("checksum", None)
    if set(data) != {"format", "system", "snapshots", "constraints", "expected"} or checksum != input_digest(data):
        raise ValueError("复现文件内容已变化或不完整，请重新导出。")
    if not isinstance(data["expected"], str) or not re.fullmatch("[a-f0-9]{64}", data["expected"]):
        raise ValueError("复现文件缺少有效的预期结果摘要")
    fields = ("system", "snapshots", "constraints")
    if not all(isinstance(data[k], dict) for k in fields) or "replay" not in data["constraints"]:
        raise ValueError("复现文件缺少原始输入或来源摘要")
    check_replay(data["constraints"], data["system"], data["snapshots"])
    return {k: _text(data[k]) for k in fields}, data["expected"]
