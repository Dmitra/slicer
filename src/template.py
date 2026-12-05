"""Minimal evaluator for Bambu Studio custom G-code templates ({if}/{else}/{expr}/[var])."""
import math
import re

TAG = re.compile(r"\{([^{}]*)\}|\[([A-Za-z_][A-Za-z0-9_]*)\]")
FUNCTIONS = {"max": max, "min": min, "ceil": math.ceil, "floor": math.floor, "int": int, "abs": abs}


def split_top_level(text: str, token: str) -> tuple[str, str] | None:
    depth = 0
    for i, ch in enumerate(text):
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif depth == 0 and text.startswith(token, i):
            return text[:i], text[i + len(token):]
    return None


def convert_ternary(expr: str) -> str:
    """Rewrite C-style `a ? b : c` (possibly nested in parentheses) as Python conditionals."""
    out, i = [], 0
    while i < len(expr):
        if expr[i] == "(":
            depth, j = 1, i + 1
            while depth:
                depth += {"(": 1, ")": -1}.get(expr[j], 0)
                j += 1
            out.append("(" + convert_ternary(expr[i + 1:j - 1]) + ")")
            i = j
        else:
            out.append(expr[i])
            i += 1
    flat = "".join(out)
    head = split_top_level(flat, "?")
    if head is None:
        return flat
    condition, rest = head
    branches = split_top_level(rest, ":")
    if branches is None:
        raise ValueError(f"Malformed ternary: {expr}")
    return f"(({branches[0]}) if ({condition}) else ({convert_ternary(branches[1])}))"


def to_python(expr: str) -> str:
    expr = expr.replace("||", " or ").replace("&&", " and ")
    expr = re.sub(r"!(?!=)", " not ", expr)
    expr = re.sub(r"\btrue\b", "True", expr)
    expr = re.sub(r"\bfalse\b", "False", expr)
    return convert_ternary(expr)


def evaluate(expr: str, variables: dict) -> object:
    return eval(to_python(" ".join(expr.split())), {"__builtins__": {}}, {**FUNCTIONS, **variables})


def format_value(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e9:
            return str(int(value))
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def render(template: str, variables: dict) -> str:
    """Render a template; branches are tracked with a stack of (active, taken) flags."""
    output, stack, position = [], [], 0
    active = True
    for match in TAG.finditer(template):
        if active:
            output.append(template[position:match.start()])
        position = match.end()
        brace, bracket = match.group(1), match.group(2)
        if bracket is not None:
            if active:
                output.append(format_value(variables[bracket]))
            continue
        body = brace.strip()
        keyword = body.split(None, 1)[0] if body else ""
        if keyword == "if" or body.startswith("if("):
            condition = active and bool(evaluate(body[2:], variables))
            stack.append((active, condition))
            active = condition
        elif keyword == "elsif":
            parent, taken = stack[-1]
            condition = parent and not taken and bool(evaluate(body[5:], variables))
            stack[-1] = (parent, taken or condition)
            active = condition
        elif keyword == "else":
            parent, taken = stack[-1]
            active = parent and not taken
            stack[-1] = (parent, True)
        elif keyword == "endif":
            active, _ = stack.pop()
        elif active:
            output.append(format_value(evaluate(body, variables)))
    if stack:
        raise ValueError("Unbalanced {if} in template")
    if active:
        output.append(template[position:])
    return "".join(output)
