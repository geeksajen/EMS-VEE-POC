# CLAUDE.md

## Keep documentation in sync with the implementation

Whenever you add, modify, or remove a feature, or make any other change that affects what the documentation says (UI, workflow, API, data model, validation rules, configuration, deployment), update the wiki, the website, and the README as part of the same task. The task is not done until all of them match the implementation.

| Documentation | Files | Update when |
|---|---|---|
| README | `README.md`, `deploy/README.md` | Features, setup, commands, configuration, project structure, or deployment change |
| Wiki | `wiki/*.md` | Concepts, architecture, schema, algorithms, or any referenced file, function, or code snippet changes |
| Website | `website/index.html` | Platform features change. Update all three languages: Traditional Chinese, Simplified Chinese, and English |
| User manual | `website/manual.html` (Traditional Chinese), `website/manual-cn.html` (Simplified Chinese), `website/manual-en.html` (English); shared `manual.css` and `manual.js` | Screens, labels, roles, or operating steps change. Update all three languages. The app is in Traditional Chinese only, so the other two quote the exact on-screen label in `<span class="ui" lang="zh-Hant">` next to its translation |

Rules:

- Check every row for each change, and search the docs for the old names, numbers, and behavior. Edit only what the change affects.
- Describe only what is implemented. Remove or correct outdated statements, including "not supported yet" and "future work" notes that no longer apply.
- Retake affected screenshots in `docs/screenshots/`, `website/img/`, and `website/img/manual/` when the UI visibly changes.
- Keep each document in its existing language and style.
- Commit the documentation together with the code. Pushing `website/` to `main` deploys the website automatically.
- Pushing `wiki/` to `main` publishes the GitHub Wiki automatically (`.github/workflows/wiki.yml`). Edit only `wiki/`, never the GitHub Wiki itself: the next publish overwrites online edits. Pages deleted or renamed in `wiki/` must be removed from the GitHub Wiki by hand. After pushing, check that the workflow run succeeded.
- When finishing a task, state which documents were updated, and which needed no change and why.
