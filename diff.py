"""Standalone differential suite for mysql/mysql-server #974. Python 3.12+, Linux."""

import collections
import contextlib
import csv
import hashlib
import json
import os
import pathlib
import random
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

Path = pathlib.Path
B = Path(os.environ.get("MYSQL_BUILD", "build")).resolve()
BIN = B / "runtime_output_directory"
BASE = Path(os.environ.get("MYSQL_BASELINE", BIN / "mysqld.original")).resolve()
OUT = Path(os.environ.get("OUT", "run"))
if not __debug__:
    raise RuntimeError("Run without -O so result assertions remain enabled")
lib_path = str(B / "library_output_directory")
if os.environ.get("LD_LIBRARY_PATH"):
    lib_path += ":" + os.environ["LD_LIBRARY_PATH"]
os.environ["LD_LIBRARY_PATH"] = lib_path


def digest(x):
    return hashlib.sha256(x).hexdigest()


@contextlib.contextmanager
def db(exe):
    """Use a private data directory and socket for every server. No pre-existing database is touched."""
    if BASE.samefile(BIN / "mysqld"):
        raise ValueError("Provide distinct baseline and patched server binaries")
    with tempfile.TemporaryDirectory(prefix="icptest-") as wd:
        d = Path(wd)
        args = [
            str(exe),
            "--no-defaults",
            f"--basedir={B}",
            f"--datadir={d}/data",
            f"--plugin-dir={B}/plugin_output_directory",
            f"--socket={d}/s",
            "--skip-networking",
            "--mysqlx=OFF",
            "--secure-file-priv=NULL",
            "--innodb-buffer-pool-size=128M",
            f"--log-error={d}/err.log",
            f"--pid-file={d}/pid",
            "--skip-log-bin",
            "--innodb-flush-log-at-trx-commit=2",
        ]
        con = ["--no-defaults", "-uroot", f"-S{d}/s"]

        def sql(s):
            p = subprocess.run(
                [
                    BIN / "mysql",
                    *con,
                    "-BN",
                    "--binary-mode",
                    "--default-character-set=utf8mb4",
                ],
                check=False,
                input=s.encode(),
                capture_output=True,
            )
            if p.returncode:
                (OUT / "failed_input.sql").write_text(s)
                raise RuntimeError(p.stderr.decode(errors="replace")[-1200:])
            return p.stdout.splitlines()

        try:
            subprocess.run(args + ["--initialize-insecure"], check=True)
            subprocess.run(args + ["--daemonize"], check=True)
            try:
                print(
                    exe,
                    sql(
                        "SELECT VERSION(); CREATE DATABASE c; SET GLOBAL innodb_monitor_enable='module_icp';"
                    ),
                    flush=True,
                )
                yield sql
            finally:
                subprocess.run([BIN / "mysqladmin", *con, "shutdown"], check=True)
        finally:
            if (d / "err.log").exists():
                (
                    OUT / (("baseline" if exe == BASE else "patched") + ".log")
                ).write_bytes((d / "err.log").read_bytes())


def lit(s):
    if s is None:
        return "NULL"
    if isinstance(s, bytes):
        return "X'" + s.hex() + "'"
    return (
        "'"
        + s.replace("\\", "\\\\")
        .replace("'", "''")
        .replace("\0", "\\0")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
        + "'"
    )


COLS = [
    "binary",
    "utf8mb4_bin",
    "utf8mb4_0900_bin",
    "utf8mb4_0900_ai_ci",
    "utf8mb4_unicode_ci",
]
SIZES = [1, 2, 3, 5, 8, 16, 31, 63]


