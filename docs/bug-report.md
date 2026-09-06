# DiceLang 健壮性审计报告

日期：2026-09-06
范围：错误契约（边界"永不抛异常"）的有效性、全模块异常逃逸排查、序列化往返完整性。

## 修复状态总览（2026-09-06 第一批修复后）

| 编号 | 缺陷 | 状态 |
|---|---|---|
| P0-1 | 宏自引用死循环 | ✅ 已修复（定义期校验 + 当即绑定展开，环结构性不可表示；步数上限保留为纵深防御） |
| P0-2 | family 谎报 → AttributeError | ✅ 已修复（is_reduced 就绪谓词，见 docs/family-report.md；节奏条件②原样保留。原报告的"嵌套组分发 reconstruct 坑"已随 2026-10-06 括号选择器分发整体移除而消失，见 docs/family-improvement.md） |
| P1-1 | 骰子面数 < 1 → ValueError 逃逸 | ✅ 已修复（`sides < 1` → 空骰池，`1d0`/`1d(-6)` 恒为 0） |
| P1-2 | 深嵌套 → RecursionError 逃逸 | ✅ 已修复（`max_depth` 默认 200：解析递归计数 + 解析后迭代检查 + 求值逐步检查） |
| P1-3 | `4d6count h1` 等 pos 缺失节点触发 assert AttributeError | ✅ 已修复（EvaluatorError 断言条件化：显式 pos/length 优先） |
| P1-4 | 裸骰 `d6` 未实现（prefix_parselets 有意图、match 无分支） | ✅ 已修复（缺省骰 `d6` ≡ `1d6`，含选择器链） |
| P2-1 | 序列化注册表缺口 | ⬜ 待修（一行：注册 result/error 模块） |
| P2-2 | 未知字段静默丢弃 + 版本戳缺失 | ⬜ 待修 |
| P3-1 | README API 示例错误 / 结构缺 serialize.py | ✅ 已修正（全部示例改为可运行写法并逐条验证） |
| P3-3 | pytest-benchmark 插件假死 | ⬜ 按维护者决定不写入文档，自行排查 |

## 一、审计方法

**契约定义**（todo.md 架构约定）：三层边界 `Lexer → Parser.parse() → Evaluator.eval() → Interpreter.interpret()` 永不抛异常，总是返回包装类型（ErrorStmt/ErrorRes）。`DiceLangError` 及其子类是**预期内的领域失败**（数据的一部分）；其他任何异常到达边界之外即为**违约，视同 bug**。

**契约的推论（2026-10-07 澄清）**：既然 `DiceLangError` = 「预期内的领域失败」，那么**违反设计前提的程序缺陷绝不能用它表达**——否则会被 `eval()` 吞成 `ErrorRes`，让本报告赖以抓 bug 的 fuzz oracle（`except DiceLangError: 放过 / except Exception: pytest.fail`）失效。据此统一为两大互斥家族，判据是「**该失败能否由合法输入触发**」：

| 家族 | 语义 | 成员 | 边界行为 |
|---|---|---|---|
| `DiceLangError` | 预期内的**领域失败**（属输入数据） | `LexerError` / `ParserError` / `EvaluatorError` / `TodoError` | 被 `eval()` 吞成 `ErrorRes` |
| `InternalError`（**刻意不继承前者**） | **程序缺陷**（违反设计前提/内部不变量） | `NonConvergenceError`；（`DiceResNode.value` 未就绪时的取值守卫） | 穿透边界，被 fuzz 捕获 |

本轮据此修正的三处：

1. **简化不收敛（步数超限）**：`EvaluatorError` → `NonConvergenceError`。这是一处历史化石——P0-1 之前宏自引用是**用户可构造**的非收敛来源（故当时是领域失败），P0-1 使宏环结构性不可表示后前提失效，错误类型却没跟着改。
2. **`DiceResNode.value` 未就绪时取值**：`AttributeError` → `InternalError`。门控放行了未就绪节点属求值器缺陷；用 `AttributeError` 会被误读为"属性不存在"、并诱导调用方退回 `hasattr` 式判断（而就绪性的唯一判据是 `is_reduced`）。
3. **空 token 流**：`Parser.parse()` 对空输入实际以 `IndexError` 穿透（`__init__` 把 tokens 默认置 `[]` 而非 `None`，使 `is None` 判断失效；末尾又抛 `SyntaxError` 而非 `ParserError`）——**违反「parse() 永不抛异常」的契约**。已改为在 `parse()` 入口以 `ParserError` 兜住（属输入问题）。

