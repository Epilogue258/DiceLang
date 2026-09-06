"""
集成测试：Lexer → Parser → Evaluator 全链路
输入字符串，验证最终求值结果。
"""

import random

import pytest

from dicelang.error import DiceLangError
from dicelang.evaluator import Evaluator
from dicelang.interpreter import Interpreter
from dicelang.lexer import Lexer
from dicelang.parser import Parser
from dicelang.result import ErrorRes, ExprRes

RNG = random.Random(42)  # 固定随机种子, 以便复现


# --- 辅助函数 ---
class _Color:
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def eval_str(source: str, rng: random.Random = RNG) -> ExprRes | DiceLangError:
    """从字符串走完整链路求值，返回 ExprRes 或错误。"""
    try:
        tokens = Lexer.tokenize(source)
        stmt = Parser(tokens).parse()
        result = Evaluator(rng=rng).eval(stmt)
        if isinstance(result, ErrorRes):
            return result.value
        assert isinstance(result, ExprRes), f"期望 ExprRes, 得到 {type(result).__name__}: {result}"
        return result
    except DiceLangError as e:
        return e


def eval_steps(source: str, rng: random.Random = RNG) -> list[str] | DiceLangError:
    """从字符串走完整链路，返回每一步化简的字符串表示。"""
    try:
        tokens = Lexer.tokenize(source)
        stmt = Parser(tokens).parse()
        result = Evaluator(rng=rng).eval(stmt)
        if isinstance(result, ErrorRes):
            return result.value
        assert isinstance(result, ExprRes), f"期望 ExprRes, 得到 {type(result).__name__}"
        return list(result.steps)
    except DiceLangError as e:
        return e


def _log(source: str, result) -> None:
    is_err = isinstance(result, DiceLangError)
    tag = f"{_Color.RED}{_Color.BOLD}Error{_Color.RESET}" if is_err else f"{_Color.GREEN}OK{_Color.RESET}"
    raw = f"{_Color.YELLOW}{result}{_Color.RESET}" if is_err else str(result)
    indented = raw.replace("\n", "\n  ")
    print(f"\n  case={source!r}  [{tag}]\n  {indented}")


# ============================================================
# 基本算术
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("1 + 2", 3),
        ("10 - 3", 7),
        ("4 * 5", 20),
        ("7 / 2", 3),  # 地板除
        ("7 % 3", 1),
        ("2 ^ 10", 1024),
        ("0 + 0", 0),
        ("1 - 1", 0),
        ("0 * 999", 0),
    ],
)
def test_arithmetic_basic(source, expected: int):
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes), f"期望 ExprRes, 得到 {type(result).__name__}: {result}"
    assert result.value == expected


# ============================================================
# 运算符优先级
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("1 + 2 * 3", 7),  # 1+(2*3)
        ("2 * 3 + 1", 7),  # (2*3)+1
        ("2 + 3 ^ 2", 11),  # 2+(3^2)
        ("2 ^ 3 * 4", 32),  # (2^3)*4
        ("(1 + 2) * 3", 9),  # 括号覆盖优先级
        ("(2 + 3) ^ 2", 25),
        ("2 * (3 + 4)", 14),
    ],
)
def test_precedence(source, expected: int):
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes)
    assert result.value == expected


# ============================================================
# 幂运算右结合
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("2 ^ 3 ^ 2", 512),  # 2^(3^2) = 2^9 = 512
        ("3 ^ 1 ^ 5", 3),  # 3^(1^5) = 3^1 = 3
    ],
)
def test_power_right_associative(source, expected: int):
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes)
    assert result.value == expected


# ============================================================
# 一元运算符
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("-1", -1),
        ("+5", 5),
        ("-1 + 5", 4),
        ("-(3 + 4)", -7),
        ("-2 * 3", -6),
        ("2 * -3", -6),
    ],
)
def test_unary_ops(source, expected: int):
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes)
    assert result.value == expected


