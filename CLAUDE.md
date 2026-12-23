# CLAUDE.md

## Keep documentation in sync with the implementation

Whenever you add, modify, or remove a feature, or make any other change that affects what the documentation says (UI, workflow, API, data model, validation rules, configuration, deployment), update the wiki, the website, and the README as part of the same task. The task is not done until all of them match the implementation.

| Documentation | Files | Update when |
|---|---|---|
| README | `README.md`, `deploy/README.md` | Features, setup, commands, configuration, project structure, or deployment change |
| Wiki | `wiki/*.md` | Concepts, architecture, schema, algorithms, or any referenced file, function, or code snippet changes |
| Website | `website/index.html` | Platform features change. Update all three languages: Traditional Chinese, Simplified Chinese, and English |
| User manual | `website/manual.html` | Screens, labels, roles, or operating steps change |

Rules:

- Check every row for each change, and search the docs for the old names, numbers, and behavior. Edit only what the change affects.
- Describe only what is implemented. Remove or correct outdated statements, including "not supported yet" and "future work" notes that no longer apply.
- Retake affected screenshots in `docs/screenshots/`, `website/img/`, and `website/img/manual/` when the UI visibly changes.
- Keep each document in its existing language and style.
- Commit the documentation together with the code. Pushing `website/` to `main` deploys the website automatically.
- The published GitHub Wiki is a separate repository and does not update automatically. After changing `wiki/`, publish it by following the last section of `wiki/Home.md`, which includes the required `.md` link conversion. If you cannot push to it, say so.
- When finishing a task, state which documents were updated, and which needed no change and why.