对照：`max_depth` 超限仍是 `ParserError`/`EvaluatorError`——它**用户可触发**、属预期内失败。详见 `src/dicelang/error.py` 顶部/底部注释。

**本轮未改动的非 `DiceLangError` 站点（经审查，维持或待决）**：

| 站点 | 现状 | 判断 |
|---|---|---|
| `serialize.py:191/203` `ValueError`（未知的类 / 缺字段） | 抛裸 `ValueError` | **待决**：serialize 不在 eval 边界内、无"永不抛异常"契约。损坏/跨版本文件属输入问题，若要统一可引入 `SerializeError(DiceLangError)`。但"未知的类"也可能是 `_CLS_REGISTRY` 注册缺口（P2-1：未注册 result/error 模块）的**症状**——即缺陷伪装成数据错误。建议先修 P2-1 再定夺。 |
| `error.py` 的 `assert`（pos/length 定位断言） | `AssertionError` | ✅ 维持：内部不变量，已是非 `DiceLangError`，正确。（可选择性统一到 `InternalError`，收益甚微。） |
| `TodoError` | 继承 `DiceLangError` | ✅ 维持：未实现功能的命中是**当前构建的预期输出**，被 `ErrorRes` 优雅降级是合理设计。 |
| `fold` 的 `children[0]/[1]` 等潜在 `IndexError`、深树 `RecursionError` | 裸内建异常 | ✅ 维持：均为"本不该发生"的程序缺陷，已天然属于非 `DiceLangError` 家族；如要统一识别可改抛 `InternalError`。 |

**这条契约本身就构成了审计的测试 oracle**：fuzz 测试里 `except Exception: pytest.fail()` 之所以能精确抓真 bug，正是因为契约把"预期失败"和"程序错误"切开了。

**手段**：

1. 随机 fuzz：200 例随机无环宏图（0–4 个宏，仅允许引用更早定义的宏）+ 复杂表达式（骰子/选择器/max/min/算术），每例 3 秒护栏。结果：64 例求值成功、133 例 ErrorRes、**3 例异常逃逸、0 挂起**。
2. 序列化全类型往返：13 类 AST/Statement 节点 + 4 类 Result + 错误对象/未知字段/缺字段/宏环/状态持久化。
3. 定向最小复现：每条缺陷均有最小表达式级复现。
4. 边界探测：深嵌套/深链对递归限的压力测试。

**发现 6 条缺陷（P0×2、P1×2、P2×2）+ 3 条低优先级事项。** 逐条如下。

---

## 二、缺陷清单

### P0-1 宏自引用死循环（契约无法捕获的失败模式：挂起）

**复现**

```python
interp = Interpreter("&a = &a")   # 定义本身成功返回 MacroDefRes
interp.append("0 + &a")           # 注意：裸 "&a" 开头会被解析成宏定义，必须内嵌引用
list(interp())                    # ← 死循环，CPU 100%，内存随 steps 增长
```

互引用 `&a = &b; &b = &a` 后求值 `0 + &a` 同理。对照组：无环宏链 `&a = &b + 1; &b = 1d6` + `0 + &a` 正常收敛。

**根因**

- `eval_stmt` 的化简循环（`evaluator.py:319`、`327`）是 `while True`，无步数上限；
- `simplify(MacroRefNode)` 直接返回 `self.macros[node.name]`（`evaluator.py:278`），自引用构成不动点，永远到不了 `NumberNode`；
- 宏定义时不求值、不查环（`MacroDefStmt` 分支直接存储，`evaluator.py:364-367`），因此坏状态在定义阶段静默通过。

**理论注**：化简循环的终止性可以证明——度量 μ(T) = (Φ(T), w(T)) 字典序下降，其中 w 是未完成工作点计数（每趟 simplify 至少前进一处），Φ 是宏展开势（Σ 未展开引用的 (1+完全展开大小)，每次解包恰减 1）。**Φ 良定义 ⟺ 宏图无环**；环使展开无限、Φ 无定义，终止性失去保证。200 例无环宏 fuzz 0 挂起即为经验验证。

**方案**

