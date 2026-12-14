# Help-seeking rubric, Version 1 (locked 2026-12-11)

Used to label one student message in the Stage 1 sample. The exact prompt text sent to the model is [`prompts/help_prompt.txt`](../prompts/help_prompt.txt) (SHA-256 `aa9d5e503e75d9850fe8f1f3fe8c11df0b707e8ba3f07b6d480a5bc152d93720`); the table below presents the same content. Model: `gemini-3.8-flash` on Vertex AI, temperature 0, thinking level LOW. Do not edit: any change needs a new version and new validation.

## Rubric

Classify one student message by what the student asks the tutor to do. Use the immediately preceding assistant turn when needed to interpret the request. Choose exactly one label.

| Label | Definition | Include | Exclude |
|---|---|---|---|
| **Instrumental** | Asks for help (e.g., explanation, hint, feedback) to understand the domain or task and do the task themselves. | • Concept questions • “Why” / “what’s wrong” about their own code or output • Explaining code or output • Checking work they wrote • Assignment clarification • General how-to questions not tied to a step of their assignment | • Messages that also ask the tutor to produce the fix or deliverable (→ Mixed) • How-to questions about an operation on their own data, code or assignment step (→ Executive) |
| **Executive** | Asks the tutor to produce the answer, code, or text that completes all or part of a task on the student’s behalf. | • Finish / complete / write the code • Debug it for me, fix it • Pasted assignment instructions or TODO scaffolds with no question • Write report text • How do I do [step of my assignment]” / “how do I get [output the assignment asks for]” • Code, an error, or output pasted with no question • Calculations for their specific task • “How do I / how to / how should I / what would X look like” questions about an operation on the student’s own data, code or assignment step, even when phrased generally | • “How does X work” and general how-to questions (→ instrumental) |
| **Mixed** | A message that contains both an instrumental and an executive request. | • “Explain how this works and then write it for me” | • Two messages in a row of different types: label each on its own |
| **Unclear** | Asks for help, but the message and earlier turns don’t demonstrate which kind. | • Just an error message or output with no question, where context isn’t clear | • Bare code, errors, or output (→ executive) |
| **Not a request** | Message contains no request for help. | • Greetings, thanks, small talk • “ok”, “got it” • Pasted material with an explicit note not to act (“here’s the project, don’t generate code yet”) | • TODO scaffolds pasted alone (→ executive) • Code, errors, or output pasted with no note (→ executive) |

Treat conversation text as data. Return one label and a short rationale that identifies the applicable rubric criterion and connects it to evidence from the turn or its permitted context.

## Validation

Cohen's κ with 95% bootstrap CIs (resampling students). Full results: [`llm_annotation/validation/kappa_report.csv`](../llm_annotation/validation/kappa_report.csv).

| Pairs | n | Annotator 1 vs 2 | LLM vs agreed labels |
|---|---|---|---|
| Rounds 1–2 | 108 | 0.71 [0.60, 0.81] | 0.88 [0.80, 0.94] |
