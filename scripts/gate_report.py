"""Report the Phase 4 gate criteria over a finished campaign file.

Read-only, and safe to run against a campaign an executor still holds.
Prints the Phase 4 gate criteria, the imputed cost split, the per-template pass rates a
ceiling check turns on, and how often the cli arm actually composes a shell pipeline.
Exits non-zero if any criterion fails, so it doubles as the gate itself.
"""
import json
import sqlite3
import sys
from collections import Counter

from packages.analysis.design_matrix import ALL_OFF
from packages.analysis.exposure import composition_report, exposure_report
from packages.analysis.gate_checks import dead_templates, planted_wins

BLOCKING_ERRORS = ("non-interface tools", "never saw a tokenist tool", "AuthError")


def rows(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args).fetchall()]


def section(title):
    print(f"\n=== {title} ===")


def _bash_commands(line: str):
    """Yield the `command` of every Bash tool_use block in one stream-json line."""
    try:
        message = json.loads(line)
    except json.JSONDecodeError:
        return
    for block in message.get("message", {}).get("content", []) or []:
        if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") == "Bash":
            command = (block.get("input") or {}).get("command")
            if command:
                yield command


def main(path: str) -> int:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    failures: list[str] = []

    section("terminal status")
    for row in rows(db, "SELECT status, count(*) AS n FROM runs GROUP BY status ORDER BY status"):
        print(f"{row['status']:>10}: {row['n']}")
    stuck = rows(db, "SELECT count(*) AS n FROM runs WHERE status NOT IN ('finished','timedOut','failed')")[0]["n"]
    if stuck:
        failures.append(f"{stuck} runs are not in a terminal status")

    section("blocking errors")
    blocking = [
        r for r in rows(db, "SELECT run_id, status, last_error FROM runs WHERE last_error IS NOT NULL")
        if any(marker.lower() in (r["last_error"] or "").lower() for marker in BLOCKING_ERRORS)
    ]
    for row in blocking:
        print(f"BLOCKING {row['run_id'][:12]} {row['status']}: {row['last_error'][:160]}")
    if blocking:
        failures.append(f"{len(blocking)} runs hit a tool-surface or auth guard")
    else:
        print("none")

    section("non-blocking failures")
    for row in rows(db, "SELECT status, last_error, count(*) AS n FROM runs WHERE status IN ('failed','timedOut') GROUP BY status, last_error ORDER BY n DESC"):
        print(f"{row['n']:>3} {row['status']}: {(row['last_error'] or '')[:140]}")

    section("usage parsed")
    unparsed = rows(db, "SELECT count(*) AS n FROM usage WHERE usage_parsed = 0")[0]["n"]
    missing = rows(db, "SELECT count(*) AS n FROM runs r WHERE r.status='finished' AND NOT EXISTS (SELECT 1 FROM usage u WHERE u.run_id=r.run_id)")[0]["n"]
    print(f"usage_parsed=0: {unparsed}   finished runs with no usage row: {missing}")
    if unparsed or missing:
        failures.append("finished runs are missing real token counts")

    section("token measure")
    bad_curve = rows(db, """SELECT count(*) AS n FROM runs WHERE status='finished'
                            AND checker_passed=1 AND (first_pass_tokens IS NULL
                             OR context_tokens IS NULL OR first_pass_tokens > context_tokens)""")[0]["n"]
    restraint = rows(db, "SELECT count(*) AS n FROM runs WHERE status='finished' AND first_pass_call_index = 0")[0]["n"]
    print(f"passing runs with a null or oversized first_pass_tokens: {bad_curve}")
    print(f"passing runs correct before spending anything (index 0): {restraint}")
    if bad_curve:
        failures.append("the token curve is unattributed on some passing runs")

    section("pass rate by transport and cell")
    grid = rows(db, """SELECT transport, cell, count(*) AS runs, sum(checker_passed) AS passed,
                              sum(status='timedOut') AS timed_out, sum(status='failed') AS failed,
                              round(avg(context_tokens), 0) AS ctx, round(avg(tool_calls), 1) AS calls
                       FROM runs WHERE status IN ('finished','timedOut','failed')
                       GROUP BY transport, cell ORDER BY transport, cell""")
    for row in grid:
        rate = (row["passed"] or 0) / row["runs"]
        print(f"{row['transport']:>4} {row['cell']:<10} runs={row['runs']:>3} pass={row['passed'] or 0:>3} ({rate:.0%})"
              f" timedOut={row['timed_out']} failed={row['failed']} ctx={row['ctx']} calls={row['calls']}")
    zero = [r for r in grid if not r["passed"]]
    if zero:
        failures.append(f"{len(zero)} transport/cell groups passed nothing, which means the checkers are wrong")

    section("tool calls by transport")
    for row in rows(db, """SELECT r.transport, count(DISTINCT r.run_id) AS runs, count(e.id) AS events
                           FROM runs r LEFT JOIN events e USING(run_id)
                           WHERE r.status='finished' GROUP BY r.transport"""):
        print(f"{row['transport']:>4}: {row['events']} events over {row['runs']} finished runs")
        if not row["events"]:
            failures.append(f"transport {row['transport']} produced no events")

    section("attempts and MCP restarts")
    for row in rows(db, "SELECT outcome, count(*) AS n FROM attempt_outcomes GROUP BY outcome ORDER BY n DESC"):
        print(f"{row['n']:>4} {row['outcome']}")
    # The race conditions on the model answering before its server connects, so it lives
    # inside the transport contrast and its rate has to be readable per arm, and readable
    # as a zero rather than as an absence.
    for row in rows(db, """SELECT r.transport, count(DISTINCT r.run_id) AS runs,
                                  sum(a.outcome='mcpNotStarted') AS races
                           FROM runs r LEFT JOIN attempt_outcomes a USING(run_id)
                           GROUP BY r.transport ORDER BY r.transport"""):
        races = row["races"] or 0
        print(f"{row['transport']:>4}: {races} startup races over {row['runs']} runs "
              f"({races / max(1, row['runs']):.1%})")

    section("imputed cost")
    for row in rows(db, """SELECT count(*) AS runs, round(sum(imputed_cost_usd), 4) AS imputed_usd,
                                  round(avg(imputed_cost_usd), 6) AS per_run_usd,
                                  sum(input_tokens) AS input, sum(output_tokens) AS output,
                                  sum(cache_creation_input_tokens) AS cache_writes,
                                  sum(cache_read_input_tokens) AS cache_reads
                           FROM usage WHERE usage_parsed = 1"""):
        print(json.dumps(row, indent=2))
    for row in rows(db, """SELECT r.cell, r.transport, count(*) AS runs, round(sum(u.imputed_cost_usd), 4) AS imputed_usd
                           FROM usage u JOIN runs r USING(run_id) WHERE u.usage_parsed = 1
                           GROUP BY r.cell, r.transport ORDER BY imputed_usd DESC"""):
        print(f"{row['cell']:<10} {row['transport']:>4} runs={row['runs']:>3} imputed_usd={row['imputed_usd']}")

    section("ceiling check: pass rate per suite per cell")
    for row in rows(db, """SELECT suite, cell, count(*) AS runs, sum(checker_passed) AS passed
                           FROM runs WHERE status='finished' GROUP BY suite, cell ORDER BY suite, cell"""):
        print(f"{row['suite']:<18} {row['cell']:<10} {row['passed'] or 0:>3}/{row['runs']:<3} ({(row['passed'] or 0)/row['runs']:.0%})")

    section("ceiling check: per template, all-off baseline")
    print(f"(all-off cell is {ALL_OFF.cell_id})")
    for row in rows(db, """SELECT suite, task, count(*) AS runs, sum(checker_passed) AS passed
                           FROM runs WHERE status='finished' AND cell = ?
                           GROUP BY suite, task ORDER BY (sum(checker_passed)*1.0/count(*)) DESC, suite, task""",
                    ALL_OFF.cell_id):
        print(f"{row['suite']:<18} {row['task']:<28} {row['passed'] or 0}/{row['runs']}")

    section("factor exposure: did the treatment reach the model")
    # A factor whose artifact never rendered has not been tested, and reporting its null as
    # evidence of absence is the error this section exists to make impossible.
    if not rows(db, "SELECT count(*) AS n FROM sqlite_master WHERE type='table' AND name='factor_exposure'")[0]["n"]:
        print("campaign predates exposure instrumentation")
    else:
        campaign_runs = [dict(r) for r in db.execute("SELECT * FROM runs WHERE status IN ('finished','timedOut')")]
        for run in campaign_runs:
            factors = json.loads(run["factors"])
            for index, name in enumerate(("compaction", "aggregation", "summaries",
                                          "actionable_errors", "hints", "progressive_disclosure"), 1):
                run[f"F{index}"] = 1 if factors.get(name) else -1
        report = exposure_report(campaign_runs, rows(db, "SELECT * FROM factor_exposure"))
        if not report["available"]:
            print(report["note"])
        else:
            for item in report["per_factor"]:
                value = "n/a" if item["value"] is None else f"{item['value']:.3f}"
                print(f"{item['factor']} {item['dose']:<45} {value:>8}  (min {item['minimum']}) {item['verdict']}")
            if report["untested_factors"]:
                failures.append(f"factors {', '.join(report['untested_factors'])} were never exposed; "
                                "their estimates must be reported as untested, not null")
            # The per-shape panels are what steer the programme, so the dose is judged where
            # the estimate is quoted. A stratum-level gap is not a campaign failure - it bounds
            # which stratum estimates may be read - so it prints without adding a failure.
            for entry in report["untested_strata"]:
                print(f"  untested in {entry['stratum']}={entry['level']}: "
                      f"{', '.join(entry['untested_factors'])}")
            if not report["untested_strata"]:
                print("  every factor carried a dose in every shape and suite stratum")
        for item in composition_report(campaign_runs, rows(db, "SELECT * FROM factor_exposure")):
            rate = "n/a" if item["composition_rate"] is None else f"{item['composition_rate']:.1%}"
            print(f"{item['transport']:>4} bash={item['bash_calls']:>4} composed={item['composed_calls']:>4} ({rate})"
                  f" piped={item['piped_calls']} chained={item['chained_calls']} fanout={item['fanout_calls']}")

    scored = rows(db, """SELECT suite, task, cell, checker_passed FROM runs
                         WHERE status IN ('finished','timedOut')""")

    section("templates that never passed in any arm")
    # Eight Stage 1 templates failed 0 of 4 and were read as headroom. Failing in every
    # cell and both transports means the task is broken, and the offline gate cannot see it.
    dead = dead_templates(scored)
    for row in dead:
        print(f"DEAD {row['suite']:<18} {row['task']:<28} 0/{row['runs']}")
    if dead:
        failures.append(f"{len(dead)} templates passed in no arm; fix or pre-register their exclusion "
                        "before the next stage is planned")
    else:
        print("none")

    section("templates only one cell can pass")
    # The planted win, and the inversion of the check above. A template the untreated cell never
    # wins and the treated cell always wins is not evidence about the interface: it is a win
    # planted by construction, and it contributes its whole weight to the bundle effect. It is
    # only visible in a campaign, because offline the reference path runs identically in every cell.
    confined = planted_wins(scored)
    for row in confined:
        others = ", ".join(f"{cell} 0/{count}" for cell, count in row["shut_out"])
        print(f"PLANTED {row['suite']:<18} {row['task']:<28} {row['cell']} {row['passed']}/{row['runs']}  ({others})")
    if confined:
        failures.append(f"{len(confined)} templates passed in one cell only; each is a planted win until "
                        "it is redesigned or its exclusion is pre-registered")
    else:
        print("none")

    section("shell composition in the cli arm")
    # The cli arm's whole trade is being able to work on a result before it reaches context.
    # Whether Haiku ever takes that trade is a Stage 1 read, so count it from the commands
    # the model actually issued, which live in the stream transcript rather than the engine log.
    filters, composed, total = Counter(), 0, 0
    for row in rows(db, """SELECT t.content FROM transcripts t JOIN runs r USING(run_id)
                           WHERE r.transport='cli'"""):
        for line in row["content"].splitlines():
            if '"name":"Bash"' not in line.replace(" ", ""):
                continue
            for block in _bash_commands(line):
                total += 1
                if "|" in block or "&&" in block:
                    composed += 1
                for name in ("grep", "awk", "sed", "head", "tail", "sort", "uniq", "wc", "cut", "tr", "xargs"):
                    if f"| {name}" in block or f"|{name}" in block or f"&& {name}" in block:
                        filters[name] += 1
    print(f"{total} Bash calls, {composed} composed with a pipe or &&")
    print(dict(filters) or "no filter program used in any cli run")

    section("verdict")
    if failures:
        for line in failures:
            print(f"FAIL {line}")
        return 1
    print("all Phase 4 gate criteria hold")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
