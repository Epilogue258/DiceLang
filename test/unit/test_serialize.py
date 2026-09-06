"""序列化/反序列化测试。

主要测各类 AST 节点、Statement、宏、Roll 等的往返（round-trip）正确性。
"""

from __future__ import annotations

import json
from dataclasses import fields

import pytest

from dicelang import astnode as ast
from dicelang.serialize import (
    dumps,
    from_dict,
    load_macros,
    load_state,
    load_vars,
    loads,
    macros_from_dict,
    macros_to_dict,
    save_macros,
    save_state,
    save_vars,
    to_dict,
    vars_from_dict,
    vars_to_dict,
)
from dicelang.statement import ExprStmt, MacroDefStmt, VarDefStmt
from dicelang.tokens import TokenType


def _roundtrip(obj, hint=object):
    """序列化 → dict → 反序列化，再比较是否相等。"""
    d = to_dict(obj)
    restored = from_dict(d, hint)
    assert obj == restored, f"Round-trip 失败:\n  原始: {obj!r}\n  恢复: {restored!r}"
    return restored


def _json_roundtrip(obj):
    """JSON 字符串往返。"""
    json_str = dumps(obj)
    restored = loads(json_str)
    assert obj == restored, f"JSON round-trip 失败:\n  原始: {obj!r}\n  恢复: {restored!r}"
    return restored


# ── 基本类型 ────────────────────────────────────────────────────────────


class TestPrimitives:
    def test_none(self):
        assert to_dict(None) is None
        assert from_dict(None) is None

    def test_int(self):
        assert to_dict(42) == 42
        assert from_dict(42) == 42

    def test_str(self):
        assert to_dict("hello") == "hello"
        assert from_dict("hello") == "hello"

    def test_bool(self):
        assert to_dict(True) is True
        assert from_dict(False) is False

    def test_list(self):
        assert to_dict([1, 2, 3]) == [1, 2, 3]
        assert from_dict([1, 2, 3]) == [1, 2, 3]

    def test_tuple(self):
        obj = (1, 2, 3)
        restored = _roundtrip(obj, tuple[int, ...])
        assert isinstance(restored, tuple)


# ── TokenType ──────────────────────────────────────────────────────────


class TestTokenType:
    def test_serialize(self):
        assert to_dict(TokenType.DICE) == "D"
        assert to_dict(TokenType.NUMBER) == "NUMBER"

    def test_deserialize(self):
        t = from_dict("D", TokenType)
        assert t is TokenType.DICE or t == TokenType.DICE

    def test_all_token_types(self):
        for tt in TokenType:
            restored = _roundtrip(tt, TokenType)
            assert restored is tt or restored == tt


# ── Roll ───────────────────────────────────────────────────────────────


class TestRoll:
    def test_basic_roll(self):
        roll = ast.Roll(value=5, sides=6)
        _roundtrip(roll)

    def test_marked_roll(self):
        roll = ast.Roll(value=3, sides=8, marked=True)
        _roundtrip(roll)

    def test_exploded_roll(self):
        roll = ast.Roll(value=10, sides=10, exploded=True)
        _roundtrip(roll)

    def test_reroll_chain(self):
        roll = ast.Roll(value=5, sides=6, reroll_chain=(1, 3, 5))
        _roundtrip(roll)

    def test_all_fields(self):
        roll = ast.Roll(value=7, sides=20, marked=True, exploded=True, reroll_chain=(1, 2, 3, 5, 7))
        _roundtrip(roll)


# ── AST 节点 ───────────────────────────────────────────────────────────


