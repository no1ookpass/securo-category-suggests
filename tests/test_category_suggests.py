"""What the annotator is allowed to say, and when it says nothing."""

from __future__ import annotations

from category_suggests import Plugin, build_memory, normalise_tokens, star_prefix_merchants

SWIM = "cat-swim"
GROCERIES = "cat-groceries"
FUEL = "cat-fuel"
WORK = "cat-work"
SHOPPING = "cat-shopping"

CATEGORIES = [
    {"id": GROCERIES, "name": "Groceries"},
    {"id": FUEL, "name": "Transport"},
    {"id": SWIM, "name": "Education"},
    {"id": WORK, "name": "Work Expenses"},
    {"id": SHOPPING, "name": "Shopping"},
]


def call(rows, history, categories=CATEGORIES):
    return Plugin().annotate({"rows": rows, "history": history, "categories": categories}, None)


def history_of(*entries):
    return [
        {"description": description, "payee": payee, "category_id": category_id, "date": "2026-01-01"}
        for description, payee, category_id in entries
    ]


def row(row_id="t1", description="", payee=None, category_id=None):
    return {
        "id": row_id,
        "description": description,
        "payee": payee,
        "category_id": category_id,
        "amount": -10.0,
        "currency": "NZD",
        "date": "2026-12-01",
    }


def test_a_payee_with_history_is_proposed():
    marks = call(
        [row(description="Z ENERGY KILBIRNIE", payee="Z Energy")],
        history_of(("Z ENERGY KILBIRNIE", "Z Energy", FUEL), ("Z ENERGY NEWTOWN", "Z Energy", FUEL)),
    )
    assert len(marks) == 1
    mark = marks[0]
    assert mark["transaction_id"] == "t1"
    assert mark["label"] == "Transport"
    assert mark["category_id"] == FUEL
    assert mark["tone"] == "attention"
    assert mark["tooltip"] == "2 of 2 earlier decisions for Z Energy agree"


def test_one_decision_is_not_enough():
    assert call([row(payee="Z Energy")], history_of(("Z", "Z Energy", FUEL))) == []


def test_a_split_majority_below_the_share_abstains():
    # Two of three is 0.67 and suggests; two of four is 0.5 and does not.
    three = history_of(("a", "Shop", GROCERIES), ("b", "Shop", GROCERIES), ("c", "Shop", FUEL))
    assert len(call([row(payee="Shop")], three)) == 1
    four = history_of(
        ("a", "Shop", GROCERIES), ("b", "Shop", GROCERIES), ("c", "Shop", FUEL), ("d", "Shop", FUEL)
    )
    assert call([row(payee="Shop")], four) == []


def test_a_description_token_carries_a_row_with_no_payee():
    marks = call(
        [row(description="COUNTDOWN WGTN 4412")],
        history_of(("COUNTDOWN WGTN 4412", None, GROCERIES), ("COUNTDOWN KILBIRNIE", None, GROCERIES)),
    )
    assert [m["category_id"] for m in marks] == [GROCERIES]


def test_a_token_shared_by_two_merchants_is_not_evidence():
    history = history_of(
        ("THE WAREHOUSE ALBANY", "The Warehouse", GROCERIES),
        ("BUNNINGS WAREHOUSE", "Bunnings", FUEL),
    )
    assert call([row(description="MITRE 10 WAREHOUSE")], history) == []


def test_an_aggregator_prefix_with_several_shops_is_not_evidence():
    history = history_of(
        ("SMZ*VAPORIUM SILVERDALE", "Vaporium", FUEL),
        ("SMZ*THE AVENUE HAIR", "Avenue Hair", SWIM),
    )
    assert call([row(description="SMZ*VAPEYS SILVERDALE")], history) == []


def test_a_gateway_code_never_votes_for_itself():
    # FC* FREEPIK and FC Gem Visa are unrelated rows sharing a gateway code.
    # The second has no asterisk, so only this rule keeps them apart.
    history = history_of(
        ("FC* FREEPIK ESSENTIAL MALAGA", None, WORK),
        ("FC* FREEPIK ESSENTIAL MALAGA", None, WORK),
    )
    assert call([row(description="FC Gem Visa Gem Visa")], history) == []


def test_the_shop_behind_a_gateway_still_votes():
    history = history_of(
        ("FC* FREEPIK ESSENTIAL MALAGA", None, WORK),
        ("FC* FREEPIK ESSENTIAL MALAGA", None, WORK),
    )
    marks = call([row(description="FC* FREEPIK ANNUAL PLAN")], history)
    assert [(m["label"], m["tooltip"]) for m in marks] == [
        ("Work Expenses", "2 of 2 earlier decisions for freepik agree")
    ]


def test_a_prefix_that_names_the_shop_still_votes():
    history = history_of(
        ("MITRE10*MITRE10 ALBANY", None, SHOPPING),
        ("MITRE10*MITRE10 GLENFIELD", None, SHOPPING),
    )
    marks = call([row(description="MITRE10*MITRE10 BIRKENHEAD")], history)
    assert [m["category_id"] for m in marks] == [SHOPPING]


def test_a_categorised_row_is_left_alone():
    marks = call(
        [row(description="COUNTDOWN", payee="Woolworths", category_id=GROCERIES)],
        history_of(("COUNTDOWN", "Woolworths", GROCERIES), ("COUNTDOWN", "Woolworths", GROCERIES)),
    )
    assert marks == []


def test_a_category_the_workspace_no_longer_has_is_dropped():
    marks = call(
        [row(payee="Z Energy")],
        history_of(("a", "Z Energy", "gone"), ("b", "Z Energy", "gone")),
    )
    assert marks == []


def test_no_history_means_no_markers():
    assert call([row(payee="Z Energy")], history_of()) == []


def test_tokens_drop_settlement_noise_and_reference_codes():
    assert normalise_tokens("POS PURCHASE FC02 NZ") == frozenset()
    assert normalise_tokens("UBER EATS 4412") == frozenset({"uber", "eats"})


def test_star_prefix_pairs_name_the_shop_not_the_gateway():
    assert star_prefix_merchants("SMZ*Vapeys Silverdale") == frozenset({("smz", "vapeys")})
    # A brand's own space-delimited format is left alone.
    assert star_prefix_merchants("UBER * EATS") == frozenset()


def test_memory_counts_only_decisions_not_observations():
    memory = build_memory(
        [{"description": "COUNTDOWN", "payee": "Woolworths", "category_id": GROCERIES}],
        [{"description": "Z ENERGY", "payee": "Z Energy", "category_id": None}],
    )
    assert len(memory) == 1
    assert memory.suggest(payee="Z Energy", description="Z ENERGY") is None
