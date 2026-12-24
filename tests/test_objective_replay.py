"""Synthetic evidence. No installation, provider, simulator or Job store needed."""

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from embodied_runtime.objectives import Measurement, evaluate
from embodied_runtime.simulation import adaptive_protocol, gait
from embodied_runtime.simulation.replay import DIRECTION, GAIN, main, replay


def archive(run=26, forward=0.5, lateral=0.28):
    vector = [0.2, 1.5, 2.0, 0.0]
    params = dict(zip(gait.RANGES, vector, strict=True))
    source = f"RUN{run - 1}/candidate_4"
    digest = hashlib.sha256(json.dumps([vector]).encode()).hexdigest()
    protocol = adaptive_protocol()
    plan = dict(strategy="validate", engine=gait.ENGINE_VERSION, model=gait.MODEL_NAME,
                candidates=0, seed=0, sources=[source], parent_parameters=[params],
                experiment_key=f"{protocol}:{gait.ENGINE_VERSION}:validate:0:0:{digest}")
    score = forward - abs(lateral)
    row = dict(friction=0.95, forward_m=forward, lateral_m=lateral, score=score, fallen=False)
    outcome = dict(status="completed", winner="parent", improved=True, evaluation=row,
                   parent_evaluation=row.copy(), baseline=dict(friction=0.95, score=0.1),
                   check_friction=[0.7, 0.95, 1.2], check_falls=0, beats_references_everywhere=True,
                   check_scores=dict(parent=[0.3, score, 0.4], baseline=[0.2, 0.1, 0.15], idle=[0, 0, 0]))
    return dict(agent="fixture", job=6, source=source, parameters=params, simulation_only=True,
                protocol=protocol, validation_attempt=dict(run_id=run, plan=plan, outcome=outcome))


