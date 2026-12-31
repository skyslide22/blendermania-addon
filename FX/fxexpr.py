"""Evaluator for Trackmania fx system expressions (effect node expressions, conditions, variable updates).

Language as listed in Trackmania.exe (SPlugExpr): numbers, 'strings', identifiers (Time in ms, variables, context
inputs), + - * / %, comparisons, && ||, member access (.x .y .z .w), indexing, and the functions below.
Game rules found in tests (FxResearch/findings.md): binary operators of equal precedence group RIGHT to left,
&& / || bind tighter than comparisons, '!' and the words and/or are not accepted, unknown functions / names crash.
Values are floats, vectors (tuples) or strings; vector operations work per component.

Used by the viewport preview only (not exported, not the game): unknown context inputs (DecorationColorHSL,
UISequence, ...) evaluate to 0, which matched the game for items (DecorationColorHSL.x gave hue 0 = red).
Stateful functions (val_follow, angle_follow) return their target.

compile_expr(text) -> Expr with .const (True when it uses no Time/variables/rand) and .eval(env, rnd). ``env`` values may
be numpy arrays (one value per particle), the result then is one too. ``rnd(n)`` gives the value(s) of the n-th rand call
of the text (0 .. Expr.randoms - 1).
check_expr(text, variables) -> (errors, warnings) for the exporter.
"""
import math
import operator
import re

import numpy as np

_TOKEN = re.compile(r"\s*(?:(?P<num>\d+\.\d*(?:[eE][-+]?\d+)?f?|\.\d+(?:[eE][-+]?\d+)?f?|\d+(?:[eE][-+]?\d+)?f?)"
                    r"|(?P<str>'[^']*'|\"[^\"]*\")|(?P<id>[A-Za-z_]\w*)"
                    r"|(?P<op>&&|\|\||<=|>=|==|!=|[-+*/%<>!(),.\[\]]))")


class ExprError(ValueError):
    pass


def _tokens(text):
    pos, out = 0, []
    text = text.strip()
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m or m.end() == pos:
            raise ExprError(f"unexpected {text[pos:pos + 8]!r}")
        pos = m.end()
        kind = m.lastgroup
        out.append((kind, m.group(kind)))
    return out


# ------------------------------------------------------------------ value helpers
# Every number may be a float or a numpy array with one value per particle: the preview evaluates an expression once for
# all particles born in a time span. Vectors stay tuples (of floats / arrays), conditions are bools or bool arrays.
def _vec(v):
    return isinstance(v, tuple)


def _arr(v):
    return isinstance(v, np.ndarray)


def _map2(f, a, b):
    if _vec(a) or _vec(b):
        n = max(len(a) if _vec(a) else 1, len(b) if _vec(b) else 1)
        a = a if _vec(a) else (a,) * n
        b = b if _vec(b) else (b,) * n
        return tuple(f(x, y) for x, y in zip(a, b))
    return f(a, b)


def _map1(f, a):
    return tuple(f(x) for x in a) if _vec(a) else f(a)


def _f1(one, many):
    """function of one number: ``one`` for floats, ``many`` for arrays"""
    return lambda x: many(x) if isinstance(x, np.ndarray) else one(x)


def _f2(one, many):
    return lambda x, y: many(x, y) if isinstance(x, np.ndarray) or isinstance(y, np.ndarray) else one(x, y)


def _num(v):
    if isinstance(v, str):
        raise ExprError("string used as number")
    return v


def _truth(v):
    if _vec(v):
        out = False
        for x in v:
            out = out | (x != 0)
        return out
    if isinstance(v, str):
        return bool(v)
    return v != 0


def _flag(cond):
    """condition -> 1.0 / 0.0"""
    return cond.astype(np.float64) if _arr(cond) else 1.0 if cond else 0.0


def where(cond, a, b):
    """``a`` where the condition holds, else ``b``"""
    if not _arr(cond):
        return a if cond else b
    return _map2(lambda x, y: np.where(cond, x, y), a, b)


def _compare(f):
    def run(a, b):
        a, b = _num(a), _num(b)
        if _vec(a) and _vec(b) and not any(_arr(x) for x in a + b):
            return _flag(f(a, b))
        return _flag(f(a[0] if _vec(a) else a, b[0] if _vec(b) else b))
    return run


def _equal(a, b):
    if _vec(a) or _vec(b):
        if not (_vec(a) and _vec(b) and len(a) == len(b)):
            return False
        out = True
        for x, y in zip(a, b):
            out = out & (x == y)
        return out
    texts = [isinstance(v, str) or _arr(v) and v.dtype.kind == "U" for v in (a, b)]
    return a == b if texts[0] == texts[1] else False


