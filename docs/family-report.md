# P0-2 分析报告：family 谎报与折叠门控的契约重构

日期：2026-09-06
状态：**方案 A 已落地**（is_reduced 就绪谓词；条件②节奏机制原样保留；`(1+2)*(3+4)` 冗余括号剥除随 is_reduced 顺带实现）。本文保留完整分析过程存档。
关联：docs/bug-report.md P0-2

> **后续变更（2026-10-06）**：本文提到的「括号选择器分发」（`_distribute_selectors`、`GroupNode.selectors`）已**整体移除**——`(...)` 现在只承载优先级。因此本文中围绕分发的路径追踪（§2.4 `0 + (1 + 2)re` 一节、§三·三方案对嵌套组的处理、§五 遗留项中的分发 reconstruct 坑）已属**历史记录**，其中的修复建议不再适用于当前代码。分步节奏机制（§2.5）与 `is_reduced` 契约（§三·方案 A）仍然是当前设计的基石，未受移除影响。详见 docs/family-improvement.md。

---

## 一、问题陈述

**现象**：特定表达式在求值时抛出 `AttributeError`，穿透 `eval()` 的"永不抛异常"边界：

| 复现 | 逃逸异常 |
|---|---|
| `0 + -3d10if>3` | `'UnaryOpNode' object has no attribute 'value'` |
| `0 + (1 + 2)re` | `'GroupNode' object has no attribute 'value'` |
| `0 + (max(1,2)+max(3,4))h1` | 同上 |
| `((2d6)h1)h2` | `'HighestMod' object has no attribute 'value'`（嵌套组，另一条路径） |

对照：`1 + (2d6)h1` **正常**——这正是"感觉复杂"的根源：谎报只在特定结构组合下引爆，直觉难以覆盖。

**为什么复杂**：bug 不在某一行的笔误，而在 `family` 属性被迫同时服务两个互相冲突的角色。理解修复方案需要先看清门控机制的全貌。

---

## 二、机制解剖

### 2.1 family 的两个隐含角色

`Family` 位掩码（NONE/ADD/MUL/POW/DICE，ALL = 全集）在每个节点上以 property 形式存在。通读全部消费点后（grep 确认：family 的**唯一**消费者是 `evaluator.py:341-344` 的折叠门控），它实际承担了两个角色：

- **角色一：族别标记**——"本节点属于哪类运算"（ADD/MUL/POW/DICE），供 `same_family` 的父侧交集使用。
- **角色二：就绪信号**——`ALL` 被门控当作"本子树已完全归约、可以当作值使用"的标志。

### 2.2 折叠门控与其不对称性

`evaluator.py:341-344`：

```python
if (
    all(child.family == ast.Family.ALL for child in simplified_child)   # 条件①：化简后的子节点
    and self.same_family(node, node.children)                            # 条件②：原始子节点！
):
    return self.fold(node, simplified_child)
```

两个条件检查的是**两份不同的子节点**：条件① 用递归化简后的 `simplified_child`，条件② 的 `node.children` 读的是**原始字段**。`fold` 的二元/一元/函数分支随即对子节点取 `.value`。

### 2.3 ".value" 的真实载体集合

遍历 astnode.py：AST 节点中能以值身份取 `.value` 的**只有两类**：

- `NumberNode`（字段）
- `DiceResNode` 且无未执行选择器（property，带选择器时会主动 raise）

于是真实的契约应当是：**"`family == ALL` ⟹ 节点 ∈ {NumberNode, 无选择器 DiceResNode}"**。两个谎报点正是对这个契约的违反：

1. `UnaryOpNode.family` 无条件返回 ALL（`astnode.py:310-311`）——其操作数可能仍是带选择器的 DiceRes。
2. `GroupNode.family` 带选择器时强制返回 ALL（`astnode.py:334`，注释"有选择器时强制流入 fold"）——这是为了让带选择器的 Group 能流进 fold 完成选择器分发而开的口子。

