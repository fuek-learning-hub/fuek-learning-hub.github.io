"""Computed checks for maths lessons: the last line of defence against wrong worked examples.

Every worked example in a maths lesson must carry one LaTeX comment line, written by the writer:

    % CHECK: <expression> == <expected value> | shows: <answer as printed in the example>

- <expression> is evaluated with SymPy in a separate process with a time limit.
- <expected value> is what the example claims. It is compared symbolically, not as text.
- <answer as printed> must appear in the example text, so the printed answer is the checked answer.
- A check that fails, cannot run, times out, or is missing rejects the lesson, and the writer
  receives the computed value as the reason.

Only the names in ALLOWED are available to an expression. Nothing else is run.
"""
import json
import re
import subprocess
import sys

TIMEOUT_S = 20
CHECK_LINE = re.compile(r"^\s*%\s*CHECK:\s*(.+?)\s*$")
EXAMPLE = re.compile(r"\\begin\{example\}(.*?)\\end\{example\}", re.S)
# Names and symbols that a check may never contain.
BANNED = re.compile(r"__|\bimport\b|\bopen\s*\(|\bexec\b|\beval\b|\bcompile\b|\bglobals\b|\blocals\b|[;\\]")

# The runner is a separate Python process that only knows the maths names below.
RUNNER = r'''
import json, sys
import sympy as sp
from sympy import Matrix, Rational, sqrt, pi, E, I, simplify, factor, expand, diff, integrate, solve, Symbol, symbols, Eq, oo, limit, log, exp, sin, cos, tan, factorial, binomial, det

def Lin(A, b):
    """Solve A x = b. Returns the solution as a list, one value per unknown."""
    sol = list(sp.linsolve((Matrix(A), Matrix(b))))
    if not sol:
        return "no solution"
    return list(sol[0])

def same(a, b):
    if isinstance(a, (list, tuple, sp.Tuple)) or (hasattr(a, "__iter__") and not isinstance(a, (str, sp.Basic))):
        a, b = list(a), list(b)
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    try:
        return sp.simplify(sp.sympify(a) - sp.sympify(b)) == 0
    except Exception:
        return str(a) == str(b)

ALLOWED = dict(sp=sp, Matrix=Matrix, Rational=Rational, det=det, sqrt=sqrt, pi=pi, E=E, I=I,
               simplify=simplify, factor=factor, expand=expand, diff=diff, integrate=integrate,
               solve=solve, Symbol=Symbol, symbols=symbols, Eq=Eq, oo=oo, limit=limit, log=log,
               exp=exp, sin=sin, cos=cos, tan=tan, factorial=factorial, binomial=binomial, Lin=Lin,
               x=Symbol('x'), y=Symbol('y'), z=Symbol('z'), t=Symbol('t'), n=Symbol('n'), a=Symbol('a'), b=Symbol('b'), k=Symbol('k'))

out = []
for item in json.loads(sys.stdin.read()):
    rec = {"expr": item, "ok": False, "got": "", "expected": "", "error": ""}
    try:
        lhs, rhs = item.rsplit("==", 1)
        got = eval(lhs.strip(), {"__builtins__": {}}, dict(ALLOWED))
        want = eval(rhs.strip(), {"__builtins__": {}}, dict(ALLOWED))
        rec["got"] = str(got)
        rec["expected"] = str(want)
        rec["ok"] = bool(same(got, want))
    except Exception as e:
        rec["error"] = type(e).__name__ + ": " + str(e)[:160]
    out.append(rec)
print(json.dumps(out))
'''


def _squash(s):
    """Removes spaces and dollar signs, so '(5/3, 2/3, -1)' matches '( 5/3,2/3,-1 )'."""
    return re.sub(r"[\s$]", "", s)


def find_checks(body):
    """Returns (checks, reasons). Each check is (example_number, expression, shown_answer, example_text)."""
    reasons, checks = [], []
    examples = EXAMPLE.findall(body)
    for n, ex in enumerate(examples, 1):
        lines = [CHECK_LINE.match(l).group(1) for l in ex.split("\n") if CHECK_LINE.match(l)]
        if not lines:
            reasons.append("worked example %d has no CHECK line (a LaTeX comment that begins with the word CHECK). "
                           "Add one that verifies its main result." % n)
        for line in lines:
            if "| shows:" not in line:
                reasons.append("the CHECK line in example %d has no '| shows:' part. Write the answer the example "
                               "prints after it." % n)
                continue
            expr, shown = [p.strip() for p in line.split("| shows:", 1)]
            if "==" not in expr:
                reasons.append("the CHECK line in example %d has no '==' between the expression and the expected value."
                               % n)
                continue
            if BANNED.search(expr):
                reasons.append("the CHECK line in example %d uses a name or symbol that is not allowed." % n)
                continue
            printed = "\n".join(l for l in ex.split("\n") if not CHECK_LINE.match(l))
            checks.append((n, expr, shown, printed))
    return checks, reasons


def run_checks(exprs):
    """Runs the expressions in a separate process. Returns one result dict per expression."""
    def failed(msg):
        return [{"expr": e, "ok": False, "got": "", "expected": "", "error": msg} for e in exprs]
    try:
        p = subprocess.run([sys.executable, "-c", RUNNER], input=json.dumps(exprs), capture_output=True,
                           encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return failed("timed out after %d seconds" % TIMEOUT_S)
    if p.returncode != 0 or not p.stdout.strip():
        last = (p.stderr or "no output").strip().splitlines()
        return failed("runner failed: " + (last[-1][:160] if last else "no output"))
    return json.loads(p.stdout.strip().splitlines()[-1])


def verify(body):
    """Returns a list of reasons. An empty list means every computed check passes.
    Used for maths lessons only."""
    checks, reasons = find_checks(body)
    if not checks:
        if not reasons and EXAMPLE.search(body):
            reasons.append("the worked examples have no computed checks. Add CHECK comment lines.")
        return reasons
    results = run_checks([c[1] for c in checks])
    for (n, expr, shown, ex), res in zip(checks, results):
        if res["error"]:
            reasons.append("the CHECK in example %d could not run (%s). Rewrite it so it runs: %s"
                           % (n, res["error"], expr))
            continue
        if not res["ok"]:
            reasons.append("CHECK failed in example %d: %s gives %s, but the example says %s. "
                           "Recompute the example by hand and correct both the working and the answer."
                           % (n, expr.split("==")[0].strip(), res["got"], res["expected"]))
            continue
        text = _squash(ex)
        parts = [_squash(p).strip("()[]") for p in re.split(r"[,;]| and ", shown) if p.strip()]
        missing = [p for p in parts if p and p not in text]
        if missing:
            reasons.append("in example %d the checked answer '%s' is not printed in the example text (missing: %s). "
                           "Print the checked answer exactly." % (n, shown, ", ".join(missing)))
    return reasons


if __name__ == "__main__":
    text = open(sys.argv[1], encoding="utf-8").read()
    problems = verify(text)
    print("VERIFIED" if not problems else "REJECTED")
    for p in problems:
        print(" -", p)
    sys.exit(1 if problems else 0)
