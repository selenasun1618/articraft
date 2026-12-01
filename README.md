# Articraft LEGO

Build LEGO assemblies from a prompt with the internal Codex CLI agent. Articraft searches a local Rebrickable catalog, prepares meshes from LDraw, and checks whether U.S. Brick Owl sellers list enough pieces to build the compiled model.

## Set up

Use Python 3.12, a recent `uv`, and a signed-in [Codex CLI](https://learn.chatgpt.com/docs/codex/cli).

```sh
uv sync --locked
uv run articraft init
```

Set `ARTICRAFT_CODEX_MODEL` to a model available in your Codex CLI and `BRICKOWL_API_KEY` to your [Brick Owl API key](https://www.brickowl.com/user/api_keys) in `.env`.

Enable **Wishlist/Collection View/Edit** on the key to use the viewer’s **Buy on Brick Owl** button. Articraft creates a private wishlist in the account that owns the key and opens it in your browser.

Place the [Rebrickable CSV export](https://rebrickable.com/downloads/) in `data/lego/rebrickable_catalog/` and the [LDraw parts library ZIP](https://library.ldraw.org/updates) at `data/lego/ldraw-complete.zip`. `ARTICRAFT_LEGO_CATALOG_DIR` and `ARTICRAFT_LEGO_LDRAW_LIBRARY` override those paths.

Keep `studio_connectivity_parts.csv` in the `lego/` directory under your Articraft data root. Articraft indexes Rebrickable parts whose mesh LDraw ID appears in this list. It rebuilds the index whenever the Rebrickable export or Studio list changes. [Studio connectivity CSV](https://github.com/selenasun1618/articraft/blob/main/data/lego/studio_connectivity_parts.csv)

## Build a model

```sh
uv run articraft generate "Build a two-color LEGO bridge with red piers and a blue deck."
```

The internal agent uses LEGO tools to find, preview, stock-check, and prepare parts. It authors `model.py` with managed OBJ meshes. Articraft compiles the model, sends an isometric render back to the agent, and builds a bill of materials from the compiled links and their prepared mesh provenance.

A successful run requires a render of the latest compiled revision and enough verified new and used pieces on every BOM line. Articraft counts lots from U.S.-based Brick Owl sellers shipping to the U.S. Its 300-lot response cap makes a full result a lower bound. That still proves availability when the returned quantity meets the requirement. A failed stock check leaves a staged draft and reports the affected parts. [Brick Owl availability API](https://www.brickowl.com/api_docs#availability)

## Inspect or revise an assembly

```sh
uv run articraft library list
just viewer
uv run articraft fork <record-id> "Make the deck longer."
uv run articraft rerun <record-id>
```

The active revision contains `model.py`, prepared OBJ inputs with LDraw attribution, and `lego/render.png`, `lego/bom.json`, and `lego/stock.json`. The viewer links to these from the record's metadata panel. Articraft serves the compiled URDF and its meshes from its materialization cache. A new generation or edit needs a fresh compile, render, and stock check.

Articraft runs `model.py` as Python during compilation. Compile local records from sources you trust.

## Development

```sh
uv sync --locked --group dev
uv run ruff check .
uv run pytest -q
```

See [repository guidelines](AGENTS.md), [contributing](CONTRIBUTING.md), and the [security policy](SECURITY.md). The original Articraft research code is described in the [paper](https://arxiv.org/abs/2605.15187). Repository code is licensed under [Apache 2.0](LICENSE). Prepared mesh provenance records the applicable [LDraw library licenses](https://library.ldraw.org/documentation/licenses-and-legal/ldraworg-contributor-agreement).
