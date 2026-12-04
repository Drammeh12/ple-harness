# Experiment plan

Every run is `uv run python eval/run.py <this repo>` on the 29 dev tasks, from a clone of the PLE kit. Before each
run, set `model_api` and the `env:` switches in `submission.yaml`, and keep each run's `runs/<run>/` folder: its
scores, token counts and costs feed the writeup's tables and figures. The final commit holds the defaults and the
`artifacts/` of run 3.

| Run | Model | Switches (`env:`) | Answers |
|---|---|---|---|
| 1 | gemini-3.8-flash | `PROMPT: "base"`, `MAX_REVIEWS: "0"` | The kit's custom-openai sample, our baseline |
| 2 | gemini-3.8-flash | `MAX_REVIEWS: "0"` | What the engineering brief and contract alone add |
| 3 | gemini-3.8-flash | none (defaults) | The full harness: brief, contract and review gate |
| 4 | gpt-oss-120b | none | Does it help a second model family? (criterion 3) |
| 5 | gpt-oss-120b | `PROMPT: "base"`, `MAX_REVIEWS: "0"` | Baseline on the second family |
| 6 | gemini-3.8-flash | `MAX_REVIEWS: "1"` | One review versus two: the budget curve (criterion 4) |
| 7 | gemini-3.8-flash | `VISION: "0"` | What seeing drawings adds, and what it costs in tokens |

Runs 1 to 3 and 7 are the ablation ("we added X, and the dev score went from A to B", criterion 1). Runs 3 and 6, with
the token counts of every run, give the score-versus-cost plot and where it levels off (criterion 4). Failures from
run 3 are sorted by cause (missing file, wrong format, broken hard constraint, wrong code clause, unit error,
stopped early, timeout) for the failure-breakdown figure (criteria 1 and 2).

The writeup must name the model and the judge used for local scores, so record both for every run.