# ============================================================
# 括号表达式
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("(1)", 1),
        ("((1))", 1),
        ("(1 + 2)", 3),
        ("((1 + 2))", 3),
        ("(1 + 2) * (3 + 4)", 21),
        ("((1 + 2) * 3)", 9),
    ],
)
def test_group(source, expected: int):
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes)
    assert result.value == expected


# ============================================================
# 骰子表达式
# ============================================================


def test_dice_basic():
    """1d6 的结果应在 [1, 6] 范围内"""
    result = eval_str("1d6")
    _log("1d6", result)
    assert isinstance(result, ExprRes)
    assert 1 <= result.value <= 6


def test_dice_multiple():
    """3d6 的结果应在 [3, 18] 范围内"""
    result = eval_str("3d6")
    _log("3d6", result)
    assert isinstance(result, ExprRes)
    assert 3 <= result.value <= 18


def test_dice_deterministic():
    """固定种子下骰子结果确定"""
    rng = random.Random(42)
    result1 = eval_str("2d6", rng=rng)
    rng2 = random.Random(42)
    result2 = eval_str("2d6", rng=rng2)
    assert isinstance(result1, ExprRes)
    assert isinstance(result2, ExprRes)
    assert result1.value == result2.value


def test_dice_in_expression():
    """骰子在表达式中的混合运算"""
    result = eval_str("1d1 + 5")
    _log("1d1 + 5", result)
    assert isinstance(result, ExprRes)
    assert result.value == 6  # 1d1 必定为 1


def test_dice_sides_1():
    """1d1 始终为 1"""
    result = eval_str("4d1")
    _log("4d1", result)
    assert isinstance(result, ExprRes)
    assert result.value == 4


def test_dice_with_arithmetic():
    """骰子与算术的复合"""
    # 1d1 = 1, 1 + 2 * 1d1 = 1 + 2*1 = 3
    result = eval_str("1 + 2 * 1d1")
    _log("1 + 2 * 1d1", result)
    assert isinstance(result, ExprRes)
    assert result.value == 3


def test_dice_range_large():
    """较大面数骰子的范围检查"""
    result = eval_str("1d100")
    _log("1d100", result)
    assert isinstance(result, ExprRes)
    assert 1 <= result.value <= 100


# ============================================================
# 选择器（h/l/k/t）—— 固定种子 RNG(42)，4d6→[6,6,1,1]
# ============================================================


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("4d6h2", 12),     # [(6),(6),1,1] → 12
        ("4d6h3l3", 14),   # [(6),(6),(1),(1)] → 14（全选=全求）
        ("4d6h2k", 12),    # [(6),(6),1,1] k → [6,6] → 12
        ("4d6h2t", 2),     # [(6),(6),1,1] t → [1,1] → 2
        ("4d6t", 14),      # 无标记，t 不变 → [6,6,1,1] → 14
        ("4d6k", 0),       # 无标记，k 丢弃全部 → [] → 0
        ("4d6if>4", 12),   # if>4 标记6,6 → 12
        ("4d6ifc>4", 2),   # ifc>4 标记后计数 → 2
        ("4d6 count", 4),  # 无标记时 count → 全数 → 4
    ],
)
def test_selectors(expr: str, expected: int):
    """选择器求值验证"""
    rng = random.Random(42)
    result = eval_str(expr, rng=rng)
    _log(expr, result)
    assert isinstance(result, ExprRes), f"期望 ExprRes, 得到 {type(result).__name__}"
    assert result.value == expected


# ============================================================
# 化简步骤（to_str）
# ============================================================


def test_steps_basic():
    """验证化简步骤的数量和内容"""
    steps = eval_steps("1 + 2")
    _log("1 + 2 steps", steps)
    assert not isinstance(steps, DiceLangError)
    # 至少有原式和最终结果两步
    assert len(steps) >= 2
    assert steps[0] == "1 + 2"
    assert steps[-1] == "3"