### 2.4 引爆路径（pass 级追踪）

**`0 + -3d10if>3`**：解析为 `BinaryOp(0 + UnaryOp(-, DiceNode(3,10, [if>3])))`。某趟化简中，子节点化简为 `[Number(0), UnaryOp(DiceRes带选择器)]`。条件①：Number(ALL) ✓、UnaryOp(谎报 ALL) ✓；条件②：原始 children 中 UnaryOp 同样谎报 ALL → `ADD & ALL & ALL` 真值 → 放行 fold → 对 UnaryOp 取 `.value` → **炸**。

**`0 + (1 + 2)re`**（更隐蔽，两缺陷叠加）：

1. `simplify(Group带选择器)` 走特殊分发分支，重建为 `Group无选择器[BinaryOp(1+2)]`；同趟递归把 BinaryOp 折成 `Number(3)`，但重建后的 Group 自身 family 是 NONE（原子是 BinaryOp，族别 ADD ≠ ALL）→ 条件② 拦下 → **Group 没能自折叠**，以 `Group无选择器[Number(3)]` 的形态返回给父节点——它距离折成 `Number(3)` 只差一趟。
2. 父节点 `BinaryOp(0 + Group)` 的门控：条件① 检查化简后的子节点——Group 无选择器、原子是 Number → family ALL（**这一步是诚实的！**）；条件② 检查**原始**子节点——`Group带选择器` 谎报 ALL → 真值 → 放行 fold → 对 Group 取 `.value` → **炸**。

也就是说 `0 + (1 + 2)re` 同时踩了两颗雷：谎报让父节点抢跑（条件②），而 `Group无选择器[Number]` 这个中间形态本身"family=ALL 但无 .value"——它靠"下一趟自折叠"续命，父节点任何一趟抢跑都会引爆。

### 2.5 关键澄清：same_family 不是冗余，而是分层折叠节奏的载体

~~本节初稿曾论断"same_family 对诚实节点冗余"~~——**该论断有误**，错误根源是把条件①的"化简后子节点"与条件②的"原始子节点"混为一谈。设计者（维护者）澄清了真实意图：**每步化简应呈现教科书式的分层归约**，如 `(2+2+2)*(3+3+3)` → `(6) * (9)` → `54`，而非一次 DFS 直接坍缩成 `54`。

这个节奏正是条件②创造的：条件②对**原始**子节点做族别交集——

- **同族级联**：`+(+(2,2),2)` 的原始子节点族别为 `[ADD, ALL]`，与父 `ADD` 交集非零 → 同一趟内整条加法链坍缩；
- **跨族暂停**：`*(+(…), +(…))` 的原始子节点族别为 `[ADD, ADD]`，与父 `MUL` 交集为 0 → 即便递归已把子链折成 Number，本趟也不折叠 → **恰好停出 `(6) * (9)` 这一步**，下一趟再折。

换句话说：条件① 决定"能不能折"（就绪性），条件② 决定"这一趟折不折"（节奏性）。`1 + 2 * 3 → 1 + 6 → 7` 的中间步同样来自条件②（`ADD & ALL & MUL = 0`）。**方案 A 只替换条件①，条件②一字不动——节奏机制完整保留**（第三节有 16 用例的逐字对比实证）。

初稿的冗余论证错在：只检查了"所有子节点就绪时交集是否为 0"，而交集发生在原始子节点上，其族别在折叠前是"未就绪孩子的族别"（如 MUL 下的 ADD），交集恰好在此时为 0。教训：**same_family 读原始子节点不是实现瑕疵，而是节奏语义——任何重构都必须原样保留这一读取时机。**

### 2.6 谎报的完整危害：既是崩溃 bug，也是节奏 bug

