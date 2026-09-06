# DiceLang 耦合度审计

日期：2026-10-06
触发：`family` 折叠门控的一连串"隐式复杂度"教训后，对全代码库做一次结构化耦合审查。
范围：`src/dicelang/`（11 个模块，约 2241 行）。基线 `307 passed, 4 xfailed`。

---

## 〇、结论先行

**整体耦合度：中等偏低（6.5 / 10，越低越好）。核心数据流是干净的，没有循环依赖，没有全局可变状态。**

真正的问题不在"模块之间"，而在**模块内部的一处约定式契约**——它没有类型系统保护，全靠 6 行注释和 3 个必须同步覆写的方法维系。这正是 `family` 事件让人"害怕"的根源：**恐惧不是来自代码量，而是来自"违反契约不会当场报错、只会在特定输入下静默出错"**。

如果把这一处契约用代码固化（约 4 处小改动，见 §四），整体隐式复杂度可以降到 4/10 的量级。

| 维度 | 评价 | 说明 |
|---|---|---|
| 模块间循环依赖 | ✅ 无 | 依赖是单向的 `tokens → error → astnode → parser → evaluator → interpreter` |
| 全局可变状态 | ✅ 无 | 所有状态在 `Evaluator`/`Interpreter` 实例内，无模块级单例 |
| 数据流清晰度 | ✅ 好 | Lexer→Parser→Evaluator→Interpreter 四段式，边界契约明确（永不抛异常） |
| 单一职责 | ⚠️ 中等 | `evaluator.py` 一个 match 分支承载 9 种选择器语义，偏胖但可接受 |
| **约定式契约** | ⚠️ **薄弱** | `__iter__`/`children`/`reconstruct` 三件套靠人肉同步（**头号热点**） |
| 隐式分支 | ⚠️ 中等 | "空 tuple"同时表示"空容器"与"空元组字段"这一双关在 4 处复制 |

---

## 一、模块依赖图（无环，值得肯定）

```
tokens ──┐
error  ──┼──> astnode ──> parser ──> evaluator ──> interpreter
result ──┤                  │            │
statement┘                  └────────────┘
serialize ──> astnode / statement / result / error   （只读反射，不反向依赖）
```

**没有循环 import**，`serialize.py` 通过 `_CLS_REGISTRY` 反射注册，也不产生反向耦合。这是整个项目最健康的一面——`family` 那类问题虽然吓人，但**从未扩散成模块间的意大利面**。

`serialize.py` 的反射驱动设计（新增节点类型无需手写序列化）是**降低耦合**的正面范例：它把"序列化什么"从硬编码列表变成了对 `fields()` 的自动适配。

---

## 二、头号热点：`__iter__` / `children` / `reconstruct` 三件套契约

### 现象

`AstNode` 定义了三个"看起来正交"的接口：

```python
def __iter__(self):        # 基类：逐个 yield 字段的「值」
@property
def children(self):        # 基类：过滤出子节点
    return [c for c in self if isinstance(c, AstNode)]
@staticmethod
def reconstruct(node, attrs):  # 基类：按 fields() 顺序 zip 回填
```

对**标量字段**的节点（`BinaryOpNode` 等）三者天然自洽。但只要节点有**容器字段**（`GroupNode.group: list`、`FuncCallNode.args: GroupNode`），三者就全部失效，必须**同时覆写**：

| 方法 | 不覆写的后果 |
|---|---|
| `__iter__` | 基类 yield 出「整个 list」而非元素 → `simplify` 无法下钻 → `(1+2)*3` 死循环 |
| `reconstruct` | 基类按 `fields()` 顺序 `zip` → 与 `__iter__` 的"只产出元素"错位 → `strict=True` 报 `ValueError` |
| `children` | 基类会对非 AstNode 元素报错/漏掉 → 门控与节奏判定取不到正确子节点 |