def test_steps_nested():
    """嵌套表达式的化简步骤"""
    steps = eval_steps("1 + 2 * 3")
    _log("1 + 2 * 3 steps", steps)
    assert not isinstance(steps, DiceLangError)
    assert steps[0] == "1 + 2 * 3"
    assert steps[-1] == "7"


def test_steps_dice():
    """骰子表达式有化简步骤"""
    rng = random.Random(42)
    steps = eval_steps("2d1", rng=rng)
    _log("2d1 steps", steps)
    assert not isinstance(steps, DiceLangError)
    assert len(steps) >= 2
    assert steps[-1] == "2"


# ============================================================
# 复杂表达式
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("1 + 2 + 3 + 4", 10),
        ("2 * 3 * 4", 24),
        ("100 / 3 / 3", 11),  # (100//3)//3 = 33//3 = 11
        ("2 ^ 3 + 4 * 5", 28),  # 8+20
        ("(2 + 3) * (4 + 5)", 45),
        ("((1 + 1) + 1) * ((1 + 1) + 1)", 9),
    ],
)
def test_complex_expressions(source, expected: int):
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes)
    assert result.value == expected


# ============================================================
# 错误处理
# ============================================================


@pytest.mark.parametrize(
    "source",
    [
        "1 @ 2",  # 非法字符
        "1 +",  # 表达式不完整
    ],
)
def test_error_invalid_input(source):
    """非法输入应抛出某种 DiceLangError"""
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, DiceLangError)


# ============================================================
# 健壮性边界：空骰池 / 嵌套深度 / 化简步数
# ============================================================


@pytest.mark.parametrize(
    "source, expected",
    [
        ("1d0", 0),
        ("5d0", 0),
        ("2d(1d0)", 0),  # 内层空骰池作为面数
        ("1d(-6)", 0),  # 负面数与 0 同规则：sides < 1 → 空池
        ("0d6", 0),
    ],
)
def test_dice_nonpositive_sides(source, expected):
    """无合法面的骰子（sides < 1）结果恒为 0：结果集为空，空池求和为 0。"""
    result = eval_str(source)
    _log(source, result)
    assert isinstance(result, ExprRes), f"期望 ExprRes, 得到 {type(result).__name__}: {result}"
    assert result.value == expected


def test_deep_parens_rejected():
    """超过 max_depth（默认 200）的括号嵌套应返回错误，而非 RecursionError 逃逸。"""
    result = eval_str("0 + " + "(" * 250 + "1" + ")" * 250)
    _log("250 层括号", result)
    assert isinstance(result, DiceLangError)


def test_deep_chain_rejected():
    """左深链由迭代循环构建，不受解析递归栈约束——解析后的迭代式深度检查必须兜底。"""
    result = eval_str("0 + " + " + 1" * 600)
    _log("600 项加法链", result)
    assert isinstance(result, DiceLangError)


def test_moderate_depth_still_ok():
    result = eval_str("0 + " + "(" * 100 + "1" + ")" * 100)
    _log("100 层括号", result)
    assert isinstance(result, ExprRes)
    assert result.value == 1


def test_macro_self_reference_rejected_at_definition():
    """宏当即绑定：自引用在定义期即被拒绝，错误定位指向引用本身。"""
    interp = Interpreter("&a = &a; 0 + &a")
    results = list(interp())
    _log("&a = &a; 0 + &a", results[0])
    assert isinstance(results[0], ErrorRes)
    assert "未定义的宏" in str(results[0].value)


def test_macro_forward_reference_rejected():
    """先定义后使用：前向引用在定义期拒绝（调转定义顺序即可）。"""
    interp = Interpreter("&a = &b; &b = 1d6; 0 + &a")
    results = list(interp())
    _log("&a = &b; &b = 1d6", results[0])
    assert isinstance(results[0], ErrorRes)
    assert "未定义的宏" in str(results[0].value)


