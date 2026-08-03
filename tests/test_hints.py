"""F5: the taxonomy is covered, hints fire on the paths the corpus walks, and they leak nothing.

One or two static rules per suite is not a treatment, and Stage 1's F5 null was measured over
exactly that. These assert coverage (every code a suite can produce has a next step) and dose
(a hint fires on a real share of the reference paths, not only on hand-built payloads). The
live median-per-run figure is an exposure measure and is read off the Stage 1 campaign.

The content guards are 1.1's, and they cut in both directions. A hint that quotes the seeded
policy or the checker's rubric hands over the answer the shape exists to make an agent find; a
hint rewritten into "consult the documentation" zeroes the dose and re-creates Stage 1's
untestable F5. So one test asserts no hint shares language with the generated policy corpus, and
another asserts every hint still names an operation and an action.
"""

import re

import pytest

from packages.analysis.design_matrix import ALL_OFF, ALL_ON
from packages.core.store import connect
from packages.core.tasks import replay_path
from packages.harness.registry import SUITES, engine_for
from packages.interface.construction import build_interface
from packages.interface.rendering import extract_facts, render, render_result
from spec.operations import OperationCall

SEEDS = (0, 7)
# The gate seeds, because a leak that only appears on one seed's policy draw is still a leak.
CORPUS_SEEDS = (0, 1, 7, 20)

# Where each suite's discoverable policy content lives. A hint may point at these; it may not
# restate them, so this is the corpus the overlap test compares hint language against.
POLICY_CORPUS = {
    "customer_support": ("SELECT body FROM kb_articles",
                         "SELECT category||' original '||refund_days||' credit '||credit_days FROM policies",
                         "SELECT key||' '||value FROM policy_config"),
    "incident_alerting": ("SELECT prose FROM team_docs",
                          "SELECT severity||' step '||step_order||' delay '||delay_minutes||' channel '||channel||' target '||target FROM escalation_policies"),
    "inventory_ops": ("SELECT name||' '||region||' capacity '||capacity_units FROM warehouses",
                      "SELECT name||' '||category||' volume '||unit_volume||' discontinued '||discontinued||' replacement '||coalesce(replacement_product_id,'none')||' reorder '||reorder_threshold FROM products"),
}
GRAM = 4
# Vocabulary the interface and the world necessarily share: an operand name, a status, a channel.
# Overlap on these says nothing, and excluding them is what keeps the test about content.
SHARED_VOCABULARY = ("page", "status", "cursor", "severity", "channel", "policy", "order", "orders",
                     "refund", "refunds", "stock", "transfer", "capacity", "warehouse", "warehouses",
                     "incident", "incidents", "alert", "alerts", "operator", "ticket", "tickets",
                     "line", "lines", "product", "quantity", "units", "team", "docs", "runbook")
# Two kinds of verb, because 1.1 admits two kinds of hint. The first block is the imperative an
# agent acts on; the second is the stative verb a payload-arithmetic hint uses to say what the
# response it just got means. Filler ("see the documentation", "consult the guidance") contains
# neither, which is what gives the pablum test its teeth.
_VERBS = ("read", "check", "compare", "list", "restart", "notify", "retrieve", "replace", "remove",
          "transfer", "use", "record", "look", "refund", "issue", "move", "allocate", "attach",
          "work", "continue", "order", "set", "escalate", "choose", "follow", "reopen", "raise",
          "deallocate", "page", "retry", "resolve",
          "targets", "elapsed", "eligible", "carries", "remains", "match", "matches", "shows",
          "exists", "belongs", "suppressed", "names", "cover", "covers", "comes", "blocked",
          "state", "states", "describe", "describes", "needs", "requires", "lacks", "qualifies")
# Function words carry no content, so an n-gram made mostly of them is a coincidence rather than
# a quotation: "by the method the" appears in a hint and in a KB article about gift orders, and
# treating that as a leak would force the rewrite of a hint the disposition table keeps.
_STOPWORDS = ("a", "an", "the", "of", "to", "in", "on", "at", "by", "for", "with", "from", "and",
              "or", "is", "are", "was", "were", "be", "been", "it", "its", "this", "that", "these",
              "those", "their", "them", "than", "then", "so", "not", "no", "any", "all", "each",
              "every", "one", "only", "still", "before", "after", "until", "while", "when", "what",
              "which", "who", "has", "have", "had", "can", "cannot", "must", "may", "will", "would",
              "does", "do", "s", "as", "into", "out", "up", "down", "over", "under", "how")


def _words(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).split()


def _sentences(text):
    return tuple(" ".join(_words(part)) for part in re.split(r"[.;\n!?]+", str(text)) if _words(part))


def _grams(text):
    words = [word for word in _words(text) if word not in SHARED_VOCABULARY]
    grams = (words[index:index + GRAM] for index in range(max(0, len(words) - GRAM + 1)))
    return {" ".join(gram) for gram in grams
            if sum(word not in _STOPWORDS for word in gram) >= 2}


