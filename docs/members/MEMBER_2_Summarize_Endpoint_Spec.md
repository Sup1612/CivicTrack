# New Endpoint Request — Case Summary (for precedent-engine)

Hey — small addition to `precedent-engine`, shouldn't touch anything you've already built. I'd like to add an NLP case-summary feature to the Legal Aid and Judge dashboards, and it fits naturally in your service since you already have `ANTHROPIC_API_KEY` and `anthropic` in your `requirements.txt`.

---

## New endpoint — add to `routes.py`

```
POST /api/v1/precedent/summarize
```

### Request body

```json
{
  "case_id": "string",
  "charges": [
    { "act": "string", "section": "string", "offense_category": "string" }
  ],
  "case_notes": "string (free text, optional)"
}
```

### Response (same envelope as your other endpoints)

```json
{
  "success": true,
  "data": {
    "case_id": "string",
    "summary": "2-3 sentence plain-English summary of the charges and situation",
    "cited_sections": [
      { "section": "66C", "act": "IT_Act", "description": "Identity Theft" }
    ],
    "generated_at": "ISO timestamp"
  },
  "error": null
}
```

---

## What it should do internally

Call the Anthropic API (you already have `ANTHROPIC_API_KEY` in `config.py`) with a prompt along the lines of:

> "Summarize this case in 2-3 plain-English sentences for a legal aid worker. List the applicable statutory sections with a one-line description each. Charges: {charges}. Notes: {case_notes}."

Parse the sections back out into the `cited_sections` array.

---

## Same rules as your existing `/search` endpoint

- Call `log_action()` before returning, `action_type: "precedent_summarize"` — same pattern as your existing `precedent_search` route
- Keep the standard `{success, data, error}` envelope
- No need to touch `shared_schemas` — this doesn't need a new class, just returns a dict shape like above. (Let me know if you'd rather I add a `SummaryResult` model to `shared_schemas/models.py` — I own that file, just say the word and I'll add it same day.)

---

## Open question for you

Do you want `cited_sections` to come from the LLM's own extraction (fast, but can occasionally hallucinate section numbers), or matched/validated against your corpus for accuracy? Flagging this as your call since you know your data setup best — happy to go with whichever fits your timeline.

---

## What I'll do on my end

Wire this into a new "Case Summary" card on both the Legal Aid and Judge dashboards, calling it through the gateway like everything else — no direct calls to your service from the frontend.

No rush, whenever you get to it — just flagging early so it doesn't collide with whatever you're mid-building.