def test_macro_eager_binding_redefinition_inert():
    """当即绑定：重定义 &b 不影响已定义的 &a——&a 永远按定义时的 1d6 求值。"""
    interp = Interpreter("&b = 1d6; &a = &b; &b = 2d6; 0 + &a")
    results = list(interp())
    _log("&b = 1d6; &a = &b; &b = 2d6; 0 + &a", results[-1])
    assert isinstance(results[-1], ExprRes)
    assert 1 <= results[-1].value <= 6


def test_macro_redefinition_cycle_inert():
    """重定义环（三条定义逐条合法）在当即绑定下退化为取旧值，无环可成。"""
    interp = Interpreter("&a = 5; &b = &a; &a = &b; 0 + &a")
    results = list(interp())
    _log("&a = 5; &b = &a; &a = &b; 0 + &a", results[-1])
    assert isinstance(results[-1], ExprRes)
    assert results[-1].value == 5


def test_macro_expansion_descends_into_selectors():
    """展开不变式：存储的宏体不含任何宏引用——含选择器参数（h(&b)）。"""
    interp = Interpreter("&b = 2; &a = 4d6 h(&b)")
    list(interp())
    body = str(interp.macros["a"])
    _log("宏体", body)
    assert "&" not in body, f"宏体仍含引用: {body!r}"


def test_macro_def_res_shows_expanded_form():
    """MacroDefRes.expr_str 显示展开式，让当即绑定在输出中可见。"""
    interp = Interpreter("&b = 1d6; &a = &b + 1")
    results = list(interp())
    assert results[0].expr_str == "1D6"
    assert results[1].expr_str == "1D6 + 1"


def test_bare_dice_prefix():
    """缺省骰 d6 ≡ 1d6（prefix_parselets 声明的意图，此前 match 中缺失）。"""
    result = eval_str("d1")
    _log("d1", result)
    assert isinstance(result, ExprRes)
    assert result.value == 1
    result = eval_str("d(2+4)")
    _log("d(2+4)", result)
    assert isinstance(result, ExprRes)
    assert 1 <= result.value <= 6


def test_count_not_last_is_error_not_crash():
    """count 后跟选择器：应为带定位的 ErrorRes，而非 assert AttributeError。"""
    result = eval_str("4d6count h1")
    _log("4d6count h1", result)
    assert isinstance(result, DiceLangError)
    assert "最后一个选择器" in str(result)


# ============================================================
# family 契约（is_reduced 就绪谓词）：P0-2 谎报复现转正
# ============================================================


def test_unary_with_pending_selectors_in_binary():
    """曾因 UnaryOpNode.family 谎报 ALL 而崩溃：0 + -3d10if>3。"""
    result = eval_str("0 + -3d10if>3")
    _log("0 + -3d10if>3", result)
    assert isinstance(result, ExprRes), f"得到 {type(result).__name__}: {result}"
    assert -30 <= result.value <= -1


def test_group_selector_on_dice_free_group():
    """组选择器已废：0 + (1 + 2)re 现在应在 parser 层被拒。

    历史：曾因 GroupNode.family 强制 ALL 导致分发崩溃；后选择器分发整体移除，
    括号不再携带选择器，残留的 `re` 落入中缀循环报错。
    """
    result = eval_str("0 + (1 + 2)re")
    _log("0 + (1 + 2)re", result)
    assert isinstance(result, DiceLangError), f"得到 {type(result).__name__}: {result}"
    assert "中缀" in str(result)


def test_group_selector_on_funcall_group():
    """同上另一形态：0 + (max(1,2)+max(3,4))h1 现在应在 parser 层被拒。"""
    result = eval_str("0 + (max(1,2)+max(3,4))h1")
    _log("0 + (max(1,2)+max(3,4))h1", result)
    assert isinstance(result, DiceLangError), f"得到 {type(result).__name__}: {result}"
    assert "中缀" in str(result)


def test_nested_group_selectors_terminates():
    """嵌套组选择器已废：((2d6)h1)h2 现在应在 parser 层被拒（且不得死循环）。"""
    result = eval_str("((2d6)h1)h2")
    _log("((2d6)h1)h2", result)
    assert isinstance(result, DiceLangError), f"得到 {type(result).__name__}: {result}"
    assert "中缀" in str(result)