class ObjectiveTests(unittest.TestCase):
    def test_units_and_boundaries(self):
        data = {"duration": Measurement("s", 3, "clock"), "distance": Measurement("m", 2, "sensor")}
        rule = dict(metric="duration", unit="s", op="le", threshold=3)
        spec = {"version": 1, "all": [rule]}
        self.assertEqual(evaluate(spec, data)["status"], "pass")
        for change in (dict(unit="m"), dict(unit="ratio", divide_by="distance"),
                       dict(metric="duration * 2"), dict(op="=="), dict(formula="anything"),
                       dict(threshold=True), dict(threshold=float("inf")), dict(threshold=float("nan"))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate(dict(spec, all=[dict(rule, **change)]), data)

    def test_reject_invalid_objectives(self):
        for spec in (None, {}, dict(GAIN, version=True), dict(GAIN, version=2), dict(GAIN, all=[]),
                     dict(GAIN, all=GAIN["all"] * 17), dict(GAIN, any=[])):
            with self.assertRaises(ValueError):
                evaluate(spec, {})

    def test_nonpositive_denominator_and_gain_boundary(self):
        for value, expected in [(0, "unknown"), (-1, "unknown"), (0.1, "pass")]:
            facts = dict(score=Measurement("m", 0.15, "trial"),
                         baseline_score=Measurement("m", value, "baseline"))
            self.assertEqual(evaluate(GAIN, facts)["status"], expected)


class ReplayTests(unittest.TestCase):
    def test_same_evidence_different_objectives(self):
        bundle = archive()
        original = deepcopy(bundle)
        self.assertEqual(replay(bundle, GAIN)["status"], "pass")
        result = replay(bundle, DIRECTION, bundle)
        self.assertEqual(result["status"], "fail")
        self.assertEqual([c["status"] for c in result["objective"]["checks"]], ["pass", "fail"])
        self.assertEqual(result["reference"]["run"], 26)
        self.assertEqual(bundle, original)

    def test_forward_inclusive_and_signed_drift_exclusive(self):
        for x, y, expected in [(0.4, -0.039, "pass"), (0.399, 0, "fail"),
                               (0.4, 0.04, "fail"), (0.4, -0.04, "fail")]:
            with self.subTest(x=x, y=y):
                self.assertEqual(replay(archive(28, x, y), DIRECTION, archive())["status"], expected)

    def test_missing_reference_and_missing_measurements(self):
        bundle = archive(28, 0.4, 0.01)
        self.assertEqual(replay(bundle, DIRECTION)["status"], "unknown")
        outcome = bundle["validation_attempt"]["outcome"]
        del outcome["evaluation"]["lateral_m"]
        self.assertEqual(replay(bundle, DIRECTION, archive())["status"], "unknown")
        del outcome["check_scores"]["idle"]
        self.assertEqual(replay(bundle, GAIN)["status"], "unknown")
        outcome["check_scores"]["baseline"][2] = 0.4
        self.assertEqual(replay(bundle, GAIN)["status"], "fail")

    def test_validate_independently_of_summary(self):
        for changes, status in [
            (dict(check_scores={}), "unknown"), (dict(check_falls=1), "fail"),
            (dict(winner="baseline"), "fail"), (dict(improved=False), "fail"),
            (dict(beats_references_everywhere=False), "fail"),
        ]:
            bundle = archive()
            bundle["validation_attempt"]["outcome"].update(changes)
            self.assertEqual(replay(bundle, GAIN)["status"], status)

    def test_winning_reference_is_never_candidate_evidence(self):
        bundle = archive()
        outcome = bundle["validation_attempt"]["outcome"]
        outcome.update(winner="baseline", evaluation=outcome["baseline"], improved=False)
        result = replay(bundle, GAIN)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["objective"]["status"], "unknown")

    def test_refusal_is_inconclusive(self):
        bundle = archive()
        bundle["validation_attempt"]["outcome"] = dict(status="refused", phase="admission")
        self.assertEqual(replay(bundle, GAIN)["status"], "unknown")

    def test_incompatible_references(self):
        for change in (dict(agent="other"), dict(job=7), dict(protocol="old"),
                       dict(source="RUN23/candidate_1"), dict(simulation_only=False)):
            with self.assertRaises(ValueError):
                replay(archive(28), DIRECTION, dict(archive(), **change))
        for ref in (archive(29), archive(28, 0.4, 0.01)):
            with self.assertRaises(ValueError):
                replay(archive(28), DIRECTION, ref)
        ref = archive()
        ref["validation_attempt"]["outcome"]["check_scores"]["idle"][0] = 0.31
        with self.assertRaises(ValueError):
            replay(archive(28), DIRECTION, ref)

    def test_contradictory_or_invalid_evidence(self):
        for change in (dict(score=1), dict(forward_m=False), dict(lateral_m=float("nan")),
                       dict(friction=0.7), dict(fallen=0)):
            bundle = archive()
            bundle["validation_attempt"]["outcome"]["evaluation"].update(change)
            with self.assertRaises(ValueError):
                replay(bundle, GAIN)
        bundle = archive()
        bundle["parameters"]["frequency_hz"] = 1.6
        with self.assertRaises(ValueError):
            replay(bundle, GAIN)
        bundle = archive()
        bundle["validation_attempt"]["outcome"]["check_friction"].reverse()
        with self.assertRaises(ValueError):
            replay(bundle, GAIN)

    def test_cli_default_and_custom_leave_files_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input.json"
            spec = Path(temp) / "criteria.json"
            before = json.dumps(archive())
            path.write_text(before)
            spec.write_text(json.dumps(GAIN))
            for extra in ([], ["--objective", str(spec)]):
                output = io.StringIO()
                with patch("sys.argv", ["replay", str(path), "--reference", str(path), *extra]), redirect_stdout(output):
                    main()
                result = json.loads(output.getvalue())
                self.assertEqual((result if extra else result["gain"])["status"], "pass")
                self.assertEqual(path.read_text(), before)
                self.assertEqual(spec.read_text(), json.dumps(GAIN))
