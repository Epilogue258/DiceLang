# 序列化技术方案

## 概述

为 Interpreter 提供持久化能力：会话结束时自动保存变量和宏，下次启动时恢复。

## 架构

```
Interpreter(file="state.json")  ← 用户入口
    ├── save() ──────────────┐
    ├── load() ──────────────┤
    ├── __enter__() → load() │  全部委托给
    └── __exit__()  → save() │
                              ▼
                         Serializer           ← 对外唯一暴露的序列化类
                           ├── classmethod save_state(path, vars, macros)
                           └── classmethod load_state(path) → (vars, macros)
                                     │
                                     ▼
                              serialize.py     ← 底层 AST 反射序列化
                              dumps / loads / dump / load
```

## 类设计

### `serialize.py`（已有，不变）

底层工具函数，专门处理单一 AST 节点的序列化：

- `dumps(node) → str` — AST → JSON 字符串
- `loads(s) → AstNode` — JSON → AST
- `dump(node, path)` — AST → 文件
- `load(path) → AstNode` — 文件 → AST

所有函数基于 `fields()` 反射，新增节点类型零维护。

### `Serializer` 类（新增，`src/dicelang/serializer.py`）

**职责**：包装完整会话状态（变量 + 宏）的读写。

```python
class Serializer:
    """会话状态序列化器。对外唯一暴露的序列化入口。"""

    @classmethod
    def save_state(cls, path: str | Path, vars: dict[str, int], macros: dict[str, AstNode]) -> None:
        """保存完整会话状态到文件。
        
        文件格式：
        {
            "vars": {"name": int, ...},
            "macros": {"name": "__cls__ ast dict", ...}
        }
        """

    @classmethod
    def load_state(cls, path: str | Path) -> tuple[dict[str, int], dict[str, AstNode]]:
        """从文件加载完整会话状态。文件不存在时返回 ({}, {})。"""
```

**设计要点**：

1. 纯 classmethod——无需实例化
2. 宏的 AST 节点用 `serialize.dumps` 序列化（嵌套在 state dict 中）
3. 文件不存在时 `load_state` 返回空字典，不抛异常
4. 类本身作为 API 边界：Interpreter 只依赖 `Serializer`，不碰底层 `serialize.py`

### `Interpreter` 改动

新增字段和控制流：

```python
class Interpreter:
    def __init__(self, text: str = "", *, file: str | None = None, ...):
        self.file = file
        ...

    # --- 上下文管理器 ---
    def __enter__(self):
        if self.file:
            self.vars, macros = self.load()
            self.macros = macros
            self.evaluator.vars = self.vars
            self.evaluator.macros = self.macros
        return self

    def __exit__(self, *args):
        if self.file:
            self.save()
        return False  # 不吞异常

    # --- 显式保存/加载 ---
    def save(self):
        Serializer.save_state(self.file, self.vars, self.macros)

    def load(self):
        return Serializer.load_state(self.file)

    def persist(self, file: str):
        """切换持久化文件并立即保存。"""
        self.file = file
        self.save()
```

## 用法示例

```python
# 1) 持久化会话（with 自动保存）
with Interpreter(file="state.json") as interp:
    interp.replace("x = 3d6; y = d20 + x")
    list(interp)  # 执行所有语句
# with 结束时自动写入 state.json

# 2) 后续会话自动恢复
with Interpreter(file="state.json") as interp:
    interp.replace("x + y")
    results = list(interp)

# 3) 显式操作（不用 with）
interp = Interpreter(file="state.json")
interp.load()                          # 等价于 __enter__ 的后半段
interp.evaluator.vars = interp.vars
interp.replace("x + y")
list(interp)
interp.save()

# 4) 纯内存（无文件）
interp = Interpreter("1+1")
list(interp)
```

## 文件格式

```json
{
    "vars": {
        "strength": 18,
        "hp": 42
    },
    "macros": {
        "fireball": {
            "__cls__": "DiceNode",
            "count": {"__cls__": "NumberNode", "value": 8},
            "sides": {"__cls__": "NumberNode", "value": 6},
            "selectors": [
                {"__cls__": "HighestMod", "count": {"__cls__": "NumberNode", "value": 2}}
            ]
        }
    }
}
```

- 变量：纯 `{name: int}`
- 宏：AST 节点用底层反射格式（同 `serialize.dumps`）
- 人可部分读（变量名清晰），宏可重新 parse

## 语义边界

| 操作 | 文件不存在 | 文件存在 |
|------|-----------|---------|
| `enter` / `load()` | 返回空 `({}, {})` | 加载并赋值 `self.vars/macros` |
| `exit` / `save()` | 创建新文件 | 覆盖 |

- `__exit__` 返回 `False`——异常照常传播，不吞
- `file=None` 时 `enter/exit` 为 no-op
- `save()` 不抛异常，写入失败时 raise（让调用方决定处理）

## 待决问题

1. **宏复解析**：`load_state` 返回的宏 AST 节点已被底层 `loads` 重建——不再需要 parse。但 `from __future__ import annotations` 下类型注解为字符串，`get_type_hints` 已处理。
2. **Roll 嵌套**：`DiceResNode.rolls` 中的 `Roll` NamedTuple 已有特殊标记 `__roll__`，底层已处理。
3. **向后兼容**：文件格式变化时需版本号。首次发布无此需求，后续可加 `"version": 1` 字段。