class TestAstNodes:
    def test_number_node(self):
        node = ast.NumberNode(value=42, pos=0, length=2)
        _roundtrip(node)

    def test_binary_op(self):
        node = ast.BinaryOpNode(
            op=TokenType.PLUS,
            left=ast.NumberNode(value=1),
            right=ast.NumberNode(value=2),
        )
        _roundtrip(node)

    def test_unary_op(self):
        node = ast.UnaryOpNode(
            op=TokenType.MINUS,
            operand=ast.NumberNode(value=5),
        )
        _roundtrip(node)

    def test_dice_node(self):
        node = ast.DiceNode(
            count=ast.NumberNode(value=2),
            sides=ast.NumberNode(value=6),
            selectors=(),
        )
        _roundtrip(node)

    def test_dice_with_selectors(self):
        node = ast.DiceNode(
            count=ast.NumberNode(value=3),
            sides=ast.NumberNode(value=8),
            selectors=(
                ast.HighestMod(count=ast.NumberNode(value=2)),
                ast.KeepMod(),
            ),
        )
        _roundtrip(node)

    def test_dice_res_node(self):
        node = ast.DiceResNode(
            rolls=(
                ast.Roll(value=5, sides=6),
                ast.Roll(value=3, sides=6, marked=True),
                ast.Roll(value=1, sides=6, exploded=True),
            ),
            selectors=(),
        )
        _roundtrip(node)

    def test_complex_expression(self):
        """完整的骰子表达式 AST：1 + 2d6h2k"""
        node = ast.BinaryOpNode(
            op=TokenType.PLUS,
            left=ast.NumberNode(value=1),
            right=ast.DiceNode(
                count=ast.NumberNode(value=2),
                sides=ast.NumberNode(value=6),
                selectors=(
                    ast.HighestMod(count=ast.NumberNode(value=2)),
                    ast.KeepMod(),
                ),
            ),
        )
        _roundtrip(node)

    def test_var_node(self):
        node = ast.VarNode(name="atk", pos=0, length=3)
        _roundtrip(node)

    def test_macro_ref(self):
        node = ast.MacroRefNode(name="atk", pos=0, length=4)
        _roundtrip(node)

    def test_func_call(self):
        node = ast.FuncCallNode(
            func="max",
            args=ast.GroupNode(
                group=[ast.NumberNode(value=1), ast.NumberNode(value=2), ast.NumberNode(value=3)]
            ),
        )
        _roundtrip(node)

    def test_group_node(self):
        node = ast.GroupNode(
            group=[ast.NumberNode(value=1), ast.NumberNode(value=2)],
        )
        _roundtrip(node)

    def test_group_node_no_selectors_field(self):
        """`GroupNode` 不再携带选择器：`selectors` 字段已移除，构造即报错。"""
        assert "selectors" not in {f.name for f in fields(ast.GroupNode)}
        with pytest.raises(TypeError):
            ast.GroupNode(  # type: ignore[call-arg]
                group=[ast.NumberNode(value=1)],
                selectors=(ast.HighestMod(count=ast.NumberNode(value=1)),),
            )

    def test_condition_mod(self):
        node = ast.ConditionMod(
            condition=TokenType.GTE,
            threshold=ast.NumberNode(value=4),
        )
        _roundtrip(node)

    def test_explode_mod(self):
        node = ast.ExplodeMod(
            count=None,
            condition=TokenType.GT,
            threshold=ast.NumberNode(value=3),
        )
        _roundtrip(node)

    def test_explode_mod_with_count(self):
        node = ast.ExplodeMod(
            count=ast.NumberNode(value=3),
            condition=None,
            threshold=None,
        )
        _roundtrip(node)

    def test_reroll_mod(self):
        node = ast.RerollMod(
            count=ast.NumberNode(value=2),
            condition=TokenType.LT,
            threshold=ast.NumberNode(value=3),
        )
        _roundtrip(node)

    def test_map_mod(self):
        node = ast.MapMod(map_to=ast.NumberNode(value=10))
        _roundtrip(node)

    def test_count_mod(self):
        node = ast.CountMod(is_ifc=True)
        _roundtrip(node)

    def test_all_modifier_types(self):
        """所有后缀修饰器序列化。"""
        node = ast.DiceNode(
            count=ast.NumberNode(value=4),
            sides=ast.NumberNode(value=6),
            selectors=(
                ast.HighestMod(count=ast.NumberNode(value=2)),
                ast.LowestMod(count=ast.NumberNode(value=1)),
                ast.KeepMod(),
                ast.ThrowMod(),
                ast.CountMod(is_ifc=True),
                ast.ExplodeMod(
                    count=ast.NumberNode(value=2),
                    condition=TokenType.EQ,
                    threshold=ast.NumberNode(value=6),
                ),
                ast.RerollMod(
                    count=ast.NumberNode(value=1),
                    condition=TokenType.LT,
                    threshold=ast.NumberNode(value=3),
                ),
                ast.ConditionMod(
                    condition=TokenType.GTE,
                    threshold=ast.NumberNode(value=5),
                ),
                ast.MapMod(map_to=ast.NumberNode(value=10)),
            ),
        )
        _roundtrip(node)


