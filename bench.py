"""Check the benchmark results and print ICP rejection counts without measuring latency."""

from pathlib import Path

from diff import BASE, BIN, OUT, PRE, db

OUT.mkdir(exist_ok=True)
for exe in (BASE, BIN / "mysqld"):
    with db(exe) as conn:
        rows = conn(PRE + Path("benchmark.sql").read_text())
        assert len(rows) == 13 and rows[0].endswith(b"OK"), rows
        assert rows[2::3] == [
            b"4\t210000\t512",
            b"1\t12\t128",
            b"99\t4950000\t12672",
            b"1\t1\t128",
        ]
        for plan, rejected in zip(rows[1::3], rows[3::3], strict=True):
            print(plan.decode(), "rejected", rejected.decode(), flush=True)
        assert rows[9::3] == ([b"0", b"0"] if exe == BASE else [b"99000", b"999"])
