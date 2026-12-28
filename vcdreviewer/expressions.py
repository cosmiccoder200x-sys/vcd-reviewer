"""Small assertion grammar over unsigned, MSB-first strings of 0/1/x/z."""

from collections import deque
import re
from operator import ge, gt, le, lt

TOKEN = re.compile(
    r"\d+'[bBhHdD][0-9a-fA-FxXzZ_]+|0[xX][0-9a-fA-F_]+|\d+|"
    r"[a-zA-Z_$][\w$]*(?:\.[a-zA-Z_$][\w$]*)*|"
    r"\|->|\|=>|##|===|!==|==|!=|<=|>=|&&|\|\||[!&|^<>()\[\]:,]"
)
PRECEDENCE = {
    "||": 1, "&&": 2, "|": 3, "^": 4, "&": 5,
    "==": 6, "!=": 6, "===": 6, "!==": 6,
    "<": 7, "<=": 7, ">": 7, ">=": 7,
}
RELATION = {"<": lt, "<=": le, ">": gt, ">=": ge}
MAX_CYCLES = 65536


def unknown(bits):
    return "x" in bits or "z" in bits


def truth(bits):
    if "1" in bits:
        return "1"
    return "x" if unknown(bits) else "0"


def bit_op(op, a, b):
    if op == "&" and "0" in (a, b):
        return "0"
    if op == "|" and "1" in (a, b):
        return "1"
    if a not in "01" or b not in "01":
        return "x"
    return str(int(a != b)) if op == "^" else a


def binary(op, a, b):
    if op in ("&&", "||"):
        return bit_op(op[0], truth(a), truth(b))
    width = max(len(a), len(b))
    a, b = a.zfill(width), b.zfill(width)
    if op in ("&", "|", "^"):
        return "".join(bit_op(op, x, y) for x, y in zip(a, b))
    if op not in ("===", "!==") and (unknown(a) or unknown(b)):
        return "x"
    if op in RELATION:
        return str(int(RELATION[op](a, b)))
    equal = a == b
    return str(int(equal if op in ("==", "===") else not equal))


def literal(text):
    text = text.lower().replace("_", "")
    if "'" not in text:
        return format(int(text, 16 if text.startswith("0x") else 10), "b")
    size, body = text.split("'")
    width = int(size)
    if not 1 <= width <= 1_000_000:
        raise ValueError
    base, digits = body[0], body[1:]
    if not digits:
        raise ValueError
    if base == "b" and set(digits) <= set("01xz"):
        bits = digits
    elif base == "h":
        bits = "".join(d * 4 if d in "xz" else format(int(d, 16), "04b")
                       for d in digits)
    elif base == "d":
        bits = format(int(digits), "b")
    else:
        raise ValueError
    return bits[-width:].rjust(width, bits[0] if bits[0] in "xz" else "0")


def vector_helper(name, value):
    if name == "$isunknown":
        return str(int(unknown(value)))
    if unknown(value):
        return "x"
    ones = value.count("1")
    return str(int(ones == 1 or (name == "$onehot0" and ones == 0)))


class Expression:
    """Compile once. Signal readers are resolved at the end of the VCD header."""

    def __init__(self, text, resolve):
        self.resolve = resolve
        self.depth = 0
        self.tokens = []
        pos = 0
        while pos < len(text):
            if text[pos].isspace():
                pos += 1
                continue
            match = TOKEN.match(text, pos)
            if not match:
                raise ValueError(f"unexpected character at column {pos + 1}")
            self.tokens.append((match[0], pos + 1))
            if len(self.tokens) > 256:
                raise ValueError("expression exceeds 256 tokens")
            pos = match.end()
        self.tokens.append(("", pos + 1))
        self.index = 0
        self.accept("always")
        self.antecedent = None
        self.lower = self.upper = 0
        expr = self.parse()
        if self.peek() in ("|->", "|=>"):
            self.antecedent = expr
            offset = int(self.take() == "|=>")
            low = high = 0
            if self.accept("##"):
                if self.accept("["):
                    low = self.number()
                    self.expect(":")
                    high = self.number()
                    self.expect("]")
                else:
                    low = high = self.number()
                if low > high:
                    self.error("reversed cycle range")
            self.lower, self.upper = low + offset, high + offset
            expr = self.parse()
        if self.peek():
            self.error(f"unexpected token {self.peek()!r}")
        self.consequent = expr
        self.history = deque(maxlen=self.depth)

    def error(self, message):
        raise ValueError(f"{message} at column {self.tokens[self.index][1]}")

    def peek(self):
        return self.tokens[self.index][0]

    def take(self):
        token = self.peek()
        if not token:
            self.error("unexpected end of expression")
        self.index += 1
        return token

    def accept(self, token):
        if self.peek() != token:
            return False
        self.take()
        return True

    def expect(self, token):
        if not self.accept(token):
            self.error(f"expected {token!r}")

    def number(self, limit=MAX_CYCLES):
        token = self.peek()
        if not token.isdecimal() or len(token) > 18 or int(token) > limit:
            self.error(f"expected integer from 0 to {limit}")
        return int(self.take())

    def parse(self, minimum=1):
        left = self.atom()
        while PRECEDENCE.get(self.peek(), 0) >= minimum:
            op = self.take()
            right = self.parse(PRECEDENCE[op] + 1)
            left = lambda s, a=left, b=right, op=op: binary(op, a(s), b(s))
        return left

    def atom(self):
        if self.accept("!"):
            operand = self.atom()
            return lambda s: {"0": "1", "1": "0", "x": "x"}[truth(operand(s))]
        if self.accept("("):
            expr = self.parse()
            self.expect(")")
            return expr
        token = self.peek()
        if token and token[0].isdigit():
            try:
                bits = literal(token)
            except ValueError:
                self.error("invalid literal")
            self.take()
            return lambda s: bits
        if token.startswith("$"):
            return self.helper()
        return self.signal()

    def signal(self):
        name = self.peek()
        if not name or not (name[0].isalpha() or name[0] == "_"):
            self.error("expected signal or literal")
        indices = self.resolve(name)
        self.take()
        if not self.accept("["):
            return lambda s: s[name]
        left = self.number(10**18 - 1)
        right = self.number(10**18 - 1) if self.accept(":") else left
        if left not in indices or right not in indices:
            self.error(f"index outside {name}")
        self.expect("]")
        a, b = indices.index(left), indices.index(right)
        if a <= b:
            return lambda s: s[name][a:b + 1]
        return lambda s: s[name][b:a + 1][::-1]

    def helper(self):
        name = self.take()
        self.expect("(")
        if name in ("$onehot", "$onehot0", "$isunknown"):
            expr = self.parse()
            self.expect(")")
            return lambda s: vector_helper(name, expr(s))
        if name not in ("$rose", "$fell", "$past", "$stable"):
            self.error(f"unknown helper {name}")
        read = self.signal()
        depth = self.number() if name == "$past" and self.accept(",") else 1
        if not depth:
            self.error("$past depth must be positive")
        self.expect(")")
        self.depth = max(self.depth, depth)

        def evaluate(sample):
            value = read(sample)
            if len(self.history) < depth:
                return "x" * len(value) if name == "$past" else "0"
            old = read(self.history[-depth])
            if name == "$past":
                return old
            if name == "$stable":
                return str(int(old == value))
            edge = "01" if name == "$rose" else "10"
            return str(int(old[-1] + value[-1] == edge))

        return evaluate