- A.（推荐，底线）化简循环加步数上限（如 1000 步）→ `EvaluatorError("化简步数超限，宏可能自引用")`。覆盖 `eval_stmt` 的 ExprStmt/VarDefStmt 两处循环及 `to_str` 生成器。一行防护同时防御未来任何非收敛路径。
- B.（可选叠加）宏定义后对宏引用图做 DFS 查环，定义期即拒绝。注意互引用环横跨多条定义（`&a = &b` 时 `&b` 尚未定义），检查须在每次定义后对全图做；且改变了"定义总是成功"的现状，属语义决策。

### P0-2 family 谎报 → AttributeError 逃逸（违约：非 DiceLangError 穿透 eval）

**复现**（fuzz 3 例逃逸全部属于此类）

| 表达式 | 逃逸异常 |
|---|---|
| `0 + -3d10if>3` | `AttributeError: 'UnaryOpNode' object has no attribute 'value'` |
| `0 + (1 + 2)re` | `AttributeError: 'GroupNode' object has no attribute 'value'` |
| `0 + (max(1,2)+max(3,4))h1` | 同上 |
| `((2d6)h1)h2` | `AttributeError: 'HighestMod' object has no attribute 'value'`（嵌套路径，见下） |

对照：`1 + (2d6)h1` **正常**——Group 内骰子下一趟自折叠，父节点拿到的是真有 `.value` 的 `DiceResNode`。谎报只在 Group 无法立即自折叠时（内容非骰子，如纯算术/函数调用）暴露。

**根因**

`family` 的隐含契约是 **"family == ALL ⟹ 已完全化简、可取 `.value`"**。两处违反：

1. `UnaryOpNode.family` 无条件返回 `Family.ALL`（`astnode.py:310-311`），而其操作数可能仍是带未执行选择器的 `DiceResNode`。
2. `GroupNode.family` 带选择器时强制返回 `ALL`（`astnode.py:331-338`，注释"有选择器时强制流入 fold"）。

`evaluator.py:293-297` 的折叠闸门由两个条件组成：`all(child.family == ALL)` 检查**化简后**的子节点，而 `same_family(node, node.children)` 检查**原始**子节点——原始子节点上谎报的 ALL 使闸门放行，`fold` 的二元/函数分支随即对未归约节点取 `.value`，炸出 `AttributeError`（不在 `eval()` 的 `except EvaluatorError` 范围内，直接穿透）。

嵌套括号路径不同：`_distribute_selectors`（当时 `evaluator.py:113-128`，**该方法已于 2026-10-06 随"括号选择器分发整体移除"被删除**）透过 `GroupNode.__iter__`（先 yield 选择器再 yield group，`astnode.py:322-325`）递归，把外层选择器也分发进了内层选择器的子表达式，产生含 `HighestMod` 的畸形状态。

**方案**

- A.（推荐）**family 诚实化**：`UnaryOpNode.family` = `ALL iff operand.family == ALL`；`GroupNode.family` 带选择器时返回 `NONE`。父节点多等一趟，Group 在原子全部归约后自折叠（其无选择器分支的 family 逻辑本就如此），求值语义不变。预期代价：部分表达式的化简步骤数变化，相关测试的步骤快照需更新。
- B.（防御式，不修契约只修症状）`fold` 中取值改为 `value_or_error(child)` 助手，非 `NumberNode`/无选择器 `DiceResNode` 时抛 `EvaluatorError`。
- 无论 A/B，建议补一条**不变式测试**：fuzz 断言"任何被 fold 的节点，其 family=ALL 的子节点必可取 `.value`"，防止契约再次被无声破坏。

---

### P1-1 骰子面数 < 1 → ValueError 逃逸（违约；语义已定）

**复现**：`1d0`、`2d(1d0)`、`1d(-6)` → `ValueError: empty range in randrange(1, 1)`，穿透 `eval()`。

**根因**：`fold` 的 DiceNode 分支（`evaluator.py:99`）调用 `randint(1, sides)`，`sides < 1` 时 random 模块抛 `ValueError`；`eval()` 只捕获 `EvaluatorError`（`evaluator.py:378-381`）。

**既定语义**（已讨论定案）：`1d0` 合法且必然为 0——与 `0d6 → 0` 同一原则：**结果集为空，空池求和为 0**。

**方案**：`fold` 中 `if sides < 1: rolls = ()`（空骰池，复用 `0d6` 既有路径）。选空池而非"N 个 0 值骰"的三个理由：