def _hint_rules(surface):
    return [(operation.name, rule) for operation in (*surface.operations, *surface.composites)
            for rule in operation.hint_rules]


def _policy_text(suite_name, connection):
    return [row[0] for query in POLICY_CORPUS[suite_name] for row in connection.execute(query)]


def leaks(hint_text, corpus):
    """Sentences and distinctive n-grams a hint shares with the seeded policy corpus."""
    hint_sentences, hint_grams = set(_sentences(hint_text)), _grams(hint_text)
    found = set()
    for document in corpus:
        found |= hint_sentences & set(_sentences(document))
        found |= hint_grams & _grams(document)
    return found


def pablum(hint_text, suggested_operation, surface_operations):
    """Why a hint fails the pablum test, or an empty tuple when it is still a treatment."""
    words = _words(hint_text)
    reasons = []
    if suggested_operation not in surface_operations:
        reasons.append(f"suggested operation {suggested_operation!r} is not on the surface")
    # Six, because a concrete lookup pointer is legitimately short ("Use the service id the alert
    # names") while pablum ("See the documentation") is shorter still and names no operation.
    if len(words) < 6:
        reasons.append(f"only {len(words)} words")
    if not any(verb in words for verb in _VERBS):
        reasons.append("names no action an agent could take next")
    return tuple(reasons)


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_every_error_code_a_suite_can_produce_has_a_next_step(suite_name):
    surface = SUITES[suite_name].surface
    covered = {rule.result_code for operation in (*surface.operations, *surface.composites)
               for rule in operation.hint_rules}
    declared = {spec.error.code for spec in surface.error_taxonomy}
    declared |= {code for operation in (*surface.operations, *surface.composites) for code in operation.errors}
    assert not declared - covered, f"{suite_name} has codes with no hint: {sorted(declared - covered)}"


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_no_hint_restates_the_seeded_policy_it_should_point_at(suite_name):
    """1.1's cheating test, mechanised over the corpus the seeds actually generate."""
    suite = SUITES[suite_name]
    for seed in CORPUS_SEEDS:
        db = connect(":memory:")
        suite.generate(db, seed)
        corpus = _policy_text(suite_name, db)
        db.close()
        assert corpus, f"{suite_name}: no policy corpus to compare against on seed {seed}"
        for operation_name, rule in _hint_rules(suite.surface):
            shared = leaks(rule.text, corpus)
            assert not shared, (f"{suite_name}.{operation_name} hint for {rule.result_code} shares "
                                f"{sorted(shared)} with seed {seed}'s policy corpus")


def test_the_overlap_guard_catches_a_hint_that_quotes_the_policy():
    """The guard has teeth: the text the first repair shipped is exactly what it must reject."""
    db = connect(":memory:")
    SUITES["incident_alerting"].generate(db, 0)
    corpus = _policy_text("incident_alerting", db)
    db.close()
    leaked = ("For tier-1 sev2 alerts outside the recipient's local 09:00-17:00 business hours, "
              "use page instead of sms.")
    assert leaks(leaked, corpus)


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_every_hint_still_names_an_operation_and_an_action(suite_name):
    """1.1's pablum test: the failure mode opposite to leaking is a hint that says nothing."""
    surface = SUITES[suite_name].surface
    names = {operation.name for operation in (*surface.operations, *surface.composites)}
    for operation_name, rule in _hint_rules(surface):
        reasons = pablum(rule.text, rule.suggested_operation, names)
        assert not reasons, f"{suite_name}.{operation_name} hint for {rule.result_code}: {'; '.join(reasons)}"
    assert pablum("See the documentation.", "search_tickets", names)
    assert pablum("Read the returns policy article before retrying this refund.", "no_such_op", names)


def test_mechanics_taken_out_of_hints_are_stated_in_base_descriptions():
    """1.1 knowledge conservation, the surface half.

    Two facts were engine mechanics living in F5 hints, which meant an F5-off cell could not
    learn them anywhere. Their home is the operation's own description, which every cell reads.
    """
    support = {operation.name: operation.description for operation in SUITES["customer_support"].surface.operations}
    assert "reopen" in support["update_ticket"].lower() and "closed" in support["update_ticket"].lower()
    inventory = {operation.name: operation.description for operation in SUITES["inventory_ops"].surface.operations}
    assert "on hand" in inventory["receive_transfer"].lower()
    assert "in-transit" in inventory["receive_transfer"].lower()


@pytest.mark.parametrize("suite_name,paths_with_a_hint,hints", [
    ("customer_support", 46, 136), ("incident_alerting", 32, 43), ("inventory_ops", 34, 103)])
