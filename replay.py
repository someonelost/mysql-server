"""Replay the original queries and reduced cases, varying the access path and ICP independently."""

import json

from diff import BASE, BIN, OUT, PRE, Path, ThreadPoolExecutor, db, lit

OUT.mkdir(exist_ok=True)
cases = []
for name, coll, p, s, v in [
    ("nul", "utf8mb4_0900_ai_ci", 8, "\0" * 9 + " ", "\0" * 7 + " "),
    ("eszett", "utf8mb4_unicode_ci", 1, "ß", "ss"),
]:
    ddl = f"DROP TABLE IF EXISTS t; CREATE TABLE t(id INT PRIMARY KEY,n INT,s VARCHAR(32) COLLATE {coll}, KEY k(n,s({p}))) ENGINE=InnoDB; INSERT INTO t VALUES (1,1,{lit(s)}),(2,2,'bb'),(3,3,'cc');"
    for kind, cond in [("eq", "n=1"), ("range", "n>0")]:
        q = f"SELECT GROUP_CONCAT(id ORDER BY id) FROM t FORCE INDEX(k) WHERE {cond} AND s={lit(v)};"
        cases.append((name + "-" + kind, PRE + ddl, q))
for f in sorted(Path("run").glob("diff-*.sql")):
    lines = f.read_text().splitlines()
    cases.append((f.stem, "\n".join(lines[:-2]), lines[-2]))


def replay(exe, tag):
    results = {}
    with db(exe) as conn:
        for name, setup, q in cases:
            script = setup + "\n"
            keys = []
            for mode in ["on", "off"]:
                script += (
                    "SET optimizer_switch='index_condition_pushdown=" + mode + "';\n"
                )
                for hint in ["FORCE", "IGNORE"]:
                    stmt = q.replace("FORCE INDEX(k)", hint + " INDEX(k)")
                    script += "EXPLAIN FORMAT=TREE " + stmt + "\n" + stmt + "\n"
                    keys.append(mode + "-" + hint)
            if tag == "baseline":
                (OUT / (name + ".sql")).write_text(script)
            raw = conn(script)
            assert len(raw) == 8
            results[name] = {
                key: {
                    "result": raw[2 * i + 1].decode(),
                    "plan": raw[2 * i].decode(errors="replace"),
                }
                for i, key in enumerate(keys)
            }
            print(tag, name, [a["result"] for a in results[name].values()], flush=True)
    (OUT / (tag + ".json")).write_text(
        json.dumps(results, indent=2, ensure_ascii=False)
    )
    return results


with ThreadPoolExecutor(2) as pool:
    a, b = pool.map(lambda z: replay(*z), [(BASE, "baseline"), (BIN / "mysqld", "pr")])
assert all(
    a[name][key]["result"] == b[name][key]["result"] for name in a for key in a[name]
)