# ============================================================
# 冗余括号剥除（is_reduced 驱动的显示规则）
# ============================================================


def test_group_paren_stripped_when_reduced():
    """组内唯一元素值就绪后括号冗余：(1+2)*(3+4) → 3 * 7 → 21。"""
    result = eval_str("(1+2)*(3+4)")
    _log("(1+2)*(3+4)", result)
    assert isinstance(result, ExprRes)
    assert result.value == 21
    assert "3 * 7" in result.steps


def test_group_cascade_paren_stripped():
    """同族级联 + 跨族暂停：(2+2+2)*(3+3+3) → 6 * 9 → 54（教科书步骤）。"""
    result = eval_str("(2+2+2)*(3+3+3)")
    _log("(2+2+2)*(3+3+3)", result)
    assert isinstance(result, ExprRes)
    assert result.value == 54
    assert "6 * 9" in result.steps


def test_group_paren_kept_for_unreduced():
    """未就绪的组内容保留括号以维持优先级语义：2 * (3 + 4) → 2 * 7 → 14。"""
    result = eval_str("2 * (3 + 4)")
    _log("2 * (3 + 4)", result)
    assert isinstance(result, ExprRes)
    assert result.value == 14
    assert "2 * (3 + 4)" in result.steps
    assert "2 * 7" in result.steps


def test_group_paren_kept_with_selectors():
    """组选择器已废：(3d6)h2 现在应在 parser 层被拒（括号只承载优先级）。"""
    result = eval_str("(3d6)h2")
    _log("(3d6)h2", result)
    assert isinstance(result, DiceLangError), f"得到 {type(result).__name__}: {result}"
    assert "中缀" in str(result)


# ============================================================
# Fuzzing 占位
# ============================================================


def test_fuzzing_full():
    """随机生成合法表达式，全链路（Lexer→Parser→Evaluator）不崩溃。"""
    import random as _random

    from dicelang.error import DiceLangError
    from dicelang.evaluator import Evaluator
    from dicelang.lexer import Lexer
    from dicelang.parser import Parser

    def _expr(rng, d=0):
        if d > 8:
            return str(rng.randint(1, 100))
        kinds = [
            lambda: str(rng.randint(1, 100)),
            lambda: f"{rng.randint(1, 6)}d{rng.randint(2, 20)}",
            lambda: f"({_expr(rng, d + 1)})",
            lambda: f"max({_expr(rng, d + 1)}, {_expr(rng, d + 1)})",
            lambda: f"min({_expr(rng, d + 1)}, {_expr(rng, d + 1)})",
        ]
        if d > 0:
            kinds.extend([
                lambda: f"{_expr(rng, d + 1)} + {_expr(rng, d + 1)}",
                lambda: f"{_expr(rng, d + 1)} - {_expr(rng, d + 1)}",
                lambda: f"{_expr(rng, d + 1)} * {_expr(rng, d + 1)}",
                lambda: f"{_expr(rng, d + 1)} / {_expr(rng, d + 1)}",
            ])
        sel = ["h1", "l1", "k", "t", "if>3", "if<5", "count", "!", "e", "re"]
        e = rng.choice(kinds)()
        if rng.random() < 0.2:
            e += rng.choice(sel)
        return e

    rng = _random.Random(42)
    ok = 0
    for _ in range(100):
        expr = _expr(rng)
        try:
            tokens = Lexer.tokenize(expr)
            stmt = Parser(tokens).parse()
            res = Evaluator(rng=_random.Random(rng.randint(0, 2**31 - 1))).eval(stmt)
            if hasattr(res, "__iter__"):
                list(res)  # 触发所有步骤生成
            ok += 1
        except DiceLangError:
            ok += 1  # 预期内的错误也算通过
        except Exception as e:
            pytest.fail(f"未预期的异常 [{expr}]: {type(e).__name__}: {e}")
    assert ok == 100
