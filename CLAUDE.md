# DiceLang

骰子表达式解析与求值的领域特定语言（DSL），面向桌游 RPG 场景。

## 约定

该文件的作用是记录 agent 在本项目中可能会遇到的常见错误和易混淆之处。
如果你在项目中遇到任何让你感到意外的情况，请及时告知与你协作的开发者，并在该文件中注明这一情况，以避免今后的 agent 重复踩坑。

## 工作流程

每次修改代码前，**必须**按以下流程操作：

1. **改前检查版本控制** - 动手前先检查 `jj log`，决定是否需要创建新变更
   ```bash
   jj log                        # 查看当前变更
   jj new                        # 如有现有变更，创建新变更
   # 或使用 branch 管理复杂改动
   ```

2. **改代码**

3. **运行测试** - 根据改动范围选择合适的测试
   ```bash
   uv run pytest test/unit/test_parser.py     # 只改了 parser
   uv run pytest test/unit/                   # 改了多个核心组件
   uv run pytest test/                        # 改动影响全局
   ```

4. **添加/更新变更描述** - 确保 `jj log` 的变更描述清晰准确
   ```bash
   jj describe -m "描述内容"     # 更新变更描述
   ```

项目使用 `uv` 管理依赖，Python 3.13.5，测试框架 pytest。

## 环境注意事项

**经验教训：**
- 遇到工具不可用时，**先问开发者**安装方式（scoop/choco/手动），而不是反复自查文件系统
- Windows 上可以通过 `where.exe <命令名>` 查找可执行文件路径

## 版本控制

项目使用 **JujuStu（jj）** 进行版本控制，而非传统 Git。

**重要约定**：有代码改动时，必须确认 `jj log` 的变更内容是否合理：

- 合理：描述清晰、改动范围正确
- 不合理：使用 `jj new` 或 `jj commit` 手动推进变更后再调整

**多功能改动**：如果改动同时涉及多项功能，可以手动添加描述，对新添加的修改进行 `squash` 或 `split`。

**历史变更**：已有的修改（非本次对话新增），就算不合理也放过，不做处理。

## 编码约定

- 注释和文档使用中文
- 错误类型继承自 `DiceLangError`，按组件分 `LexerError` / `ParserError` / `EvaluatorError`。未完成的功能使用`TodoError`

## family / is_reduced 契约（折叠门控）

- 门控条件①（就绪性）：`child.is_reduced` 是子节点可否当值的**唯一判据**（NumberNode / 无选择器 DiceResNode）。不得再用 `family == ALL` 判就绪。
- 门控条件②（节奏性）：`same_family(node, node.children)` 对**原始**子节点做族别交集——同族级联、跨族暂停一趟，造就 `(2+2+2)*(3+3+3) → (6) * (9) → 54` 的分层步骤。这是刻意设计，重构时必须保留其"读原始子节点"的时机。
- family 只承载族别标记 + 节奏载体，不再被当作就绪信号读取；`UnaryOpNode.family=ALL`、`GroupNode 带选择器时 ALL` 是刻意保留的 father 侧语义，不是 bug。
- **用反射重建节点的代码（_expand_macros、_distribute_selectors、tree_depth）必须走 `fields()` 遍历 + 基类 `AstNode.reconstruct`**——`GroupNode` 的覆写版 reconstruct 会把 attrs 全当 group 字段，配合其特殊的 `__iter__` 顺序会把选择器溢进 group。
- `GroupNode.__str__` 对"单元素且 is_reduced"的组剥除冗余括号（`(3)` → `3`）；未就绪或带选择器的组保留括号。

## 宏当即绑定（定义期展开）

- 宏在 `eval_stmt` 的 `MacroDefStmt` 分支定义期即刻展开（`Evaluator._expand_macros`）：体内所有 `MacroRefNode` 就地替换为宏体，`MacroDefRes.expr_str` 显示展开式。
- **不变式：`self.macros` 中存储的宏体必不含 `MacroRefNode`**——新增/修改宏相关代码必须维持该不变式。环（自引用/互引用/重定义环）因此在结构上不可表示，序列化后的宏也天然无环。
- 展开遍历走 `fields()` 而非 `__iter__()`（需下钻 `selectors` 等容器字段，如 `h(&b)`），重建必须用基类 `AstNode.reconstruct`——`GroupNode`/`FuncCallNode` 覆写版的 attrs 语义不同。
- 先定义后引用：定义时引用未定义的宏会在定义期报 `EvaluatorError`，定位指向引用本身。
- 内联进宏体的节点保留其定义处的 pos/length，宏体内报错定位指向宏定义处而非引用处。

## serialize.py 序列化模块

### 核心设计

- `serialize.py` 使用 **反射驱动** 的 JSON 序列化——新增/修改节点类型无需手动写序列化代码。
- 通过 `__cls__` / `__roll__` / `__error__` 等标记区分重建的目标类型。
- 类型提示（通过 `typing.get_type_hints()`）用于 tuple/list 区分、Optional 处理、TokenType 重建。

### 关键陷阱

1. **`Interpreter` 与 `Evaluator` 的 macros 引用**：
   - `Interpreter.__init__()` 创建 `Evaluator` 时传入 `self.macros`，**构造后两者指向同一 dict**。
   - 但如果后续做 `interp.macros = new_dict`，则 `interp.evaluator.macros` 仍然指向旧 dict。
   - **正确的做法是**：创建 Interpreter 时直接传入 `macros=` 参数，或用 `interp.evaluator.macros = new_dict` 同步更新。

2. **`&` 的两义性**：
   - 表达式开头的 `&` 被解析器视为宏定义（`&name = expr`）。
   - 表达式内部的 `&name` 才是宏引用。
   - 所以用 `Interpreter('&atk + 1')` 会解析为宏定义而不是宏引用。

3. **`typing.Enum` 不存在**：Python 3 的 `typing` 模块没有 `Enum`。应使用 `import enum; enum.Enum`。

4. **`from __future__ import annotations`** 导致类型提示存储为字符串。使用 `typing.get_type_hints()` 在运行时解析。

5. **`int | None` 的 `get_origin()`** 返回 `types.UnionType`（Python 3.10+），而非 `typing.Union`。需同时检查两者。

### 便捷接口

| 接口 | 用途 |
|------|------|
| `save_macros(macros, path)` / `load_macros(path)` | 宏持久化 |
| `save_vars(vars, path)` / `load_vars(path)` | 变量持久化 |
| `save_state(macros, vars, path)` / `load_state(path)` | 完整状态持久化 |
| `dumps(obj)` / `loads(json_str)` | 通用序列化/反序列化 |
| `dump(obj, fp)` / `load(fp)` | 文件读写 |
