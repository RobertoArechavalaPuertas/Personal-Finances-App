---
name: verify
description: Use before saying any change to this app is done, fixed or working, and before committing or opening a pull request.
---

# Verify

Run from the repo root. If `.venv` is missing, run the setup command in `CLAUDE.md` first.

1. **Tests:** `.venv/bin/pytest -q`. All must pass.
2. **Real app:** `.venv/bin/python scripts/smoke.py`. It starts the server on a temporary database, loads the
   sample twice, creates a category and moves a payment to it. It must end with "Smoke check passed."
3. **Screens, if a page or style changed:** start the app with `FINANCES_DB` set to a temporary file, load the sample,
   and look at a screenshot at phone size (390 px wide), light and dark. Check that nothing is cut off.
4. **No private files:** `git ls-files -co --exclude-standard | grep -iE '\.(db|pem|key|csv|json)$|(^|/)\.env'`.
   Explain every line it prints; normally it prints nothing.

If `finances/bank.py` or `finances/enable_banking.py` changed, say that the live sandbox was not checked unless it was:
the tests use a fake API.

If `finances/db.py` changed, also open a database made by the previous version and check that payments, categories
and choices are still there. Never use the owner's own database for this.

If matching in `finances/sync.py` changed, also load Enable Banking's
[sample file](https://enablebanking.com/sample-data/DK-Danske_Bank-synthetic-1.json) twice, with `DKK` replaced by `EUR`.
Expect 611 new, then 0 new. Keep the file out of the repo.

Report what you checked, what failed and what you did not check.
