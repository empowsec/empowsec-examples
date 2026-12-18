# Contributing

Thank you for helping. Bug reports, fixes and new recipes are welcome.

## Rules for recipes

- One folder per recipe with `README.md` (what it does, scopes, setup, schedule, sample output,
  troubleshooting), `.env.example` when it needs secrets, and offline tests when it has logic.
- Use only operations of the public API description (`spec/empowsec-api.yaml`) and add the recipe to
  `catalog.json` with the operations and scopes it uses; `tests/test_spec_parity.py` checks both.
- Secrets only from environment variables or a secret store; never print them.
- Anything that changes data, sends messages or posts somewhere needs a dry run.
- Keep it short and readable: a recipe is meant to be copied and adapted.
- ASCII text, LF line endings, the MIT notice (`Copyright (c) 2026 EmpowSec Corporation. MIT
  License.`) at the top of each source file. Example data uses `example.com` addresses and fictional
  names such as Jane Example.

## Checks

```bash
pytest                                           # Python recipes and repository checks
ruff check . && ruff format --check . && mypy
cd weekly-risk-summary-slack && npm run typecheck && npm test
powershell -NoProfile -File overdue-training-reminder/tests/Send-OverdueTrainingReminder.Tests.ps1
```

Tests never call the real API: they answer requests from the examples in the API description.

## Pull requests

Describe what the change does and how you tested it. By contributing you agree that your
contribution is licensed under the MIT License of this repository. Please follow the
[code of conduct](CODE_OF_CONDUCT.md).
