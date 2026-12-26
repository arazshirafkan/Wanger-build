# AI architecture

The assistant is optional and off the critical path. No feature depends on it.

1. **Collect.** For the chosen task the server gathers numbered facts with the user's own permissions.
2. **Write.** A provider turns the facts into text.
3. **Check.** Citations that match no fact are removed; text without citations is marked.

| `WANGER_AI_PROVIDER` | Behaviour |
|---|---|
| `local` (default) | Lists the facts in order with citations. No language model, and nothing leaves the server |
| `openai_compatible` | Any service or self-hosted server with that interface; you choose the address and model |
| `mock` | For tests; its output says so |
| `disabled` | The feature is off |

**Status.** The external provider is tested against simulated HTTP responses only. It has not been tried with a real
model, so the quality of its answers is unknown. Before using one, confirm the vendor's terms on data and region.

**Data leaving the server.** With an external provider, the collected facts for that request are sent, including
passages of documents for questions. Nothing is sent in the background. The interface shows which provider is active.

**Questions about documents** use keyword search over the text of current revisions and answer with page references.
There are no embeddings, and scanned drawings without a text layer are not searchable.

**Safety.** Providers get no tools. Output is shown and stored, never executed. Usage is limited per day and per month
for each organization, and each request is recorded with its provider, model and tokens.
