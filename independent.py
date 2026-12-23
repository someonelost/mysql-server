"""Independent expected rows for unambiguous binary comparisons, with a strict leading range."""

import collections
import csv
import json
import random

from diff import BASE, BIN, COLS, OUT, ThreadPoolExecutor, db, digest, lit, run


def gen(i):
    r = random.Random(9749000 + i)
    col = COLS[i % 3]
    p = [1, 2, 3, 5, 16, 32, 64, 130][i // 3]
    typ = "VARBINARY(620)" if col == "binary" else "VARCHAR(620) COLLATE " + col

    # PAD SPACE applies to utf8mb4_bin only. Compare complete values, never prefixes.
    def norm(x):
        if x is None:
            return None
        if col == "utf8mb4_bin":
            return x.rstrip(" ")
        return x.encode() if col == "binary" else x

    vals = [
        "",
        " ",
        "  ",
        "\0",
        "a",
        "a ",
        "a   ",
        "a\0",
        "A",
        "é",
        "é",
        "ß",
        "ss",
        "0",
        "0 ",
        "中",
        "中文",
        "中文甲",
        "中文乙",
        "🌅",
        "❄️",
        "\n",
        "'",
        "\\",
    ]
    for ch in ["x", "中", "🙂", "\0", " "]:
        for suffix in ["", "a", "b", " ", "  ", "\0"]:
            vals.append(ch * p + suffix)
    for _ in range(27):
        head = "".join(
            r.choices("aA   0D中甲乙éß🙂\0", k=r.choice([1, 3, p - 1, p, p + 1]))
        )
        vals.extend([head, head + " ", head + "x"])
    r.shuffle(vals)
    rows = [
        (j, r.randint(1, 25), s, r.randrange(12))
        for j, s in enumerate(vals + [None] * 5, 1)
    ]
    data = ",".join(f"({j},{n},{lit(s)},{v})" for j, n, s, v in rows)
    setup = f"DROP TABLE IF EXISTS t; CREATE TABLE t(id INT PRIMARY KEY,n INT,s {typ},v INT, KEY k(n,s({p}))) ENGINE=InnoDB; INSERT INTO t VALUES {data};\n"
    queries = []
    exp = []
    for k in range(512):
        a = vals[k % len(vals)]
        b = r.choice(vals)
        x, y = norm(a), norm(b)
        q = r.randrange(16) if k % 5 else 0
        w = r.randrange(12)
        pred = [
            f"s={lit(a)}",
            f"{lit(a)}=s",
            f"s={lit(a)} AND v<={w}",
            f"s={lit(a)} OR s={lit(b)}",
            f"(s={lit(a)} AND v<={w}) OR (s={lit(b)} AND v>{w})",
        ][k % 5]
        queries.append(
            f"SELECT GROUP_CONCAT(CONCAT(id,':',v) ORDER BY id) FROM t @H@ WHERE n>{q} AND ({pred});"
        )

        def match(s, v, x=x, y=y, w=w, k=k):
            u = norm(s)
            return [
                u == x,
                u == x,
                u == x and v <= w,
                u == x or u == y,
                (u == x and v <= w) or (u == y and v > w),
            ][k % 5]

        exp.append(
            (
                ",".join(f"{j}:{v}" for j, n, s, v in rows if n > q and match(s, v))
                or "NULL"
            ).encode()
        )
    return setup, queries, exp, col, p


def main():
    OUT.mkdir(exist_ok=True)
    hist = collections.Counter()
    with (
        db(BASE) as orig,
        db(BIN / "mysqld") as pr,
        ThreadPoolExecutor(2) as pool,
        (OUT / "independent.csv").open("w") as f,
    ):
        w = csv.writer(f)
        w.writerow(
            [
                "seed",
                "collation",
                "prefix",
                "checks",
                "prefix_plans",
                "nonempty_active",
                "mismatch",
                "python",
                "original",
                "scan",
                "patch",
                "off",
            ]
        )
        for i in range(24):
            setup, qs, expect, col, p = gen(i)
            fut = pool.submit(run, orig, setup, qs, False, "mrr=off")
            c, d, plans, _delta = run(pr, setup, qs, True, "mrr=off")
            a, b, _, _ = fut.result()
            totals = collections.Counter()
            for j, (x, y, z, k, t, plan) in enumerate(
                zip(expect, a, b, c, d, plans, strict=True)
            ):
                totals["checks"] += 1
                if b"left(" in plan.lower() and b"index condition:" in plan.lower():
                    totals["active"] += 1
                    if x != b"NULL":
                        totals["nonempty_active"] += 1
                if len({x, y, z, k, t}) != 1:
                    if totals["diff"] < 2:
                        print("diff", i, j, repr(qs[j]), x, y, z, k, t, flush=True)
                    totals["diff"] += 1
            hist.update(totals)
            w.writerow(
                [
                    9749000 + i,
                    col,
                    p,
                    512,
                    totals["active"],
                    totals["nonempty_active"],
                    totals["diff"],
                    *[digest(b"\n".join(vals)) for vals in [expect, a, b, c, d]],
                ]
            )
            f.flush()
            if i % 3 == 2:
                print(i + 1, dict(hist), flush=True)
    (OUT / "independent.json").write_text(
        json.dumps(dict(hist, diff=hist["diff"]), indent=2)
    )
    assert hist["diff"] == 0


if __name__ == "__main__":
    main()
