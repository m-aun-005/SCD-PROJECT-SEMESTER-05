# M10t Cloud GPU Fine-Tuning Guide (Beginner Step-by-Step for Kaggle)

Never run 1B–3B LLM training on your 8 GB laptop. Follow these exact steps to train for free on **Kaggle**.

---

## Step 1 — Create & Phone-Verify Your Kaggle Account (One-Time Setup)
> **Important:** Kaggle locks **GPU** and **Internet** access until you verify a phone number.
1. Go to [https://www.kaggle.com](https://www.kaggle.com) and sign up / sign in with Google.
2. Click your profile picture (top right) → **Settings**.
3. Scroll to **Phone verification** → enter your phone number and enter the SMS code.

---

## Step 2 — Upload Your 4 Training Files as a Private Kaggle Dataset
Your 4 files are in WSL2 at:
- `config/finetune.yaml`
- `jobs/finetune/train_lora.py`
- `jobs/finetune/data/train.jsonl`
- `jobs/finetune/data/test.jsonl`

*(Tip: In Windows File Explorer, you can open `\\wsl.localhost\Ubuntu-24.04\home\aoun\SCD PROJECT SEMESTER 5` to drag-and-drop these 4 files directly into your browser!)*

1. On Kaggle's left sidebar, click **Datasets** → **+ New Dataset**.
2. Drag and drop those **4 files** (`finetune.yaml`, `train_lora.py`, `train.jsonl`, `test.jsonl`) into the upload box.
3. Set **Dataset Title** to `cs4032-finetune-data`.
4. Leave visibility as **Private** (click the lock/settings icon if needed) and click **Create**.
5. Wait a few seconds until it says **Your dataset is ready** (you can close the popup).

---

## Step 3 — Create a Kaggle Notebook with GPU & Internet Enabled
1. On Kaggle's left sidebar, click **Code** → **+ New Notebook**.
2. Wait for the notebook editor to open, then look at the **right-hand sidebar** (**Session / Notebook options** — click the `|<` arrow at top-right if it's collapsed):
   - **Accelerator**: change from `None` to **`GPU T4 x2`** (or `GPU P100`).
   - **Internet**: toggle **ON** (must be ON so `pip` and Hugging Face can download `Qwen/Qwen2.5-1.5B-Instruct`).
   - **Persistence**: set to **`Files only`** (keeps `/kaggle/working` files).
3. In the same right-hand sidebar, under **Input**, click **+ Add Input**:
   - Click **Your Datasets** (or search `cs4032-finetune-data`).
   - Click the **`+`** button next to `cs4032-finetune-data` to attach it.

---

## Step 4 — Run These 4 Cells in Order

### Cell 1 — Verify GPU and Input Files
Click `+ Code`, paste this, and press **Shift + Enter**:
```python
!nvidia-smi
!ls -la /kaggle/input/cs4032-finetune-data/
```
You should see a Tesla T4 GPU and all 4 files (`finetune.yaml`, `train_lora.py`, `train.jsonl`, `test.jsonl`).

### Cell 2 — Install Fine-Tuning Libraries (~1–2 minutes)
```python
!pip install -q torch transformers peft trl datasets bitsandbytes accelerate pyyaml
```

### Cell 3 — Run QLoRA Fine-Tuning & Merge Adapter
```python
!python /kaggle/input/cs4032-finetune-data/train_lora.py \
  --config /kaggle/input/cs4032-finetune-data/finetune.yaml \
  --train-file /kaggle/input/cs4032-finetune-data/train.jsonl \
  --eval-file /kaggle/input/cs4032-finetune-data/test.jsonl \
  --output-dir /kaggle/working/scorer-lora \
  --merge
```
Watch the training loss and validation loss printed after each epoch. When it finishes, you will see:
- `Saved LoRA adapter to /kaggle/working/scorer-lora/adapter`
- `Saved merged model to /kaggle/working/scorer-lora/merged`

### Cell 4 — Zip the Output for Easy Download
```python
!cd /kaggle/working && zip -r -q scorer-lora.zip scorer-lora/adapter
!ls -lh /kaggle/working/scorer-lora.zip
```
*(In the right-hand sidebar under **Output → `/kaggle/working`**, click the `...` next to `scorer-lora.zip` → **Download** if you want a backup of the lightweight LoRA adapter, and screenshot/copy the training & validation loss table for your final report!)*

---

## Step 5 — Record Results (Never Commit Large Weights to Git)
- **Never** commit `*.safetensors` or `*.bin` weights to GitHub.
- Copy your training/validation loss and comparison numbers into `eval/finetune/comparison.md` (comparing Base `Qwen/Qwen2.5-1.5B-Instruct`, Fine-Tuned `scorer-lora`, and Hosted Groq `openai/gpt-oss-120b`; `llama-3.3-70b-versatile` was retired by Groq).
