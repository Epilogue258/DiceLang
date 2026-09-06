"""
DiceLang AST 节点定义。
为什么使用 `frozen=True, slots=True`：
- `frozen=True`：AST 节点在构造完成后不可变，避免解析/求值阶段被意外修改。
- `slots=True`：减少节点对象内存开销，适合大量小对象的场景。

设计约束：
- 所有节点使用 `frozen=True, slots=True`：降低内存占用，并防止解析/求值阶段误修改。
- 解析器按自底向上构建语法树。

说明：
- `DiceNode.selectors` 必须保持源码顺序，因为后缀修饰器语义依赖顺序。
"""

from __future__ import (
    annotations,
)  # 延迟求值, 这是为了降低children返回Self时可能的误导, 因为显然其子节点虽然仍然是节点, 但不一定是调用方相同的节点Self

import enum
from dataclasses import dataclass, fields
from typing import NamedTuple, cast

from .error import InternalError
from .tokens import TokenType


class Roll(NamedTuple):
    """骰子结果中单颗骰子的状态。

    value    — 骰值
    sides    — 源骰子面数（D6/D8/...）
    marked   — 是否被 h/l/if 等选择器标记
    exploded — 是否来自爆炸（追加骰）
    """

    value: int
    sides: int
    marked: bool = False
    exploded: bool = False
    reroll_chain: tuple[int, ...] = ()  # 重掷全链，空=未重掷


class Family(enum.Flag):  # 底层就是位掩码啦
    NONE = 0
    ADD = enum.auto()
    MUL = enum.auto()
    POW = enum.auto()
    DICE = enum.auto()
    ALL = ADD | MUL | POW | DICE


# 我也不想用kw_only, 但是不加的话就会出现dataclass的坑:
# 其默认重载了init, 但是又要求参数按照无默认值在前有默认值在后的顺序传入, 这就导致了基类的默认值在子类再次出现后会导致参数位置混乱
# 虽然目前没有这个问题, 但是在一次中间迭代中出现了这个现象, 导致了非常恼人的错误, 尽管后来发现这个迭代事实上是不必要的, 但仍然保留了kw_only
# 多说无益, 强制所有参数必须以关键字传入就完全避免了这个问题, 如果不理解自己试试不这么做会如何吧
@dataclass(frozen=True, slots=True, kw_only=True)
class AstNode:
    pos: int | None = None
    length: int | None = None

    def __str__(self) -> str:
        """子类重载为用于人类可读的简洁输出；如需结构化表示，请使用 repr。"""
        return self.__class__.__name__

    def __iter__(self):
        # 获取所有数据类的值
        for field in fields(self):
            yield getattr(self, field.name)

    @property
    def children(self) -> list[AstNode]:
        """返回所有子节点，供求值器使用。"""
        return [child for child in self if isinstance(child, AstNode)]

    @property
    def family(self) -> Family:
        return Family.NONE

    @property
    def is_reduced(self) -> bool:
        """值就绪：可作为值参与父节点折叠（即可安全取 .value）。

        这是子节点就绪的**唯一判据**（evaluator 折叠门控条件①），
        与 family 的分工：family 承载族别标记与分层折叠节奏
        （same_family 对原始子节点的交集：同族级联、跨族暂停一趟），
        不得再被当作就绪信号读取。
        """
        return False

    @staticmethod
    def reconstruct(node: AstNode, attrs: list) -> AstNode:
        """用属性列表重建同类型节点（兼容 kw_only）"""
        field_names = [f.name for f in fields(node)]
        return type(node)(**dict(zip(field_names, attrs, strict=True)))


@dataclass(frozen=True, slots=True, kw_only=True)
class NumberNode(AstNode):
    value: int

    def __str__(self) -> str:
        return str(self.value)

    @property
    def family(self) -> Family:  # NumberNode 总可折叠
        return Family.ALL

    @property
    def is_reduced(self) -> bool:
        return True


@dataclass(frozen=True, slots=True, kw_only=True)
class ModifierNode(AstNode):
    """骰子后缀修饰器基类。化简完毕后 family=ALL，否则 family=NONE。"""

    @property
    def family(self) -> Family:
        if all(isinstance(c, NumberNode) for c in self.children):
            return Family.ALL
        return Family.NONE


@dataclass(frozen=True, slots=True, kw_only=True)
class HighestMod(ModifierNode):
    """hN：标记最高的 N 个"""

    count: AstNode

    def __str__(self) -> str:
        return f"h{self.count}"


@dataclass(frozen=True, slots=True, kw_only=True)
class LowestMod(ModifierNode):
    """lN：标记最低的 N 个"""

    count: AstNode

    def __str__(self) -> str:
        return f"l{self.count}"


@dataclass(frozen=True, slots=True, kw_only=True)
class ConditionMod(ModifierNode):
    """if cond N：标记满足条件的元素"""

    condition: TokenType
    threshold: AstNode

    def __str__(self) -> str:
        return f"if{self.condition}{self.threshold}"


