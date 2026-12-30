"""Name-blind structural fingerprints.

Renaming ``factorial`` to ``zzz`` and ``n`` to ``banana`` changes nothing
here: identifiers, literals and operators are erased before comparison.
"""

from __future__ import annotations

import ast

from .concepts import parse_fragment

_MIN_WEIGHT = 4  # ``return x`` and ``total = 0`` are too common to identify anyone


class _Erase(ast.NodeTransformer):
    def visit_Name(self, node: ast.Name):
        return ast.Name(id="_", ctx=node.ctx)

    def visit_arg(self, node: ast.arg):
        return ast.arg(arg="_")

    def visit_Constant(self, node: ast.Constant):
        value = node.value
        if value is None or isinstance(value, bool):
            return node
        return ast.Constant(value=0 if isinstance(value, (int, float, complex)) else "")

    def visit_BinOp(self, node: ast.BinOp):
        self.generic_visit(node)
        node.op = ast.Add()
        return node

    def visit_Compare(self, node: ast.Compare):
        self.generic_visit(node)
        node.ops = [ast.Eq() for _ in node.ops]
        return node

    def visit_AugAssign(self, node: ast.AugAssign):
        # ``r *= i`` and ``r = r * i`` are the same idea.
        self.generic_visit(node)
        load = ast.Name(id="_", ctx=ast.Load())
        return ast.Assign(targets=[node.target], value=ast.BinOp(load, ast.Add(), node.value))


def _weight(node: ast.AST) -> int:
    ignored = (ast.expr_context, ast.operator, ast.cmpop, ast.unaryop, ast.boolop)
    return sum(1 for n in ast.walk(node) if not isinstance(n, ignored))


def _headers(statement: ast.stmt) -> list[ast.AST]:
    if isinstance(statement, (ast.For, ast.AsyncFor)):
        return [ast.For(target=statement.target, iter=statement.iter, body=[ast.Pass()], orelse=[])]
    if isinstance(statement, ast.While):
        return [ast.While(test=statement.test, body=[ast.Pass()], orelse=[])]
    if isinstance(statement, ast.If):
        return [ast.If(test=statement.test, body=[ast.Pass()], orelse=[])]
    if isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Try, ast.With)):
        return []
    if isinstance(statement, (ast.Import, ast.ImportFrom, ast.Pass)):
        return []
    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant):
        return []
    return [statement]


def fingerprints(code: str) -> dict[str, int]:
    """Map of erased statement -> weight."""
    out: dict[str, int] = {}
    for tree in parse_fragment(code).trees:
        for statement in [n for n in ast.walk(tree) if isinstance(n, ast.stmt)]:
            for header in _headers(statement):
                # Round-trip so that erasing never mutates the tree being walked.
                clone = ast.parse(ast.unparse(ast.fix_missing_locations(header))).body
                if not clone:
                    continue
                erased = ast.fix_missing_locations(_Erase().visit(clone[0]))
                weight = _weight(erased)
                if weight >= _MIN_WEIGHT:
                    out[ast.dump(erased)] = weight
    return out


def containment(shown: set[str] | dict[str, int], reference: dict[str, int]) -> float:
    """Share of the reference solution's substance that is present in ``shown``."""
    total = sum(reference.values())
    if not total:
        return 0.0
    return sum(w for fp, w in reference.items() if fp in shown) / total