在这一视角下，谎报的危害可以说得更完整：`UnaryOp(ALL)` / `Group带选择器(ALL)` 让父节点在条件②处把"未就绪的子节点"当作"同族已就绪"放行——**既绕过了就绪检查（崩溃），也绕过了分层节奏（抢跑一趟）**。方案 A 用显式就绪谓词堵住前者，条件②原样保留堵住后者的机制本身。

---

## 三、方案对比

### 方案 A（推荐）：就绪谓词，把"角色二"从 family 中剥离

新增一个显式谓词，门控的子节点侧改用谓词判定，family 退回纯族别语义：

```python
# astnode.py —— 与 family 并排，让契约可见
@property
def is_reduced(self) -> bool:
    """值就绪：可携带 .value 参与父节点折叠。基类 False。"""
    return False

# NumberNode: return True
# DiceResNode: return not self.selectors
```

门控改为（`evaluator.py:341`）：

```python
if (
    all(child.is_reduced for child in simplified_child)
    and self.same_family(node, node.children)
):
```

**优点**：

- 契约显式化："哪些节点可当值"由谓词白名单一锤定音，谎报失去存在动机（family 不再被当作就绪信号读取）。
- **零绿路径行为漂移**（论证见 2.7，原型已实证）。
- 改动面最小：astnode 加 3 个小 property + 门控 1 行。

**代价**：节点 API 多一个属性；`is_reduced` 与 `family` 并存，需要在 docstring 里写明分工（family=族别+节奏载体，is_reduced=值就绪）。

### 方案 B：family 诚实化（bug-report 原建议）

`UnaryOpNode.family` 改为"操作数就绪才 ALL"；`GroupNode` 带选择器时返回 NONE。

**可行**，但有缺陷：UnaryOp 的 family 变成条件式后，同一个属性继续兼管"father 侧族别"（需要真值以通过条件②）和"child 侧就绪"（需要 NONE 以拦截父节点）——两个角色还是挤在一个属性里，只是从"说谎"变成"一词多义"。`GroupNode 带选择器 → NONE` 同理：这个 NONE 在 father 角色下是错的（带选择器的 Group 确实能流进 fold 完成分发——虽然实际由 simplify 的特殊分支处理，family 从未被读到）。改动面涉及 astnode 两处 property + 语义重释。

### 方案 C：family 退役（~~理想终态~~ → 不推荐）

初稿曾基于"same_family 冗余"的（错误）论断建议 family 可整体退役。**澄清设计意图后此路不通**：门控若只剩"子节点就绪"单条件，条件②的节奏语义随之消失——`(2+2+2)*(3+3+3)` 将在一趟内直接坍缩为 `54`，`6*9`、`1 + 6` 这类教科书中间步全部消失，`to_str` 的分步输出退化为"原式 + 答案"。**除非放弃分层折叠节奏这一设计目标，否则条件②及其原始子节点读取必须保留**，family 作为其载体也就必须保留。

### 三方案对嵌套组 `((2d6)h1)h2` 的处理

嵌套组在原型验证中暴露出**三层独立问题**，前两层是确定性 bug：

1. **分发用错 reconstruct**：`_distribute_selectors` 递归后调用 `type(node).reconstruct`，对 GroupNode 命中的是**覆写版**——它把 attrs 全部当 group 字段，而 `GroupNode.__iter__` 先 yield 选择器后 yield group，于是**内层选择器被溢入 group 字段**（`group=[HighestMod, DiceNode]`、`selectors=()`）。这与宏展开实现中用基类 `AstNode.reconstruct` 绕开的是同一个坑。
2. **GroupNode 的 length=None**：解析器创建 GroupNode 时 length 留空（"由内容决定"），畸形状态随后触发 `EvaluatorError` 断言（"传入的 GroupNode 缺少 length"）。
3. **语义未定**：h1 留在内层组、h2 附加到骰子，次序互换——恰好不影响标记结果，纯属巧合。

A/B 都能消除最初的 `HighestMod` AttributeError，但问题 1/2 必须在实现时一并修（`_distribute_selectors` 对 GroupNode 改用基类 reconstruct），问题 3 需要补测试**钉住**实际行为，把"碰巧不崩"变成"规定如此"。

