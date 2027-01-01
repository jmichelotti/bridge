"""Closed form for sandboxed Linux agy metadata queries (ON-061). Never run the input."""

import ast
import re

# No general Python evaluator. Only JSON processing, display and GETs with a fixed
# HTTPS origin. The sandbox still matters (including for Python's import path).
_NODES = (
    ast.Module, ast.Import, ast.alias, ast.Expr, ast.Assign, ast.Name, ast.Load, ast.Store,
    ast.Constant, ast.List, ast.Tuple, ast.Set, ast.Dict, ast.Subscript, ast.Slice,
    ast.For, ast.If, ast.IfExp, ast.Pass, ast.Try, ast.ExceptHandler, ast.ListComp, ast.DictComp, ast.GeneratorExp,
    ast.comprehension, ast.Compare, ast.In, ast.NotIn, ast.Eq, ast.NotEq, ast.BoolOp,
    ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.BinOp, ast.Div, ast.Add, ast.JoinedStr,
    ast.FormattedValue, ast.Call, ast.keyword, ast.Attribute,
)
_BUILTINS = {"print", "len", "any", "str"}
_ORIGIN = re.compile(r"https://(?:api\.github\.com/|huggingface\.co/api/models)")


def _metadata_get(call: ast.Call) -> bool:
    if len(call.args) != 1 or any(k.arg != "timeout" for k in call.keywords):
        return False
    url = call.args[0]
    if isinstance(url, ast.JoinedStr) and url.values:
        url = url.values[0]
    return isinstance(url, ast.Constant) and isinstance(url.value, str) and bool(_ORIGIN.match(url.value))


def is_metadata_query(command: str) -> bool:
    if len(command) > 8192 or not command.isascii() or "\r" in command or "coding" in command:
        return False
    lines = command.split("\n")
    if lines[0] != "python3 - <<'EOF'" or lines[-1] != "EOF" or "EOF" in lines[1:-1]:
        return False
    try:
        tree = ast.parse("\n".join(lines[1:-1]))
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return False
    found_get = False
    for node in ast.walk(tree):
        if not isinstance(node, _NODES):
            return False
        if isinstance(node, ast.ExceptHandler):
            if node.name or not isinstance(node.type, ast.Name) or node.type.id != "Exception":
                return False
        if isinstance(node, ast.alias) and (node.asname or node.name not in {"json", "urllib.request"}):
            return False
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            if node.id in _BUILTINS or node.id in {"json", "urllib"}:
                return False
        if isinstance(node, ast.Attribute):
            if not isinstance(node.ctx, ast.Load) or node.attr not in {
                "request", "urlopen", "load", "get", "lower", "startswith",
            }:
                return False
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store):
            return False
        if isinstance(node, ast.Call):
            fn = node.func
            if node.keywords and not (isinstance(fn, ast.Attribute) and fn.attr == "urlopen"):
                return False
            if isinstance(fn, ast.Name) and fn.id in _BUILTINS:
                continue
            if not isinstance(fn, ast.Attribute):
                return False
            if fn.attr == "urlopen":
                if not _metadata_get(node):
                    return False
                found_get = True
            elif fn.attr not in {"load", "get", "lower", "startswith"}:
                return False
    return found_get