**血泪实证**：本次 `family` 重构中，这三点各引爆过一次：
- 去掉 `GroupNode.__iter__` → `(1+2)*3` 报"化简步数超限"（死循环）；
- 忘了 `GroupNode.reconstruct` → `zip(strict=True)` 抛 `ValueError`；
- `FuncCallNode.family` 误写 `self.args`（容器节点）而非 `self.args.group`（元素）→ `AttributeError: 'NoneType' has no attribute 'family'`。

### 为什么这是"隐式复杂度"的教科书案例

1. **违反契约不报错，只静默出错**。漏覆写 `reconstruct`，代码照样 import、照样跑 `3d6`；只有当你恰好在 `Serialization` 或嵌套组路径上调用它时才炸。
2. **三个方法的正确性互相绑定**，却写成三个独立方法。读者必须**在脑中同时持有三份实现**才能判断对错——这正是"隐式"的定义：复杂度不在任何单个方法里，而在方法的**组合约束**里。
3. **同类节点散落多处**。目前只有 `GroupNode` 和 `FuncCallNode` 需要这套契约，但下一个"带容器字段的节点"（比如未来的 `{...}` 骰池、数组字面量）会**再次踩坑**——契约只存在于 `CLAUDE.md` 的一段话和 6 行注释里。

### 建议（按性价比排序）

**① 用 `__init_subclass__` 做契约体检（推荐，最省事）**

在 `AstNode` 加一个类级自检：任何含 `list`/`tuple` 字段的子类，若未覆写 `__iter__`，在**类定义时**直接抛错。

```python
def __init_subclass__(cls, **kwargs):
    super().__init_subclass__(**kwargs)
    container_fields = [f.name for f in fields(cls)
                        if _is_container_type(cls, f.name)]
    if container_fields and "__iter__" not in cls.__dict__:
        raise TypeError(f"{cls.__name__} 有容器字段 {container_fields}，必须覆写 __iter__")
```

把"运行时静默出错"提前到"import 时报错"——**这是本次审计里收益最高的一处改动**。

**② 把三件套收敛成一个类装饰器或基类**

```python
@container_node  # 自动生成 __iter__/children/reconstruct 的一致实现
@dataclass(...)
class GroupNode(AstNode):
    group: list[AstNode]
```

让"容器节点"成为**一种显式声明的类型**，而非"三个我得记住要覆写的方法"。

**③ 至少在 `CLAUDE.md` 之外，把契约同时写成一条测试**

一条遍历所有 `AstNode` 子类的参数化测试：对每个含容器字段的类，断言 `reconstruct(node, list(node))` 能重建出等值节点。这样新节点一旦漏覆写，测试立刻红。**成本极低，覆盖下一个人。**

---

## 三、次级热点

### 3.1 "空 tuple"的双关语义（4 处复制）

`isinstance(value, (list, tuple))` 这个判断在 4 个地方各写了一遍，语义却不完全一致：

| 位置 | 意图 |
|---|---|
| `_expand_macros`（evaluator:77） | 下钻容器字段，重建同型容器 |
| `tree_depth`（astnode:454） | 下钻容器字段计数深度 |
| 基类 `__iter__`/`children` | 展开字段 |
| `serialize.py`（134/161/234） | 区分 tuple/list 的 JSON 表示 |

问题在于：一个 `tuple` 字段既可能是**"子节点容器"**（`selectors: tuple[ModifierNode, ...]`），也可能是**"就是数据"**（如未来的某种常量元组）。"空 tuple"同时表示"空容器"与"空元组字段"，这两种含义在"该不该下钻"上给出了相同答案（都不下钻），但**在"该不该视为 children"上分叉**。

这不是当前 bug，而是**未来 bug 的温床**——和当年 `family` 被同时当"族别"与"就绪"用，是同一类错误的缩小版。

**建议**：把"是不是子节点容器"变成一个**显式谓词**（按字段类型注解判断 `Annotated[list[AstNode], "children"]`，或按字段名约定），4 处共用同一个判断函数，而不是各自 `isinstance(v, (list, tuple))`。

### 3.2 `type(node).reconstruct` vs `AstNode.reconstruct` 的双路径

