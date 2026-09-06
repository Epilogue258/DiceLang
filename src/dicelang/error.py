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
