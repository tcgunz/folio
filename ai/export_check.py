"""After training: join the trained part onto Qwen3-0.6B, convert it for the phone (.litertlm), and check the phone
version reads a few receipts. Usage: python export_check.py ROUND_DIR"""
import json, os, re, subprocess, sys, glob, shutil
rd = sys.argv[1]
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer
from peft import PeftModel
base = AutoModelForCausalLM.from_pretrained('Qwen/Qwen3-0.6B', torch_dtype=torch.float32)
m = PeftModel.from_pretrained(base, os.path.join(rd, 'adapter')).merge_and_unload()
m.save_pretrained('/content/merged'); AutoTokenizer.from_pretrained('Qwen/Qwen3-0.6B').save_pretrained('/content/merged')
del m, base; print('joined')
