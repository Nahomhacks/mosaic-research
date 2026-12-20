import json
import unittest

from mosaic.domain import initial_case_state
from mosaic.render import render_state


class RenderTests(unittest.TestCase):
    def test_json_state_packet_round_trips_losslessly(self) -> None:
        state = initial_case_state("TEST", company="A: quoted company")
        rendered = render_state(state, format_name="json")
        self.assertEqual(json.loads(rendered)["MOSAIC_CASE_STATE"], state)

    def test_yaml_packet_contains_required_root_and_quoted_unknowns(self) -> None:
        rendered = render_state(initial_case_state("TEST"), format_name="yaml")
        self.assertTrue(rendered.startswith("MOSAIC_CASE_STATE:\n"))
        self.assertIn('  ticker: "TEST"', rendered)
        self.assertIn('  thesis_version: "v0.1"', rendered)
        self.assertIn('  evidence_ids: []', rendered)


if __name__ == "__main__":
    unittest.main()