def _divide_arrays(f):
    def run(a, b):
        a, b = np.broadcast_arrays(np.asarray(a, np.float64), np.asarray(b, np.float64))
        return f(a, b, out=np.zeros(a.shape), where=b != 0)
    return run


_div = _f2(lambda a, b: a / b if b != 0 else 0.0, _divide_arrays(np.divide))
_mod = _f2(lambda a, b: math.fmod(a, b) if b != 0 else 0.0, _divide_arrays(np.fmod))
_frac = _f1(lambda x: x - math.floor(x), lambda x: x - np.floor(x))
_min, _max = _f2(min, np.minimum), _f2(max, np.maximum)
_atan2 = _f2(math.atan2, np.arctan2)
_sqrt = _f1(lambda x: math.sqrt(max(0.0, x)), lambda x: np.sqrt(np.maximum(0.0, x)))
_trunc = _f1(lambda x: float(int(x)), np.trunc)
_sin, _cos = _f1(math.sin, np.sin), _f1(math.cos, np.cos)


def _pow_one(x, y):
    if x < 0:
        if float(y).is_integer():
            return -(abs(x) ** y) if int(y) % 2 else abs(x) ** y
        return 0.0
    return x ** y


def _pow_many(x, y):
    p = np.abs(x) ** y
    return np.where(np.less(x, 0), np.where(np.floor(y) == y, np.where(np.mod(y, 2) == 1, -p, p), 0.0), p)


_pow = _f2(_pow_one, _pow_many)


def _sat(x):
    return _min(1.0, _max(0.0, x))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _len(a):
    return _sqrt(sum(x * x for x in a)) if _vec(a) else abs(a)


def _normalize(a):
    n = _len(a)
    return where(n > 1e-12, _map1(lambda x: _div(x, n), a), a)


def _float_n(n):
    def f(*args):
        flat = []
        for a in args:
            flat.extend(a if _vec(a) else (a,))
        if len(flat) == 1:
            flat = flat * n
        if len(flat) != n:
            raise ExprError(f"float{n} needs {n} values")
        return tuple(x if _arr(x) else float(x) for x in flat)
    return f


def _member(v, name):
    if not _vec(v):
        return v                            # unknown input (0) or scalar: every component is the value
    idx = {"x": 0, "y": 1, "z": 2, "w": 3, "r": 0, "g": 1, "b": 2, "a": 3}
    if len(name) == 1:
        return v[idx[name]] if idx.get(name, 99) < len(v) else 0.0
    return tuple(v[idx[c]] if idx.get(c, 99) < len(v) else 0.0 for c in name)


def _index(v, k):
    """component ``k`` of a vector, 0 outside"""
    if not _vec(v):
        return 0.0
    if not _arr(k):
        return v[int(k)] if 0 <= int(k) < len(v) else 0.0
    out = np.zeros(k.shape)
    for i, x in enumerate(v):
        out = np.where(np.trunc(k) == i, x, out)
    return out


