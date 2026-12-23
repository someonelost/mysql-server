from pathlib import Path

from diff import BASE, BIN, OUT, PRE, ThreadPoolExecutor, db

OUT.mkdir(exist_ok=True)


def check(exe):
    with db(exe) as conn:
        r = conn(PRE + Path("smoke.sql").read_text())
        print(exe, r, flush=True)
        assert len(r) == 11
        assert r[1:9] + r[10:] == [
            b"11",
            b"11,13",
            b"11,15",
            b"14",
            b"11",
            b"14,17",
            b"14",
            b"19",
            b"20",
        ]
        assert (b"left(" in r[0].lower()) == (exe != BASE)
        assert b"left(" not in r[9].lower()


with ThreadPoolExecutor(2) as p:
    list(p.map(check, [BASE, BIN / "mysqld"]))