1. 显示诚实：`5D0 → [] → 0` 与 `0D6 → [] → 0` 一致；
2. 避开默认爆炸条件 `value == sides` 在 `0 == 0` 时把每颗骰连爆到 9 次上限、步骤输出 `D0!0` 垃圾链的陷阱；
3. 爆炸/重掷的 `randint` 只迭代已存在的 roll，空池下不可达，**一处修复覆盖全链路**。

**待定**：`sides < 0` 一并归 0（统一规则 `sides < 1`，推荐，文档只需一句）还是抛 `EvaluatorError`（把负面数当笔误拦截）。

### P1-2 深嵌套 → RecursionError 逃逸（违约）

**复现**：约 **330 层**以上括号嵌套（`0 + ((((…1…))))×330`）→ `RecursionError` 逃逸。对照：左深加法链 500 层 OK（解析的中缀循环是迭代式的）、右深幂链 300 层 OK。

**根因**：Pratt 解析的 `parse_expr`/`prefix_parse` 每层括号消耗 2-3 帧递归，Python 默认递归限 1000。`simplify`/`fold` 对树深同样递归，链条更长时同样会到限。

**方案**

- A. 文档化语言限制（"嵌套深度 ≤ ~300"），超限行为未定义。多数 DSL 的做法，但违约依旧。
- B.（推荐）解析层加深度计数器（Lexer 或 Parser 内递归深度 > 阈值时抛 `ParserError`）→ 是 `DiceLangError`，边界自动包装为 `ErrorStmt`，契约恢复。成本极低，阈值给足余量（如 200）。

### P1-3 pos 缺失节点触发 assert → AttributeError（违约；审计后补发现）

**复现**：`4d6count h1`（count 后跟选择器）→ `AssertionError: EvaluatorError 传入的 DiceResNode 缺少 pos`。

**根因**：`EvaluatorError.__init__` 无条件断言 `ast_tree.pos`（`error.py:56-57`），而 `DiceResNode` 只在 fold 中创建、pos 恒为 None（`evaluator.py` 的 DiceNode 折叠分支不传 pos）。count 分支明明显式传了 `pos=mod.pos`（指向选择器关键字），断言仍先炸在 ast_tree 上。

**方案**：断言条件化——ast_tree 提供上下文，pos/length 允许调用方显式指定，仅当两者都缺时才要求 ast_tree 自带定位。已按此修复。

### P1-4 裸骰 `d6` 未实现（功能缺陷；审计后补发现）

**复现**：`d6` → "d 是关键字，无法命名"；`hp += d6` → "不能将「d」当作前缀运算符"。原 README 的 `hp += d6` 示例一直不可运行。

**根因**：`prefix_parselets` 表声明了 `DICE: 60  # 缺省骰 d6 = 1d6` 的意图，但 `prefix_parse` 的 match 没有 DICE 分支；语句首的 DICE 还会被 `_scan_def_names` 当作关键字命名直接拒绝。

**方案**：`prefix_parse` 补 DICE 分支（面数按中缀 DICE 右绑定力 71 解析，阻止 `d6h2` 的 h 被面数吞掉，随后照常吃选择器链）；`_scan_def_names` 对语句首、名为空且类型为 DICE 的关键字放行给表达式解析。已按此修复，`d6`/`d(2+4)`/`hp += d6` 全部可用。

---

### P2-1 序列化注册表缺口：Result 全家无法往返、错误子类降级

**复现**（往返体检实测）

- `loads(dumps(ExprRes(...)))` → `ValueError: 未知的类: ExprRes`——`ExprRes`/`VarDefRes`/`MacroDefRes`/`ErrorRes` **全部**无法往返（现有 423 行序列化测试恰好未覆盖 Result 类，故未被发现）；
- `ParserError` 往返后降级为基类 `DiceLangError`（message/pos/length 保留，`cls` 字段写入了但查表必 miss）。

**根因**：`_CLS_REGISTRY` 只扫描 `ast`、`stmt` 两个模块（`serialize.py:43-44`）；`result.py`、`error.py` 未注册。

**方案**：`for _mod in (ast, stmt, result, error):`——一行修复。

**连带坑**：注册后 `EvaluatorError` 重建走 `cls(message=..., pos=..., length=...)`，不含 `ast_tree`，将触发 `error.py:56-57` 的 `assert ast_tree.pos is not None` → `AttributeError`。需同步处理（三选一）：断言改条件式（`ast_tree` 为 None 时跳过）；`__error__` 分支对 `EvaluatorError` 回退基类；或序列化时把 `ast_tree` 的 pos/length 一并带上、重建时绕过断言。

