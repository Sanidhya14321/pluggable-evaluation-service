"""How accurate is the evaluator itself? A seeded fault-injection benchmark.

For a plugin, a *scenario* is a synthetic target: for every case of a real published test set it
returns an observation that is either clean (what a correct system would return) or carries one
known, injected defect. The expected verdict of each check is written down with the scenario,
before anything runs. The plugin's real checks then run through the real core runner (real
thresholds, error wrapping, decision), and every verdict is compared with its expectation.

What it measures: does each check catch the defect it is meant to catch (sensitivity), stay
quiet on clean cases (specificity), say N/A where a check cannot apply, and does the run-level
decision certify the clean target and reject every faulty one. What it does not measure: the
quality of labels produced upstream of the checks (e.g. an LLM judge), or checks whose input is
the test data rather than the target (drift); those are listed in the report as not measured."""
