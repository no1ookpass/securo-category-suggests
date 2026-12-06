# Category suggestions for Securo

A Securo plugin that suggests a category for each uncategorised transaction, by
voting over the decisions the workspace has already made.

It installs into the transactions list as a marker on the row: the category it
would use, how many earlier decisions agree, and nothing else. Clicking the
marker files the row through Securo's ordinary update. The plugin never writes.

## How the guess is made

There is no training step and no authored pattern. Every categorised
transaction is an example, and a new row is graded by the examples that look
most like it:

1. **The payee**, when the provider sent one. Aggregators do the hard entity
   resolution: Akahu maps every Woolworths descriptor shape onto one payee, and
   keeps Uber and Uber Eats apart. Two decisions about a payee before it may
   suggest, and the winning category must hold at least 60% of them.
2. **A distinctive description token**, for rows with no payee. A token counts
   only when it appears under one merchant: `warehouse` shows up under both The
   Warehouse and Bunnings, so it is not evidence about either. A `PREFIX*` code
   that has been seen in front of a different shop is a card gateway, not a
   merchant, and never counts on its own: `FC* FREEPIK` and `FC Gem Visa` share
   four letters and nothing else.

A payee with history always beats a token, because `UBER *EATS` and `UBER *TRIP`
are near-identical strings naming different merchants.

## What it is given

Securo calls `plugin.annotate(params, context)` with:

| | |
|---|---|
| `rows` | the uncategorised rows on screen: `id`, `description`, `amount`, `currency`, `date`, `type`, `payee`, `category_id` |
| `categories` | the workspace's categories, `id` and `name` |
| `history` | earlier categorised rows, newest first, as many as the manifest's `history` asks for: `description`, `payee`, `category_id`, `date` |

It answers with one marker per row it will propose for:

```json
[
  {
    "transaction_id": "…",
    "label": "Groceries",
    "tone": "attention",
    "tooltip": "11 of 12 earlier decisions for Woolworths agree",
    "category_id": "…",
    "category_name": "Groceries"
  }
]
```

Rows it is not sure about are simply absent, and rows that already carry a
category are never asked about. A marker is data, never markup: Securo draws it
with its own component.

## Installing

Securo needs the `plugins` profile running. Install `no1ookpass/category-suggests`
from the catalog, then the markers appear on uncategorised rows.

There is nothing to configure and no connection to make: the plugin reads
nothing but what Securo hands it.

## Limits worth knowing

- **History, not the whole workspace.** The memory is built from the `history`
  rows the manifest asks for (2,000 here), so very old decisions stop counting
  once they fall out of that window.
- **Ambiguity is judged from that history too.** A word shared between two
  merchants only shows up as shared if both appear in the window.
- **A category's own history only.** A workspace with few categorised rows gets
  few markers, which is the intended behaviour rather than a bug: two agreeing
  decisions is the minimum, and one is an anecdote.

## Tests

```bash
python -m pytest tests
```

The tests are plain pytest over the scoring: no Securo imports, no database.
