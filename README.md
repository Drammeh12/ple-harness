# Bash Lucent PLE harness

Bash Lucent's entry for **Google - Agent Harness on Physical-Engineering's Last Exam** on Kaggle.

A harness is the program that drives an AI model through a real engineering task: it gives the model tools (run code, read and write files, the task's own apps) and keeps it working until the deliverables are written. This one is built on Google's `custom-openai` sample from the [PLE kit](https://github.com/google-research/ple), with four additions aimed at how PLE grades work.

## What is different

1. **An engineer's brief, written around the grading.** In PLE, breaking any hard constraint (safety, code compliance, feasibility) caps a design item at 0.4, and only a fully compliant design earns the objective part of the score. The system prompt tells the model to get every constraint right first, with a margin, then optimize. It also asks for numbers computed in code with explicit units, cited code clauses, and a complete first version of every file early.
2. **A deliverable contract.** Early in each task the model calls `declare_deliverables` with the exact path of every file the task asks for, each hard constraint with its limit and source, and the objective.
3. **A review gate before stopping.** When the model tries to finish, the harness checks every declared file inside the task container: it exists, is not empty, and really opens as its format (docx, xlsx and pptx are checked as real Office files, PDFs for a header and end marker, JSON and CSV by parsing). The results go back to the model with its own list of hard constraints to re-check in code. A second review runs only if a file is still missing or broken, and no review runs when too little time is left to act on it.

4. **Eyes for drawings.** With `view_image`, the model sees a PDF page or an image as a picture and can zoom into a region, such as the title block or a dense detail, to read small dimensions, grid labels and callouts. Text extraction loses what a drawing says through position, and Google names misread drawing callouts as a common agent failure. Pages are rendered inside the task container with whatever it has (pdftoppm, PyMuPDF, pypdfium2, Pillow); only the newest 3 pictures stay in the conversation, to keep its cost down. It is offered to models that take images (Gemini and Claude).

The gate only reads files the model itself declared. It never reads graders, reference files or `artifacts/`, as the competition rules require.

## Files

| File | What it is |
|---|---|
| `submission.yaml` | Entry name, model, install and start commands |
| `serve.py` | Starts the WebSocket server |
| `harness.py` | The agent: loop, tools, prompt, review gate |
| `contract.py` | The deliverable contract and the in-container file check |
| `vision.py` | The `view_image` tool: renders and zooms drawings for the model |
| `taskbridge.py` | The kit's serve protocol, unchanged |
| `test/` | Tests for the review gate: `python3 -m unittest test.test_gate -v` |
| `local/gemini-proxy.yaml` | Local runs only: serves `gemini-3.8-flash` from a Google AI Studio key |
| `local/groq-proxy.yaml` | Local runs only: serves `gpt-oss-120b` from Groq, the second model family |
| `EXPERIMENTS.md` | The runs behind the writeup |
| `artifacts/` | Added after the practice run: what the harness produced on the 29 dev tasks |

## Model

`model_api` is `google-cloud/gemini-3.8-flash`. Stage 2 ranks entries on score and cost together, and an entry needs a mean score of at least 0.138 to win a prize. In the PLE paper, the open-weight models that cost under $0.20 a task scored under 7%, below that bar, while Gemini 3.8 Flash scored 26.4% in Google's own harness at a fraction of the top models' cost. The harness speaks the OpenAI Chat Completions API, so trying another sponsored model (for example `claude-opus-5-5` or `gemini-4-argon`) is a one-line change in `submission.yaml`; the artifacts must then be generated again with that model.

## Switches for experiments

`PROMPT: "base"` restores the kit sample's prompt and removes `declare_deliverables`; `MAX_REVIEWS: "0"` turns the review gate off; `VISION: "0"` removes `view_image`. Both together give the kit's `custom-openai` sample unchanged, the baseline for the ablations in `EXPERIMENTS.md`.

## Running the practice tasks

You need a machine with Docker, about 30 GB of free disk, and ideally 16 GB of memory or more (each task needs 4 to 12 GB for itself, plus 4 GB for the harness). Then, from a clone of the PLE kit:

```bash
uv tool install harbor==0.20.0 --with websockets
export HF_TOKEN=<Hugging Face read token, after accepting the dataset's terms>

# the model: Google Cloud (kit/model_proxy/start.sh) or a Google AI Studio key (this repo's local/gemini-proxy.yaml)
export MODEL_PROXY_URL=http://localhost:4000 MODEL_PROXY_KEY=<the key the proxy was started with>

uv run python -m kit check ../ple-harness        # must end with "ready to submit"
uv run python eval/run.py ../ple-harness         # runs and scores the dev set, writes artifacts/
uv run python -m kit artifacts ../ple-harness    # checks the artifacts
```

Keep every key in your shell or in an env file outside this repository. The entry itself holds no keys.

## License

Apache License 2.0. See `LICENSE` and `NOTICE`.
