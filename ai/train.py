"""Teach Qwen3-0.6B to read receipts (LoRA fine-tuning), then check it on receipts it hasn't seen.
Runs in Google Colab on a free T4 graphics card (about 15-25 minutes), or on a plain computer for a quick test (--smoke).
Usage: python train.py --train syn-train.jsonl --val syn-val.jsonl --out /content/drive/MyDrive/Redoic-AI-training/round-1"""
import argparse, json, math, os, random, re, time
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import LoraConfig, get_peft_model

p = argparse.ArgumentParser()
p.add_argument('--model', default='Qwen/Qwen3-0.6B'); p.add_argument('--train'); p.add_argument('--val'); p.add_argument('--out', default='out')
p.add_argument('--epochs', type=float, default=2); p.add_argument('--bs', type=int, default=8); p.add_argument('--lr', type=float, default=2e-4)
p.add_argument('--rank', type=int, default=32); p.add_argument('--maxlen', type=int, default=1536); p.add_argument('--nval', type=int, default=150)
p.add_argument('--smoke', action='store_true')
a = p.parse_args()
dev = 'cuda' if torch.cuda.is_available() else 'cpu'
print('device', dev, torch.cuda.get_device_name(0) if dev == 'cuda' else '')
tok = AutoTokenizer.from_pretrained(a.model)
model = AutoModelForCausalLM.from_pretrained(a.model, torch_dtype=torch.float32).to(dev)
model.gradient_checkpointing_enable(); model.enable_input_require_grads()
model = get_peft_model(model, LoraConfig(r=a.rank, lora_alpha=a.rank * 2, lora_dropout=0.05, task_type='CAUSAL_LM',
                                         target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj']))
model.print_trainable_parameters()

THINK = '<think>\n\n</think>\n\n'   # what Qwen3 writes before its answer when asked "/no_think"
def prompt_ids(user):
    s = tok.apply_chat_template([{'role': 'user', 'content': user}], add_generation_prompt=True, tokenize=False)
    return tok(s, add_special_tokens=False)['input_ids']
def example(row):
    u, ans = row['messages'][0]['content'], row['messages'][1]['content']
    pi = prompt_ids(u); ci = tok(THINK + ans + '<|im_end|>', add_special_tokens=False)['input_ids']
    ids = (pi + ci)[:a.maxlen]; lab = ([-100] * len(pi) + ci)[:a.maxlen]
    return ids, lab

rows = [json.loads(l) for l in open(a.train)]; val = [json.loads(l) for l in open(a.val)][:a.nval]
if a.smoke: rows, val = rows[:8], val[:2]
data = [example(r) for r in rows]
print('examples', len(data), 'longest', max(len(x[0]) for x in data), 'tokens')
if dev == 'cuda' or a.smoke:
    print('--- one example as the model sees it ---\n' + tok.decode(data[0][0])[-400:])

opt = torch.optim.AdamW([q for q in model.parameters() if q.requires_grad], lr=a.lr, weight_decay=0.0)
steps = math.ceil(len(data) / a.bs * a.epochs) if not a.smoke else 2
sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1, (s + 1) / 30) * max(0.05, 1 - s / steps))
scaler = torch.amp.GradScaler('cuda', enabled=dev == 'cuda')
model.train(); t0 = time.time(); order = []
for s in range(steps):
    if len(order) < a.bs: order += random.sample(range(len(data)), len(data))
    batch = [data[order.pop()] for _ in range(a.bs)]; L = max(len(x[0]) for x in batch)
    ids = torch.tensor([x[0] + [tok.pad_token_id] * (L - len(x[0])) for x in batch], device=dev)
    lab = torch.tensor([x[1] + [-100] * (L - len(x[1])) for x in batch], device=dev)
    att = torch.tensor([[1] * len(x[0]) + [0] * (L - len(x[0])) for x in batch], device=dev)
    with torch.autocast(dev, dtype=torch.float16, enabled=dev == 'cuda'):
        loss = model(input_ids=ids, attention_mask=att, labels=lab).loss
    scaler.scale(loss).backward(); scaler.unscale_(opt); torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
    scaler.step(opt); scaler.update(); opt.zero_grad(); sched.step()
    if s % 20 == 0 or s == steps - 1:
        el = time.time() - t0; print(f"step {s + 1}/{steps}  loss {loss.item():.4f}  {el / 60:.1f} min, about {el / (s + 1) * (steps - s - 1) / 60:.0f} min to go", flush=True)

os.makedirs(a.out, exist_ok=True); model.save_pretrained(os.path.join(a.out, 'adapter')); tok.save_pretrained(os.path.join(a.out, 'adapter'))
print('saved the trained part to', os.path.join(a.out, 'adapter'))

# ---- check it on receipts it never saw ----
F = ['store', 'date', 'subtotal', 'tax', 'tip', 'total', 'payment']
def ns(x): return re.sub(r'[^a-z0-9]', '', str(x).lower())
def amt(x):
    x = str(x or '').replace('$', '').replace(',', '').strip()
    try: return f"{float(x):.2f}" if x else ''
    except Exception: return x
def same(k, pv, av):
    if k == 'store': return ns(pv) == ns(av) or (len(ns(pv)) >= 4 and (ns(pv) in ns(av) or ns(av) in ns(pv)))
    if k in ('subtotal', 'tax', 'tip', 'total'): return amt(pv) == amt(av)
    return str(pv or '').strip().lower() == str(av or '').strip().lower()
model.eval(); ok = {k: 0 for k in F}; full = 0; bad = 0; out = []; t1 = time.time()
for r in val:
    pi = torch.tensor([prompt_ids(r['messages'][0]['content'])], device=dev)
    with torch.no_grad(), torch.autocast(dev, dtype=torch.float16, enabled=dev == 'cuda'):
        g = model.generate(input_ids=pi, attention_mask=torch.ones_like(pi), max_new_tokens=140, do_sample=False, pad_token_id=tok.pad_token_id)
    txt = tok.decode(g[0][pi.shape[1]:], skip_special_tokens=True); txt = re.sub(r'<think>[\s\S]*?</think>', '', txt).strip()
    m = re.search(r'\{[\s\S]*\}', txt)
    try: pr = json.loads(m.group(0)) if m else {}
    except Exception: pr = {}; bad += 1
    ans = json.loads(r['messages'][1]['content']); res = {k: same(k, pr.get(k, ''), ans.get(k, '')) for k in F}
    for k in F: ok[k] += res[k]
    full += all(res.values()); out.append({'pred': pr, 'answer': ans})
n = len(val)
print(f"\nCHECK on {n} receipts it never saw ({(time.time() - t1) / max(1, n):.1f} s each):")
print('  ' + '  '.join(f"{k} {ok[k]}/{n}" for k in F))
print(f"  all details right: {100 * sum(ok.values()) // (n * len(F))}%   receipts fully right: {full}/{n}   unreadable answers: {bad}")
print("  (Redoic's instant reader on the same 150 receipts: 75% of details, 43 of 150 fully right)")
json.dump(out, open(os.path.join(a.out, 'check.json'), 'w'), indent=1)
