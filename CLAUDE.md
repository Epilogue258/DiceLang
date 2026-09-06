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
- **异常分两大互斥家族，判据唯一：该失败能否由合法输入触发。**
  - **能 → `DiceLangError`**（`LexerError`/`ParserError`/`EvaluatorError`/`TodoError`）：预期内的**领域失败**，属输入数据的一部分，由 `Evaluator.eval()` 包装成 `ErrorRes` 交给上层。它意味着「用户写的东西不合法」。
  - **不能 → `InternalError` 家族**（**刻意不继承 `DiceLangError`**）：**程序缺陷**（违反设计前提/内部不变量）。它必须穿透 `eval()` 边界、被 fuzz 的 `except Exception` 捕获；一旦被塞回 `DiceLangError`，就会伪装成 `ErrorRes` 令安全网失效。现有成员：`NonConvergenceError`（化简不收敛）、`DiceResNode.value` 在未就绪时抛的 `InternalError`（门控放行了未就绪节点）。
  - 对照：`max_depth` 超限（嵌套过深）仍是 `EvaluatorError`——它**用户可触发**、属预期内的领域失败；而步数超限**用户已无法触发**（P0-1 后宏环结构性不可表示），故归为程序缺陷。
  - 详见 `src/dicelang/error.py` 顶部/底部注释与 `docs/bug-report.md` 契约定义。

## family / is_reduced 契约（折叠门控）

- 门控条件①（就绪性）：`child.is_reduced` 是子节点可否当值的**唯一判据**（NumberNode / 无选择器 DiceResNode）。不得再用 `family == ALL` 判就绪。
- 门控条件②（节奏性）：`same_family(node, node.children)` 对**原始**子节点做族别交集——同族级联、跨族暂停一趟，造就 `(2+2+2)*(3+3+3) → (6) * (9) → 54` 的分层步骤。这是刻意设计，重构时必须保留其"读原始子节点"的时机。
- **⚠️ 两个条件刻意读取不同的子节点集合，不得"顺手改对称"**：条件① 读化简后的 `simplified_child`，条件② 读原始的 `node.children`。代码中已抽为具名变量 `children_reduced` / `rhythm_allows`，改动前先读那段注释。
- family 只承载族别标记 + 节奏载体，不再被当作就绪信号读取；`UnaryOpNode.family=ALL` 是刻意保留的含混语义，不是 bug。
- **用反射重建节点的代码（_expand_macros、tree_depth）必须走 `fields()` 遍历 + 基类 `AstNode.reconstruct`**——`GroupNode` 的覆写版 reconstruct 会把 attrs 全当 group 字段，配合其特殊的 `__iter__` 顺序会把内容溢出。若需自行处理容器字段（如 `FuncCallNode.args`），必须像 `GroupNode`/`FuncCallNode` 那样同时覆写 `__iter__`、`children`、`reconstruct` 三件套，缺一不可。
- `GroupNode.__str__` 对"单元素且 is_reduced"的组剥除冗余括号（`(3)` → `3`）；未就绪的组保留括号以维持优先级语义。

### 括号选择器分发已彻底移除（曾经的 S1/S6）

**`(...)` 现在只承载优先级，不携带选择器。** 相关的三处代码均已删除：

| 位置 | 已删除的内容 |
|------|-------------|
| `parser.py` `prefix_parse` `LPAREN` 分支 | `selectors=tuple(self._parse_selectors())` |
| `evaluator.py` `simplify` | `isinstance(node, GroupNode) and node.selectors` 的特殊分支 |
| `evaluator.py` `fold` `GroupNode` 分支 | 分发推入逻辑；`_distribute_selectors` 方法整体删除 |
| `astnode.py` `GroupNode` | `selectors` 字段、`family` 的选择器特判 |

**删除后的行为**（已由测试钉住）：`(3d6)h2`、`(1+2d6)h1`、`((2d6)h1)h2` 等残留选择器会落回 parser 中缀循环，报
`不支持的中缀操作: HIGHEST, 位于5, 内容: h`（带精确位置 + 原文 token）。

⚠️ 这因此**消解了原 S1 缺陷**（组选择器静默漏掉算术项）和 **S6 未定案**（无骰组选择器静默忽略）——两者都是分发机制的产物，机制移除后问题不再存在。代价是 `(...)` 不再能带选择器；若将来要支持"对集合整体取高低"，应走 `dice-parser` 的集合字面量路线（显式 `{...}` 池语法），而非重新引入括号选择器。

### 残留缺陷（见 docs/family-improvement.md）

- **S4 输出噪音**：`to_str` 只认 `NumberNode` 为终点，`(1+1)d6` 会出现 `2D6 → 2D6` 无进展重复步。修 S2（`DiceResNode` 选择器耗尽即转 `NumberNode`）可连带消除。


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
