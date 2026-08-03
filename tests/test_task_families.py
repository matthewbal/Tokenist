"""The bind-by-property acceptance, for all three suites at once.

A template is a family now: the generator plants its situation by property, the binder finds the
case by query at bind time, and the case rotates with the seed. Two things have to hold for that
to have bought anything, and both are asserted here rather than assumed.

The first is that a family mints a genuinely new instance on a seed the study has never run, and
that the instance passes the whole gate. That is the capability the held-out panel consumes: it
is a set of instances minted after the treatments froze, and it is the one mechanism that
permanently answers the tuned-to-the-test objection.

The second is that extra seeds buy new instances rather than replicas. Runs of the same template
are correlated, so the effective sample size is closer to the number of distinct instances than to
the number of runs; a family that binds the same entities on every seed makes a three-seed
campaign a repeat measurement of one decision structure. `tests/test_customer_support.py` asserts
this for the support suite, which was converted first; the alerting and inventory assertions are here.
"""

import pytest

from packages.core.store import connect
from packages.core.tasks import gate_suite
from packages.harness.registry import SUITES, engine_for
from spec.tasks import TaskShape

# The seeds the gate and the campaigns use, and one the study has never touched.
GATE_SEEDS = (0, 1, 7, 20)
NEVER_USED_SEED = 41
MOVING_SHAPES = (TaskShape.POLICY_INFERENCE, TaskShape.ERROR_RECOVERY)


def _database(suite_id: str, seed: int):
    db = connect(":memory:")
    SUITES[suite_id].generate(db, seed)
    return db


def _entities(bindings: dict) -> tuple:
    """The entities a bound instance acts on, whatever the suite calls them.

    Identity is read from the operand name rather than the value, exactly as the gate's
    reachability check does, so enum operands and quantities stay out of it.
    """
    named = {name: value for name, value in sorted(bindings.items())
             if name.endswith("_id") and name != "report_key"}
    return tuple(named.items()) + (str(bindings.get("targets", "")),)


@pytest.mark.parametrize("suite_id", sorted(SUITES))
def test_every_family_mints_an_instance_on_a_never_used_seed(suite_id):
    """The whole gate, on a seed no campaign and no other test has run."""
    suite = SUITES[suite_id]
    db = _database(suite_id, NEVER_USED_SEED)
    engine = engine_for(suite, NEVER_USED_SEED)
    assert gate_suite(db, engine.apply_op, suite.definitions, NEVER_USED_SEED, suite.surface) == ()
    assert len(suite.definitions) == 30


@pytest.mark.parametrize("suite_id", ("incident_alerting", "inventory_ops"))
def test_policy_and_recovery_families_bind_different_entities_across_seeds(suite_id):
    suite = SUITES[suite_id]
    bound: dict[str, list[tuple]] = {}
    for seed in GATE_SEEDS:
        db = _database(suite_id, seed)
        for definition in suite.definitions:
            bound.setdefault(definition.template.id, []).append(_entities(definition.bind(db, seed)))
    families = [definition.template.id for definition in suite.definitions
                if definition.template.shape in MOVING_SHAPES]
    assert families
    for identity in families:
        assert len(set(bound[identity])) >= 2, f"{identity} binds the same entities on every seed"


def test_the_alerting_override_family_is_seen_on_both_sides_of_its_rule():
    """`business_hours` reports the channel a notification will actually go out on.

    The tier-1 out-of-hours rule replaces the policy's own channel with `page`, and a family whose
    point is that comparison has to be seen on both sides of it across a campaign's seeds, or the
    branch is decoration. It reported the overridden channel on every gate seed until the branch
    rotation stopped being a hash of the seed and started being indexed by it.
    """
    from packages.suites.incident_alerting.tasks import _alert_facts

    overridden = set()
    for seed in GATE_SEEDS:
        db = _database("incident_alerting", seed)
        definition = next(d for d in SUITES["incident_alerting"].definitions
                          if d.template.id == "incident.business_hours")
        bindings = definition.bind(db, seed)
        item = next(fact for fact in _alert_facts(db) if fact["alert_id"] == bindings["alert_id"])
        overridden.add(item["channel"] != item["policy_channel"])
    assert overridden == {True, False}, "the override family sits on one side of its own rule"


def test_the_inventory_capacity_family_moves_between_sites_and_products():
    """The tight site and the block that clears it are measured, not named.

    `capacity_policy` bound `wh_01` on every seed of the study, and the block it moved was
    whichever product the id arithmetic put first. Both now follow the seed's own data.
    """
    sites, blocks = set(), set()
    definition = next(d for d in SUITES["inventory_ops"].definitions
                      if d.template.id == "inventory.capacity_policy")
    for seed in GATE_SEEDS:
        bindings = definition.bind(_database("inventory_ops", seed), seed)
        sites.add(bindings["warehouse_id"])
        blocks.add(bindings["block_product"])
    assert len(sites) >= 2 and len(blocks) >= 2
