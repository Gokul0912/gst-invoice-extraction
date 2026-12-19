import argparse
import json
import random
from pathlib import Path

import torch
from huggingface_hub import snapshot_download
from peft import LoraConfig, get_peft_model
from transformers import AutoModelForCausalLM, AutoTokenizer

from invoices import repaired_rule, rule

MODEL = "Qwen/Qwen2.5-0.5B-Instruct"


def read_records(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def prompt(tokenizer, record):
    blocks = "\n".join(f"{p},{x},{y},{value}" for p, x, y, value in record["blocks"])
    instructions = "Pair SKU and GST by page and nearest row. "
    if "case" in record:
        instructions += (
            "If a GST block has two amounts, assign them to consecutive items in order. "
            "If GST is missing, calculate NET times GST_RATE divided by 100. "
            "A GST amount above the first SKU on a page can continue the last item "
            "from the previous page. "
        )
    return tokenizer.apply_chat_template([{
        "role": "user",
        "content": "Extract ordered JSON pairs [[SKU, GST integer], ...]. "
                   "Blocks are page,column,row,text, with headers at row zero. "
                   + instructions + "Return JSON only.\n" + blocks,
    }], tokenize=False, add_generation_prompt=True)


def score_rule(record, predict_rule=rule):
    try:
        values = predict_rule(record)
    except (KeyError, ValueError) as error:
        return {"values": None, "exact": False, "error": str(error)}
    return {"values": values, "exact": values == record["expected"]}


@torch.inference_mode()
def predict(model, tokenizer, records):
    model.eval()
    results = []
    for record in records:
        inputs = tokenizer(prompt(tokenizer, record), return_tensors="pt",
                           add_special_tokens=False).to("cuda")
        output = model.generate(**inputs, max_new_tokens=128, do_sample=False,
                                pad_token_id=tokenizer.eos_token_id)
        raw = tokenizer.decode(output[0, inputs.input_ids.shape[1]:], skip_special_tokens=True)
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            parsed = None
        results.append({"id": record["id"], "raw": raw, "exact": parsed == record["expected"]})
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=12)
    parser.add_argument("--eval-cases", type=int, default=4)
    args = parser.parse_args()
    if args.steps < 1 or args.eval_cases < 1:
        parser.error("steps and eval-cases must be positive")
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        parser.error("CUDA with BF16 support is required")

    train = read_records(args.data / "train.jsonl")
    heldout = read_records(args.data / "heldout.jsonl")[:args.eval_cases]
    args.output.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(4905)
    snapshot = snapshot_download(MODEL, local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(snapshot)
    model = AutoModelForCausalLM.from_pretrained(snapshot, dtype=torch.bfloat16,
                                               attn_implementation="eager").to("cuda")
    torch.cuda.set_per_process_memory_fraction(0.70)
    torch.cuda.reset_peak_memory_stats()
    base = predict(model, tokenizer, heldout)
    model = get_peft_model(model, LoraConfig(task_type="CAUSAL_LM", r=8, lora_alpha=16,
                                           target_modules=["q_proj", "v_proj"]))
    model.train()
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=2e-4)
    rng = random.Random(4905)
    indices = list(range(len(train)))
    for step in range(args.steps):
        if step % len(indices) == 0:
            rng.shuffle(indices)
        record = train[indices[step % len(indices)]]
        prefix = tokenizer.encode(prompt(tokenizer, record), add_special_tokens=False)
        answer = tokenizer.encode(json.dumps(record["expected"], separators=(",", ":")),
                                  add_special_tokens=False) + [tokenizer.eos_token_id]
        if len(prefix) + len(answer) > 768:
            raise ValueError(f"{record['id']} exceeds the 768-token smoke limit")
        inputs = torch.tensor([prefix + answer], device="cuda")
        labels = torch.tensor([[-100] * len(prefix) + answer], device="cuda")
        optimizer.zero_grad(set_to_none=True)
        loss = model(input_ids=inputs, labels=labels, use_cache=False).loss
        if not torch.isfinite(loss):
            raise RuntimeError(f"Non-finite loss at step {step + 1}")
        loss.backward()
        optimizer.step()
        print(f"step {step + 1}/{args.steps}, loss {loss.item():.4f}", flush=True)

    model.save_pretrained(args.output / "adapter")
    tuned = predict(model, tokenizer, heldout)
    rows = [{"case": record.get("case", "clean"), "expected": record["expected"],
             "rule": score_rule(record),
             "repaired_rule": score_rule(record, lambda row: repaired_rule(row["blocks"])),
             "base": b, "lora": t}
            for record, b, t in zip(heldout, base, tuned, strict=True)]
    summary = {"model": MODEL, "training_steps": args.steps, "cases": len(rows),
               "rule_exact": sum(row["rule"]["exact"] for row in rows),
               "repaired_rule_exact": sum(row["repaired_rule"]["exact"] for row in rows),
               "base_exact": sum(row["base"]["exact"] for row in rows),
               "lora_exact": sum(row["lora"]["exact"] for row in rows),
               "peak_allocated_mib": round(torch.cuda.max_memory_allocated() / 2**20)}
    summary["by_case"] = {}
    for case in sorted({row["case"] for row in rows}):
        subset = [row for row in rows if row["case"] == case]
        summary["by_case"][case] = {
            "cases": len(subset),
            **{f"{method}_exact": sum(row[method]["exact"] for row in subset)
               for method in ("rule", "repaired_rule", "base", "lora")},
        }
    (args.output / "results.json").write_text(json.dumps(
        {"summary": summary, "rows": rows}, indent=2), encoding="utf8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
