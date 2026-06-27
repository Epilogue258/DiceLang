"""AST 节点 JSON 序列化与反序列化。

利用 dataclass 的 fields() 实现反射——新增/修改节点类型无需手动写序列化代码。

约定：
- 每个 dataclass 序列化为 {"__cls__": "类名", "field": ..., ...}
- TokenType (StrEnum) → 字符串，反序列化时 TokenType(str) 重建
- Roll (NamedTuple) → {"__roll__": true, ...}，特殊标记
- None 字段直接序列化为 null
- tuple → JSON 数组，反序列化时按字段类型提示还原为 tuple
- 普通 dict → json 对象
"""

from __future__ import annotations

import enum
import json
import types
import typing
from dataclasses import MISSING, fields, is_dataclass
from pathlib import Path
from typing import Any, get_args, get_origin

from . import astnode as ast
from . import statement as stmt
from .error import DiceLangError
from .tokens import TokenType

# ── 类型注册表 ──────────────────────────────────────────────────────────
# 收集所有可序列化的类，用于 __cls__ → class 的反查

_CLS_REGISTRY: dict[str, type] = {}


def _register_module_classes(module: object) -> None:
    """将模块内所有 dataclass 加入注册表。"""
    for name in dir(module):
        obj = getattr(module, name)
        if isinstance(obj, type) and (is_dataclass(obj) or issubclass(obj, DiceLangError)):
            _CLS_REGISTRY[name] = obj


for _mod in (ast, stmt):
    _register_module_classes(_mod)


# ── 类型检查辅助 ────────────────────────────────────────────────────────


def _get_type_hints(cls: type) -> dict[str, type]:
    """安全获取类型提示，处理 from __future__ import annotations 的字符串注释。"""
    try:
        return typing.get_type_hints(cls)
    except Exception:
        return {f.name: f.type for f in fields(cls)}


def _is_union_type(origin: type | None) -> bool:
    """检查 origin 是否为 Union 或 Optional 的类型构造器。"""
    return origin is types.UnionType or origin is typing.Union


def _unwrap_optional(tp: type) -> type | None:
    """如果 tp 是 Optional[X]，返回 X；否则返回 tp。"""
    origin = get_origin(tp)
    if _is_union_type(origin):
        args = get_args(tp)
        non_none = [a for a in args if a is not type(None)]
        if len(non_none) == 1:
            return non_none[0]
    return tp


def _get_container_type(tp: type) -> tuple[type, type] | None:
    """如果 tp 是 list[X] 或 tuple[X, ...]，返回 (origin, element_type)。"""
    origin = get_origin(tp)
    if origin in (list, tuple):
        args = get_args(tp)
        if args:
            return origin, args[0]
    return None


# ── 序列化（对象 → dict / JSON） ──────────────────────────────────────


def to_dict(obj: Any) -> Any:
    """递归地将 DiceLang 对象转换为 JSON 兼容结构。"""
    if obj is None:
        return None

    # 基本类型直接返回
    if isinstance(obj, (int, float, str, bool)):
        return obj

    # TokenType (StrEnum) → 字符串
    if isinstance(obj, TokenType):
        return str(obj)

    # Roll (NamedTuple) → 带标记的 dict
    if isinstance(obj, ast.Roll):
        return {
            "__roll__": True,
            "value": obj.value,
            "sides": obj.sides,
            "marked": obj.marked,
            "exploded": obj.exploded,
            "reroll_chain": obj.reroll_chain,
        }

    # DiceLangError → 带标记的 dict（仅序列化 message/pos/length）
    if isinstance(obj, DiceLangError):
        return {
            "__error__": True,
            "cls": type(obj).__name__,
            "message": str(obj).partition("\n")[0],
            "pos": obj.pos,
            "length": obj.length,
        }

    # dataclass → {"__cls__": ..., field: value, ...}
    if is_dataclass(obj) and not isinstance(obj, type):
        data: dict[str, Any] = {"__cls__": type(obj).__name__}
        for field in fields(obj):
            value = getattr(obj, field.name)
            data[field.name] = to_dict(value)
        return data

    # 枚举（非 TokenType，如 Family）
    if isinstance(obj, enum.Enum):
        return obj.name

    # 序列与映射
    if isinstance(obj, (list, tuple)):
        return [to_dict(item) for item in obj]

    if isinstance(obj, dict):
        return {k: to_dict(v) for k, v in obj.items()}

    # 兜底：转字符串（不应触发）
    return str(obj)


# ── 反序列化（dict / JSON → 对象） ────────────────────────────────────


