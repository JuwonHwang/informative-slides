---
name: wrapup
description: Creates presentation material that shares a research project with other people. It reads the background and goal in GOAL.md, the decisions in the meeting notes, and the results in the meeting material, writes a scene document, and builds scene slides from it with `explainer-slides`, so that people who do not know the field can follow. Use it when material for people outside the project is needed, for example "make a presentation", "material to share with the team", "introduce this project", "발표 자료 만들어", "팀에 공유할 자료", "이 프로젝트 소개 자료". Meeting material is created by `meet`.
---

# Presentation material

Presentation material shows people who do not know this project or its field why the research is done, what was found, and what remains. It is built with the `explainer-slides` skill: each scene keeps one real example on screen and adds one thing per step, with one sentence per step. Unlike meeting material (`meet`), it does not include internal action items, ongoing discussions, or options awaiting a decision.

## Ask first

Ask the user the following before writing. Do not write without the answers.

- Audience. Examples: research team, business team, external conference
- Talk length
- Purpose of the talk: sharing information, requesting feedback, or requesting resources or approval

## Read

1. `GOAL.md`: background, goal, success criteria
2. The `Decisions` section of the meeting notes `meetings/*-note.md` (or the section with the same role, if the note is written in another language): which decisions set the current method
3. The most recent meeting material `meetings/*-slides.md`: results, their conditions, and sources

## Scene order

Start from the scene order of `explainer-slides` (`../explainer-slides/SKILL.md`, `장면의 순서`) and fill it from the sources:

| Scene | Content |
|---|---|
| Object and task | One real example from the project (a recorded series, a question, an input), named after it appears, then the task on that example. Connect it to a problem the audience has |
| Approach | The same example passing through the method's steps to the output, one step at a time. If a model is trained, training and evaluation are separate steps |
| Goal | What counts as success, shown as a countable criterion (6 of 10 questions) |
| What this work changed | The part of the method this work changed or added, coloured on the same example |
| Results | Measured results only, one chart per scene. Axes and baselines (chance level or the most common answer, and an existing method when there is one) appear one step before the results. The evaluation scope (inside or outside the training distribution, synthetic or real data, number of seeds) is in the labels and the scene sentences |
| Limitations | Measurement scope and conditions not yet checked |
| Next steps or requests | Match the purpose of the talk. If there is a request, state what is requested and why |

There is no appendix. Evidence that only a reader rechecking a claim needs (more examples, detailed settings) belongs in a detailed report made with `informative-slides`; mention in the delivery that one can be made.

## Principles

- **Attach evidence to every fact.** Every fact and number in a scene comes from the sources (section 8 of `rules/document.md`). Values made up for illustration (a curve shape, a worked example) are marked as such in the source line.
- **Do not claim more than was measured.** Do not generalize beyond the measured conditions. Do not drop the limitations scene.
- **Do not present undecided items as decided.** Leave ongoing discussions out, or mark them `under review`.
- **Match terms to the audience.** List every concept the audience does not know. Each is shown before it is named, in the scene where it is first needed (`rules/scenes.md`). Names used only inside the project (variable names, condition names) are replaced by what they refer to.
- **Do not quote the conversation.** Write decisions and arguments, not the user's words.
- Write in the user's language (section 10 of `rules/document.md`).

## Save and confirm

1. Write the scene document to `wrapup/YYYY-MM-DD-<audience>.md` (example: `wrapup/2026-11-03-business-team.md`) in the scene document format of `rules/scenes.md` in the plugin folder (`../../rules/scenes.md` relative to this skill folder). These files are tracked by git, not kept in `.informative-slides/`.
2. Check the document by step 3 of the `explainer-slides` procedure and fix it. Do not stop to ask the user to approve the document; the answers to `Ask first` are the only questions.
3. Build the slides `wrapup/YYYY-MM-DD-<audience>.html` from the document by steps 4 to 6 of the `explainer-slides` procedure (deck, checks with per-step captures, reader review with the audience from `Ask first` as the reader). Do not add content that is not in the document.
4. Show the slides to the user with the document path, and deliver as in step 7 of `explainer-slides`. Commit only when the user requests it.