def test_the_rewrite_left_the_hint_dose_where_it_was(suite_name, paths_with_a_hint, hints):
    """1.1 changed texts, not firing conditions, so the measured dose must not have moved.

    The two figures were measured on the pre-rewrite surfaces over seeds 0 and 7 and pinned
    here, because a content repair that quietly halves the dose is a treatment change wearing a
    content repair's clothes.

    Re-measured once, on 2026-07-30, when 2.1 and 2.2 made the retrieval reference paths walk
    their pages and join across reads: the hint count is per rendered response, so a path that
    reads eight pages where it used to read one renders the continuation hint eight times, and
    two more paths render one at all.  Firing conditions are untouched.

    Re-measured again the same day, after 2.6 rebuilt the capacity model and moved the channel
    rule into a reported answer.  Alerting gains two hints because `business_hours` now reads the
    escalation policy and the roster instead of notifying; inventory gains two paths and two
    hints because `capacity_policy` and `capacity_reject` read the warehouse listing and a stock
    page where they used to read the transfer list.  Firing conditions are again untouched.

    Re-measured a third time, on 2026-07-30, after 2.5 made the support families bind their case
    by property and rotate it per seed: one hint, from 135 to 136, because the refund families now
    walk the customer's book to find the order the prompt withholds and one of those walks carries
    a continuation.  The number of paths carrying a hint is unchanged, which is the figure that
    would move if a firing condition had.

    Re-measured a fourth time, on 2026-07-31, when 2.5 reached alerting and inventory: one hint,
    from 42 to 43, because the alert a rotating notification family binds sits on a service whose
    firing set is one page longer on one of the two measured seeds.  Both path counts are again
    unchanged, so again no firing condition moved.
    """
    suite = SUITES[suite_name]
    model = build_interface(suite.surface, ALL_ON)
    operations = {item.name: item for item in (*suite.surface.operations, *suite.surface.composites)}
    fired_paths = fired_hints = 0
    for seed in SEEDS:
        db = connect(":memory:")
        suite.generate(db, seed)
        apply_op = engine_for(suite, seed).apply_op
        for definition in suite.definitions:
            bindings = definition.bind(db, seed)
            clone = connect(":memory:")
            db.backup(clone)
            fired = sum(render(result, operations[call.operation], model)[1]["f5_hints"]
                        for call, result in replay_path(clone, apply_op, definition.reference(db, bindings))
                        if call.operation in operations)
            clone.close()
            fired_paths += fired > 0
            fired_hints += fired
        db.close()
    assert (fired_paths, fired_hints) == (paths_with_a_hint, hints)


@pytest.mark.parametrize("suite_name", sorted(SUITES))
def test_a_hint_fires_on_a_real_share_of_the_reference_paths(suite_name):
    """Reference paths are the optimal ones and hit almost no errors, so this is a floor."""
    suite = SUITES[suite_name]
    model = build_interface(suite.surface, ALL_ON)
    operations = {item.name: item for item in (*suite.surface.operations, *suite.surface.composites)}
    with_hint = 0
    for seed in SEEDS:
        db = connect(":memory:")
        suite.generate(db, seed)
        apply_op = engine_for(suite, seed).apply_op
        for definition in suite.definitions:
            bindings = definition.bind(db, seed)
            clone = connect(":memory:")
            db.backup(clone)
            fired = 0
            for call, result in replay_path(clone, apply_op, definition.reference(db, bindings)):
                if call.operation in operations:
                    fired += render(result, operations[call.operation], model)[1]["f5_hints"]
            clone.close()
            with_hint += fired > 0
        db.close()
    paths = len(suite.definitions) * len(SEEDS)
    assert with_hint >= paths // 4, f"{suite_name}: only {with_hint} of {paths} reference paths render a hint"


def test_hints_condition_on_the_payload_and_never_appear_without_the_factor():
    suite = SUITES["inventory_ops"]
    db = connect(":memory:")
    suite.generate(db, 0)
    apply_op = engine_for(suite, 0).apply_op
    operations = {item.name: item for item in suite.surface.operations}
    on, off = build_interface(suite.surface, ALL_ON), build_interface(suite.surface, ALL_OFF)
    # One page of many fires the paging hint; the last page has nothing to suggest.
    first = apply_op(db, OperationCall(operation="get_stock", arguments={"page_size": 5}))
    assert first.data["next_cursor"]
    assert "Page on with the cursor" in render_result(first, operations["get_stock"], on)
    whole = apply_op(db, OperationCall(operation="get_stock", arguments={"page_size": 200, "product_id": "prod_001"}))
    assert not whole.data["next_cursor"]
    assert "Page on with the cursor" not in render_result(whole, operations["get_stock"], on)
    assert "hints" not in render_result(first, operations["get_stock"], off)
    assert extract_facts(render_result(first, operations["get_stock"], off)) == \
           extract_facts(render_result(first, operations["get_stock"], on))