def from_dict(data: Any, hint: type = object) -> Any:
    """递归地将 JSON 兼容结构恢复为 DiceLang 对象。

    Args:
        data: 要反序列化的数据。
        hint: 期望的类型提示（用于 tuple/list 区分、Optional 处理等）。
    """
    if data is None:
        return None

    # ── 处理容器类型 ──
    container = _get_container_type(hint)
    if container is not None:
        origin, elem_type = container
        if isinstance(data, list):
            result = [from_dict(item, elem_type) for item in data]
            return tuple(result) if origin is tuple else list(result)

    # 如果是 Optional，unwrap 后继续
    unwrapped = _unwrap_optional(hint)

    # ── 处理标记 dict ──
    if isinstance(data, dict):
        # Roll 重建
        if data.get("__roll__"):
            return ast.Roll(
                value=data["value"],
                sides=data["sides"],
                marked=data.get("marked", False),
                exploded=data.get("exploded", False),
                reroll_chain=tuple(data.get("reroll_chain", ())),
            )

        # DiceLangError 重建（仅基本信息）
        if data.get("__error__"):
            cls_name = data.get("cls", "DiceLangError")
            cls = _CLS_REGISTRY.get(cls_name, DiceLangError)
            return cls(message=data.get("message", ""), pos=data.get("pos"), length=data.get("length"))

        # dataclass 重建
        if "__cls__" in data:
            cls_name = data["__cls__"]
            cls = _CLS_REGISTRY.get(cls_name)
            if cls is None:
                raise ValueError(f"未知的类: {cls_name}")
            type_hints = _get_type_hints(cls)
            kwargs: dict[str, Any] = {}
            for field in fields(cls):
                if field.name in data:
                    field_hint = type_hints.get(field.name, field.type)
                    kwargs[field.name] = from_dict(data[field.name], field_hint)
                elif field.default is not MISSING:
                    continue  # 使用默认值
                elif field.default_factory is not MISSING:
                    continue
                else:
                    raise ValueError(f"反序列化 {cls_name} 时缺少字段: {field.name}")
            return cls(**kwargs)

        # 普通 dict
        hint_origin = get_origin(unwrapped) if unwrapped is not object else None
        if _is_union_type(hint_origin):
            # 如果是 dict[str, X] 类型的 Union 等，跳过
            pass
        elif hint_origin is dict:
            _, val_type = get_args(unwrapped)
            return {k: from_dict(v, val_type) for k, v in data.items()}
        # 没有类型提示的常规 dict
        return {k: from_dict(v) for k, v in data.items()}

    # ── 处理基本类型 ──
    if isinstance(data, (int, float, bool)):
        return data

    # 字符串：如果 hint 是 TokenType，重建为 TokenType
    if isinstance(data, str):
        if unwrapped is TokenType:
            return TokenType(data)
        # enum.Flag (如 Family) → 按 name 重建
        if isinstance(unwrapped, type) and issubclass(unwrapped, enum.Enum):
            try:
                return unwrapped[data]
            except KeyError:
                return data
        return data

    # list（无容器类型提示）
    if isinstance(data, list):
        return [from_dict(item) for item in data]

    return data


# ── 顶层序列化 / 反序列化接口 ──────────────────────────────────────────


def dumps(obj: Any, indent: int = 2, ensure_ascii: bool = False, **kwargs) -> str:
    """将 DiceLang 对象序列化为 JSON 字符串。"""
    return json.dumps(to_dict(obj), indent=indent, ensure_ascii=ensure_ascii, **kwargs)


def loads(json_str: str) -> Any:
    """从 JSON 字符串反序列化 DiceLang 对象。"""
    return from_dict(json.loads(json_str))


def load(fp: str | Path) -> Any:
    """从文件读取并反序列化。"""
    data = json.loads(Path(fp).read_text(encoding="utf-8"))
    return from_dict(data)


def dump(obj: Any, fp: str | Path, indent: int = 2, ensure_ascii: bool = False, **kwargs) -> None:
    """将对象序列化并写入文件。"""
    Path(fp).write_text(dumps(obj, indent=indent, ensure_ascii=ensure_ascii, **kwargs), encoding="utf-8")


# ── 宏专属便捷接口 ──────────────────────────────────────────────────────


def macros_to_dict(macros: dict[str, ast.AstNode]) -> dict[str, Any]:
    """将宏字典 (name → AstNode) 转换为可序列化的 dict。"""
    return {name: to_dict(node) for name, node in macros.items()}


def macros_from_dict(data: dict[str, Any]) -> dict[str, ast.AstNode]:
    """从 dict 恢复宏字典。"""
    return {name: from_dict(node) for name, node in data.items()}


def save_macros(macros: dict[str, ast.AstNode], path: str | Path) -> None:
    """将宏保存到 JSON 文件。"""
    dump(macros_to_dict(macros), path)


def load_macros(path: str | Path) -> dict[str, ast.AstNode]:
    """从 JSON 文件加载宏。"""
    return macros_from_dict(load(path))


# ── 变量专属便捷接口 ────────────────────────────────────────────────────


def vars_to_dict(variables: dict[str, int]) -> dict[str, int]:
    """变量直接可序列化（int 值），仅做类型标注用。"""
    return dict(variables)


def vars_from_dict(data: dict[str, Any]) -> dict[str, int]:
    """从 dict 恢复变量字典。"""
    return {str(k): int(v) for k, v in data.items()}


def save_vars(variables: dict[str, int], path: str | Path) -> None:
    """将变量保存到 JSON 文件。"""
    dump(vars_to_dict(variables), path)


def load_vars(path: str | Path) -> dict[str, int]:
    """从 JSON 文件加载变量。"""
    return vars_from_dict(load(path))


# ── 完整解释器状态持久化 ────────────────────────────────────────────────


def save_state(
    macros: dict[str, ast.AstNode],
    vars: dict[str, int] | None = None,
    path: str | Path = "dicelang_state.json",
) -> None:
    """将宏和变量保存到单个 JSON 文件。"""
    payload: dict[str, Any] = {
        "version": 1,
        "macros": macros_to_dict(macros),
    }
    if vars is not None:
        payload["vars"] = vars_to_dict(vars)
    dump(payload, path)


def load_state(path: str | Path = "dicelang_state.json") -> dict[str, Any]:
    """从 JSON 文件加载状态，返回 {"macros": ..., "vars": ...}。"""
    payload = load(path)
    result: dict[str, Any] = {}
    if "macros" in payload:
        result["macros"] = macros_from_dict(payload["macros"])
    if "vars" in payload:
        result["vars"] = vars_from_dict(payload["vars"])
    return result
