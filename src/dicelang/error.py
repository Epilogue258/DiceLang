"""DiceLang 异常定义。

异常分两大互斥家族（判据：**该失败能否由合法输入触发**）：

- ``DiceLangError`` — 预期内的**领域失败**（属输入数据）。可由合法输入触发，
  由边界（``Evaluator.eval``）包装成 ``ErrorRes`` 交给上层渲染。
- ``InternalError`` — **程序缺陷**（违反设计前提/内部不变量）。不应由合法输入触发，
  刻意**不继承** ``DiceLangError``，从而穿透边界、被 fuzz 的 ``except Exception`` 捕获。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 仅为类型标注；运行时不导入，避免 astnode → error 的循环依赖
    from .astnode import AstNode
    from .tokens import Token


class DiceLangError(Exception):
    """DiceLang 相关错误的基类。

    标准化属性（所有子类必须提供）：
    - pos: int | None     错误在源文本中的起始位置
    - length: int | None  错误片段长度（renderer 用 source[pos:pos+length] 切片标红）
    """
    pos: int | None
    length: int | None

    def __init__(self, message: str = "", **kwargs):
        super().__init__(message)
        self.pos = kwargs.pop("pos", None)
        self.length = kwargs.pop("length", None)
        self._extra: dict[str, object] = kwargs

    def _extra_info(self) -> dict[str, str]:
        return {k: repr(v) for k, v in self._extra.items() if v is not None}

    def __str__(self) -> str:
        msg = super().__str__() or self.__class__.__name__
        info = self._extra_info()
        if not info:
            return msg
        details = "\n".join(f"  {k}: {v}" for k, v in info.items())
        return f"{msg}\n{details}"


class LexerError(DiceLangError):
    """用于表示词法分析阶段的错误。"""

    def __init__(self, message, pos=None, length=None, **kwargs):
        super().__init__(message, pos=pos, length=length, **kwargs)


class ParserError(DiceLangError):
    """用于表示语法分析阶段的错误。"""

    def __init__(self, message: str = "", token: Token | None = None, pos=None, length=None, tokens=None, **kwargs):
        self.token = token
        self.pos = pos if pos is not None else (token and token.pos)
        self.length = length if length is not None else (token and len(token.text))
        self.tokens = tokens
        super().__init__(message, pos=self.pos, length=self.length, token=token, tokens=tokens, **kwargs)


class EvaluatorError(DiceLangError):
    """用于表示计算/执行阶段的错误。"""

    def __init__(self, message: str = "", ast_tree: AstNode | None = None, **kwargs):
        self.ast_tree = ast_tree
        if ast_tree is not None:
            # ast_tree 只提供错误上下文（哪个表达式炸了）；pos/length 允许调用方显式
            # 指定（如标红选择器关键字而非整个骰子表达式），仅当两者都缺时才要求
            # ast_tree 自带定位——fold 产物（如 DiceResNode）没有 pos，不能一刀切断言。
            if kwargs.get("pos") is None:
                assert ast_tree.pos is not None, f"EvaluatorError 传入的 {type(ast_tree).__name__} 缺少 pos"
                kwargs.setdefault("pos", ast_tree.pos)
            if kwargs.get("length") is None:
                assert ast_tree.length is not None, f"EvaluatorError 传入的 {type(ast_tree).__name__} 缺少 length"
                kwargs.setdefault("length", ast_tree.length)
        kwargs["ast_tree"] = ast_tree
        super().__init__(message, **kwargs)


class TodoError(DiceLangError):
    def __init__(self, message: str = "", **kwargs):
        if not message:
            message = "这是条TODO错误, 理论上在上线时项目内不应有任何除此以外的引用。"
        super().__init__(message, **kwargs)


# ============================================================================
# 以下异常**刻意不继承 DiceLangError**。
#
# 约定：DiceLangError 的语义是「预期内的领域失败」——属于输入数据的一部分，
# 由求值边界（Evaluator.eval）包装成 ErrorRes 交给上层渲染。它意味着
# 「用户写的东西不合法」，而不是「程序有缺陷」。
#
# 反之，违反设计前提的**程序缺陷**必须用一个非 DiceLangError 的异常表达，
# 从而：
#   1. 穿透 eval() 的 `except EvaluatorError` 边界，不被吞成 ErrorRes；
#   2. 被 fuzz 的 `except Exception: pytest.fail` 捕获，而不是伪装成一条合法结果。
#
# 判据（唯一）：**该失败能否由合法输入触发。** 不能（=违约）→ 归本家族；
# 能（=用户写了不合法的东西）→ 归 DiceLangError。
# ============================================================================


class InternalError(RuntimeError):
    """程序缺陷基类：违反设计前提或内部不变量。

    **刻意不继承 DiceLangError**——命中本类意味着 DiceLang 实现有 bug，
    而非用户输入不合法。它必须穿透 eval() 边界并被 fuzz 捕获。

    新增"本不该发生"的防御性检查时，请继承本类，而不要新建一个继承
    DiceLangError 的异常——那会让它重新伪装成 ErrorRes，令安全网失效。
    """

    def __init__(self, message: str = "", **kwargs):
        super().__init__(message)


class NonConvergenceError(InternalError):
    """化简步数超限：违反「任何合法输入必然收敛」这一设计前提。

    为什么是程序缺陷而非领域失败：整个折门控（simplify/fold）的设计、错误分类与
    测试**都以「一定收敛」为前提**，收敛性由实现保证（P0-1 已使宏环结构性不可表示，
    用户输入不再能构造不终止的重写链）。故命中步数上限 = 求值器自身引入了不收敛的
    重写规则 = 违约，不是「用户输入不合法」。
    """

    def __init__(self, message: str = "", **kwargs):
        super().__init__(message)
