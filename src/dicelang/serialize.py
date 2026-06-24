"""AST 节点 JSON 序列化与反序列化。

利用 dataclass 的 fields() 实现反射——新增/修改节点类型无需手动写序列化代码。

约定：
- 每个节点序列化为 {"__cls__": "类名", "field": ..., ...}
- TokenType (StrEnum) → 字符串，反序列化时 TokenType(str) 重建
- Roll (NamedTuple) → {"__roll__": true, ...}，特殊标记
- None 字段直接序列化为 null
"""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any, get_args, get_origin

from . import astnode as ast
from .tokens import TokenType

# --- 注册表 ---
_CLS_REGISTRY: dict[str, type] = {}


def _build_registry():
    for name in dir(ast):
        obj = getattr(ast, name)
        if not (is_dataclass(obj) and isinstance(obj, type) and issubclass(obj, ast.AstNode)):
            continue
        if obj in (ast.AstNode, ast.ModifierNode):
            continue
        _CLS_REGISTRY[name] = obj


_build_registry()


# ============================================================
# 序列化
# ============================================================


def to_dict(node: ast.AstNode) -> dict[str, Any]:
    """AST 节点 → dict。"""
    result: dict[str, Any] = {"__cls__": type(node).__name__}
    for f in fields(node):
        result[f.name] = _serialize(getattr(node, f.name))
    return result


def _serialize(obj: Any) -> Any:
    if isinstance(obj, ast.AstNode):
        return to_dict(obj)
    if isinstance(obj, ast.Roll):
        return {
            "__roll__": True,
            "value": obj.value,
            "sides": obj.sides,
            "marked": obj.marked,
            "exploded": obj.exploded,
            "reroll_chain": list(obj.reroll_chain),
        }
    if isinstance(obj, TokenType):
        return str(obj)
    if isinstance(obj, tuple):
        return [_serialize(item) for item in obj]
    # int, str, bool, None → 直接返回
    return obj


def dumps(node: ast.AstNode, **json_kwargs) -> str:
    """序列化为 JSON 字符串。"""
    return json.dumps(to_dict(node), ensure_ascii=False, **json_kwargs)


def dump(node: ast.AstNode, path: str | Path, **json_kwargs):
    """序列化并写入文件。"""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(to_dict(node), f, ensure_ascii=False, **json_kwargs)


# ============================================================
# 反序列化
# ============================================================


def from_dict(data: dict[str, Any]) -> ast.AstNode:
    """dict → AST 节点（反射重建）。"""
    cls_name = data["__cls__"]
    cls = _CLS_REGISTRY[cls_name]
    kwargs: dict[str, Any] = {}
    for key in data:
        if key == "__cls__":
            continue
        kwargs[key] = _deserialize(data[key], cls, key)
    return cls(**kwargs)


def _deserialize(obj: Any, parent_cls: type | None = None, field_name: str | None = None) -> Any:
    if isinstance(obj, dict):
        if obj.get("__roll__"):
            return ast.Roll(
                value=obj["value"],
                sides=obj["sides"],
                marked=obj.get("marked", False),
                exploded=obj.get("exploded", False),
                reroll_chain=tuple(obj.get("reroll_chain", ())),
            )
        if "__cls__" in obj:
            return from_dict(obj)
        return {k: _deserialize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        items = [_deserialize(item) for item in obj]
        if parent_cls is not None and field_name is not None:
            field_type = _get_field_type(parent_cls, field_name)
            if field_type is not None and field_type is tuple:
                return tuple(items)
        return items
    if isinstance(obj, str):
        if parent_cls is not None and field_name is not None:
            if _get_field_type(parent_cls, field_name) is TokenType:
                return TokenType(obj)
    return obj


def _get_field_type(cls: type, field_name: str) -> type | None:
    """返回字段类型的 origin（如 tuple、TokenType），处理 Optional 和泛型。

    使用 typing.get_type_hints() 解决 from __future__ import annotations 导致的字符串注解。
    """
    from typing import get_type_hints

    hints = get_type_hints(cls, include_extras=False)
    tp = hints.get(field_name)
    if tp is None:
        return None
    return _unwrap_optional(tp)


def _unwrap_optional(tp: Any) -> Any:
    """从 Optional[X] / X | None 中提取 X 的 origin；
    非 Union 的泛型（如 tuple[...]）直接返回 origin。"""
    origin = get_origin(tp)
    if origin is not None:
        args = get_args(tp)
        # 是否为 Optional / Union（含 None 参数）
        if any(a is type(None) for a in args):
            for arg in args:
                if arg is not type(None):
                    inner = get_origin(arg)
                    return inner if inner is not None else arg
        # 非 Union 泛型（tuple[X], list[X] 等）→ 返回 origin
        return origin
    return tp


def loads(json_str: str) -> ast.AstNode:
    """JSON 字符串 → AST 节点。"""
    return from_dict(json.loads(json_str))


def load(path: str | Path) -> ast.AstNode:
    """从文件读取并反序列化。"""
    with open(path, encoding="utf-8") as f:
        return from_dict(json.load(f))
