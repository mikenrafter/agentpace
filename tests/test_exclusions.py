"""Owner exclusions survive replay and cover every learning consumer."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agentpace import (
    calibration,
    cli,
    estimate,
    exclusions,
    ingest,
    learn,
    local_runs,
    paths,
    quantiles,
    research,
    run_forecast,
    schema,
)
from tests.synthetic import row
from tests.test_calibration import DAY, NOW, obs

TASK = "node:delegated-task:command%3Amcp%3Asynthetic%3Adelegate-task%3Aone"


class Exclusions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.state = root / "state"
        self.home = root / "home"
        self.home.mkdir()
        patch = mock.patch.dict(
            os.environ, AGENTPACE_HOME=str(self.home), AGENTPACE_STATE=str(self.state)
        )
        patch.start()
        self.addCleanup(patch.stop)

    def command(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as error:
                code = error.code
        return code, out.getvalue(), err.getvalue()

    def observations(self):
        bad = obs("sol", "implementation", age_days=1, actual=9000, p80=100, run_id="run:bad")
        bad.update(
            delegated=True,
            thread_id="thread:delegated-task:command:mcp:synthetic:delegate-task:one",
            ordinal=1,
        )
        good = obs(
            "sol",
            "implementation",
            age_days=2,
            actual=10,
            p80=100,
            run_id="run:good",
            delegated=False,
        )
        return bad, good

    def test_future_task_exclusion_survives_rebuild_and_include(self):
        # why: an owner may label an active run before learn has ever seen it.
        # catches: requiring a completed row or storing the label only in observations.
        self.assertEqual(self.command("label", TASK, "--exclude", "owner outlier")[0], 0)
        bad, good = self.observations()
        learn.append_observations(self.state, [bad, good])
        self.assertEqual(
            [r["run_id"] for r in learn.reference_rows(self.state, after=0)], ["run:good"]
        )
        self.assertEqual(learn.read_store(self.state)[0]["censor_reason"], "none")
        (self.state / "observations.jsonl").unlink()
        learn.append_observations(self.state, [bad, good])
        self.assertEqual(
            [r["run_id"] for r in learn.reference_rows(self.state, after=0)], ["run:good"]
        )
        self.assertEqual(self.command("label", TASK, "--include")[0], 0)
        self.assertEqual(
            {r["run_id"] for r in learn.reference_rows(self.state, after=0)},
            {"run:bad", "run:good"},
        )

    def test_legacy_ref_is_listed_with_reason_and_excluded_from_fit(self):
        # why: runs must remain inspectable while their duration stops influencing estimates.
        # catches: hiding excluded rows or filtering only the learned store.
        bad, good = row(), row(offset_s=60)
        schema.write_rows(paths.local_runs(), [bad, good])
        self.assertEqual(
            self.command("label", ingest.run_ref(bad), "--exclude", "owner outlier")[0], 0
        )
        code, out, _ = self.command("runs")
        self.assertEqual(code, 0)
        self.assertIn("excluded: owner outlier", out)
        self.assertIn(ingest.run_ref(good), out)
        self.assertEqual(estimate._usable([bad, good]), [good])
        self.assertEqual(self.command("label", ingest.run_ref(bad), "--include")[0], 0)
        self.assertEqual(estimate._usable([bad, good]), [bad, good])

    def test_every_history_consumer_ignores_the_outlier(self):
        # why: a replayed row bypasses learn, so each public fitting seam needs the same policy.
        # catches: filtering learn but leaving forecast, quantile, research or calibration samples.
        bad, good = self.observations()
        self.assertEqual(self.command("label", TASK, "--exclude", "owner outlier")[0], 0)
        query = local_runs.make_row(start=NOW + 1, end=NOW + 2, model="sol", kind="implementation")
        self.assertEqual([v for v, _ in run_forecast.distribution([bad, good], query)], [10])
        self.assertEqual(run_forecast.context(query, [bad, good])["project_count"], 1)
        self.assertEqual(
            quantiles.fit([bad] * 90 + [good] * 10, rounds=0)["models"][0]["intercept"], 10
        )
        measured = research.history([dict(bad, kind="research"), dict(good, kind="research")])
        self.assertEqual(measured["n"], 1)
        report = calibration.calibrate([bad, good], now=NOW, window_s=7 * DAY)
        self.assertEqual(report["groups"][0]["this"]["n"], 1)

    def test_vigil_run_meta_and_natural_censor_are_preserved(self):
        # why: holds can name a task directly, and include must never undo usage-limit censoring.
        # catches: matching only T3 columns or implementing include by clearing censor_reason.
        from agentpace import exclusions

        self.assertEqual(self.command("label", TASK, "--exclude", "owner outlier")[0], 0)
        hold = dict(
            id="hold", source="vigil-ledger", link={"run": TASK}, censor_reason="usage-limit"
        )
        good = dict(id="other", censor_reason="none")
        marked = exclusions.apply([hold, good])
        self.assertEqual(marked[0]["exclusion_reason"], "owner outlier")
        self.assertEqual(marked[1], good)
        self.assertEqual(self.command("label", TASK, "--include")[0], 0)
        self.assertEqual(exclusions.apply([hold, good]), [hold, good])

    def test_blank_reason_and_conflicting_flags_refuse(self):
        # why: accidental empty labels must not silently remove a run from evidence.
        # catches: accepting whitespace reasons or ambiguous include/exclude commands.
        self.assertEqual(self.command("label", TASK, "--exclude", " ")[0], 2)
        self.assertEqual(self.command("label", TASK, "--exclude", "x", "--include")[0], 2)

    def test_task_alias_does_not_exclude_a_later_turn_on_the_thread(self):
        # why: a dispatch reference names its own execution, not every follow-up turn.
        # catches: treating the delegate thread as an unconditional task alias.
        from agentpace import exclusions

        bad, good = self.observations()
        later = dict(good, thread_id=bad["thread_id"], ordinal=2)
        learn.append_observations(self.state, [bad, later])
        self.assertEqual(self.command("label", bad["id"], "--exclude", "owner outlier")[0], 0)
        self.assertEqual([r["run_id"] for r in exclusions.usable([bad, later])], ["run:good"])
        self.assertEqual(self.command("label", TASK, "--include")[0], 0)
        self.assertEqual(len(exclusions.usable([bad, later])), 2)

    def test_replayed_vigil_meta_keeps_the_task_identity(self):
        # why: replayed vigil history must honor the same override as learned observations.
        # catches: discarding meta.run while decoding a completed ledger item.
        from agentpace import exclusions

        self.assertEqual(self.command("label", TASK, "--exclude", "owner outlier")[0], 0)
        record = dict(
            v=1,
            outcome="done",
            hold="synthetic",
            label="run",
            started_at=100,
            ended_at=200,
            meta={"run": TASK},
        )
        replayed = local_runs.ledger_row(record)
        good = local_runs.make_row(start=300, end=400, model="sol")
        self.assertEqual(exclusions.usable([replayed, good]), [good])

    def test_owner_edited_file_and_invalid_json(self):
        # why: the policy file is editable and must not silently ignore malformed intent.
        # catches: supporting only command-written aliases, or treating corruption as no policy.
        from agentpace import exclusions

        bad, good = self.observations()
        self.state.mkdir()
        policy = self.state / "overrides.json"
        policy.write_text(json.dumps({TASK: "manual reason"}))
        self.assertEqual(exclusions.usable([bad, good]), [good])
        policy.write_text("{")
        with self.assertRaisesRegex(ValueError, "overrides.json: invalid JSON"):
            exclusions.usable([bad, good])

    def test_last_and_listing_use_learned_chronology(self):
        # why: learned observations have no legacy batch/cache, but their handles must work.
        # catches: requiring runs.jsonl for last or listing more than --last rows.
        bad, good = self.observations()
        learn.append_observations(self.state, [bad, good])
        self.assertEqual(self.command("label", "last", "--exclude", "latest outlier")[0], 0)
        code, out, _ = self.command("runs", "--last", "1")
        self.assertEqual(code, 0)
        self.assertEqual(
            out, f"{bad['id']}  sol  implementation  9000.0s  excluded: latest outlier\n"
        )
        self.assertEqual(
            [r["run_id"] for r in learn.reference_rows(self.state, after=0)], ["run:good"]
        )

    def test_calibration_explicit_state_uses_its_own_overrides(self):
        # why: --state must not accidentally consult the default state's policy.
        # catches: filtering explicit-state observations with AGENTPACE_STATE overrides.
        from agentpace import exclusions

        bad, good = self.observations()
        exclusions.update(TASK, "custom-state outlier", [bad, good], self.state)
        with mock.patch.dict(os.environ, AGENTPACE_STATE=str(self.home / "other-state")):
            report = calibration.calibrate([bad, good], now=NOW, window_s=7 * DAY, state=self.state)
        self.assertEqual(report["groups"][0]["this"]["n"], 1)


class ContextFilterCost(unittest.TestCase):
    def test_context_mode_reads_exclusions_once_per_distribution(self):
        # why: `agentpace eta` hung for minutes on a 3k-row store because context mode re-filtered the
        # whole history through the overrides for every row, decoding every row's aliases N times.
        # catches: exclusion keys computed per row per row (quadratic) instead of once per row.
        history = [
            obs("sol", "implementation", age_days=1 + i / 10, actual=100 + i, p80=200, run_id=f"run:{i}")
            for i in range(30)
        ]
        query = local_runs.make_row(start=NOW + 1, end=NOW + 2, model="sol", kind="implementation")
        with mock.patch.object(exclusions, "keys", wraps=exclusions.keys) as keys:
            pairs = run_forecast.distribution(history, query, mode="context")
        self.assertEqual(len(pairs), 30)
        self.assertLessEqual(keys.call_count, len(history))


class RowContexts(unittest.TestCase):
    def history(self):
        rows = []
        for i in range(60):
            r = obs("sol", "implementation", age_days=(i * 7) % 13 / 3, actual=50 + i, p80=200, run_id=f"run:{i}")
            r.update(project=f"p{i % 3}", session=f"s{i % 4}", expect_s=(100 + i) if i % 5 else 0)
            if i % 7 == 0:
                r["run_end"] = r["end"] + 3600
            rows.append(r)
        return rows

    def test_one_sweep_matches_the_per_row_context(self):
        # why: context mode needs every row's own context; the sweep must equal the per-row definition.
        # catches: off-by-one cutoffs, tie order on equal ends, session order or run_end handling drifting.
        usable = self.history()
        self.assertEqual(
            run_forecast._row_contexts(usable),
            [run_forecast._context(r, usable) for r in usable],
        )

    def test_context_mode_does_not_rescan_history_per_row(self):
        # why: one context per row by rescanning all rows is quadratic: 11 s of `eta` on a 3k-row store.
        # catches: distribution falling back to calling _context once per history row.
        usable = self.history()
        query = local_runs.make_row(start=NOW + 1, end=NOW + 2, model="sol", kind="implementation")
        with mock.patch.object(run_forecast, "_context", wraps=run_forecast._context) as scan:
            run_forecast.distribution(usable, query, mode="context")
        self.assertEqual(scan.call_count, 1)