# name -> (min args, max args, function(*args, rnd)); rnd() gives a value in [0, 1)
FUNCTIONS = {
    "min": (2, 2, lambda a, b, r: _map2(_min, a, b)),
    "max": (2, 2, lambda a, b, r: _map2(_max, a, b)),
    "clamp": (3, 3, lambda a, lo, hi, r: _map2(_min, _map2(_max, a, lo), hi)),
    "sat": (1, 1, lambda a, r: _map1(_sat, a)),
    "lerp": (3, 3, lambda a, b, f, r: _map2(lambda x, d: x + d, a,
                                            _map2(lambda d, ff: d * ff, _map2(lambda x, y: y - x, a, b), f))),
    "pow": (2, 2, lambda a, b, r: _map2(_pow, a, b)),
    "sqrt": (1, 1, lambda a, r: _map1(_sqrt, a)),
    "sqr": (1, 1, lambda a, r: _map1(lambda x: x * x, a)),
    "sin": (1, 1, lambda a, r: _map1(_sin, a)),
    "cos": (1, 1, lambda a, r: _map1(_cos, a)),
    "tan": (1, 1, lambda a, r: _map1(_f1(math.tan, np.tan), a)),
    "asin": (1, 1, lambda a, r: _map1(lambda x: _f1(math.asin, np.arcsin)(_max(-1.0, _min(1.0, x))), a)),
    "acos": (1, 1, lambda a, r: _map1(lambda x: _f1(math.acos, np.arccos)(_max(-1.0, _min(1.0, x))), a)),
    "atan": (1, 1, lambda a, r: _map1(_f1(math.atan, np.arctan), a)),
    "atan2": (2, 2, lambda y, x, r: _map2(_atan2, y, x)),
    "frac": (1, 1, lambda a, r: _map1(_frac, a)),
    "floor": (1, 1, lambda a, r: _map1(_f1(math.floor, np.floor), a)),
    "abs": (1, 1, lambda a, r: _map1(abs, a)),
    "sign": (1, 1, lambda a, r: _map1(lambda x: where(x > 0, 1.0, -1.0), a)),
    "dot": (2, 2, lambda a, b, r: sum(x * y for x, y in zip(a, b))),
    "cross": (2, 2, lambda a, b, r: _cross(a, b)),
    "len": (1, 1, lambda a, r: _len(a)),
    "normalize": (1, 1, lambda a, r: _normalize(a)),
    "yaw": (1, 2, lambda a, *rest: _atan2(a[0], a[2]) if _vec(a) else 0.0),
    "comp": (2, 2, lambda a, n, r: _index(a, n)),
    "rad2deg": (1, 1, lambda a, r: _map1(_f1(math.degrees, np.degrees), a)),
    "deg2rad": (1, 1, lambda a, r: _map1(_f1(math.radians, np.radians), a)),
    "rand": (2, 2, lambda lo, hi, r: lo + (hi - lo) * r()),
    "rand01": (0, 0, lambda r: r()),
    "smoothstep": (1, 1, lambda a, r: _map1(lambda x: _sat(x) * _sat(x) * (3.0 - 2.0 * _sat(x)), a)),
    "select": (3, 3, lambda c, a, b, r: where(_truth(c), a, b)),
    "cond": (3, 3, lambda c, a, b, r: where(_truth(c), a, b)),
    "mod": (2, 2, lambda a, b, r: _map2(_mod, a, b)),
    "div": (2, 2, lambda a, b, r: _map2(_div, a, b)),
    "not": (1, 1, lambda a, r: 1.0 - _flag(_truth(a))),
    "and": (2, 2, lambda a, b, r: _flag(_truth(a) & _truth(b))),
    "float2": (1, 2, lambda *a: _float_n(2)(*a[:-1])),
    "float3": (1, 3, lambda *a: _float_n(3)(*a[:-1])),
    "float4": (1, 4, lambda *a: _float_n(4)(*a[:-1])),
    "int3": (1, 3, lambda *a: tuple(_trunc(x) for x in _float_n(3)(*a[:-1]))),
    "val_follow": (2, 4, lambda cur, target, *rest: target),
    "angle_follow": (2, 4, lambda cur, target, *rest: target),
    "normalize_angle": (1, 1, lambda a, r: _atan2(_sin(a), _cos(a))),
    # item fx have no events: IsEvent('...') is always true in items (tested: Checkpoint, Waypoint, Trigger, Finish)
    "IsEvent": (1, 1, lambda a, r: 1.0),
}
_RANDOM = {"rand", "rand01"}
_BINARY = {
    "+": lambda a, b: _map2(operator.add, _num(a), _num(b)),
    "-": lambda a, b: _map2(operator.sub, _num(a), _num(b)),
    "*": lambda a, b: _map2(operator.mul, _num(a), _num(b)),
    "/": lambda a, b: _map2(_div, _num(a), _num(b)),
    "%": lambda a, b: _map2(_mod, _num(a), _num(b)),
    "<": _compare(operator.lt),
    "<=": _compare(operator.le),
    ">": _compare(operator.gt),
    ">=": _compare(operator.ge),
    "==": lambda a, b: _flag(_equal(a, b)),
    "!=": lambda a, b: 1.0 - _flag(_equal(a, b)),
    "&&": lambda a, b: _flag(_truth(a) & _truth(b)),
    "||": lambda a, b: _flag(_truth(a) | _truth(b)),
}


# Functions the game knows (SPlugExpr names in Trackmania.exe). Anything else - fmod, cond, floor, ... - crashed the
# game in tests (unknown function / unknown name = crash on map load), so the exporter refuses it.
GAME_FUNCTIONS = {
    "min", "max", "clamp", "sat", "lerp", "pow", "sqrt", "sqr", "sin", "cos", "tan", "asin", "acos", "atan", "atan2",
    "frac", "abs", "sign", "dot", "cross", "len", "normalize", "yaw", "comp", "rad2deg", "deg2rad", "rand", "rand01",
    "smoothstep", "select", "mod", "div", "not", "and", "normalize_angle", "val_follow", "angle_follow",
    "float2", "float3", "float4", "IsEvent",
}
# UISequence values that crash: 'UIInteraction' crashed the editor right after validation (tested, FxEvents2)
CRASHING_SEQUENCES = ("UIInteraction",)
# Inputs that need no InputClassId: Time (ms), LodZMin (camera distance: about 0.38 x (metres - 1)), Period (seconds per
# frame), all tested in items. Other names must be variables of the fx system.
GAME_INPUTS = {"Time", "LodZMin", "Period"}
# Inputs of the Nadeo podium / decoration context (InputClassId 0x2F0DD000 = 789434368)
CONTEXT_INPUTS = {"DecorationColorHSL", "UISequence"}
MAX_STACK = 128        # nesting 128 worked in game, 256 crashed

