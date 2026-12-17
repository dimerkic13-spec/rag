"""Run five frozen synthetic profiles twice and compare non-timing retrieval evidence."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=False)
    for profile in ("A0","A1","B","C","C+"):
        baseline=None
        for seed in ("13","29"):
            folder=args.output/f"{profile}-{seed}"
            cmd=[sys.executable,str(ROOT/"scripts/rag006_eval.py"),"run","--profile",profile,
                 "--upstream",str(args.upstream),"--out",str(folder)]
            subprocess.run(cmd,check=True,env={**os.environ,"PYTHONHASHSEED":seed})
            obs=[json.loads(line) for line in (folder/"observations.jsonl").read_text(encoding="utf-8").splitlines()]
            evidence=[(r["id"],r["keys"],r["segment_keys"],r["ranking"],r["metrics"],r["config_id"]) for r in obs]
            if len(evidence)!=37 or any(r["answer"] is not None or r["error"] or r["evidence"]!="offline_overlap" for r in obs):
                raise ValueError("Incomplete offline comparison")
            if baseline is not None and evidence!=baseline:
                raise ValueError(f"{profile}: inconsistent retrieval")
            baseline=evidence
        replay=folder.parent/f"{profile}-replay"
        subprocess.run([sys.executable,str(ROOT/"scripts/rag006_eval.py"),"report","--input",
                        str(folder/"observations.jsonl"),"--out",str(replay)],check=True)
        for file in ("summary.json","report.md"):
            if (folder/file).read_bytes()!=(replay/file).read_bytes():
                raise ValueError(f"Replay differs: {file}")
    print("Verified 185 retrieval observations twice; five reports replayed.")


if __name__=="__main__":
    main()