# ── Statement ──────────────────────────────────────────────────────────


class TestStatements:
    def test_expr_stmt(self):
        stmt = ExprStmt(value=ast.NumberNode(value=42))
        _roundtrip(stmt)

    def test_var_def_stmt(self):
        stmt = VarDefStmt(
            names=("x", "y"),
            expr=ast.DiceNode(
                count=ast.NumberNode(value=3),
                sides=ast.NumberNode(value=6),
            ),
            op=TokenType.ASSIGN,
        )
        _roundtrip(stmt)

    def test_macro_def_stmt(self):
        stmt = MacroDefStmt(
            names=("atk",),
            expr=ast.BinaryOpNode(
                op=TokenType.PLUS,
                left=ast.NumberNode(value=1),
                right=ast.DiceNode(
                    count=ast.NumberNode(value=2),
                    sides=ast.NumberNode(value=6),
                ),
            ),
        )
        _roundtrip(stmt)


# ── 宏持久化（核心场景） ──────────────────────────────────────────────


class TestMacros:
    def test_macros_dict(self):
        macros: dict[str, ast.AstNode] = {
            "atk": ast.DiceNode(
                count=ast.NumberNode(value=2),
                sides=ast.NumberNode(value=6),
                selectors=(ast.HighestMod(count=ast.NumberNode(value=2)),),
            ),
            "full_atk": ast.BinaryOpNode(
                op=TokenType.PLUS,
                left=ast.MacroRefNode(name="atk"),
                right=ast.NumberNode(value=5),
            ),
        }
        # dict → dict 往返
        d = macros_to_dict(macros)
        restored = macros_from_dict(d)
        assert macros.keys() == restored.keys()
        for k in macros:
            assert macros[k] == restored[k], f"宏 {k!r} 往返失败"

    def test_macros_json_roundtrip(self):
        macros: dict[str, ast.AstNode] = {
            "d6": ast.DiceNode(
                count=ast.NumberNode(value=1),
                sides=ast.NumberNode(value=6),
            ),
            "d20_adv": ast.DiceNode(
                count=ast.NumberNode(value=2),
                sides=ast.NumberNode(value=20),
                selectors=(ast.HighestMod(count=ast.NumberNode(value=1)),),
            ),
        }
        d = macros_to_dict(macros)
        json_str = json.dumps(d)
        restored_dict = json.loads(json_str)
        restored = macros_from_dict(restored_dict)
        for k in macros:
            assert macros[k] == restored[k]

    def test_save_load_macros(self, tmp_path):
        macros: dict[str, ast.AstNode] = {
            "d20": ast.DiceNode(
                count=ast.NumberNode(value=1),
                sides=ast.NumberNode(value=20),
            ),
        }
        path = tmp_path / "macros.json"
        save_macros(macros, path)
        assert path.exists()
        loaded = load_macros(path)
        assert loaded == macros


# ── 变量持久化 ─────────────────────────────────────────────────────────


