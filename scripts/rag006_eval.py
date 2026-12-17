"""Frozen synthetic RAG-006 protocol. No network in offline or report mode."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from uuid import uuid4

import rag006_lab as lab
from rag006_lab import ROOT, PROFILES, digest, integrity, read, sha
from rag_quality import ratio

CASES = ROOT / "tests/datasets/rag006-synthetic.json"
FIXTURE = CASES.with_name("rag006-fixture.json")
CONFIG = ROOT / "configs/rag006-experiment.example.json"
MORPH = ROOT / "infra/morphology"
sys.path.insert(0,str(MORPH))
from experiment import PIN, JiebaKeywordTableHandler
from handler import DEFAULT_TERMS

REFUSAL = "В предоставленной документации отсутствует информация для ответа на данный вопрос."
GRADES = ("PASS","PARTIAL","FAIL")


def write(path, value):
    lab.safe_values(value)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")


def factory(profile, upstream):
    integrity()
    if profile == "A0":
        if not upstream or git(upstream,"rev-parse","HEAD") != PIN:
            raise ValueError("A0 needs the pinned upstream Dify checkout")
        directory = upstream / "api/core/rag/datasource/keyword/jieba"
        for file in ("jieba_keyword_table_handler.py","stopwords.py"):
            raw = subprocess.check_output(["git","-C",upstream,"show",f"HEAD:api/core/rag/datasource/keyword/jieba/{file}"])
            if raw != (directory/file).read_bytes():
                raise ValueError("Modified upstream handler or stopwords")
        sys.path.insert(0,str(upstream.resolve()/"api"))
        from core.rag.datasource.keyword.jieba.jieba_keyword_table_handler import JiebaKeywordTableHandler as Stock
        return Stock()
    if profile == "A1":
        spec = importlib.util.spec_from_file_location("rag006_original",lab.REFERENCE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.JiebaKeywordTableHandler()
    return JiebaKeywordTableHandler(mode=profile[0],strategy="priority",aliases=lab.ALIAS if profile=="C+" else "")


def git(repo,*args):
    return subprocess.check_output(["git","-C",repo,*args],text=True).strip()


def retrieval_metrics(targets, ranking):
    wanted = set(targets)
    if not wanted:
        return {}
    ids = [r["logical_id"] for r in ranking[:3]]
    hits = len(wanted.intersection(ids))
    rr = next((1/i for i,k in enumerate(ids,1) if k in wanted),0)
    return dict(hit1=int(bool(ids and ids[0] in wanted)),hit3=int(bool(hits)),mrr=rr,
                precision=hits/3,precision_returned=ratio(hits,len(ids)),recall=hits/len(wanted))


def preflight(cfg):
    lab.validate(cfg)
    d = lab.call(cfg,'datasets/'+cfg["dataset_id"])
    if (d["id"]!=cfg["dataset_id"] or d["indexing_technique"]!="economy" or d["document_count"]!=1):
        raise ValueError("Expected one synthetic document in an economy dataset")
    if cfg["profile"]=="C+" and (d["name"]!="RAG006-CPLUS" or cfg["dataset_id"]!=read(CONFIG)["dataset_id"]
                                    or cfg["document_id"]!=read(CONFIG)["document_id"]):
        raise ValueError("C+ laboratory identity mismatch")
    return {"dataset_id":d["id"],"indexing_technique":d["indexing_technique"]}


def verify_app(cfg):
    s=cfg["verified_settings"]
    expected=dict(model="GigaChat-2-Pro",temperature=.1,top_p=1,max_tokens=2048,
                  context_binding="Knowledge Retrieval/result",user_binding="START/sys.query",
                  memory=False,vision=False,reranking=False,score_threshold=False,top_k=3)
    if any(s[k]!=v or isinstance(v,bool) and s[k] is not v for k,v in expected.items()):
        raise ValueError("Verify Chatflow settings in the lab before E2E")
    if not s["app_id"] or not all(re.fullmatch("[0-9a-f]{64}",s[k] or "") for k in ("system_prompt_sha256","user_prompt_sha256")):
        raise ValueError("Missing operator-verified application ID or prompt hashes")
    info=lab.call(cfg,"info",app=True)
    if not s["app_name"] or info["name"]!=s["app_name"] or info["mode"] not in ("advanced-chat","chat"):
        raise ValueError("Expected chat app")


def ranked(records, segments, cfg, chat=False):
    by_uuid={s["uuid"]:s for s in segments}
    result=[]
    for rank,item in enumerate(records,1):
        s=item if chat else item["segment"]
        uid=s["segment_id"] if chat else s["id"]
        if (uid not in by_uuid or s["document_id"]!=cfg["document_id"] or
                chat and s.get("dataset_id")!=cfg["dataset_id"]):
            raise ValueError("Unexpected document or segment in response")
        content = s.get("content")
        if content is not None and lab.normalize(content)!=lab.normalize(by_uuid[uid]["content"]):
            raise ValueError("Unexpected content for synthetic segment")
        result.append(dict(resource_content=content,position=by_uuid[uid]["position"],rank=rank,uuid=uid,logical_id=by_uuid[uid]["logical_id"],
                           document_id=s["document_id"],score=item.get("score")))
    return result


def base_row(c, conf, run_id):
    return dict(**c, run_id=run_id,date=datetime.now(timezone.utc).isoformat(),commit=conf["commit"],
                config_id=conf["config_id"],mode=conf["mode"],part=conf["part"],profile=conf["profile"],
                evidence=None,keys=None,segment_keys=None,ranking=None,metrics={},answer=None,
                retrieval="NOT_RUN",generation="NOT_RUN",e2e="NOT_RUN",claims=None,refused=None,
                search_s=None,generation_s=None,total_s=None,error=None,limitations=[])


def answer_checks(case, answer):
    """Expose evidence for review; a matching token cannot establish semantic correctness."""
    patterns = {
        "18443": r"(?<!\d)18443(?!\d)", "365": r"(?<!\d)365(?!\d)",
        "8 ГБ": r"(?<!\d)8\s*(?:ГБ|гигабайт\w*)", "25 ГБ": r"(?<!\d)25\s*(?:ГБ|гигабайт\w*)",
        "TEST-101": r"(?<!\w)TEST-101(?!\w)", "TEST-202": r"(?<!\w)TEST-202(?!\w)",
        "setup-test.exe": r"(?<![\w.-])setup-test\.exe(?![\w-])",
        "перезагруз": r"перезагру[зж]", "дней": r"\b(?:день|дня|дней|сут\w*)\b"
    }
    expected = case["expected"]
    tokens = {tok: bool(re.search(pattern,answer,re.I)) for tok,pattern in patterns.items()
              if tok.casefold() in expected.casefold()}
    if case["id"]=="CP-FINAL-014":
        tokens["перезагрузка"]=bool(re.search(r"перезагру[зж]",answer,re.I))
    return dict(expected_markers=tokens,
                numbers=re.findall(r"(?<![\w-])\d+(?!\w)",answer),
                error_codes=re.findall(r"\bTEST-\d+\b",answer,re.I),
                mentions_negation=bool(re.search(r"\b(?:не|нет|без)\b",answer,re.I)),
                possible_unsupported_negative=bool(re.search(r"443\s+не\s+использ",answer,re.I)),
                scope=case["category"],review_required=True)


def observe(row, cfg, handler, segments, index, mode, part):
    q=row["question"]
    raw=handler.extract_keywords(q,None)
    keys=handler.extract_keywords(q)
    row["keys"]={"full":sorted(raw),"limited":sorted(keys),"origin":"local_handler"}
    row["segment_keys"]=index
    start=time.perf_counter()
    if mode=="offline":
        if part=="e2e":
            row["limitations"].append("Offline generation unavailable; use reviewed observations")
            return
        scores=[(len(keys.intersection(v["limited"])),k) for k,v in index.items()]
        ordered=sorted(((s,k) for s,k in scores if s), key=lambda x:(-x[0],x[1]))[:3]
        row["ranking"]=[dict(rank=i,logical_id=k,uuid=next(s.get("uuid") for s in segments if s["logical_id"]==k),
                             score=n) for i,(n,k) in enumerate(ordered,1)]
        row["evidence"]="offline_overlap"
    elif part=="retrieval":
        body=dict(query=q,retrieval_model=dict(search_method="keyword_search",top_k=3,
                  reranking_enable=False,score_threshold_enabled=False))
        records=lab.call(cfg,f'datasets/{cfg["dataset_id"]}/retrieve',body)["records"]
        row["ranking"]=ranked(records,segments,cfg)
        row["evidence"]="dataset_retrieve"
    else:
        response=lab.call(cfg,"chat-messages",dict(query=q,inputs={},response_mode="blocking",
                          conversation_id="",user="rag006-synthetic"),app=True)
        row["total_s"]=time.perf_counter()-start
        answer=response["answer"]
        if not isinstance(answer,str) or not answer.strip():
            raise ValueError("Missing answer")
        resources=response.get("metadata",{}).get("retriever_resources")
        if resources is not None:
            row["ranking"]=ranked(resources,segments,cfg,chat=True)
        row["answer"]=answer
        row["answer_checks"]=answer_checks(row,answer)
        row["evidence"]="chat_response_resources" if resources is not None else "chat_response_only"
        row["limitations"].append("Exact LLM context and generation-only time unavailable")
        row["generation"]="REVIEW_REQUIRED"
        row["e2e"]="REVIEW_REQUIRED"
        if answer.strip()==REFUSAL:
            row["refused"]=True
            row["e2e"]="FAIL" if row["targets"] else "PASS"
    if part=="retrieval":
        row["search_s"]=time.perf_counter()-start
    if row["ranking"] is not None:
        row["metrics"]=retrieval_metrics(row["targets"],row["ranking"])
        if row["targets"]:
            recall=row["metrics"]["recall"]
            row["retrieval"]="PASS" if recall==1 else "PARTIAL" if recall else "FAIL"
        else:
            row["limitations"].append("No target segments; retrieval grade inapplicable")


def apply_reviews(rows, reviews):
    by_id={r["id"]:r for r in rows}
    for key,review in reviews.items():
        r=by_id[key]
        if (not r["answer"] or review["run_id"]!=r["run_id"] or review["answer_sha256"]!=sha(r["answer"].encode())
                or review["e2e"] not in GRADES or review["generation"] not in (*GRADES,"REVIEW_REQUIRED")
                or type(review["refused"])!=bool):
            raise ValueError("Review does not match observation")
        claims=review["claims"]
        if not isinstance(claims,list) or any(type(c["supported"])!=bool or not c["text"].strip() for c in claims):
            raise ValueError("Invalid reviewed claims")
        if not review["refused"] and not claims or review["e2e"]=="PASS" and (
                any(not c["supported"] for c in claims) or review["refused"]==bool(r["targets"])):
            raise ValueError("Inconsistent review")
        if review["generation"] in GRADES and not review.get("context_evidence"):
            raise ValueError("Cite verified Chatflow context for a generation grade")
        if review.get("generation_s") is not None:
            seconds=review["generation_s"]
            if (type(seconds) not in (float,int) or not math.isfinite(seconds) or seconds<0 or
                    not review.get("server_trace_id")):
                raise ValueError("Generation time needs server telemetry")
            r["generation_s"]=seconds
            r["server_trace_id"]=review["server_trace_id"]
        r.update({k:review[k] for k in ("generation","e2e","claims","refused")})
        r["expert_context_evidence"]=review.get("context_evidence")


def summary(rows):
    graded=[r for r in rows if r["e2e"] in GRADES]
    reviewed=[r for r in graded if r["claims"] is not None]
    claims=[c for r in reviewed for c in r["claims"]]
    denom=sum(bool(r["targets"]) for r in rows)
    hit_observed=sum(bool(r["metrics"]) for r in rows)
    result={"search_coverage":ratio(hit_observed,denom),"search_planned":denom,
            "search_observed":hit_observed,"refusal_planned":len(rows)-denom,
            "answer_coverage":ratio(sum(r["answer"] is not None for r in rows),len(rows)),
            "planned":len(rows),"retrieval_observed":sum(r["ranking"] is not None for r in rows),
            "answers_observed":sum(r["answer"] is not None for r in rows),"graded":len(graded),
            "coverage":ratio(len(graded),len(rows))}
    for grade in (*GRADES,"NOT_RUN","REVIEW_REQUIRED"):
        result[grade]=sum(r["e2e"]==grade for r in rows)
    for grade in GRADES:
        result[grade+"_rate"]=ratio(result[grade],len(graded))
    refusals=[r for r in graded if not r["targets"]]
    positive=[r for r in graded if r["targets"]]
    result.update(correct_refusal=ratio(sum(r["e2e"]=="PASS" and r["refused"] is True for r in refusals),len(refusals)),
                  false_refusal=ratio(sum(r["refused"] is True for r in positive),len(positive)),
                  unsupported_claims=ratio(sum(not c["supported"] for c in claims),len(claims)),
                  answers_with_unsupported=ratio(sum(any(not c["supported"] for c in r["claims"]) for r in reviewed),len(reviewed)),
                  claims_reviewed=len(claims),answers_claim_reviewed=len(reviewed))
    for k in ("hit1","hit3","mrr","precision","precision_returned","recall","search_s","generation_s","total_s"):
        values=[r.get(k,r["metrics"].get(k)) for r in rows]
        measured=[v for v in values if v is not None]
        result[k]=statistics.mean(measured) if measured else None
        result[k+"_n"]=len(measured)
    return result


def report(rows, out):
    sums={"all":summary(rows)}
    for suite in ("main","independent"):
        sums[suite]=summary([r for r in rows if r["suite"]==suite])
    write(out/"summary.json",sums)
    template={}
    for r in rows:
        if r["answer"] is not None:
            template[r["id"]]=dict(run_id=r["run_id"],answer_sha256=sha(r["answer"].encode()),
                    e2e=r["e2e"],generation=r["generation"],refused=r["refused"],claims=r["claims"],
                    context_evidence=r.get("expert_context_evidence"))
    write(out/"review-template.json",template)
    lines=["# RAG-006",f"Профиль {rows[0]['profile']}, {rows[0]['mode']} / {rows[0]['part']}.",
           "| Метрика | Все | Основные | Независимые |","|---|---:|---:|---:|"]
    for k in sums["all"]:
        vals=[s[k] for s in sums.values()]
        lines.append("| "+k+" | "+" | ".join("N/A" if v is None else str(round(v,5)) for v in vals)+" |")
    lines+=["","| Вопрос | Выдача по рангу | Поиск | Генерация | E2E | Ошибка |","|---|---|---|---|---|---|"]
    for r in rows:
        names=", ".join(i["logical_id"] for i in r["ranking"] or [])
        lines.append(f"| {r['id']} | {names} | {r['retrieval']} | {r['generation']} | {r['e2e']} | {r['error'] or ''} |")
    (out/"report.md").write_text("\n".join(lines)+"\n",encoding="utf-8")


def execution(args,cfg):
    live=args.mode=="live"
    profile=args.profile or cfg["profile"]
    if live and (not args.approved_lab or profile!=cfg["profile"]):
        raise ValueError("Live requires explicit approval and matching lab profile")
    cases=[c for c in read(CASES) if all(not value or c[key]==value for key,value in
           (("id",args.test),("category",args.category),("suite",args.suite)))]
    if not cases:
        raise ValueError("Empty case selection")
    containers=None
    if live:
        preflight(cfg)
        containers=lab.profile_probe(cfg)
        snap=lab.export(cfg)
        if args.part=="e2e":
            verify_app(cfg)
    else:
        snap=read(args.corpus)
    seg=lab.verify_snapshot(snap)
    h=factory(profile,args.upstream)
    index={}
    for s in seg:
        full=sorted(h.extract_keywords(s["content"],None))
        limited=sorted(h.extract_keywords(s["content"],cfg["keyword_limit"]))
        if live and set(limited)!=set(s["keywords"]):
            raise ValueError("Index keys do not match active handler; abort before queries")
        index[s["logical_id"]]=dict(full=full,limited=limited,stored=s.get("keywords"))
    conf=dict(commit=git(ROOT,"rev-parse","HEAD"),mode=args.mode,part=args.part,profile=profile,
              origin=snap["origin"],dify="1.9.2",upstream=PIN,containers=containers,
              evaluator_sha256=sha(Path(__file__).read_bytes()),transport_sha256=sha(Path(lab.__file__).read_bytes()),
              handler_sha256={"A0":lab.A0,"A1":lab.A1}.get(profile,sha((MORPH/"handler.py").read_bytes())),
              a1_sha256=lab.A1,source_sha256=lab.SOURCE,split_sha256=digest([(s["logical_id"],s["content"]) for s in seg]),
              questions_sha256=sha(CASES.read_bytes()),selection=[c["id"] for c in cases],
              aliases=lab.ALIAS if profile=="C+" else "",keyword_limit=cfg["keyword_limit"],
              protected_terms=DEFAULT_TERMS+","+cfg["protected_terms"],top_k=3,reranking=False,score_threshold=False,
              active_mode=profile[0] if profile in ("C","C+") else profile,
              app_settings=cfg["verified_settings"] if live else None,
              dataset_id=snap.get("dataset_id"),document_id=snap.get("document_id"),
              protected_terms_active=profile not in ("A0","A1"),
              index_sha256=digest(index),query_keyword_limit=10,key_selection="priority" if profile in ("B","C","C+") else "original",
              llm_settings_source="operator_verified" if live and args.part=="e2e" else None)
    conf["dictionary_sha256"]=digest([conf["protected_terms"],conf["aliases"]])
    conf["config_id"]=digest(conf)
    out=args.out
    out.mkdir(parents=True,exist_ok=False)
    write(out/"config.json",conf)
    write(out/"segments.json",snap)
    rows=[]
    run_id=str(uuid4())
    blocked=None
    with (out/"observations.jsonl").open("x",encoding="utf-8") as f:
        for c in cases:
            r=base_row(c,conf,run_id)
            if blocked:
                r["error"]=blocked
            else:
                try:
                    observe(r,cfg,h,seg,index,args.mode,args.part)
                except (ValueError,KeyError,TypeError,OSError) as exc:
                    r["error"]=str(exc) if isinstance(exc,ValueError) and str(exc).startswith("Dify HTTP ") else type(exc).__name__
                    if live:
                        blocked="Stopped after transport or evidence error; see preceding case"
            f.write(json.dumps(r,ensure_ascii=False,allow_nan=False)+"\n")
            f.flush()
            rows.append(r)
    report(rows,out)
    return int(any(r["error"] for r in rows))


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("command",choices=["preflight","export","profile","run","report"])
    p.add_argument("--config",type=Path,default=CONFIG)
    p.add_argument("--mode",choices=["offline","live"],default="offline")
    p.add_argument("--part",choices=["retrieval","e2e"],default="retrieval")
    p.add_argument("--profile",choices=PROFILES)
    p.add_argument("--test"); p.add_argument("--category"); p.add_argument("--suite",choices=["main","independent"])
    p.add_argument("--upstream",type=Path); p.add_argument("--corpus",type=Path,default=FIXTURE)
    p.add_argument("--out",type=Path); p.add_argument("--input",type=Path); p.add_argument("--reviews",type=Path)
    p.add_argument("--approved-lab",action="store_true")
    args=p.parse_args(argv)
    integrity()
    cfg=read(args.config)
    lab.validate(cfg)
    if args.command=="report":
        if not args.input or not args.out:
            p.error("report needs --input observations.jsonl and new --out")
        rows=[json.loads(line) for line in args.input.read_text(encoding="utf-8-sig").splitlines()]
        if not rows or len({(r["run_id"],r["config_id"]) for r in rows})!=1 or len({r["id"] for r in rows})!=len(rows):
            raise ValueError("Mixed or duplicate observations")
        conf=read(args.input.parent/"config.json")
        frozen=conf.copy()
        identity=frozen.pop("config_id")
        if digest(frozen)!=identity or rows[0]["config_id"]!=identity:
            raise ValueError("Observation configuration mismatch")
        if conf["questions_sha256"]!=sha(CASES.read_bytes()):
            raise ValueError("Question set changed")
        cases={c["id"]:c for c in read(CASES)}
        found={r["id"]:r for r in rows}
        if not set(found)<=set(conf["selection"]):
            raise ValueError("Unknown observation")
        restored=[]
        for key in conf["selection"]:
            if key in found:
                r=found[key]
                if any(r[k]!=v for k,v in cases[key].items()):
                    raise ValueError("Case identity mismatch")
            else:
                r=base_row(cases[key],conf,rows[0]["run_id"])
                r["error"]="Missing observation in incomplete run"
            restored.append(r)
        rows=restored
        if args.reviews:
            apply_reviews(rows,read(args.reviews))
        args.out.mkdir(parents=True,exist_ok=False)
        write(args.out/"reviewed.json",rows)
        report(rows,args.out)
        return 0
    if args.command=="run":
        if not args.out:
            p.error("run needs new --out")
        if os.getenv("RAG_PROTECTED_TERMS","")!=cfg["protected_terms"]:
            p.error("RAG_PROTECTED_TERMS must match configuration")
        return execution(args,cfg)
    if not args.approved_lab:
        p.error("Lab operations require --approved-lab")
    if args.command=="profile":
        print(json.dumps(lab.profile_probe(cfg)))
    elif args.command=="preflight":
        print(json.dumps(preflight(cfg)))
    else:
        if not args.out or args.out.exists():
            p.error("export needs new --out file")
        snap=lab.export(cfg)
        args.out.parent.mkdir(parents=True,exist_ok=True)
        write(args.out,snap)
    return 0


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as error:
        # Keep server payloads, local tokens and Docker command lines out of logs.
        sys.exit(f"RAG-006 stopped: {error}" if isinstance(error,ValueError) else f"RAG-006 stopped: {type(error).__name__}")
