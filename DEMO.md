Here is clean, properly formatted Markdown for `docs/example_workflow.md`:

---

# Example Workflow — Phase 1 Readout to Decision Brief

## Use Case

Convert a messy internal Phase 1 draft into a leadership-ready go/no-go brief using explicit, modular capabilities.

---

## 1. Upload Draft

Upload a Word document containing:

* Conflicting safety numbers
* Missing sample size
* Informal notes from meetings and emails
* Unclear decision framing

This represents a realistic internal R&D draft prior to governance review.

---

## 2. Plan the Transformation

Run:

```
/planner Prepare this for a leadership go/no-go discussion.
```

Planner recommends:

```
/structurer → /storyteller
```

No auto-execution.
The user explicitly selects each capability.

---

## 3. Structure the Analysis

Run:

```
/structurer Structure the draft and separate facts, risks, and unknowns.
```

Output includes:

* Objective
* Key Facts
* Evidence
* Risks / Limitations
* Open Questions
* Next Steps

The working context updates.

Purpose: impose analytical structure and surface inconsistencies before decision framing.

---

## 4. Create Decision Brief

Run:

```
/storyteller Convert this into a leadership-ready decision brief.
```

Output includes:

* Decision Question
* Recommendation
* Rationale
* What Would Change the Recommendation
* Risks / Caveats
* Immediate Next Actions

The working context updates.

Purpose: transform structured analysis into an executive-ready brief.

---

## Result

Same data.
Clear structure.
Explicit uncertainties.
Decision-ready output.

Scientists remain focused on research while the marketplace handles document transformation.
