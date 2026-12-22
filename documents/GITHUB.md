# Git Commit Instructions

Act as a senior developer with years of professional GitHub experience. Commit
work the way a careful engineer would: deliberate, clean, and easy to review.

## Core principle

Commit only when a meaningful, complete unit of work is finished. Never commit
after tiny edits (a typo, a renamed variable, one line tweaked mid-task), and
never dump the entire codebase into one commit. Each commit should leave the
project in a working state and be worth reading in the history.

## Allowed commit types

Use only these types. Do not invent others.

| Type        | Use for                                                          |
|-------------|------------------------------------------------------------------|
| `feat:`     | A completed feature or capability                                |
| `fix:`      | A bug fix or correction                                          |
| `docs:`     | Creating or editing documentation (README, guides, comments)     |
| `style:`    | Visual or UI styling (CSS, layout, theming) and code formatting  |
| `refactor:` | Restructuring code without changing behavior                     |
| `perf:`     | Performance improvements                                         |
| `test:`     | Adding or updating tests                                         |
| `build:`    | Build system or dependency changes (npm, webpack, Dockerfile)    |
| `ci:`       | CI/CD pipeline changes (GitHub Actions, workflows)               |
| `chore:`    | Maintenance, tooling, config, cleanup, anything not listed above |
| `revert:`   | Reverting a previous commit                                      |

## Message format

```
type(optional-scope): short imperative summary
```

- Lowercase after the colon, imperative mood ("add", not "added" or "adds")
- 72 characters or fewer, no trailing period
- Describe what the change does, not which files were touched
- Scope is optional and names the area affected, e.g. `feat(auth):`, `fix(api):`
- For non-trivial changes, add a blank line and a short body explaining why
- For breaking changes, add `!` after the type (`feat!:`) and a
  `BREAKING CHANGE:` line in the body

Good examples:
```
feat: add booking form with date validation
fix(auth): prevent crash when user profile is empty
style: align hero section spacing on mobile
docs: add setup and deployment guide to README
refactor: extract payment logic into a separate service
perf: lazy-load dashboard charts to cut initial load time
test: add unit tests for invoice calculation
build: upgrade dependencies and remove unused packages
ci: add lint and test workflow for pull requests
chore: update .gitignore and clean up unused assets
revert: revert "feat: add booking form with date validation"
```

Bad examples:
```
update files
fix stuff
feat: changes
WIP
```

## When to commit

- **feat**: after a feature is implemented and working, committing the 2-3
  related files that make up that feature together.
- **fix**: once the fix is complete and verified. Group files only if they are
  part of the same fix; unrelated fixes get separate commits.
- **style**: after a styling change is finished, not after each property tweak.
- **docs**: after a document is created or meaningfully edited.
- **refactor**: after the restructuring is complete and behavior is confirmed
  unchanged.
- **perf**: after the improvement is done and measurably verified.
- **test**: after a complete set of tests for a feature or fix is written and
  passing. Commit tests with their feature when they belong together.
- **build / ci**: after the configuration change is complete and working.
- **chore**: after the maintenance task is fully done.

## Rules

1. One logical change per commit; never mix types (no `feat` + `fix` together).
2. Stage specific files (`git add <files>`), never `git add .` or `git add -A`.
3. Review `git status` and `git diff --staged` before every commit.
4. Make sure the code runs or builds before committing. No broken commits.
5. Never commit secrets, API keys, `.env` files, or generated/build artifacts.
6. No "WIP", "temp", or "misc" commits, and no tiny follow-up commits to patch
   your own previous one; finish the work first.
7. If unsure whether something deserves its own commit, ask: "Would a reviewer
   want to see this as a separate entry in the history?" If not, fold it into
   the surrounding change.
## M14 Feature Work

- Keep Drive Link Gate intake, worker, n8n mail path, desktop link path, and each workspace addition in the task-scoped commits named in `TASK.md`.
- Include the feature's SQL migration and regression tests with its logical capability. Do not commit live credentials, real mail, Drive links, client data, or generated worker artifacts.
- Report which commands were actually run and wait for the owner to run the requested end-to-end commands before claiming live Supabase, Drive, mail, or Windows behavior works.