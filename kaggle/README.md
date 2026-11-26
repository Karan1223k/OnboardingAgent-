# Running the agent on a free Kaggle GPU

Why: Gemini's free tier allows only 20 requests a day per model. Gemma 4 26B through Ollama on
Kaggle's free GPUs (2 × T4, 16 GB each) is free, has no request limit, and runs 4 clients at once.

## One-time setup (Kaggle website)
1. Create a free account at kaggle.com and **verify your phone** (Settings). That unlocks GPUs and internet.
2. **Create → Dataset** → upload `kaggle/onboarding_agent_bundle.zip` → name it e.g. `onboarding-agent-bundle`.
3. **Create → Notebook** → **File → Import Notebook** → upload `kaggle/onboarding_agent_kaggle.ipynb`.
4. In the notebook's right panel: **Accelerator → GPU T4 x2**, **Internet → On**, **Add Input** → your dataset.

## Each run
1. On the laptop: `./scripts/make_kaggle_bundle.sh` (rebuilds the zip with the latest code; never includes `.env`).
2. On Kaggle: update the dataset with the new zip (**New Version**), then in the notebook set `RUN = "dev"` or `"final"`.
3. **Save Version → Save & Run All (Commit)**. It runs on Kaggle's servers: you can close the browser and the laptop.
4. When done: open the version → **Output** → download `results_*.zip` → unzip it into the project folder.

## If something goes wrong
- The **smoke test** cell runs one client first. If it says FAILED, stop and send its output for debugging.
- `ollama ps` in the warm-up cell doesn't show `100% GPU`: the model didn't fit in GPU memory and is running slowly
  on the CPU. Set `MODEL = "gemma3:12b"` and run again.
- The run stopped halfway (Kaggle sessions last up to 12 h): run again. `--resume` skips clients that already finished.