class TestVars:
    def test_vars_roundtrip(self):
        variables = {"x": 10, "y": 3, "hp": 42}
        d = vars_to_dict(variables)
        restored = vars_from_dict(d)
        assert restored == variables

    def test_save_load_vars(self, tmp_path):
        variables = {"str": 18, "dex": 14, "con": 16}
        path = tmp_path / "vars.json"
        save_vars(variables, path)
        loaded = load_vars(path)
        assert loaded == variables


# ── 完整状态持久化 ──────────────────────────────────────────────────


class TestState:
    def test_save_load_state(self, tmp_path):
        macros: dict[str, ast.AstNode] = {
            "d20": ast.DiceNode(count=ast.NumberNode(value=1), sides=ast.NumberNode(value=20)),
        }
        variables = {"str": 18, "hp": 42}

        path = tmp_path / "state.json"
        save_state(macros=macros, vars=variables, path=path)
        assert path.exists()

        loaded = load_state(path)
        assert loaded["macros"] == macros
        assert loaded["vars"] == variables

    def test_state_without_vars(self, tmp_path):
        macros: dict[str, ast.AstNode] = {
            "d6": ast.DiceNode(count=ast.NumberNode(value=1), sides=ast.NumberNode(value=6)),
        }
        path = tmp_path / "state.json"
        save_state(macros=macros, path=path)

        loaded = load_state(path)
        assert loaded["macros"] == macros
        assert "vars" not in loaded

    def test_load_state_file_not_found(self, tmp_path):
        path = tmp_path / "nonexistent.json"
        with pytest.raises(FileNotFoundError):
            load_state(path)


# ── JSON 完整性（验证输出是人类可读的） ─────────────────────────────


class TestJsonReadability:
    def test_output_is_pretty(self):
        node = ast.BinaryOpNode(
            op=TokenType.PLUS,
            left=ast.NumberNode(value=1),
            right=ast.NumberNode(value=2),
        )
        out = dumps(node)
        # 应该包含换行缩进
        assert "\n  " in out
        # class 标记
        assert '"__cls__"' in out
        assert '"BinaryOpNode"' in out

    def test_macro_output_readable(self):
        macros: dict[str, ast.AstNode] = {
            "atk": ast.DiceNode(
                count=ast.NumberNode(value=2),
                sides=ast.NumberNode(value=6),
            ),
        }
        out = dumps(macros_to_dict(macros))
        parsed = json.loads(out)
        assert "atk" in parsed


# ── 边界情况 ────────────────────────────────────────────────────────────


class TestEdgeCases:
    def test_empty_tuple_selectors(self):
        node = ast.DiceNode(
            count=ast.NumberNode(value=1),
            sides=ast.NumberNode(value=6),
            selectors=(),
        )
        _roundtrip(node)

    def test_deeply_nested(self):
        """嵌套深度较大的表达式。"""
        node = ast.BinaryOpNode(
            op=TokenType.PLUS,
            left=ast.BinaryOpNode(
                op=TokenType.MULTIPLY,
                left=ast.NumberNode(value=2),
                right=ast.DiceNode(
                    count=ast.NumberNode(value=3),
                    sides=ast.DiceNode(
                        count=ast.NumberNode(value=1),
                        sides=ast.NumberNode(value=4),
                    ),
                ),
            ),
            right=ast.UnaryOpNode(
                op=TokenType.MINUS,
                operand=ast.NumberNode(value=1),
            ),
        )
        _json_roundtrip(node)

    def test_complex_dice_with_all_mods(self):
        """4d6h3kl1e! if==6:1 — 当然这只是展示序列化能力，不保证组合语义正确。"""
        node = ast.DiceNode(
            count=ast.NumberNode(value=4),
            sides=ast.NumberNode(value=6),
            selectors=(
                ast.HighestMod(count=ast.NumberNode(value=3)),
                ast.KeepMod(),
                ast.LowestMod(count=ast.NumberNode(value=1)),
                ast.ConditionMod(
                    condition=TokenType.EQ,
                    threshold=ast.NumberNode(value=6),
                ),
                ast.MapMod(map_to=ast.NumberNode(value=1)),
            ),
        )
        _roundtrip(node)
