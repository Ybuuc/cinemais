"""Код метрикалары: LOC, функция өлшемі, McCabe, когнитивтік күрделілік (жуықтап), дубликаттар."""
import ast, sys, json, re, hashlib
from pathlib import Path
from collections import defaultdict

def cyclomatic(fn):
    c = 1
    for n in ast.walk(fn):
        if n is not fn and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            pass
        if isinstance(n, (ast.If, ast.For, ast.While, ast.IfExp, ast.ExceptHandler, ast.With, ast.Assert, ast.comprehension)):
            c += 1 if not isinstance(n, ast.With) else 0
        elif isinstance(n, ast.BoolOp):
            c += len(n.values) - 1
    return c

def cognitive(fn):
    total = 0
    def visit(node, depth):
        nonlocal total
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.If, ast.For, ast.While, ast.ExceptHandler)):
                total += 1 + depth
                visit(ch, depth + 1)
            elif isinstance(ch, ast.BoolOp):
                total += 1
                visit(ch, depth)
            elif isinstance(ch, ast.IfExp):
                total += 1 + depth
                visit(ch, depth + 1)
            elif isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                visit(ch, depth + 1)
            else:
                visit(ch, depth)
    visit(fn, 0)
    return total

def func_metrics(path):
    src = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    out = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            # өз денесінің ішіндегі кірістірілген функцияларды McCabe-ке қоспаймыз
            def own_nodes(f):
                stack = list(ast.iter_child_nodes(f))
                while stack:
                    x = stack.pop()
                    yield x
                    if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                        continue
                    stack.extend(ast.iter_child_nodes(x))
            c = 1
            for x in own_nodes(n):
                if isinstance(x, (ast.If, ast.For, ast.While, ast.IfExp, ast.ExceptHandler, ast.Assert, ast.comprehension)):
                    c += 1
                elif isinstance(x, ast.BoolOp):
                    c += len(x.values) - 1
            out.append({"file": str(path), "name": n.name, "line": n.lineno,
                        "length": n.end_lineno - n.lineno + 1, "cc": c,
                        "args": len(n.args.args), "nested_def": any(isinstance(x,(ast.FunctionDef,)) for x in ast.walk(n) if x is not n)})
    return out

def loc(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    blank = sum(1 for l in lines if not l.strip())
    comment = sum(1 for l in lines if l.strip().startswith("#"))
    return {"total": len(lines), "blank": blank, "comment": comment, "code": len(lines) - blank - comment}

def duplicates(paths, min_lines=4):
    norm = {}
    for p in paths:
        ls = []
        for i, l in enumerate(Path(p).read_text(encoding="utf-8").splitlines(), 1):
            s = re.sub(r"\s+", " ", l.strip())
            if s and not s.startswith("#") and s not in (")", "(", "],", "]", "},", "}"):
                ls.append((i, s))
        norm[p] = ls
    seen = defaultdict(list)
    for p, ls in norm.items():
        for k in range(len(ls) - min_lines + 1):
            win = tuple(s for _, s in ls[k:k + min_lines])
            seen[win].append((p, ls[k][0], ls[k + min_lines - 1][0]))
    groups = [v for v in seen.values() if len(v) > 1]
    # біріктіру: қабаттасатын үзінділерді жою
    merged, used = [], set()
    for g in sorted(groups, key=lambda g: (g[0][0], g[0][1])):
        key = tuple((p, a) for p, a, _ in g)
        if any((p, a) in used for p, a, _ in g):
            continue
        for p, a, b in g:
            for x in range(a, b + 1):
                used.add((p, x))
        merged.append(g)
    dup_lines = sum(1 for _ in used)
    return merged, dup_lines

if __name__ == "__main__":
    files = sys.argv[1:]
    res = {"loc": {f: loc(f) for f in files}, "functions": [m for f in files for m in func_metrics(f)]}
    dups, dl = duplicates(files)
    res["duplicates"] = [[{"file": p, "from": a, "to": b} for p, a, b in g] for g in dups]
    res["duplicated_lines"] = dl
    json.dump(res, sys.stdout, ensure_ascii=False, indent=1)