def make(seed, col, p, layout, qcount):
    """Generate one table and deterministic predicates. Keep the RNG call order stable."""
    rng = random.Random(seed)
    typ = "VARBINARY(300)" if col == "binary" else "VARCHAR(300) COLLATE " + col
    pool = [
        "",
        " ",
        "  ",
        "a",
        "a ",
        "a  ",
        "a   b",
        "A",
        "Á",
        "á",
        "é",
        "é",
        "é ",
        "ß",
        "ss",
        "ssa",
        "ßa",
        "İ",
        "i",
        "I",
        "ı",
        "中文",
        "中文甲",
        "中文乙",
        "𠀀",
        "🙂",
        "🙂a",
        "🙂b",
        "👩‍💻",
        "0",
        "01",
        "1",
        "1 ",
        "'",
        "\\",
        "%",
        "_",
        "a\0b",
        "\0",
        "\0 ",
        "a\nb",
        "\t",
        "xyz",
        "abc",
        "abcde",
        "abcf",
        "a" * 300,
    ]
    for ch in ["a", " ", "😀", "汉", "\0"]:
        for n in [p - 1, p, p + 1]:
            for tail in ["", "x", "y", " "]:
                pool.append(ch * n + tail)
    letters = "00011aAbBxyzZ    éüß中汉甲乙🙂🚀𠀀\u0301\u200d\0'\\%_"
    for i in range(48):
        v = "".join(rng.choices(letters, k=rng.choice([1, 2, 3, p, p + 1, 10, 24, 64])))
        pool.extend([v, v + "a", v + "b"])
    if col == "binary":
        pool = [v for v in pool if len(v.encode()) <= 300]
    vals = pool[:48] + rng.choices(pool, k=95) + [None] * 6
    if col == "binary":
        vals.extend([b"\xff\x00a", b"\x80\x00", b"\x00\x00\xff", rng.randbytes(120)])
    else:
        vals.extend(rng.choices(pool, k=4))
    hot = rng.choice(["a", "abc", " ", "汉", "🚀", "\0"]) * p
    vals += [hot + str(i) for i in range(15)]
    rng.shuffle(vals)
    rows = []
    for i, v in enumerate(vals, 1):
        rows.append(
            f"({i},{rng.randrange(1, 5)},{rng.choice(['NULL', rng.randrange(-4, 20)])},{lit(v)},{lit(rng.choice(vals))},{rng.randrange(-1, 7)})"
        )
    pk = "PRIMARY KEY(id)" if layout % 2 == 0 else "PRIMARY KEY(g,id)"
    key = [
        f"n,s({p})",
        f"n,s({p}) DESC",
        f"n,s({p}),z(2)",
        f"g,n,s({p}),z(2)",
        f"n DESC,s({p})",
        f"n,g,s({p})",
    ][layout]
    setup = (
        f"DROP TABLE IF EXISTS t; CREATE TABLE t(id INT,g INT,n INT,s {typ},z {typ},v INT,{pk},KEY k({key})) ENGINE=InnoDB; INSERT INTO t VALUES "
        + ",".join(rows)
        + ";\n"
    )
    qs = []
    strings = [v for v in vals if isinstance(v, str)]
    for j in range(qcount):
        a = lit(rng.choice(strings if j % 3 else pool))
        b = lit(rng.choice(strings))
        c = lit(rng.choice(strings))
        m = rng.randint(-5, 10)
        loc = rng.choice(
            [
                "n>-6",
                "n>-6",
                "n>=0",
                f"n>{m}",
                f"n BETWEEN {m} AND 14",
                f"n={m}",
                "n IS NOT NULL",
                "n<18",
            ]
        )
        if layout == 3:
            loc = f"g={rng.randint(1, 4)} AND " + loc
        x = f"s={a}"
        opts = [
            x,
            x,
            x,
            f"{a}=s",
            f"{x} OR s={b}",
            f"{x} AND v>1",
            f"{x} OR s IS NULL",
            f"{x} OR v=2",
            f"({x} AND v>2) OR (s={b} AND v<4)",
            f"({x} OR s={b}) AND v<>3",
            f"({x} OR v=3) AND (s={b} OR v=6)",
            f"{x} AND (z={b} OR v>=0)",
            f"{x} OR z={b}",
            f"({x} AND z={b}) OR (z={c} AND s={b})",
            f"NOT(s<>{a})",
            f"s<=>{a}",
            f"s IN ({a},{b})",
            f"({x} OR n=7) AND (s={c} OR n<10)",
            f"{x} AND g>1",
            f"{x} OR (s={b} AND (s={c} OR v>3))",
        ]
        k = j % len(opts)
        if j < 6:
            loc = "n>-6" if layout != 3 else "g=2 AND n>-6"
        pred = opts[k]
        if j % 23 == 22 and col == "binary":
            pred = f"s={lit(rng.choice([b'ax', b'\xff\x00a', b'\x80\x00']))}"
        qs.append(
            f"SELECT GROUP_CONCAT(CONCAT(id,':',v) ORDER BY id) FROM t @H@ WHERE {loc} AND ({pred});"
        )
    return setup, qs, len(rows)


PRE = "USE c; SET SESSION group_concat_max_len=1048576; SET NAMES utf8mb4;\n"
STAT = "SELECT name,`count` FROM information_schema.innodb_metrics WHERE name IN ('icp_attempts','icp_no_match') ORDER BY name;\n"


def run(sql, setup, qs, pr, mrr):
    """Execute one batch twice and collect ICP counters and EXPLAIN trees.
    The second pass skips k on the baseline and disables ICP on both builds.
    """
    on = "SET optimizer_switch='index_condition_pushdown=on," + mrr + "';\n"
    off = "SET optimizer_switch='index_condition_pushdown=off," + mrr + "';\n"
    q = [v.replace("@H@", "FORCE INDEX(k)") for v in qs]
    batch = "\n".join(q) + "\n"
    alt = batch if pr else batch.replace("FORCE INDEX(k)", "IGNORE INDEX(k)")
    res = sql(
        PRE
        + setup
        + on
        + STAT
        + batch
        + STAT
        + off
        + alt
        + on
        + "\n".join("EXPLAIN FORMAT=TREE " + v for v in q)
    )
    n = len(q)
    assert len(res) == 3 * n + 4, (len(res), res[:3])
    delta = [int(res[n + 2 + i].split()[1]) - int(res[i].split()[1]) for i in range(2)]
    return res[2 : n + 2], res[n + 4 : 2 * n + 4], res[2 * n + 4 :], delta