@dataclass(frozen=True, slots=True, kw_only=True)
class KeepMod(ModifierNode):
    """k：保留标记元素，清除标记"""

    def __str__(self) -> str:
        return "k"


@dataclass(frozen=True, slots=True, kw_only=True)
class ThrowMod(ModifierNode):
    """t：丢弃标记元素，清除标记"""

    def __str__(self) -> str:
        return "t"


@dataclass(frozen=True, slots=True, kw_only=True)
class CountMod(ModifierNode):
    """count / ifc：统计标记元素个数（而非求和）"""

    is_ifc: bool = False

    def __str__(self) -> str:
        return "ifc" if self.is_ifc else "count"


@dataclass(frozen=True, slots=True, kw_only=True)
class ExplodeMod(ModifierNode):
    """! / e：爆炸骰，满足条件时追加新 Roll（默认满值）。"""

    count: AstNode | None
    condition: TokenType | None
    threshold: AstNode | None

    def __str__(self) -> str:
        # e / eN / eN>=X / e>=X
        parts = ["!"]
        if self.count is not None:
            parts.append(str(self.count))
        if self.condition is not None:
            parts.append(str(self.condition))
            if self.threshold is not None:
                parts.append(str(self.threshold))
        return "".join(parts)


@dataclass(frozen=True, slots=True, kw_only=True)
class RerollMod(ModifierNode):
    """re / reroll：将满足条件的骰子重掷。"""

    count: AstNode | None
    condition: TokenType | None
    threshold: AstNode | None

    def __str__(self) -> str:
        return f"re{self.count or ''}{self.condition or ''}{self.threshold or ''}"


@dataclass(frozen=True, slots=True, kw_only=True)
class MapMod(ModifierNode):
    """:N 将当前所有被标记元素的值替换为 N，并清除标记。"""

    map_to: AstNode

    def __str__(self) -> str:
        return f":{self.map_to}"


@dataclass(frozen=True, slots=True, kw_only=True)
class DiceNode(AstNode):
    count: AstNode
    sides: AstNode
    selectors: tuple[ModifierNode, ...] = ()  # 有序的选择器链

    @property
    def family(self) -> Family:
        for c in self.children:
            if isinstance(c, NumberNode):
                continue
            if isinstance(c, DiceResNode) and not c.selectors:
                continue
            return Family.NONE
        return Family.DICE

    def __str__(self) -> str:
        base = f"{self.count}D{self.sides}"
        if self.selectors:
            base += " " + " ".join(str(s) for s in self.selectors)
        return base


@dataclass(frozen=True, slots=True, kw_only=True)
class DiceResNode(AstNode):
    rolls: tuple[Roll, ...]
    selectors: tuple[ModifierNode, ...]

    @property
    def family(self) -> Family:
        if self.selectors:
            return Family.DICE
        return Family.ALL

    @property
    def is_reduced(self) -> bool:
        return not self.selectors

    def sum(self) -> int:
        """有标记求和标记项，无标记全求。"""
        marked = [r.value for r in self.rolls if r.marked]
        return sum(marked or [r.value for r in self.rolls])

    @property
    def value(self) -> int:
        """无选择器时返回值，否则抛 InternalError。

        带选择器却读取 .value，意味着折叠门控放行了未就绪节点——是求值器缺陷
        （违约），故抛 InternalError（非 DiceLangError 家族），令其穿透边界。
        刻意不用 AttributeError：那会掩盖为"属性不存在"，并诱导调用方退回
        hasattr 式判断——而就绪性的唯一判据是 is_reduced。
        """
        if self.selectors:
            raise InternalError(
                "DiceResNode 仍有未执行的选择器，无法取值——门控应先确认 is_reduced 为真"
            )
        return self.sum()

    def __str__(self) -> str:
        def fmt(r: Roll) -> str:
            if r.reroll_chain:
                inner = "|".join(str(v) for v in r.reroll_chain)
            elif r.exploded:
                inner = f"D{r.sides}!{r.value}"
            else:
                inner = str(r.value)
            return f"({inner})" if r.marked else inner

        s = f"[{', '.join(fmt(r) for r in self.rolls)}]"
        if self.selectors:
            s += " " + " ".join(str(m) for m in self.selectors)
        return s


@dataclass(frozen=True, slots=True, kw_only=True)
class BinaryOpNode(AstNode):
    """
    二元运算符节点
    op: 运算符类型
    left: 左子表达式节点
    right: 右子表达式节点
    """

    op: TokenType  # 为加减乘除等单独设计节点是不必要的——太繁琐
    left: AstNode
    right: AstNode

    @property
    def family(self) -> Family:
        match self.op:
            case TokenType.PLUS | TokenType.MINUS:
                return Family.ADD
            case TokenType.MULTIPLY | TokenType.DIVIDE | TokenType.MOD:
                return Family.MUL
            case TokenType.POW:
                return Family.POW
            case _:  # pragma: no cover
                return Family.NONE  # 正常来说这不应该被触发, 是不是漏了运算符啦?

    def __str__(self) -> str:
        return f"{self.left} {self.op} {self.right}"