### P2-2 未知字段静默丢弃 + 版本戳缺失（数据完整性）

**复现**：`NumberNode` 的 JSON 注入 `bogus_field: 999` → `loads` 静默丢弃不报错。`save_state` 写入 `version: 1` 但 `load_state` 不校验；`save_macros`/`save_vars` 连版本戳都没有。

**风险**：格式已在演化（`Roll` 近期刚加过 `reroll_chain` 字段），"旧文件 × 新代码"无感丢数据、"新文件 × 旧代码"静默缺字段。

**方案**：`from_dict` 的 dataclass 分支加 strict 检查（未知字段 → `ValueError`，可做成可选参数）；`save_*` 统一版本戳，`load_*` 校验不符即拒绝。

---

### P3 级（文档与小修）

- **P3-1** README 快速开始示例 `list(interp("4d6h2 + ..."))` 与实际 API 不符：`Interpreter.__call__` 无参（`interpreter.py:82-84`），实际用法是 `Interpreter(text)` 后 `list(interp())`（`run.py` 即如此），照 README 写会 `TypeError`。README 项目结构图缺 `serialize.py`。
- **P3-2** `4d6count h1`（count 后跟选择器）语法上可解析、求值时才报"count 必须是最后一个选择器"——已被正确包装为 `ErrorRes`，非缺陷；语法收紧与否属取舍。
- **P3-3** pytest-benchmark 插件启动时收集机器信息（WMI 依赖）在本机假死导致测试假挂。与仓库代码无关；临时方案 `pytest -p no:benchmark`（`test_benchmarks.py` 目前为全注释占位，禁用无损失）。根治需修系统 WMI/RPC。

---

## 三、契约设计评估

**结论：这个设计是对的，且已经用实战证明了自己——建议保留，补三块短板。**

**做对了的**：

1. **错误二分法清晰**：`DiceLangError` = 预期内的领域失败（数据），其余异常 = 程序错误（bug）。这让 fuzz 测试获得了精确的 oracle——本次审计发现的全部违约（P0-2、P1-1、P1-2）都是被 `except Exception: fail` 直接抓出来的。一个吞掉一切异常的设计会把这 3 个 bug 全部藏住。**契约没有失效，契约在报警。**
2. **分层包装正确**：每层只包自己那类错误（LexerError→ErrorStmt、ParserError→ErrorStmt、EvaluatorError→ErrorRes），`interpret()` 对 `ErrorStmt` 短路。pos/length 源码定位全程流转，渲染层可用。
3. **窄捕获是对的**：边界只捕 `EvaluatorError` 而非 `Exception`，让未知错误大声逃逸——这正是它能当 oracle 的原因。不要为了"生产更稳"改成宽捕获；宽捕获是**嵌入方**（机器人外壳）的职责，不是库的。

**建议补的三块短板**：

1. **终止性需要独立防护**。异常契约管不了挂起——死循环不抛任何东西。P0-1 的步数上限是把"永不抛异常"的承诺补全为"永不抛异常**且必然终止**"的必要条件。
2. **契约目前是隐式的**，散落在各模块 docstring。建议：在 `error.py` 的 `DiceLangError` docstring 里写一段权威契约声明（边界清单、二分法、family=ALL 不变式），并加一张 **hostile-input 契约测试表**——恶意输入清单（空串、`1d0`、深嵌套、全角混排、`&a = &a`（待 P0-1 修复后加入）……），断言 `list(interp())` 全程只返回 `Result` 不抛不挂，作为永久回归防线。
3. **内部不变式要测试钉死**。P0-2 的根源是 `family=ALL ⟹ .value 可取` 这个不变式只存在于直觉里。把它写进测试（fuzz 断言），契约从"文档"升级为"受保护的资产"。

## 四、修复优先级建议

| 批次 | 内容 | 成本 |
|---|---|---|
| 1（一行级） | 序列化注册表补 result/error 两模块；`EvaluatorError` 断言条件化；README API 示例修正 | 极低 |
| 2（小改） | `sides < 1 → 空骰池`（含 1d0/负面数/嵌套测试）；化简步数上限；解析深度上限 | 低 |
| 3（中改） | family 诚实化（UnaryOp/GroupNode）+ 不变式测试；步骤快照更新 | 中 |
| 4（加固，可选） | 序列化 strict 模式 + 版本戳；hostile-input 契约测试表；宏定义期查环 | 中 |
