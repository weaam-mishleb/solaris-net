## What and why

<!-- One or two sentences. Link the task (e.g. T043) or open question if there is one. -->

## How I tested

<!-- Commands you ran, or the hardware test and where its results are (docs/validation/). -->

## Checklist (constitution, "Development Workflow")

- [ ] CI is green: unit tests, every board firmware builds, Python checks
- [ ] Only my layer's folders changed, or that folder's owner is a reviewer (IV, `.github/CODEOWNERS`)
- [ ] No contract changed, **or** every reviewer of that contract approved this PR (I)
- [ ] New versions are pinned exactly, and no secrets or local settings are committed (V)
- [ ] Changes to RF, power or timing have hardware results attached
- [ ] Someone else approves and merges this. I don't merge my own PR.