# Binary operators, loosest first. Tested in game: equal precedence groups RIGHT to left (8-4-2 = 6, 24/4/2 = 12,
# 12/8*4 = 12/(8*4)); && and || bind tighter than comparisons ('2 < 3 && 1 < 2' is false, '2 > 3 || 3 < 2' true).
_LEVELS = (("<", "<=", ">", ">=", "==", "!="), ("&&", "||"), ("+", "-"), ("*", "/", "%"))


def _deep(fn):
    """the parser recurses ~10 frames per nesting level: allow the game's 128 levels (Python default limit 1000)"""
    import sys

    def wrapper(*a, **kw):
        old = sys.getrecursionlimit()
        if old < 4000:
            sys.setrecursionlimit(4000)
        try:
            return fn(*a, **kw)
        finally:
            sys.setrecursionlimit(old)
    return wrapper


class _Parser:
    """recursive descent, game rules (see _LEVELS); every rule returns (fn(env, rnd), dynamic, stack)
    where stack is the evaluation stack depth the expression needs."""

    def __init__(self, text):
        self.toks = _tokens(text)
        self.i = 0
        self.names = set()        # identifiers read (inputs / variables)
        self.functions = set()    # functions called
        self.randoms = 0          # rand calls
        self.problems = []        # syntax the game does not accept (parsed anyway for the preview)

    def peek(self, value=None):
        if self.i >= len(self.toks):
            return None
        t = self.toks[self.i]
        return t if value is None or t[1] == value else None

    def take(self, value=None):
        t = self.peek(value)
        if t is None:
            raise ExprError(f"expected {value!r}" if value else "unexpected end")
        self.i += 1
        return t

    @_deep
    def parse(self):
        r = self.binary(0)
        if self.peek() is not None:
            raise ExprError(f"unexpected {self.peek()[1]!r}")
        return r

    def binary(self, level):
        if level >= len(_LEVELS):
            return self.unary()
        left, dyn, st = self.binary(level + 1)
        t = self.peek()
        if t is not None and t[0] == "op" and t[1] in _LEVELS[level]:
            op = self.take()[1]
            right, d2, st2 = self.binary(level)            # right to left
            return self._bin(op, left, right), dyn or d2, max(st, 1 + st2)
        if t is not None and t[0] == "id" and t[1] in ("and", "or"):
            raise ExprError(f"'{t[1]}' is no operator in the game: use {t[1]}(a, b)" if t[1] == "and"
                            else "'or' is no operator in the game: use (a) || (b)")
        return left, dyn, st

    def _bin(self, op, l, r):
        f = _BINARY[op]
        return lambda e, rnd: f(l(e, rnd), r(e, rnd))

    def unary(self):
        t = self.peek()
        if t is not None and t[1] in ("-", "+", "!") and t[0] == "op":
            self.take()
            fn, dyn, st = self.unary()
            if t[1] == "-":
                return (lambda e, rnd: _map1(operator.neg, _num(fn(e, rnd)))), dyn, st
            if t[1] == "!":
                self.problems.append("'!' does not work in the game (the expression is ignored): use not(a)")
                return (lambda e, rnd: 1.0 - _flag(_truth(fn(e, rnd)))), dyn, st
            return fn, dyn, st
        return self.postfix()

    def postfix(self):
        fn, dyn, st = self.primary()
        while True:
            if self.peek("."):
                self.take(".")
                name = self.take()[1]
                fn = (lambda f, n: lambda e, rnd: _member(f(e, rnd), n))(fn, name)
            elif self.peek("["):
                self.take("[")
                idx, d2, st2 = self.binary(0)
                self.take("]")
                fn = (lambda f, ix: lambda e, rnd: _index(f(e, rnd), ix(e, rnd)))(fn, idx)
                dyn, st = dyn or d2, max(st, 1 + st2)
            else:
                return fn, dyn, st

    def primary(self):
        kind, value = self.take()
        if kind == "num":
            v = float(value.rstrip("fF"))
            return (lambda e, rnd: v), False, 1
        if kind == "str":
            s = value[1:-1]
            return (lambda e, rnd: s), False, 1
        if value == "(":
            r = self.binary(0)
            self.take(")")
            return r
        if kind == "id":
            if self.peek("("):
                return self.call(value)
            if value in ("true", "True"):
                return (lambda e, rnd: 1.0), False, 1
            if value in ("false", "False"):
                return (lambda e, rnd: 0.0), False, 1
            name = value
            self.names.add(name)
            return (lambda e, rnd: e.get(name, 0.0)), True, 1    # Time, variables; unknown inputs = 0
        raise ExprError(f"unexpected {value!r}")

    def call(self, name):
        self.take("(")
        self.functions.add(name)
        args, dyn, st = [], name in _RANDOM, 1
        if not self.peek(")"):
            while True:
                fn, d, s = self.binary(0)
                st = max(st, len(args) + s)
                args.append(fn)
                dyn = dyn or d
                if not self.peek(","):
                    break
                self.take(",")
        self.take(")")
        spec = FUNCTIONS.get(name)
        if spec is None or name not in GAME_FUNCTIONS:
            raise ExprError(f"unknown function {name}()")
        lo, hi, f = spec
        if not lo <= len(args) <= hi:
            raise ExprError(f"{name}() takes {lo}..{hi} arguments, got {len(args)}")
        if name in _RANDOM:
            nth = self.randoms
            self.randoms += 1
            return (lambda e, rnd: f(*[a(e, rnd) for a in args], lambda: rnd(nth))), dyn, st
        return (lambda e, rnd: f(*[a(e, rnd) for a in args], rnd)), dyn, st


