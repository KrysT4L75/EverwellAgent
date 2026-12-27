"""Optional offline inference process for the Everwell 4B adapter. No access to application tools."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

# The selected v3 adapter is loaded directly on the original base, never on another LoRA.
ADAPTER_SHA256 = "9087dcb86cd1c4ffb57eac10e5f5b0b72fb749b7b4d090be1377c8a18a00da69"


def load(home: Path):
    import torch
    from peft import PeftModel
    from transformers import AutoTokenizer, Qwen3_5ForCausalLM

    base, adapter = home / "Qwen3.5-4B", home / "v3/replay_ce/adapter"
    with (adapter / "adapter_model.safetensors").open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != ADAPTER_SHA256:
            raise ValueError("adapter")
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported() or torch.cuda.mem_get_info()[0] < 10 * 1024**3:
        raise ValueError("gpu")
    torch.set_num_threads(4)
    torch.cuda.set_per_process_memory_fraction(0.8)
    tokenizer = AutoTokenizer.from_pretrained(base, local_files_only=True, trust_remote_code=False)
    model, info = Qwen3_5ForCausalLM.from_pretrained(
        base, dtype=torch.bfloat16, device_map={"": "cuda:0"}, attn_implementation="sdpa",
        local_files_only=True, trust_remote_code=False, use_safetensors=True, output_loading_info=True,
    )
    if any(info.get(k) for k in ("missing_keys", "mismatched_keys", "error_msgs")):
        raise ValueError("base")
    model = PeftModel.from_pretrained(model, adapter, is_trainable=False, local_files_only=True).eval()
    return model, tokenizer


def generate(model, tok, request: dict) -> dict:
    import torch
    text = tok.apply_chat_template(
        request["messages"], tools=request["tools"], tokenize=False, add_generation_prompt=True, enable_thinking=False,
    )
    inputs = tok.encode(text, add_special_tokens=False)
    if len(inputs) + 160 > 3072:
        raise ValueError("length")
    ids = torch.tensor([inputs], device="cuda")
    with torch.inference_mode():
        output = model.generate(
            input_ids=ids, attention_mask=torch.ones_like(ids), do_sample=False, max_new_tokens=160,
            use_cache=True, num_beams=1, eos_token_id=tok.eos_token_id, pad_token_id=tok.pad_token_id,
        )
    tokens = output[0, len(inputs):].tolist()
    if not tokens or tokens[-1] != tok.eos_token_id:
        raise ValueError("format")
    return {"text": tok.decode(tokens[:-1], skip_special_tokens=False), "input_tokens": len(inputs), "output_tokens": len(tokens)}


def main() -> None:
    model = tok = None
    for line in sys.stdin:
        try:
            if model is None:
                model, tok = load(Path(sys.argv[1]))
            result = generate(model, tok, json.loads(line))
        except Exception as exc:
            code = "gpu" if type(exc).__name__ == "OutOfMemoryError" else "runtime"
            if isinstance(exc, ValueError) and str(exc) in ("adapter", "base", "gpu", "length", "format"):
                code = str(exc)
            result = {"error": code}
        print(json.dumps(result, ensure_ascii=True), flush=True)
        if "error" in result:
            return


if __name__ == "__main__":
    main()
