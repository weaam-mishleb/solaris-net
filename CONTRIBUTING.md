# Working together

The rules come from the constitution (`project/.specify/memory/constitution.md`, "Development Workflow
& Quality Gates"). This page turns them into steps.

## Every change

1. Start from the latest `main`, on a new branch:

```bash
git switch main && git pull
```

```bash
git switch -c feature/<layer>-<what>
```

2. Work only in your layer's folders. [`.github/CODEOWNERS`](.github/CODEOWNERS) lists who owns what.
   A change in someone else's folder needs that person as a reviewer.
3. Run the checks below before you push. CI runs the same ones.
4. Push the branch and open a pull request to `main`. Fill in the template.
5. Wait for CI to pass and for **one approval from another team member**. Then the reviewer merges.
   Nobody merges their own pull request.
6. A contract file (`project/specs/*/contracts/`, `project/contracts/`) needs **every** reviewer of
   that contract, not just one. GitHub cannot check this, so the reviewer who merges checks it.
7. After the merge, delete the branch. Everyone runs `git pull` on `main` before starting the next task.

## Run the CI checks on your computer

Firmware (from `project/firmware`, needs PlatformIO 6.2.0):

```bash
pio test -e native
```

```bash
pio run $(sed -n 's/^\[env:\([^]]*\)\]$/-e \1/p' platformio.ini | grep -vx -- '-e native')
```

Python (from `project/`, in a venv with the pinned requirements of `contracts/`, `simulator/` and `gateway/`):

```bash
python -m compileall -q -x '/\.' .
```

```bash
python tools/tests/test_proto_vectors.py
```

```bash
python contracts/validate_examples.py
```

## Git identity

Set your name and email once, so commits show who wrote them:

```bash
git config --global user.name "Your Name"
```

```bash
git config --global user.email "you@example.com"
```

## Repository settings (repo owner)

GitHub → Settings → Rules → Rulesets → New branch ruleset, target branch `main`:
- Restrict deletions; block force pushes.
- Require a pull request before merging:
  - 1 approval;
  - dismiss stale approvals when new commits are pushed;
  - require review from Code Owners.
- Require status checks to pass: `firmware` and `python` (the CI jobs).

GitHub enforces rulesets on private repositories only with GitHub Pro or Team. GitHub Pro is free for
students with the GitHub Student Developer Pack. Without it, these rules are only an agreement, and the
team has to keep them by hand.