class Expr:
    def __init__(self, text: str):
        self.text = text
        p = _Parser(text)
        fn, self.dynamic, self.stack = p.parse()
        self.names, self.functions, self.problems, self.randoms = p.names, p.functions, p.problems, p.randoms
        self._fn = fn
        self.const = not self.dynamic
        self._value = fn({}, lambda n: 0.5) if self.const else None

    def eval(self, env=None, rnd=None):
        if self.const:
            return self._value
        return self._fn(env or {}, rnd or (lambda n: 0.5))


_cache: dict = {}


def compile_expr(text):
    """Expr or None (empty / invalid: the caller uses its default); compiled once per text"""
    if not text or not str(text).strip():
        return None
    text = str(text)
    if text not in _cache:
        try:
            _cache[text] = Expr(text)
        except (ExprError, KeyError, IndexError, ValueError, TypeError, ZeroDivisionError, RecursionError):
            _cache[text] = None
    return _cache[text]


def check_expr(text, variables=(), context=False) -> tuple[list, list]:
    """(errors, warnings) of one expression for the game. errors crash the game (unknown function, unknown name,
    too deep); warnings make the game ignore the expression (syntax it does not accept, '!')."""
    if not text or not str(text).strip():
        return [], []
    text = str(text)
    p = _Parser.__new__(_Parser)
    try:
        p.__init__(text)
        _fn, _dyn, stack = p.parse()
    except RecursionError:
        return [f"'{text[:40]}...' is nested too deep (max {MAX_STACK}: crashes the game)"], []
    except ExprError as e:
        msg = str(e)
        if msg.startswith("unknown function"):
            return [f"{msg} in '{text}' (crashes the game)"], []
        return [], [f"'{text}': {msg} (the game ignores it)"]
    known = set(GAME_INPUTS) | set(variables) | (CONTEXT_INPUTS if context else set())
    errors = [f"unknown name '{n}' in '{text}' (not a variable of this fx: crashes the game)"
              for n in sorted(p.names - known)]
    if stack > MAX_STACK:
        errors.append(f"'{text[:40]}...' is nested {stack} deep (max {MAX_STACK}: crashes the game)")
    for seq in CRASHING_SEQUENCES:
        if f"'{seq}'" in text:
            errors.append(f"'{text}': UISequence '{seq}' crashes the editor (tested)")
    warnings = [f"'{text}': {w}" for w in p.problems]
    if "IsEvent" in p.functions:
        warnings.append(f"'{text}': IsEvent() is always true in items (items get no events, tested)")
    return errors, warnings


def truthy(v):
    """bool, or a bool array for a value per particle"""
    return _truth(v)


def as_type(v, var_type: int):
    """value as a variable of the type keeps it: 0 bool (6 reads back as 1, tested), 1 int"""
    if var_type == 0:
        return _flag(_truth(v))
    if var_type == 1 and not isinstance(v, (tuple, str)):
        return _trunc(v)
    return v
