"""Category suggestions for Securo, as a plugin.

Securo calls `plugin.annotate(params, context)` with the uncategorised rows the
viewer is looking at, the workspace's categories, and - because the manifest
asks for it - up to `history` earlier categorised rows. This answers with a
marker per row it is willing to propose a category for, and nothing for the
rest.

The guess is a vote over what the workspace already decided. There is no
training step and no authored pattern: every categorised transaction is an
example, and a new row is graded by the examples that look most like it. The
examples are the rows themselves, so a category chosen today is part of the
memory the next time it is built - nothing to retrain, nothing to invalidate.

Two indexes, consulted strongest first:

1. **payee** - the provider's merchant entity. Aggregators do the hard entity
   resolution for us: Akahu maps every Woolworths descriptor shape onto one
   payee, and keeps Uber and Uber Eats apart.
2. **description tokens** - for rows with no payee (imports, manual entries).
   Only *distinctive* tokens count: a token becomes usable evidence once
   decisions about transactions containing it agree on one category. A
   ``PREFIX*`` code that has been seen in front of a different shop is a card
   gateway and never counts, however many decisions sit behind it.

A payee with its own history always beats a token, because "UBER *EATS" and
"UBER *TRIP" are near-identical strings but different merchants.

Nothing here writes. A marker is a proposal with its evidence attached; the
person decides, and Securo files it through its ordinary update.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Optional

#: Decisions about a key before it may suggest anything at all. One is an
#: anecdote; two is a repeat, which is when "last time it was X" becomes fair.
MIN_EVIDENCE = 2
#: Share of those decisions the winning category must hold. A clear majority,
#: not purity: a shop with two legitimate uses should still suggest its
#: majority, and the count is shown so 2-of-3 is not mistaken for a pattern.
MIN_SHARE = 0.6
#: How many different payees a token may appear under before it stops counting
#: as evidence. "woolworths" only ever showed up under the Woolworths payee, so
#: it identifies that merchant; "warehouse" appears under The Warehouse and
#: Bunnings Warehouse, and letting it vote suggested Groceries for a DIY store.
MAX_TOKEN_PAYEES = 1
#: Card-processor and settlement noise that carries no identity. Place and store
#: names are deliberately absent: they are exactly the part that varies, and
#: keeping them out of the token set is what lets a brand match across suburbs.
_NOISE_TOKENS = frozenset(
    {
        "pending", "eftpos", "pos", "purchase", "payment", "paymt", "txn",
        "transaction", "tfr", "ref", "reference", "card", "visa", "debit",
        "credit", "nz", "ltd", "limited", "co", "inc", "com", "www", "http",
        "https", "help", "online",
        "to", "from", "for", "and", "the", "of", "at",
    }
)

#: Reference codes that survive the digit filter: a short letter run followed by
#: digits (``fc02``) or the reverse (``2go``). Neither identifies a merchant.
_CODE_SHAPE = re.compile(r"^[a-z]{1,3}\d+$|^\d+[a-z]{1,3}$")

_SPLIT = re.compile(r"[^0-9a-z]+")

#: ``SMZ*Vapeys``: the part before the asterisk is a card aggregator, the part
#: after it is the shop. A space before the asterisk (``UBER * EATS``) is a
#: brand's own format and is left alone.
_STAR_PREFIX = re.compile(r"(?<![0-9a-z])([a-z0-9]{2,12})\*")


def normalise_tokens(text: Optional[str]) -> frozenset[str]:
    """The tokens in a bank descriptor that identify the merchant."""
    if not text:
        return frozenset()
    tokens = _SPLIT.split(text.lower())
    return frozenset(
        token
        for token in tokens
        if len(token) > 1
        and not token.isdigit()
        and token not in _NOISE_TOKENS
        and not _CODE_SHAPE.match(token)
    )


def star_prefix_merchants(text: Optional[str]) -> frozenset[tuple[str, str]]:
    """The ``(prefix, merchant)`` pairs a descriptor contains.

    ``SMZ*Vapeys Silverdale`` and ``SMZ*The Avenue Hair`` are two unrelated
    shops billed through one aggregator. The prefix is not the shop, so it must
    not be taught as one.
    """
    if not text:
        return frozenset()
    lowered = text.lower()
    pairs = set()
    for match in _STAR_PREFIX.finditer(lowered):
        for token in _SPLIT.split(lowered[match.end():]):
            if (
                len(token) > 1
                and not token.isdigit()
                and token not in _NOISE_TOKENS
                and not _CODE_SHAPE.match(token)
            ):
                pairs.add((match.group(1), token))
                break
    return frozenset(pairs)


class Memory:
    """Counts of past decisions, indexed by payee and by distinctive token."""

    def __init__(self) -> None:
        self._by_payee: dict[str, Counter[str]] = {}
        self._by_token: dict[str, Counter[str]] = {}
        self._token_payees: dict[str, set[Optional[str]]] = {}
        self._prefix_merchants: dict[str, set[str]] = {}

    def _note_prefixes(self, description: Optional[str]) -> None:
        for prefix, merchant in star_prefix_merchants(description):
            self._prefix_merchants.setdefault(prefix, set()).add(merchant)

    def _gateways(self) -> frozenset[str]:
        """Tokens that name a card gateway rather than a shop.

        ``FC* FREEPIK`` and ``FC Gem Visa`` are unrelated rows that happen to
        start with the same gateway code, and the second has no asterisk, so
        nothing but this rule tells them apart. Once a token has been seen in
        front of a merchant that is *not itself*, the shop is the word after
        the asterisk - which is tokenised anyway - and the gateway never votes
        on its own. One such descriptor is enough: the code has already shown
        it is not the merchant.

        A prefix that names the shop (``MITRE10*MITRE10 ALBANY``) is not a
        gateway, so it keeps voting.
        """
        return frozenset(
            prefix
            for prefix, merchants in self._prefix_merchants.items()
            if any(merchant != prefix for merchant in merchants)
        )

    def add(self, category_id: str, *, payee: Optional[str], description: Optional[str]) -> None:
        """Record one confirmed decision. Every categorisation is learning."""
        if payee:
            self._by_payee.setdefault(payee, Counter())[category_id] += 1
        self._note_prefixes(description)
        for token in normalise_tokens(description):
            self._by_token.setdefault(token, Counter())[category_id] += 1
            self._token_payees.setdefault(token, set()).add(payee)

    def observe(self, *, payee: Optional[str], description: Optional[str]) -> None:
        """Note that a descriptor exists, without treating it as a decision.

        A word that turns up under more than one merchant anywhere is not
        evidence about either of them.
        """
        self._note_prefixes(description)
        for token in normalise_tokens(description):
            self._token_payees.setdefault(token, set()).add(payee)

    def __len__(self) -> int:
        return sum(sum(c.values()) for c in self._by_payee.values())

    @staticmethod
    def _vote(
        counter: Optional[Counter[str]], min_evidence: int, min_share: float
    ) -> Optional[tuple[str, float, int]]:
        """Pick a winner from a counter, or nothing if the evidence is thin."""
        if not counter:
            return None
        total = sum(counter.values())
        if total < min_evidence:
            return None
        category_id, top = counter.most_common(1)[0]
        share = top / total
        if share < min_share:
            return None
        return category_id, share, total

    def suggest(
        self,
        *,
        payee: Optional[str],
        description: Optional[str],
        min_evidence: int = MIN_EVIDENCE,
        min_share: float = MIN_SHARE,
    ) -> Optional[dict[str, Any]]:
        """A category with its evidence, or None when the memory is not sure."""
        if payee:
            counter = self._by_payee.get(payee)
            vote = self._vote(counter, min_evidence, min_share)
            if vote is not None:
                category_id, share, total = vote
                return {
                    "category_id": category_id,
                    "confidence": share,
                    "evidence": total,
                    "agreed": counter[category_id],
                    "source": "payee",
                    "matched": payee,
                }

        # No usable entity evidence: fall back to the most trustworthy single
        # token. One token, not a sum, so a row cannot accumulate evidence by
        # matching several weak tokens at once.
        best: Optional[dict[str, Any]] = None
        best_rank: tuple[int, float] = (0, 0.0)
        gateways = self._gateways()
        # Sorted, because normalise_tokens returns a set: without this the
        # winner between two equally supported tokens is decided by hash order.
        for token in sorted(normalise_tokens(description)):
            # The word in front of an asterisk names the gateway, not the shop:
            # its decisions belong to the shops behind it, and a descriptor
            # that merely starts with the same letters is not one of them.
            if token in gateways:
                continue
            if len(self._token_payees.get(token, ())) > MAX_TOKEN_PAYEES:
                continue
            counter = self._by_token.get(token)
            vote = self._vote(counter, min_evidence, min_share)
            if vote is None:
                continue
            category_id, share, total = vote
            rank = (total, share)
            if best is not None and rank <= best_rank:
                continue
            best_rank = rank
            best = {
                "category_id": category_id,
                "confidence": share,
                "evidence": total,
                "agreed": counter[category_id],
                "source": "description",
                "matched": token,
            }
        return best


def build_memory(history: list[dict[str, Any]], rows: list[dict[str, Any]]) -> Memory:
    """A memory from the decisions Securo sent, taught the open rows' shapes too.

    The open rows are only *observed*: a descriptor nobody has filed says which
    words are ambiguous, never which category they belong to.
    """
    memory = Memory()
    for row in history:
        memory.add(
            str(row.get("category_id")),
            payee=row.get("payee"),
            description=row.get("description"),
        )
    for row in rows:
        memory.observe(payee=row.get("payee"), description=row.get("description"))
    return memory


class Plugin:
    def annotate(self, params: dict, context) -> list[dict[str, Any]]:
        """A marker per uncategorised row this workspace's history can file.

        `params["rows"]` are the open rows, `params["categories"]` is the
        workspace's list with names, and `params["history"]` is what the
        manifest asked for: earlier categorised rows, newest first.
        """
        rows = params.get("rows") or []
        history = params.get("history") or []
        names = {
            str(category["id"]): category["name"]
            for category in params.get("categories") or []
        }
        if not rows or not history:
            return []

        memory = build_memory(history, rows)
        marks: list[dict[str, Any]] = []
        for row in rows:
            # A row that already has a category is not asked about; Securo
            # leaves those out, and answering for one would only repeat it.
            if row.get("category_id"):
                continue
            suggestion = memory.suggest(
                payee=row.get("payee"), description=row.get("description")
            )
            if suggestion is None:
                continue
            name = names.get(suggestion["category_id"])
            if name is None:
                # A category the workspace no longer has: nothing to propose.
                continue
            agreed, evidence = suggestion["agreed"], suggestion["evidence"]
            marks.append(
                {
                    "transaction_id": row["id"],
                    "label": name,
                    "tone": "attention",
                    "tooltip": (
                        f"{agreed} of {evidence} earlier decisions for "
                        f"{suggestion['matched']} agree"
                    ),
                    "category_id": suggestion["category_id"],
                    "category_name": name,
                }
            )
        return marks


plugin = Plugin()
