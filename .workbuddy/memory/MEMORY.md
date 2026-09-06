# DiceLang 项目长期记忆

## 错误分类铁律（2026-10-07 确立）

- **两大互斥家族，判据唯一：该失败能否由合法输入触发。**
  - **能 → `DiceLangError`**（`LexerError`/`ParserError`/`EvaluatorError`/`TodoError`）：预期内**领域失败**（属输入数据），由 `Evaluator.eval()` 包装成 `ErrorRes`。
  - **不能 → `InternalError(RuntimeError)`**（**刻意不继承 `DiceLangError`**）：**程序缺陷**。须穿透 `eval()` 边界，让 fuzz 的 `except Exception: pytest.fail` 看见。成员：`NonConvergenceError`（步数超限/不收敛）、`DiceResNode.value` 未就绪取值守卫。
- 理由：分类错误 → 被 `except DiceLangError: ok += 1` 的 fuzz 当合法结果放过 → **安全网失效**。
- 对照：`max_depth` 超限 = `ParserError`/`EvaluatorError`（用户可触发，正确）。
- **注意**：`error.py` 用 `from __future__ import annotations` + `TYPE_CHECKING` 守卫 astnode/tokens 导入（运行时零依赖），以允许 `astnode.py → error.py` 单向依赖而不成环。改 error.py 导入时勿破坏此结构。
- 待决：`serialize.py` 的 `ValueError`（未知的类/缺字段）是否改归 `SerializeError(DiceLangError)`——先修 P2-1 注册缺口再定。

## family / 折叠门控契约（折叠架构核心）

- 门控在 `evaluator.py` `simplify`：条件① `children_reduced = all(child.is_reduced for child in simplified_child)`（读**化简后**）、条件② `rhythm_allows = same_family(node, node.children)`（读**原始**）。**刻意不对称，不得"顺手改对称"**——它是 `(2+2+2)*(3+3+3) → 6 * 9 → 54` 分层节奏的载体。
- `is_reduced` 是「就绪」（可否取 `.value`）的**唯一判据**；`family` 只承载族别标记 + 节奏。
- 折门控在形式上 = **项重写系统 (TRS)**：`simplify`/`fold` 是重写规则，`family` 交集是规则调度，`is_reduced` 是范式判定。理论详见 `docs/family-improvement.md §六`。

## 节点三件套覆写契约（头号耦合热点，见 docs/coupling-audit.md）

- 凡有**容器字段**（`GroupNode.group` / `FuncCallNode.args`）的节点，必须**同时**覆写 `__iter__`（yield 元素）、`children`（返回元素列表）、`reconstruct`（attrs 直接当容器）。缺一即静默出错（死循环 / `zip(strict=True)` ValueError / AttributeError）。
- 反射遍历（`_expand_macros`、`tree_depth`）必须走 `fields()` + **基类** `AstNode.reconstruct`；默认节点重建可用 `type(node).reconstruct`——两条路径对覆写类行为不同。
- 改进方向（未实施）：`AstNode.__init_subclass__` 体检容器字段契约；`reconstruct(node, list(node))` 等值往返参数化测试。

## 括号选择器分发：已于 2026-10-06 整体移除

- `(...)` 现在**只承载优先级**，不携带选择器。曾经的 S1（算术项逃逸）/ S6（无骰组选择器静默忽略）**随之消解**，不是被修好。
- 若将来要支持"对集合整体取高低"，走 `dice-parser` 的集合字面量（显式 `{...}` 池语法），**不要**重新引入括号选择器。

## 环境/工作流

- 测试：`.venv/Scripts/python.exe -m pytest test/ -q -p no:benchmark`（benchmark 插件在本机假死）。
- ruff 不在 .venv，用系统 `/c/Python313/Scripts/ruff`。
- 版本控制用 **jj**（非 git）；改前先 `jj log`，必要时 `jj new`。
