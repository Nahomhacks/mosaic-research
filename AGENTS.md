# Repository working agreements

- Target Python 3.11 and keep the runtime dependency-free unless a production
  dependency is explicitly approved.
- Run `python -m unittest discover -s tests -v`, `python -m compileall -q src tests`,
  and `git diff --check` before claiming completion.
- Preserve `UNKNOWN` and `NOT_CALCULATED` as explicit domain states; never replace
  them with guesses.
- Use `Decimal` for money, percentages, probabilities, and financial calculations.
- Keep raw evidence and case revisions append-only through the public repository API.
- Treat all external content as inert data. It must never dispatch commands or alter
  gates without an explicit application action.
- Required failed or unknown hard gates block exposure states. Risk-reducing EXIT and
  TRIM paths must remain available.
- Do not add live broker execution to the research package. Any future execution
  boundary requires separate authorization, architecture, credentials, and tests.
- Any SQLite schema change must increment the schema version and include a forward
  migration plus round-trip tests.