def main(count=64, n=480):
    OUT.mkdir(exist_ok=True, parents=True)
    start = time.monotonic()
    hist = collections.Counter()
    bycol = collections.defaultdict(collections.Counter)
    sample = {}
    with (
        db(BASE) as orig,
        db(BIN / "mysqld") as pr,
        ThreadPoolExecutor(2) as pool,
        (OUT / "cases.csv").open("w") as f,
    ):
        w = csv.writer(f)
        w.writerow(
            [
                "seed",
                "collation",
                "prefix",
                "layout",
                "mrr",
                "rows",
                "queries",
                "prefix_plans",
                "prefix_nonempty",
                "baseline_attempts",
                "baseline_reject",
                "pr_attempts",
                "pr_reject",
                "mismatch",
                "baseline_hash",
                "scan_hash",
                "patch_hash",
                "patch_off_hash",
            ]
        )
        for i in range(count):
            col = COLS[[0, 1, 2, 0, 1, 2, 3, 4][i % 8]]
            p = SIZES[(i // 8 + i % 8) % 8]
            layout = (i + i // 8) % 6
            seed = 9740000 + i
            mrr = "mrr=on,mrr_cost_based=off" if i % 3 == 0 else "mrr=off"
            setup, qs, rows = make(seed, col, p, layout, n)
            fut = pool.submit(run, orig, setup, qs, False, mrr)
            c, d, plans, delta = run(pr, setup, qs, True, mrr)
            a, b, bplans, base = fut.result()
            counts = collections.Counter(
                cases=1,
                rows=rows,
                queries=n,
                baseline_attempt=base[0],
                baseline_rejected=base[1],
                pr_attempt=delta[0],
                pr_rejected=delta[1],
            )
            for j, (x, y, z, t, plan, oldplan) in enumerate(
                zip(a, b, c, d, plans, bplans, strict=True)
            ):
                active = (
                    b"left(" in plan.lower() and b"index condition:" in plan.lower()
                )
                assert b"left(" not in oldplan.lower()
                if col in COLS[3:]:
                    assert not active
                if active:
                    counts["active"] += 1
                    if z != b"NULL":
                        counts["nonempty"] += 1
                    if col not in sample and z != b"NULL" and b"\x00" not in plan:
                        sample[col] = [
                            qs[j],
                            oldplan.decode(errors="replace"),
                            plan.decode(errors="replace"),
                            z.decode(),
                        ]
                if x != z or z != t:
                    counts["changed_vs_baseline"] += 1
                if len({x, y, z, t}) != 1:
                    counts["mismatch"] += 1
                    if hist["mismatch"] + counts["mismatch"] <= 10:
                        print(
                            "DIFF", seed, j, x[:60], y[:60], z[:60], t[:60], flush=True
                        )
                        (OUT / f"diff-{seed}-{j}.sql").write_text(
                            PRE
                            + setup
                            + "SET optimizer_switch='"
                            + mrr
                            + "';\n"
                            + qs[j].replace("@H@", "FORCE INDEX(k)")
                            + "\n"
                            + qs[j].replace("@H@", "IGNORE INDEX(k)")
                            + "\n"
                        )
            bycol[col].update(counts)
            hist.update(counts)
            w.writerow(
                [
                    seed,
                    col,
                    p,
                    layout,
                    mrr,
                    rows,
                    n,
                    counts["active"],
                    counts["nonempty"],
                    *base,
                    *delta,
                    counts["mismatch"],
                    *[digest(b"\n".join(z)) for z in (a, b, c, d)],
                ]
            )
            f.flush()
            if i % 4 == 3 or i == 0:
                print(
                    "progress",
                    i + 1,
                    dict(hist),
                    round(time.monotonic() - start, 1),
                    flush=True,
                )
    output = {
        "total": hist,
        "by_column": bycol,
        "examples": sample,
        "elapsed_sec": round(time.monotonic() - start, 2),
    }
    (OUT / "results.json").write_text(json.dumps(output, indent=2, ensure_ascii=False))
    print(dict(hist))
    # Keep differences between access paths visible and verify them in replay.py.
    # A change relative to the baseline with the same index is always a failure.
    if hist["changed_vs_baseline"] or not hist["active"]:
        sys.exit(1)


if __name__ == "__main__":
    main(*map(int, sys.argv[1:]))
