# ADR-154 — Keep every prompt in `app/prompt/` as a `Prompt` with a name and a version

- **Date:** 2026-12-29
- **Status:** accepted
- **Deciders:** maintainer
- **Ticket:** RAG-7.5

## Context
About a dozen prompts lived as strings inside the classes that send them. Two had an integer version (the chunk contexts and the graph entities, because their versions are part of a cache key), the golden dataset has its own `"v1"`, and the answer prompt, the grader, the rewrite and the rest had none. Rewording one could move a score and leave nothing in `scores.json` to say so, although the wording of a prompt is a setting of a run (P2). ADR-133 froze the prompt "by review, not by a test".

## Decision
- **One package.** `app/prompt/` holds every prompt and every wording literal that reaches a model (labels, placeholders such as `(none)`, the retry text and its reasons) as a frozen `Prompt(name, version, template)`, in modules by area (`chat`, `retrieval`, `embedding`, `memory`, `eval`). A prompt built from parts has one `Prompt` per part. The package imports nothing from `services`, `graph` or `routers` (`NOT_FOUND_TEXT` moved there for that reason). The classes keep only the code that assembles prompts. It is not split by feature, like `app/graph/`.
- **The wording is pinned by tests.** `tests/unit/test_prompt_wording.py` compares the text the model receives, for 31 fixed cases, with files captured before the move, and a template hash per `(name, version)`. Rewording needs a new version, a new row and the changed golden files, all in one commit; a row is never edited and a golden file never changes without a version bump (B3). `test_no_wording_outside_app_prompt` parses `app/` and fails on a prompt text left in a class.
- **A reworded prompt shows in the run.** `RunSettings.prompts` holds the version of each prompt a run used whose version is not 1, by name; at version 1 nothing is written, so `scores.json` and `baseline.json` keep their bytes. Only the prompts a full run can reach are recorded, and only in a full run's `scores.json` entry; the report of a retrieval-only run does not print them (`PROMPT_SETTING`; a test keeps it and the list of unrecorded prompts complete): the answer prompts always, the grader, reformulator, entities, HyDE, multi-query and self-query prompts with their technique on. `context_prompt` and `graph_prompt` stay as they were.
- **This amends ADR-133** in two places: the prompt is frozen by a test, and a changed prompt is a recorded setting, so `ScoreRegression` refuses the run as not comparable unless it starts a new series with `EVAL_NEW_BASELINE`.

## Rejected alternatives
| Alternative | Why not |
|---|---|
| Langfuse prompt management (`get_prompt`, labels) | Langfuse is an optional profile (ADR-132) and the app must run without it; `get_prompt` fails on an empty cache without a fallback, so a copy of each prompt would stay in code. A label moved in a UI (`production` is the default) changes a prompt with no commit and no run, against P2. Wording is coupled to code: placeholders, structured-output schemas, the token budget. |
| Template files (YAML, Markdown) loaded at start | Adds a loader and a place where wording and its placeholders can disagree at runtime, for an author who is also the only developer. |
| Each `Prompt` next to its class | Wording would stay spread over 13 modules; one package is where a reviewer sees every wording change. |
| A `Prompt` registry | A lookup by name that nothing needs: the classes import the constant. |

## Consequences
- Positive: a wording change is a version bump, a test row and, for a run, a new series: it cannot happen silently.
- Accepted cost: a class and its wording are in two files; a change to assembly code (`render`, `listing`) also needs the version of the prompt it feeds raised. Old class attributes (`ChunkGrader.PROMPT`...) are gone; five tests changed their reference.
- Accepted cost: `app/prompt/` is an exception to the feature folders, listed in `api-project-structure.md` and `test_feature_layout.py`.
- The golden dataset's `prompt_version` (`"v1"`) and its six topics stay in `dataset_drafter.py`: the dataset is frozen (P2).
- Not measured: no eval run was made, because the rendered prompts are byte-identical.

## Revisit when
A non-developer needs to edit prompts, or prompts must change without a deploy.
