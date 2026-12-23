"""Follow-up differential checks for PR #974. Run from the same directory as diff.py."""

import collections
import csv
import json
import random
import time

from diff import BASE, BIN, COLS, OUT, PRE, ThreadPoolExecutor, db, digest, lit


def dataset(i):
    rng = random.Random(9748000 + i)
    col = COLS[i % 4]
    p = [1, 2, 5, 17, 64, 130][i // 4 % 6]
    typ = "VARBINARY(600)" if col == "binary" else "VARCHAR(600) COLLATE " + col
    variants = [
        "",
        "abc",
        "abcd",
        "abcx",
        "abc ",
        "ABC",
        "ß",
        "ss",
        "ſ",
        "x\0y",
        "\0",
        "ss3",
        "ß3",
        " ",
        "  ",
        "中文",
        "👩‍💻",
        "🚀",
        "☃",
        "é",
        "é",
        "a",
        "a ",
        "a  ",
        "abcde",
        "\\",
        "'",
        "a'\\b",
        "𠀀",
        "e ́",
    ]
    for ch in ["a", "汉", "🙂", " "]:
        variants.extend([ch * p + x for x in ["", "a", "b", " ", "\0"]])
    variants += [
        "".join(rng.choices("aA 3汉é😀\0", k=rng.randint(1, 30))) for _ in range(28)
    ]
    values = variants + variants[:10] + [None] * 7
    rng.shuffle(values)
    pk = ["", " ,PRIMARY KEY(id)", " ,PRIMARY KEY(id,grp)"][(i // 4) % 3]
    data = ",".join(
        f"({j},{rng.randrange(8)},{lit(s)},{rng.randrange(1, 8)})"
        for j, s in enumerate(values, 1)
    )
    ddl = f"""DROP TABLE IF EXISTS t;
CREATE TABLE t (id INT NOT NULL, grp INT NOT NULL, s {typ}, v INT {pk}, KEY k(grp,s({p}))) ENGINE=InnoDB;
INSERT INTO t VALUES {data};
"""
    items = []
    agg = "GROUP_CONCAT(CONCAT(t.id,':',t.v) ORDER BY t.id)"
    agg2 = "GROUP_CONCAT(CONCAT(u.id,':',IFNULL(t.id,0),':',IFNULL(t.v,0)) ORDER BY u.id,t.id)"
    for j in range(32):
        a, b, c = [lit(x) for x in rng.sample(variants, 3)]
        q = rng.choice(
            [
                f"t.s={a}",
                f"t.s={a} OR t.s={b}",
                f"({a}=t.s AND t.v>1) OR ({b}=t.s AND t.v<6)",
                f"t.s={a} OR (t.s={c} AND t.v>1)",
            ]
        )
        items.extend(
            [
                (
                    "inner_join",
                    f"SELECT {agg2} FROM u STRAIGHT_JOIN t @H@ ON t.grp=u.g WHERE ({q}) AND t.v<>u.g;",
                ),
                (
                    "left_join",
                    f"SELECT {agg2} FROM u LEFT JOIN t @H@ ON t.grp=u.g AND ({q});",
                ),
                (
                    "exists",
                    f"SELECT GROUP_CONCAT(u.id ORDER BY u.id) FROM u WHERE EXISTS (SELECT 1 FROM t @H@ WHERE t.grp=u.g AND ({q}));",
                ),
                (
                    "limit",
                    f"SELECT GROUP_CONCAT(CONCAT(id,':',v) ORDER BY id) FROM (SELECT t.id,t.v FROM t @H@ WHERE grp>0 AND ({q}) ORDER BY grp DESC,id LIMIT 3) d;",
                ),
                (
                    "natural",
                    f"SELECT {agg} FROM t WHERE grp={rng.randrange(8)} AND ({q});",
                ),
                ("txn", f"SELECT {agg} FROM t @H@ WHERE grp>=1 AND ({q});"),
            ]
        )
    params = [lit(x) for x in rng.sample(values, 24)]
    return ddl, items, params, len(values)


def once(conn, ddl, items, params, pr):
    # Each pass sees the same uncommitted updates and rolls them back.
    conn(PRE + ddl)
    metrics = collections.Counter()
    result = []
    for passno in range(2):
        hint = "IGNORE INDEX(k)" if not pr and passno else "FORCE INDEX(k)"
        ctrl = (
            "SET optimizer_switch='index_condition_pushdown="
            + ("off" if passno else "on")
            + "';\n"
        )
        header = (
            PRE
            + ctrl
            + "START TRANSACTION; UPDATE t SET s=CASE WHEN id%2=0 THEN 'abc' ELSE '中文' END,v=8 WHERE id%7=0; DELETE FROM t WHERE id%19=0;\n"
        )
        q = [s.replace("@H@", hint) for _, s in items]
        ps1 = f"SELECT GROUP_CONCAT(CONCAT(t.id,':',t.v) ORDER BY t.id) FROM t {hint} WHERE grp>0 AND t.s=?"
        ps2 = f"SELECT GROUP_CONCAT(CONCAT(t.id,':',t.v) ORDER BY t.id) FROM t {hint} WHERE grp>? AND (t.s='abc' OR t.s='中文')"
        ps = "PREPARE a FROM " + lit(ps1) + "; PREPARE b FROM " + lit(ps2) + ";\n"
        for j, a in enumerate(params):
            ps += f"SET @a={a}, @b={j % 8}; EXECUTE a USING @a; EXECUTE b USING @b;\n"
        ps += "DEALLOCATE PREPARE a; DEALLOCATE PREPARE b;\n"
        explain = (
            "\n".join("EXPLAIN FORMAT=TREE " + s for s in q)
            if pr and not passno
            else ""
        )
        sql = header + "\n".join(q) + "\n" + ps + explain + "\nROLLBACK;"
        out = conn(sql)
        n = len(q) + len(params) * 2
        assert len(out) == n + (len(q) if explain else 0), len(out)
        if explain:
            for (cat, s), plan in zip(items, out[n:], strict=True):
                if b"left(" in plan.lower() and b"index condition:" in plan.lower():
                    metrics[cat] += 1
        result.append(out[:n])
    return result, metrics


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    start = time.monotonic()
    hist = collections.defaultdict(collections.Counter)
    plans = collections.Counter()
    with (
        db(BASE) as orig,
        db(BIN / "mysqld") as pr,
        ThreadPoolExecutor(2) as pool,
        (OUT / "transactions.csv").open("w") as f,
    ):
        w = csv.writer(f)
        w.writerow(
            [
                "seed",
                "rows",
                "checks",
                "prefix_plans_no_PS",
                "mismatch",
                "original",
                "original_off",
                "pr",
                "pr_off",
            ]
        )
        for conn in [orig, pr]:
            conn(
                PRE
                + "CREATE TABLE u(id INT PRIMARY KEY,g INT); INSERT INTO u VALUES (1,0),(2,2),(3,5),(4,7),(5,3),(6,2),(7,9),(8,NULL);"
            )
        for i in range(24):
            ddl, items, params, rows = dataset(i)
            fut = pool.submit(once, orig, ddl, items, params, False)
            (c, d), active = once(pr, ddl, items, params, True)
            (a, b), _ = fut.result()
            plans.update(active)
            tags = [k for k, q in items] + ["prepared_s", "prepared_grp"] * len(params)
            fail = 0
            for j, (tag, x, y, z, t) in enumerate(zip(tags, a, b, c, d, strict=True)):
                hist[tag]["queries"] += 1
                hist[tag]["nonempty"] += int(z != b"NULL")
                if len({x, y, z, t}) > 1:
                    hist[tag]["diff"] += 1
                    fail += 1
                    if fail <= 2:
                        print(
                            "DIFF",
                            i,
                            j,
                            tag,
                            x[:100],
                            y[:100],
                            z[:100],
                            t[:100],
                            flush=True,
                        )
            w.writerow(
                [
                    9748000 + i,
                    rows,
                    len(tags),
                    sum(active.values()),
                    fail,
                    *[digest(b"\n".join(z)) for z in (a, b, c, d)],
                ]
            )
            f.flush()
            if i % 4 == 3:
                print(
                    "progress",
                    i + 1,
                    "plans",
                    plans,
                    "diff",
                    sum(k["diff"] for k in hist.values()),
                    flush=True,
                )
    summary = {
        "total": sum(v["queries"] for v in hist.values()),
        "diff": sum(v["diff"] for v in hist.values()),
        "by_type": hist,
        "active_explain": plans,
        "elapsed_sec": round(time.monotonic() - start, 2),
    }
    print(summary)
    (OUT / "transactions.json").write_text(json.dumps(summary, indent=2))
    assert summary["diff"] == 0


if __name__ == "__main__":
    main()