### 原型实证（猴子补丁子类，未改动 src）

以 `PatchedEvaluator`（仅条件① 换为 `_is_reduced`，条件② 原样）对比真实现：

- **节奏保留**：16 个用例化简步骤**逐字一致**，含 `(2+2+2)*(3+3+3) → (6) * (9) → 54`、`1+2*3 → 1+6 → 7`、`2+3*4^2 → 2+3*16 → 2+48 → 50`、选择器链/爆炸/重掷全系列。
- **谎言复现修复**：`0 + -3d10if>3`、`0 + (1+2)re`、`0 + (max(1,2)+max(3,4))h1` 三个 AttributeError 全部变为正常求值（步骤如 `0 + -[5, 2, 1] if>3 → -5`、`0 + (3) → 3`）。
- **嵌套组**：`((2d6)h1)h2` 从 `AssertionError(pos 缺失)` 变为 `AssertionError(length 缺失)`——印证上述问题 2，需随实现一并修。

### 2.7 方案 A 的零漂移论证（验收依据）

关键命题：**当前所有依赖谎报才能通过的折叠，全部是崩溃路径**。

- UnaryOp 作为子节点被父节点折叠 → 父节点对它取 `.value` → UnaryOp 无 value → 必炸。不存在依赖谎报且成功的 UnaryOp-子折叠。
- Group 带选择器作为子节点被父节点折叠 → 同样对无 value 的 Group 取 `.value` → 必炸。
- 反之，所有绿路径中 family 的参与都是诚实的（Number/DiceRes-无选择器/自折叠成功的 Group 等），它们的折叠时机在新门控下逐一核对不变：
  - `1 + (2)`：Group[Number] 在递归中自折叠为 Number（门控两条件均诚实通过），父节点拿到 Number——新旧一致。
  - `0 + (1d6)`：DiceRes-无选择器 is_reduced ✓、family ALL ✓——一致。
  - `4d6!` 等选择器链：DiceRes-带选择器 is_reduced False → 等选择器消费后才值就绪——与旧条件①（family DICE ≠ ALL）等价。

因此验收标准：**291 个现有测试全部通过且化简步骤输出零变化**。

---

## 四、防回归配套

1. **最小复现转正**：`0 + -3d10if>3`、`0 + (1+2)re`、`0 + (max(1,2)+max(3,4))h1` 断言返回 `ExprRes`（范围断言，如 [-30, -1] / 3 / 6）。
2. **嵌套组语义钉板**：`((2d6)h1)h2` 断言正常返回且值在 [3, 12]，注释记录"分发次序互换"的现状语义。
3. **不变式 fuzz**：现有 fuzzer 已能生成一元负号与组选择器（本次 3 例逃逸均由它捕获），无需大改；可将选择器附加概率从 0.2 提到 0.35 增加此类组合密度。
4. **契约文档化**：CLAUDE.md 增补一条——"`is_reduced` 是子节点值就绪的唯一判据；family 仅作族别标记，不得再被当作就绪信号读取"。

## 五、风险与遗留

- **`_distribute_selectors` 的 reconstruct 覆写坑**（嵌套组问题 1）需随方案 A 一并修复：对 GroupNode 改用基类 `AstNode.reconstruct`，与宏展开的实现保持同一纪律。
- `GroupNode.length=None` 的约定（"由内容决定"）与 EvaluatorError 的定位断言相抵触（嵌套组问题 2），修复时需为 GroupNode 补 length 或让断言容忍 None length。
- `DiceResNode.value` 在带选择器时主动 raise 的对外契约保持不变；fold 永不再触达该路径，但渲染层等外部调用者仍需自行判断。
- 本报告不改变 P0-2 的严重级别：在修复落地前，`0 + -3d10if>3` 一类表达式仍会以 AttributeError 穿透边界。
