# Redoic receipt AI: training kit

Teaches a small free AI (Qwen3 0.6B, Apache 2.0) to read Canadian receipts for the Redoic AI Test app.
Everything here is made up: no real receipts or personal details.

- `gen.py` makes practice receipts with known answers; `noise.py` turns them into messy phone-camera text;
  `build.py` checks each answer can still be read from the messy text and writes `syn-train.jsonl` / `syn-val.jsonl`.
- `train.py` trains (LoRA) and scores the result; `export_check.py` joins it onto the base model for converting.
- `redoic-receipt-ai.ipynb` runs it all in Google Colab on a free graphics card:
  https://colab.research.google.com/github/tcgunz/folio/blob/main/ai/redoic-receipt-ai.ipynb
