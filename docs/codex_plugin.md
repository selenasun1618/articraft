# Codex CLI for Articraft

Articraft invokes the local Codex CLI from its own generation harness. Install the current [Codex CLI](https://learn.chatgpt.com/docs/codex/cli), sign in, and set `ARTICRAFT_CODEX_MODEL` to an available model ID in Articraft's `.env`.

```sh
uv run articraft generate "Build a two-color LEGO bridge with red piers and a blue deck."
```

The harness supplies the LEGO tools, manages `model.py`, and passes previews into the agent's conversation. The completed record includes the compiled model, part list, and live stock audit. See the [setup guide](../README.md) for local data and the Brick Owl key.
