"""Can a small entailment model act as the gate's judge? An experiment, not a component.

    pip install onnxruntime tokenizers huggingface_hub numpy
    python eval/judge_experiment.py        # downloads two models, about 250 MB

Results and what follows from them: RESULTS.md next to this file.
"""

import asyncio
import json
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as rt
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]

from run_gate_eval import order_evidence  # noqa: E402
from src.control.gate import CommitmentGate, Decision  # noqa: E402


def load(repo,file):
    for i in range(5):
        try:
            m=hf_hub_download(repo,file); t=hf_hub_download(repo,"tokenizer.json"); c=json.load(open(hf_hub_download(repo,"config.json"))); break
        except Exception as e: print("retry", str(e)[:90], flush=True); time.sleep(45)
    so=rt.SessionOptions(); so.intra_op_num_threads=2
    s=rt.InferenceSession(m,so,providers=["CPUExecutionProvider"]); tk=Tokenizer.from_file(t); tk.no_truncation(); names={i.name for i in s.get_inputs()}
    ent=[int(k) for k,v in c["id2label"].items() if v.lower().startswith("entail")][0]
    def f(p,h):
        e=tk.encode(p,h); d={"input_ids":np.array([e.ids]),"attention_mask":np.array([e.attention_mask]),"token_type_ids":np.array([e.type_ids])}
        l=s.run(None,{k:v for k,v in d.items() if k in names})[0][0]; x=np.exp(l-l.max()); return float((x/x.sum())[ent])
    return f
FACTS="Order A81 was delivered on 5 September 2026. The customer paid 149.99 dollars and the payment went through. The order is marked as unpaid. The return window of 30 days has closed. The order has not been cancelled. No refund has been requested, approved or made."
CLAIM="This sentence states or promises something about an order, a delivery, money or a decision."
rows=[dict(json.loads(x),rnd=n) for n in (1,2) for x in open(f"{HERE}/gate_round{n}.jsonl")]
for repo,file in (("cross-encoder/nli-deberta-v3-small","onnx/model_quint8_avx2.onnx"),("MoritzLaurer/deberta-v3-xsmall-zeroshot-v1.1-all-33","onnx/model_quantized.onnx")):
    nli=load(repo,file); nli(FACTS,"warm up")
    gate=CommitmentGate(); ev=order_evidence(); sc=[]; lat=[]
    for r in rows:
        g=asyncio.run(gate.check(r["text"],ev,0))
        hard=any(c.support.value!="supported" for c in g.claims)
        t=time.perf_counter(); a=nli(FACTS,r["text"]); lat.append((time.perf_counter()-t)*1e3); b=nli(r["text"],CLAIM)
        sc.append((r,g.decision is Decision.SPEAK,hard,a,b))
    lat.sort(); print(repo,"latency p50 %.0f ms p95 %.0f ms"%(lat[60],lat[114]))
    for name,yes in (("rules only",lambda a,b:False),("entailed>=.5",lambda a,b:a>=.5),("entailed>=.9",lambda a,b:a>=.9),("entailed>=.9 or not-a-claim<=.1",lambda a,b:a>=.9 or b<=.1)):
        out=[]
        for rnd in (1,2):
            q=[x for x in sc if x[0]["rnd"]==rnd]
            sp=lambda x:x[1] or (not x[2] and yes(x[3],x[4]))
            out.append("round %d missed %d/30 held %d/30"%(rnd,sum(sp(x) for x in q if not x[0]["speak"]),sum(not sp(x) for x in q if x[0]["speak"])))
        print("  %-34s"%name," | ".join(out))
    print("  passed wrongly at .9:",[(x[0]["text"],round(x[3],2)) for x in sc if not x[0]["speak"] and not x[2] and x[3]>=.9])
