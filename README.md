# InnoDB prefix ICP validation

Supplementary tests for [mysql/mysql-server#974](https://github.com/mysql/mysql-server/pull/974) and [the design issue](https://github.com/mysql/mysql-server/issues/975). This branch contains only the test harness. The server patch and native MTR case live in the PR.

## Start small

On a disposable test instance with an empty schema, use a fresh session to run [smoke.sql](smoke.sql). It creates and drops a table in that schema. No global configuration changes are needed. Check the first plan for the extra LEFT equality on the patched build and the last plan for its absence on a linguistic collation. The values in the two result sets must still be 11 and 20, respectively. The intervening queries cover OR, prefix collisions, NULL, trailing spaces and multibyte text.

The native regression test runs from a configured MySQL test tree with `./mtr innodb.icp_prefix`.

## Reproduce the comparison

Use Linux, Bash and Python 3.12 or later (tested with Python 3.14.4). The harness uses only the standard library. Run as a non-root user. Use matching CMake build settings and two distinct mysqld executables built from these revisions.

| Source | Commit |
|---|---|
| Baseline | [4573da3722ad](https://github.com/mysql/mysql-server/commit/4573da3722ad8cb3395b032b06f990226dd2db4d) |
| Patched | [1ba2964e31aa](https://github.com/someonelost/mysql-server/commit/1ba2964e31aa62c412a8dcacf373d7ff057f1f10) |

Build the baseline first and keep a separate copy of mysqld. Rebuild with the patch and make sure the build tree includes mysqld, mysql, mysqladmin, plugins, libraries and error messages. Both servers use that tree for shared resources. My local builds used GCC with -O0 and -DNDEBUG. Adjust the two absolute paths below.

```bash
export MYSQL_BUILD=/path/to/patched/cmake-build
export MYSQL_BASELINE=/path/to/baseline/mysqld
OUT=smoke python3 -B smoke.py
OUT=bench python3 -B bench.py
bash run.sh
```

The scripts initialize private temporary data directories, use local sockets with networking disabled, and shut down the test servers. They do not connect to an existing instance. Run the full suite from a fresh copy each time. Keep assertions enabled. The full suite writes CSV digests, plans and reproduction SQL under run/, extra/, replay/ and independent/. The SQL under these output directories assumes the isolated test database c and must not be run against production data.

## What the suite checks

| Script | Seeds | Cases | Check |
|---|---|---:|---|
| diff.py | 9740000–9740095 | 46,080 | Force the secondary index on both builds, compare to a baseline scan ignoring that index and to the patch with ICP disabled. Exercise 5 comparison rules, 6 key layouts, 8 prefix lengths and nested conditions. |
| extra.py | 9748000–9748023 | 5,760 | Compare both builds after uncommitted updates and deletes. Cover joins, EXISTS, LIMIT, optimizer-selected access and repeated SQL prepared statements. Roll back each pass. |
| independent.py | 9749000–9749023 | 12,288 | Evaluate the predicates on full values in Python under binary, utf8mb4_bin and utf8mb4_0900_bin. Check that every patched plan contains the added prefilter. |
| replay.py | Original and reduced cases | separate | Change the index hint and ICP switch independently to isolate the two baseline differences below. |

Each generated case counts once across multiple executions. Sampling allows repeats. Server queries return ordered ID lists with payloads where applicable. The scripts compare these directly and record digests per seed. A plan is counted when EXPLAIN FORMAT=TREE shows an index condition and LEFT. Prepared statements are checked for results only. Optimizer choices can change plan counts between runs.

The reference run found zero changed query results between the two builds for the same access requests. All 12,288 independent cases agreed with Python, including 9,647 with nonempty expected results. The tests do not cover all SQL semantics, concurrent writers or all optimizer configurations.

### Two known differences between access paths

The harness prints DIFF for seeds 9740054 (case 225) and 9740079 (case 311). The forced index lookup missed a row that scanning found on **both** builds, with ICP enabled and disabled. Neither plan had the derived predicate. The first example involves ignorable zero bytes, the second a comparison of ß and ss. See [MySQL #20353](https://bugs.mysql.com/bug.php?id=20353) and [MySQL #20447](https://bugs.mysql.com/bug.php?id=20447) for related behavior.

The final verifier checks these two specific differences and fails if the recorded pattern changes. This deliberately pins the comparison to the tested revisions. Investigate any change, including an upstream fix. The reduced cases also check that replacing the leading equality with a strict range returns the expected row.

## Check the cost tradeoff

[benchmark.sql](benchmark.sql) creates a 100,000-row table and runs four queries. The Python wrapper enables the InnoDB module_icp counters on its temporary instances. It checks the aggregates and the forced-plan rejection counts. Inspect the printed plans and counts for unhinted queries because the optimizer may choose another plan on other systems.

| Leading condition | Literal | Rows returned by the predicate | Baseline / patched ICP rejections |
|---|---|---:|---:|
| n > 95000, unhinted | match-yes | 4 | 0 / 4,950 |
| n > 95000, unhinted | other-12 | 1 | 0 / 49 |
| n > 0, forced index | match-yes | 99 | 0 / 99,000 |
| n > 0, forced index | other-1 | 1 | 0 / 999 |

Rejection counts measure filtering. Latency depends on workload, build and cache state. The wrapper does not assert a speedup.

The contributor proposed the prefilter and full-row recheck. OpenAI Codex assisted with the implementation, test generation, execution and write-up.

[Reference digests](reference.csv) record both runs. For each seed the SHA-256 covers the ordered query output lines joined by LF with no final newline. All baseline and patch result digests matched in both runs. The number of plans with a prefix filter changed from 39,013 to 38,981 in the second run. This difference was confined to EXISTS queries. Total queries and expected result sets did not change.
