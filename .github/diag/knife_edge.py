"""Throwaway diagnostic: how often does a variant keep its figures across numeric paths?

Each ``num_batch`` chunks the prompt differently, so the same request takes a different
floating-point path through the model: a stand-in for a different CPU. A variant that
keeps its figures on most paths is robust; one that flips is on a knife-edge.

usage: knife_edge.py VARIANT CASE MODEL
"""

import sys
from typing import Any

from benchmark.cases import CASES
from benchmark.compare import Contender, run_case
from buy_agent import agent as agent_module
from buy_agent import providers
from buy_agent.chat import Prompt
from buy_agent.extraction import EXTRACTION_PROMPT

REMINDER = (
    "\n\nCopy each product's price, rating and review count exactly as the results "
    "print them; -1 only where the results print none."
)

variant, case_name, model = sys.argv[1], sys.argv[2], sys.argv[3]
if variant == "reminder":
    agent_module.EXTRACTION_PROMPT = Prompt(
        EXTRACTION_PROMPT.system, EXTRACTION_PROMPT.human + REMINDER
    )
elif variant != "current":
    raise SystemExit(f"unknown variant {variant}")

batch = {"size": 512}
original_chat = providers.OllamaClient.chat


def chat(self: Any, **kwargs: Any) -> Any:
    kwargs["options"] = {**kwargs["options"], "num_batch": batch["size"]}
    return original_chat(self, **kwargs)


providers.OllamaClient.chat = chat  # type: ignore[method-assign]

case = CASES[case_name]
contender = Contender.served("ollama", model)
rows = []
import os
for size in [int(b) for b in os.environ.get("BATCHES", "512 256 128 64 32").split()]:
    batch["size"] = size
    run = run_case(contender, case)
    card = run.scorecard
    if card is None:
        rows.append(f"{variant:9} {case_name:10} {model:11} batch {size:3}  FAILED {run.failure}")
    else:
        right, out_of = card.counts["figures"]
        rows.append(
            f"{variant:9} {case_name:10} {model:11} batch {size:3}  score {card.score:.3f}"
            f"  figures {right}/{out_of}  model {sum(run.seconds.values()):.0f}s"
        )
    print(rows[-1], flush=True)

print("=== SUMMARY ===")
print("\n".join(rows))