代码里同时存在两种重建调用：

- **反射遍历**（`_expand_macros`、`tree_depth` 相关的重建）必须用 **基类** `AstNode.reconstruct`；
- **默认节点重建**（`simplify` 的兜底分支）用 **`type(node).reconstruct`**。

对 `GroupNode`/`FuncCallNode` 这两个覆写了 `reconstruct` 的类，两条路径**行为不同**。选错哪条，取决于上下文——这是**永久的"看情况"陷阱**，且不会报错、只会错。

**建议**：统一命名使其无法混淆。例如把基类方法改名 `reconstruct_by_fields`，覆写版叫 `reconstruct_from_children`，让"用哪个"在代码里一眼可辨；或在反射遍历处加断言"此节点不得覆写 reconstruct"。

### 3.3 化简主循环的复制

`to_str`（334）、`eval_stmt` 的 `ExprStmt`（349）/`VarDefStmt`（360）三处各写了一遍：

```python
for _ in range(_MAX_STEPS):
    if isinstance(node, NumberNode): break
    node = self.simplify(node)
    self._check_depth(...)
```

三份拷贝的**终止条件、深度检查时机、步数上限**必须保持一致，却各自独立。改一处漏两处，就是 S4 那类"无进展步骤"再次出现的入口。

**建议**：抽一个生成器 `iterate_to_normal(node) -> Iterator[AstNode]`，三处共用；`to_str` 只收集 `str`，`eval_stmt` 只取最后一项。顺带把 S4 的"收敛防护"（`str` 不变即停）加在这一个地方即可。

---

## 四、建议清单（按优先级）

| 优先级 | 改动 | 收益 | 风险 |
|---|---|---|---|
| P2-1 | `AstNode.__init_subclass__` 体检容器字段契约 | 把"静默出错"变"import 报错" | 低（纯新增） |
| P2-2 | 参数化测试：`reconstruct(node, list(node))` 等值往返 | 覆盖未来的新节点 | 低 |
| P2-3 | 抽 `iterate_to_normal` 生成器，消三处循环复制 | 消除 S4 的复发入口 | 低（行为等价） |
| P2-4 | 显式"子节点容器"谓词，统一 4 处 `isinstance(v,(list,tuple))` | 消除空 tuple 双关 | 中（涉及 serialize） |
| P3-1 | 重命名基类 `reconstruct` 使双路径可辨 | 消除"看情况"陷阱 | 低（纯重命名） |
| P3-2 | `serialize.py` 注册 result/error 模块（bug-report P2-1） | 补齐已知缺口 | 低 |

**注意**：以上**全部是"降低隐式复杂度"的结构性改动，不改变任何求值行为**。P0-2 立下的两条铁律（`is_reduced` 唯一就绪判据、`same_family` 读原始子节点）不受影响，节奏快照应零漂移。

---

## 五、对"隐式复杂度过高"恐惧的正面回应

这个恐惧是**有道理的，但被放大了**。拆开看：

1. **恐惧的真实来源是"约定式契约"**，不是代码量。`GroupNode` 的三件套、`family`/`is_reduced` 的分工——这些都是"没有编译器/类型检查帮忙、全靠注释和人肉记忆"的约定。违反时的报错**离违约点很远**（在完全无关的输入上才炸），所以每次踩坑都像"灵异事件"。

2. **但这类契约天然是有限的、可枚举的**。本次审计数下来，全库只有约 **4 处**这样的约定式契约（三件套、双路径 reconstruct、空 tuple 双关、主循环复制）。把它们逐个"代码化"（让违反契约立即报错）之后，隐式复杂度就变成显式复杂度了。

3. **架构骨架是好的**。四段式数据流 + 无循环依赖 + 无全局状态 + 反射序列化——这套骨架支撑得起继续演进。`family` 的问题是一场"局部地震"，不是"地基沉降"。

**一句话**：你不需要重写这个项目，你需要在**这 4 个点上把"我以为你知道"变成"编译器知道"**。做完之后，下次重构就不会再有心跳的感觉了。
