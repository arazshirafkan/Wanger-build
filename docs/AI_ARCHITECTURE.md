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

The organization must first agree to it under **Organization settings → Rules**; until then the local provider answers, whatever
the operator has configured. E-mail addresses and phone numbers are masked before sending. That is pattern matching: names
and other personal details inside free text are sent.

**Failures and cost.** Each call has a timeout and a limited number of retries with growing pauses, only for errors that can
pass. Requests are limited per person and minute, and per organization by day, by tokens per month and, if prices are set,
by money per month. If the model fails or a monthly limit is reached, the rule-based answer is shown and says so.

**Questions about documents** use keyword search over the text of current revisions and answer with page references.
There are no embeddings, and scanned drawings without a text layer are not searchable.

**Safety.** Nothing the assistant writes approves, pays, signs or decides anything: providers get no tools. Output is shown and stored, never executed. Each request is recorded with its provider, model and tokens.
