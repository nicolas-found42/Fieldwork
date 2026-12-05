import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from desk import Desk

FACT = "Mara has never left the island."
WRONG = "Mara: I visited the mainland years ago."


class StudioTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.id = self.desk.studio_action(
            {
                "action": "save_story",
                "data": {"title": "Harbor lights", "format": "script"},
            }
        )["id"]

    def current(self):
        return self.desk.studio_records(self.id)

    def act(self, action, **fields):
        return self.desk.studio_action(
            {
                "action": action,
                "id": self.id,
                "revision": self.current()["revision"],
                "data": fields,
            }
        )

    def stage(self):
        arrival = self.act(
            "add_scene", title="Arrival", body="  A boat nudges the quay.\n"
        )
        self.act("save_story_fact", name="Mara", kind="character", claim=FACT)
        fact = self.current()["facts"][0]["id"]
        first = self.current()["facts"][0]
        self.assertFalse(first["approved"])
        self.act("set_story_canon", fact=fact, approved=True)
        return arrival, fact

    def test_branches_reorder_and_export_without_changing_canon(self):
        first, fact = self.stage()
        storm = self.act("add_scene", title="Storm", body="The rain begins.")
        self.act("move_scene", scene=storm["scene"], shift=-1)
        visitor = self.act(
            "fork_scene",
            scene=first["scene"],
            branch=first["branch"],
            title="Unknown visitor",
            body=WRONG,
            references=[fact],
        )
        friend = self.act(
            "fork_scene",
            scene=first["scene"],
            branch=first["branch"],
            title="Old friend",
            body="Tomas waves from the boat.",
            references=[],
        )
        self.act("review_scene", scene=visitor["scene"], branch=visitor["branch"])
        scenes = self.current()["scenes"]
        self.assertEqual([row["title"] for row in scenes], ["Storm", "Arrival"])
        original, alternative, other = scenes[1]["branches"]
        self.assertEqual(alternative["parent"], original["id"])
        self.assertEqual(other["parent"], original["id"])
        self.assertEqual(original["body"], "  A boat nudges the quay.\n")
        [finding] = alternative["review"]["findings"]
        self.assertEqual((finding["reference"], finding["passage"]), (FACT, WRONG))
        self.assertEqual(finding["certainty"], "potential contradiction")
        self.assertIsNone(other["review"])
        self.act(
            "dismiss_continuity",
            scene=visitor["scene"],
            branch=visitor["branch"],
            finding=finding["id"],
        )
        self.act(
            "save_scene_branch",
            scene=visitor["scene"],
            branch=visitor["branch"],
            title="Unknown visitor",
            body="Mara waits for the unfamiliar visitor.",
            references=[fact],
        )
        self.act(
            "choose_scene_branch", scene=visitor["scene"], branch=visitor["branch"]
        )
        self.desk = Desk(self.root, mode="workspace")
        current = self.current()
        self.assertFalse(self.desk.state()["online"])
        self.assertIsNone(self.desk.state()["session"])
        self.assertEqual(self.desk.state()["accounts"], {})
        revised = current["scenes"][1]["branches"][1]
        self.assertFalse(revised["review_current"])
        self.assertIn(finding["id"], revised["dismissed"])
        result = self.desk.studio_export(self.id, current["revision"]).decode()
        self.assertIn("Mara waits for the unfamiliar visitor.", result)
        self.assertLess(result.index("## Storm"), result.index("## Arrival"))
        self.assertNotIn("Tomas waves", result)
        self.assertNotIn(WRONG, result)
        self.assertEqual(current["scenes"][1]["branches"][2]["id"], friend["branch"])
        self.assertEqual(len(current["facts"]), 1)
        self.assertTrue(current["facts"][0]["approved"])
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_local_model_uses_a_specific_branch_and_explicitly_selected_references(
        self,
    ):
        first, fact = self.stage()
        self.act(
            "save_story_fact",
            name="Hidden lighthouse",
            kind="location",
            claim="The tower is on a cliff.",
        )
        self.act(
            "fork_scene",
            scene=first["scene"],
            branch=first["branch"],
            title="Unselected",
            body="An unselected fire starts.",
        )
        with patch(
            "desk.generate", return_value="Mara studies the light from the shore."
        ) as model:
            generated = self.act(
                "generate_scene",
                scene=first["scene"],
                branch=first["branch"],
                title="Local draft",
                references=[fact],
                guidance="Write a quiet arrival.",
            )
        prompt = json.loads(model.call_args.args[0]["prompt"])
        self.assertIn("A boat nudges the quay.", prompt["selected_branch"])
        self.assertNotIn("unselected fire", str(prompt))
        self.assertNotIn("The tower is on a cliff", str(prompt))
        self.assertEqual(
            prompt["selected_references"],
            [{"name": "Mara", "text": FACT, "status": "approved canon"}],
        )
        scene = self.current()["scenes"][0]
        self.assertEqual(scene["chosen"], first["branch"])
        draft = next(
            row for row in scene["branches"] if row["id"] == generated["branch"]
        )
        self.assertEqual(draft["origin"], "local model")
        self.assertEqual(draft["parent"], first["branch"])
        self.assertFalse(self.current()["facts"][1]["approved"])
        self.act(
            "save_story_fact",
            scene=scene["id"],
            branch=draft["id"],
            name="Shore lights",
            kind="location",
            claim="Mara watches the shoreline.",
            quote="Mara studies the light from the shore.",
        )
        reference = self.current()["facts"][-1]
        self.assertFalse(reference["approved"])
        self.assertEqual(reference["origin"]["branch"], draft["id"])
        self.assertEqual(reference["origin"]["quote"], draft["body"])

    def test_local_continuity_suggestions_require_exact_passages(self):
        first, fact = self.stage()
        phrase = "Someone says they visited the mainland."
        self.act(
            "save_scene_branch",
            scene=first["scene"],
            branch=first["branch"],
            title="Original",
            body=phrase,
            references=[fact],
        )
        response = json.dumps(
            {
                "concerns": [
                    {"fact": fact, "passage": phrase},
                    {"fact": fact, "passage": "A completely invented quotation"},
                    {"fact": "unselected-fact", "passage": phrase},
                ]
            }
        )
        with patch("desk.generate", return_value=response):
            self.act("review_scene_model", scene=first["scene"], branch=first["branch"])
        [concern] = self.current()["scenes"][0]["branches"][0]["review"]["findings"]
        self.assertEqual(concern["certainty"], "uncertain")
        self.assertEqual(concern["passage"], phrase)
        self.assertEqual(concern["reference"], FACT)
