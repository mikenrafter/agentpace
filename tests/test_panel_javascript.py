"""Exercise exported JavaScript in Chromium; absent browsers produce an explicit skip."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentpace import deliverable, local_runs, panel_html
from tests.panel_browser import Browser

CHROMIUM = (
    os.environ.get("AGENTPACE_CHROMIUM")
    or shutil.which("chromium")
    or shutil.which("chromium-browser")
)


def review_case():
    rows = [
        local_runs.make_row(
            start=-2000,
            end=-2000 + v,
            model="sol",
            kind="implementation",
            project=".",
            session=str(v),
        )
        for v in range(60, 1201, 60)
    ]
    plan = dict(
        id="browser-case",
        deliverables=[
            dict(
                id="open",
                name="Open",
                done_when="Implemented",
                planned_scope="The original scope wording",
                scope={"add": {"s": dict(wording="One extra check", factor=1.5)}},
            ),
            dict(id="done", name="Finished", done_when="Saved"),
            dict(id="empty", name="Empty", done_when="Nothing"),
        ],
        tracks=[dict(id=k, name=k, deliverable=k) for k in ("open", "done", "empty")],
        tasks=[
            dict(
                id="agent",
                model="sol",
                kind="implementation",
                status="running",
                started_at=0,
                track="open",
            ),
            dict(
                id="unsafe",
                type="wait",
                seconds=5,
                basis="test",
                track="open",
                status="<svg onload=window.r1Status=1></svg>",
            ),
            dict(id="long", type="wait", seconds=4000, basis="test", track="open"),
            dict(
                id="finished",
                type="wait",
                seconds=90,
                basis="test",
                track="done",
                status="done",
                started_at=10,
                ended_at=100,
                actual_s=90,
                forecast_s=120,
            ),
        ],
    )
    return plan, rows, dict(clock="24h", forecast_method="reference", max_task_seconds=3600), 650


@unittest.skipUnless(
    CHROMIUM and os.name == "posix" and shutil.which("bash"),
    "Chromium absent; set AGENTPACE_CHROMIUM to run panel JavaScript checks",
)
class PanelJavaScript(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.browser = Browser(CHROMIUM, self.root)
        self.addCleanup(self.browser.close)

    def open_panel(self, plan, rows, config, now, warnings=None):
        result = deliverable.simulate(plan, rows, config, now=now, draws=100)
        if warnings is not None:
            result["warnings"] = warnings
        with patch.object(local_runs, "workq_text", return_value={}):
            (self.root / "panel.html").write_text(panel_html.render(result, plan))
        target = self.browser.call("Target.createTarget", dict(url="about:blank"))["targetId"]
        self.session = self.browser.call(
            "Target.attachToTarget", dict(targetId=target, flatten=True)
        )["sessionId"]
        for domain in ("Page", "Runtime", "Log"):
            self.browser.call(domain + ".enable", session=self.session)
        self.browser.call(
            "Emulation.setDeviceMetricsOverride",
            dict(width=411, height=900, deviceScaleFactor=1, mobile=False),
            self.session,
        )
        self.browser.call(
            "Page.navigate", dict(url=(self.root / "panel.html").as_uri()), self.session
        )
        self.js(
            "new Promise(r=>{if(document.readyState==='complete')r();else addEv"
            "entListener('load',r,{once:true})})"
        )
        self.js("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")

        self.assertEqual(self.browser.errors, [], "panel script raised a browser exception")

    def js(self, expression):
        return self.browser.evaluate(expression, self.session)

    def test_status_and_policy_labels_are_text(self):
        # why: valid plan strings must never execute as markup in a standalone export.
        # catches: deleting either status or policy-label escapeHTML call.
        self.open_panel(*review_case())
        self.assertIsNone(self.js("window.r1Status"))
        self.assertTrue(
            self.js(
                "[...document.querySelectorAll('.tbody dd')].some(d=>d.textContent."
                "includes('<svg'))"
            )
        )
        self.js(
            "(()=>{const t=DELIVERABLES[0].tracks[0].ms[0].tasks.find(t=>t.id=="
            "='unsafe');t.st='todo';t.policy_label='<svg onload=window.r1Policy"
            "=1></svg>';render();})()"
        )
        self.js("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        self.assertIsNone(self.js("window.r1Policy"))
        self.assertTrue(
            self.js(
                "[...document.querySelectorAll('.tbody dd')].some(d=>d.textContent."
                "includes('<svg'))"
            )
        )

    def test_combined_estimate_labels_policy_cut_and_state(self):
        # why: users need honest copy at every place a proposed scenario can be read or sent.
        # catches: dropping Combined estimate, displaying the wrong policy cut, or fake done clocks.
        self.open_panel(*review_case())
        self.assertTrue(
            self.js(
                '(()=>{const s=document.querySelector(\'[data-key="dl:done"] summary'
                "');return s.textContent.includes('done')&&!s.querySelector('.wide'"
                ");})()"
            )
        )
        self.assertTrue(
            self.js(
                '(()=>{const s=document.querySelector(\'[data-key="dl:empty"] summar'
                "y');return s.textContent.includes('nothing planned')&&!s.querySele"
                "ctor('.wide');})()"
            )
        )
        self.assertTrue(
            self.js(
                "(()=>{const t=document.querySelector('[data-key=\"task:finished\"]')"
                ";return t.textContent.includes('(recorded)')&&!t.textContent.inclu"
                "des('Commit cut');})()"
            )
        )
        self.assertTrue(
            self.js(
                "[...document.querySelectorAll('.badge.long')]"
                ".some(b=>b.textContent==='over 1 h at P80')"
            )
        )
        self.assertTrue(
            self.js(
                '[...document.querySelectorAll(\'[data-trim="open"]'
                '[data-v="none"] .what\')]'
                ".some(x=>x.textContent==='The original scope wording')"
            )
        )
        self.assertTrue(
            self.js(
                'document.querySelector(\'[data-g="cap"][data-v="1"]\')'
                ".textContent.includes('1 (now)')"
            )
        )
        self.assertFalse(
            self.js(
                "document.querySelector('[data-key=\"task:finished\"] .tbody')"
                ".textContent.includes('(median)')"
            )
        )
        self.assertTrue(self.js("document.querySelector('.runnow .el').classList.contains('over')"))
        self.js('document.querySelector(\'[data-g="policy"][data-v="aggr"]\').click()')
        self.assertEqual(
            self.js(
                "(()=>{const t=document.querySelector('[data-key=\"task:agent\"]');re"
                "turn [...t.querySelectorAll('dt')].find(d=>d.textContent==='Commit"
                " cut').nextElementSibling.textContent;})()"
            ),
            "2 min at aggressive P30",
        )
        self.js(
            "document.querySelector('#reset').click();document.querySelector('["
            'data-g="cap"][data-v="2"]\').click();document.querySelector(\'[data-'
            'add="open"][data-v="as"]\').click()'
        )
        self.assertAlmostEqual(
            self.js("AgentpacePanel.simulate(AgentpacePanel.getState()).out['task.agent'].end[1]"),
            6.25,
        )
        self.assertTrue(
            self.js(
                "document.querySelector('[data-sum=\"process\"]').value.startsWith('C"
                "ombined estimate')"
            )
        )
        self.assertTrue(
            self.js("document.querySelector('#sheetsum').textContent.includes('Combined estimate')")
        )
        self.assertTrue(
            self.js(
                "document.querySelector('#runnow h1').textContent.includes('Combined estimate')"
            )
        )

        self.js(
            "document.querySelector('#reset').click();"
            "document.querySelectorAll('.dsec').forEach(d=>d.open=true)"
        )
        self.assertTrue(
            self.js(
                "[...document.querySelectorAll('.track .tri .c:first-child')]"
                ".every(c=>c.scrollWidth<=c.clientWidth)"
            )
        )

    def test_client_caps_after_scope_and_labels_remaining(self):
        # why: combined changes use client scheduling instead of a precomputed single-option pass.
        # catches: moving the client cap before the scope factor or showing todo elapsed zero.
        rows = [
            local_runs.make_row(
                start=-10000,
                end=-10000 + v,
                model="sol",
                kind="implementation",
                project=".",
                session=str(v),
            )
            for v in (6000, 6600, 7200)
        ]
        plan = dict(
            deliverables=[
                dict(
                    id="open",
                    name="Work",
                    scope={"add": {"s": dict(wording="Extra work", factor=1.45)}},
                )
            ],
            tasks=[
                dict(
                    id="agent", model="sol", kind="implementation", status="running", started_at=0
                ),
                dict(id="later", type="wait", seconds=5, basis="test"),
            ],
        )
        self.open_panel(plan, rows, dict(clock="24h", forecast_method="reference"), 100)
        self.assertFalse(
            self.js(
                "document.querySelector('[data-key=\"task:agent\"]').textContent."
                "includes('Planning bound reached')"
            )
        )
        self.js(
            'document.querySelector(\'[data-g="cap"][data-v="2"]\').click();docum'
            'ent.querySelector(\'[data-add="open"][data-v="as"]\').click()'
        )
        self.assertTrue(
            self.js(
                "document.querySelector('[data-key=\"task:agent\"]').textContent."
                "includes('Planning bound reached')"
            )
        )
        self.assertEqual(
            self.js("AgentpacePanel.simulate(AgentpacePanel.getState()).out['task.agent'].end[2]"),
            120,
        )
        self.assertTrue(
            self.js(
                "document.querySelector('[data-key=\"task:agent\"]').textContent.incl"
                "udes('Median remaining')"
            )
        )
        self.assertTrue(
            self.js(
                "document.querySelector('[data-key=\"task:agent\"]').textContent.incl"
                "udes('P80 remaining')"
            )
        )
        self.assertFalse(
            self.js(
                "document.querySelector('[data-key=\"task:later\"]').textContent.incl"
                "udes('Elapsed')"
            )
        )

    def test_narrow_badges_warnings_and_scope_reply(self):
        # why: these visible guarantees previously survived mutation of the shipped page.
        # catches: inline narrow badges, unescaped warnings, missing prefix or stale scope header.
        plan, rows, config, now = review_case()
        config["running_tail_seconds"] = 4980
        warning = '<svg onload="window.warningExecuted=1"></svg> visible warning'
        self.open_panel(plan, rows, config, now, warnings=[warning])
        self.assertEqual(self.js("document.querySelector('.warnbox li').textContent"), warning)
        self.assertIsNone(self.js("window.warningExecuted"))
        self.assertEqual(
            self.js("document.querySelector('.tail-policy').textContent"),
            "Running tasks are planned to at most 1 h 23 min more",
        )
        for width in (360, 411):
            self.browser.call(
                "Emulation.setDeviceMetricsOverride",
                dict(width=width, height=900, deviceScaleFactor=1, mobile=False),
                self.session,
            )
            self.js("document.querySelectorAll('details').forEach(d=>d.open=true)")
            self.assertGreater(self.js("document.querySelectorAll('.slow-narrow .slow').length"), 0)
            self.assertTrue(
                self.js(
                    "[...document.querySelectorAll('.slow-narrow .slow')].every(b=>{"
                    "const r=b.getBoundingClientRect(),s=b.closest('summary')."
                    "querySelector('.row').getBoundingClientRect();"
                    "return r.height>0&&r.top>=s.bottom&&"
                    "r.right<=document.documentElement.clientWidth})"
                )
            )
        self.js('document.querySelector(\'[data-add="open"][data-v="as"]\').click()')
        self.assertIn("scope changes", self.js("document.querySelector('#sheetsum').textContent"))
        self.assertNotIn("as planned", self.js("document.querySelector('#sheetsum').textContent"))
        self.js('document.querySelector(\'[data-g="cap"][data-v="2"]\').click()')
        self.assertIn(
            "Combined estimate. Commit",
            self.js("document.querySelector('[data-sum=\"open\"]').value"),
        )

    def test_trim_only_deliverable_renders_scope_header_and_reply(self):
        # why: a trim definition must work without any add definitions.
        # catches: dereferencing absent scope.add or treating a trim-only proposal as planned.
        plan, rows, config, now = review_case()
        plan["deliverables"][0]["scope"] = {
            "trim": {"s": dict(wording="Keep the core", factor=0.5)}
        }
        self.open_panel(plan, rows, config, now)
        self.assertEqual(self.js("document.querySelectorAll('[data-add=\"open\"]').length"), 0)
        before = self.js(
            "AgentpacePanel.simulate(AgentpacePanel.getState()).out['task.agent'].end[1]"
        )
        self.js('document.querySelector(\'[data-trim="open"][data-v="s"]\').click()')
        self.assertIn("scope changes", self.js("document.querySelector('#sheetsum').textContent"))
        self.assertNotIn("as planned", self.js("document.querySelector('#sheetsum').textContent"))
        self.assertIn(
            "Scope: trim small: Keep the core",
            self.js("document.querySelector('[data-sum=\"open\"]').value"),
        )
        self.assertAlmostEqual(
            self.js("AgentpacePanel.simulate(AgentpacePanel.getState()).out['task.agent'].end[1]"),
            before / 2,
        )
        self.js('document.querySelector(\'[data-g="cap"][data-v="2"]\').click()')
        self.assertIn(
            "Combined estimate", self.js("document.querySelector('#sheetsum').textContent")
        )
        self.assertIn(
            "agents at once 2", self.js("document.querySelector('#sheetsum').textContent")
        )

    def test_limit_labels_agree_in_tail_badge_and_warning(self):
        # why: the same configured policy must not change units between visible surfaces.
        # catches: the badge using raw fractional hours or the warning keeping hour-only text.
        for seconds, label, running_limit in (
            (86400, "1 d", None),
            (1209600, "14 d", None),
            (90061, "1 d 1 h 1 min 1 s", None),
            (5000, "1 h 23 min 20 s", None),
            (86400, "1 d", 5000),
        ):
            plan = dict(tasks=[dict(id="next", type="wait", seconds=seconds + 60, basis="test")])
            row = local_runs.make_row(
                start=-seconds - 2,
                end=-1,
                model="sol",
                kind="implementation",
                project=".",
                session="long",
            )
            config = {"max_task_seconds": seconds}
            rows = [row]
            tail_label = label
            if running_limit is not None:
                config["running_tail_seconds"] = running_limit
                tail_label = "1 h 23 min 20 s"
                # This observation exceeds the tail, but not the task/history limit.
                rows.append(
                    local_runs.make_row(
                        start=-5002,
                        end=-1,
                        model="sol",
                        kind="implementation",
                        project=".",
                        session="between",
                    )
                )
            self.open_panel(plan, rows, config, 0)
            self.assertEqual(
                self.js("document.querySelector('.tail-policy').textContent"),
                f"Running tasks are planned to at most {tail_label} more",
            )
            self.assertEqual(
                self.js("document.querySelector('.badge.long').textContent"), f"over {label} at P80"
            )
            self.assertEqual(
                self.js(
                    "[...document.querySelectorAll('.warnbox li')]"
                    ".filter(w=>w.textContent.includes(' timing runs over '))"
                    ".map(w=>w.textContent)"
                ),
                [f"1 timing runs over {label} screened from forecasts; observations retained"],
            )

    def test_duration_rounds_before_choosing_minutes_or_hours(self):
        # why: crossing the rounded hour boundary should not display a contradictory 60 min.
        # catches: selecting the unit before rounding, or forcing estimates into days.
        self.open_panel(*review_case())
        self.assertEqual(
            self.js("[null,0,0.4,0.6,59.4,59.6,60,1440].map(dur)"),
            ["—", "0 min", "0 min", "1 min", "59 min", "1.0 h", "1.0 h", "24.0 h"],
        )

    def test_hour_precision_uses_unrounded_minutes(self):
        # why: rounding minutes first must not shift a forecast by a tenth of an hour.
        # catches: double rounding on either side of the hour-tenth boundaries.
        self.open_panel(*review_case())
        self.assertEqual(
            self.js("[62.5,62.6,62.7,62.8,62.9,69.1,69.2,69.3,69.4].map(dur)"),
            ["1.0 h"] * 5 + ["1.2 h"] * 4,
        )
