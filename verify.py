"""Validate the comparison hashes and distinguish different execution paths from PR regressions."""

import csv
import json
import pathlib

if not __debug__:
    raise RuntimeError("Verification requires assertions")


def read(name):
    return list(csv.DictReader(open(name, encoding="utf8", newline="")))


def load(name):
    return json.loads(pathlib.Path(name).read_text())


r = read("run/cases.csv")
e = read("extra/transactions.csv")
o = read("independent/independent.csv")
assert (len(r), len(e), len(o)) == (96, 24, 24)
assert all(
    row["baseline_hash"] == row["patch_hash"] == row["patch_off_hash"] for row in r
)
assert all(
    row["original"] == row["original_off"] == row["pr"] == row["pr_off"] for row in e
)
assert all(
    row["python"] == row["original"] == row["scan"] == row["patch"] == row["off"]
    for row in o
)
assert sum(int(row["mismatch"]) for row in r) == 2
assert [row["seed"] for row in r if row["baseline_hash"] != row["scan_hash"]] == [
    "9740054",
    "9740079",
]
ra, rb = load("replay/baseline.json"), load("replay/pr.json")
for k in ra:
    for mode in ["on", "off"]:
        for hint in ["FORCE", "IGNORE"]:
            key = mode + "-" + hint
            assert ra[k][key]["result"] == rb[k][key]["result"]
            for v in [ra, rb]:
                assert "left(" not in v[k][key]["plan"].lower()
                assert (v[k][key]["result"] == "NULL") == (
                    hint == "FORCE" and not k.endswith("-range")
                )


def total(rows, k):
    return sum(int(row[k]) for row in rows)


n = total(r, "queries") + total(e, "checks") + total(o, "checks")
a = total(r, "prefix_plans") + total(e, "prefix_plans_no_PS") + total(o, "prefix_plans")
print(
    "queries",
    n,
    "PR differences vs original",
    0,
    "prefix plans",
    a,
    "other access-path differences",
    total(r, "mismatch"),
)
print(
    "independent",
    total(o, "checks"),
    "active",
    total(o, "prefix_plans"),
    "nonempty_active",
    total(o, "nonempty_active"),
)
assert a > 0 and all(int(row["checks"]) == int(row["prefix_plans"]) for row in o)
print("OK: no patch differences. Two baseline access-path differences reproduced.")
