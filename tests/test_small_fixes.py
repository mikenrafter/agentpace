"""A plan's model read as its family (R1), the rows' weeks beside every range (R2), and the README's
bound for the one-in-ten mark (R3). Synthetic rows only; nothing here came from a real run."""

import dataclasses
import unittest

from agentpace import estimate
from tests.synthetic import dataset

FAMILY = "claude-opus-5-5"
FAMILY_NOTE = (
    "model read as its public family for {tasks}: rows store the family, so a dated, dotted or "
    "provider-prefixed id is looked up under it."
)


def plan_document(model, **extra):
    return {
        "agent_cap": 2,
        "model": model,
        "tasks": [
            {"id": "a", "kind": "feature"},
            {"id": "b", "kind": "review", "depends_on": ["a"]},
        ],
        **extra,
    }


class ModelFamily(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = estimate.fit(dataset(sessions=30))

    def plan(self, document):
        tasks, cap = estimate.tasks_from_json(document)
        return tasks, estimate.estimate(self.model, tasks, cap, draws=500)

    def test_dated_dotted_and_prefixed_ids_reach_the_family_cell(self):
        for written in (
            "claude-opus-5-5-20261001",
            "claude-opus-5.5",
            "anthropic/claude-opus-5-5",
            "us.anthropic.claude-opus-5-5-20261001-v1:0",
            "Claude-Opus-5-5",
        ):
            with self.subTest(written=written):
                tasks, plan = self.plan(plan_document(written))
                self.assertEqual([task.model for task in tasks], [FAMILY, FAMILY])
                self.assertTrue(all(task.model_as_family for task in tasks))
                self.assertEqual(
                    [task.cell for task in plan.tasks],
                    [f"feature x normal x {FAMILY}", f"review x low x {FAMILY}"],
                )
                self.assertTrue(all(task.n > 0 for task in plan.tasks))
                self.assertIn(
                    FAMILY_NOTE.format(tasks=f"a ({FAMILY}), b ({FAMILY})"), plan.warnings
                )

    def test_the_family_gives_the_canonical_output_plus_one_warning(self):
        _, canonical = self.plan(plan_document(FAMILY))
        _, dated = self.plan(plan_document("claude-opus-5-5-20261001"))
        note = FAMILY_NOTE.format(tasks=f"a ({FAMILY}), b ({FAMILY})")
        self.assertEqual(dated.warnings, (*canonical.warnings, note))
        self.assertEqual(dataclasses.replace(dated, warnings=canonical.warnings), canonical)

    def test_a_canonical_id_gives_no_warning(self):
        tasks, plan = self.plan(plan_document(FAMILY))
        self.assertFalse(any(task.model_as_family for task in tasks))
        self.assertFalse(any(note.startswith("model read as") for note in plan.warnings))

    def test_a_string_with_no_known_family_stays_as_written(self):
        for written in ("my-house-model", "other", "Mystery Model 7"):
            with self.subTest(written=written):
                tasks, plan = self.plan(plan_document(written))
                self.assertEqual([task.model for task in tasks], [written, written])
                self.assertFalse(any(task.model_as_family for task in tasks))
                self.assertFalse(any(note.startswith("model read as") for note in plan.warnings))

    def test_nothing_is_mapped_to_other(self):
        for written in ("my-house-model", "arn:aws:bedrock:custom", "x"):
            with self.subTest(written=written):
                tasks, _ = estimate.tasks_from_json(plan_document(written))
                self.assertNotIn("other", [task.model for task in tasks])

    def test_task_level_models_are_read_too_and_named_per_task(self):
        document = plan_document(FAMILY)
        document["tasks"][1]["model"] = "openai/gpt-6.2-sol"
        document["tasks"].append({"id": "c", "kind": "docs", "model": None})
        tasks, plan = self.plan(document)
        self.assertEqual([task.model for task in tasks], [FAMILY, "gpt-6.2-sol", None])
        self.assertIn(FAMILY_NOTE.format(tasks="b (gpt-6.2-sol)"), plan.warnings)

    def test_the_warning_never_quotes_the_written_id(self):
        _, plan = self.plan(plan_document("acme-proxy/claude-opus-5-5-20261001"))
        self.assertFalse(any("acme" in note for note in plan.warnings))


if __name__ == "__main__":
    unittest.main()