@dataclass(frozen=True, slots=True, kw_only=True)
class UnaryOpNode(AstNode):
    """
    一元运算符节点
    op: 运算符类型
    operand: 操作数节点
    """

    op: TokenType
    operand: AstNode

    @property
    def family(self) -> Family:
        return Family.ALL

    def __str__(self) -> str:
        return f"{self.op}{self.operand}"


@dataclass(frozen=True, slots=True, kw_only=True, unsafe_hash=False)
class GroupNode(AstNode):
    """括号分组：`(...)` 只承载优先级，**不再携带选择器**。

    历史：早期版本允许 `(3d6+2d8)h2` 并把选择器"分发"到组内每颗骰子上。
    那是误把 `(...)` 同时当作"优先级分组"与"骰池"两种角色，导致
    `(3d6+2d8)h2` 语义二义、常数被静默排除、嵌套组次序互换等一系列问题。
    分发已整体移除：选择器现在只能直接写在骰子表达式上（`3d6h2`）。
    """

    group: list[AstNode]

    def __iter__(self):
        # 必须覆写：基类 __iter__ 逐个 yield 字段值，而 group 是**容器**字段——
        # 基类会 yield 出「整个 list」而非其中的元素，导致 simplify 无法下钻
        # 组内元素（(1+2)*3 会因 BinaryOp 永不被化简而死循环）。
        # 这里只展开 group 的元素，语义与 children 属性严格一致。
        yield from self.group

    @property
    def children(self) -> list[AstNode]:
        return list(self.group)

    @staticmethod
    def reconstruct(node: AstNode, attrs: list) -> GroupNode:
        """attrs 是 __iter__ 的产出，即 group 的元素列表（不含 pos/length）。

        必须覆写：基类 reconstruct 按 fields() 顺序 zip，而 fields() 是
        (pos, length, group)，与 __iter__ 的「只产出元素」不对齐。
        与 FuncCallNode.reconstruct 同一模式。
        """
        node = cast(GroupNode, node)
        return GroupNode(group=attrs, pos=node.pos, length=node.length)

    @property
    def family(self) -> Family:
        res = Family.ALL
        for atom in self.group:
            res &= atom.family
        return res if res == Family.ALL else Family.NONE

    def __str__(self) -> str:
        # 组内唯一元素已值就绪时括号冗余：`(3) * (7)` → `3 * 7`。
        # 未就绪（如 BinaryOp）必须保留括号以维持优先级语义：`2 * (3 + 4)`。
        if len(self.group) == 1 and self.group[0].is_reduced:
            inner = str(self.group[0])
        else:
            inner = f"({', '.join(map(str, self.group))})"
        return inner


@dataclass(frozen=True, slots=True, kw_only=True)
class VarNode(AstNode):
    name: str

    @property
    def family(self) -> Family:
        return Family.NONE  # 与任何节点不同族, 故而至少需要化简一次

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True, slots=True, kw_only=True)
class MacroRefNode(AstNode):
    name: str

    @property
    def family(self) -> Family:
        return Family.NONE

    def __str__(self) -> str:
        return f"&{self.name}"


@dataclass(frozen=True, slots=True, kw_only=True)
class FuncCallNode(AstNode):
    func: str
    args: GroupNode

    def __iter__(self):
        # 遍历的是实参本身（GroupNode.group），而非 args 这个容器节点。
        yield from self.args.group

    @property
    def family(self) -> Family:
        res = Family.ALL
        for atom in self.args.group:
            res &= atom.family
        return res if res == Family.ALL else Family.NONE

    @staticmethod
    def reconstruct(node: AstNode, attrs: list) -> AstNode:
        return FuncCallNode(func=node.func, args=GroupNode(group=attrs))

    def __str__(self) -> str:
        return f"{self.func}{self.args}"


def tree_depth(root: AstNode) -> int:
    """迭代式计算 AST 最大深度。

    必须迭代而非递归：深度检查的对象正是"深到可能撑爆递归栈的树"，
    若用递归实现，检查 itself 会先于被保护的环节爆栈。
    fields() 驱动而非 __iter__()：GroupNode 的 __iter__ 顺序特殊
    （selectors 先于 group），且 selectors 是 tuple，必须下钻容器
    才能覆盖选择器参数里的子树（如 h(1+1+1+...)）。
    """
    max_depth = 0
    stack: list[tuple[AstNode, int]] = [(root, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > max_depth:
            max_depth = depth
        for field in fields(node):
            value = getattr(node, field.name)
            if isinstance(value, AstNode):
                stack.append((value, depth + 1))
            elif isinstance(value, (list, tuple)):
                for item in value:
                    if isinstance(item, AstNode):
                        stack.append((item, depth + 1))
    return max_depth
