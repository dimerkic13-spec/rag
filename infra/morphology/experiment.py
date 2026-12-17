"""Offline RAG-006 experiment. Supply an unmodified pinned Dify checkout."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from statistics import median
from time import perf_counter

from handler import JiebaKeywordTableHandler

PIN = "ec871819e46de82f2f9ee33a71a61d96a58bdb37"
# Two individual facts per section make false matches visible.
DOCUMENTS = {
    "ram": "Минимальный объем оперативной памяти составляет 8 ГБ.",
    "disk": "Минимальный объем свободного места составляет 25 ГБ.",
    "setup": "Для установки необходимо запустить файл setup-test.exe.",
    "reboot": "После установки необходимо перезагрузить компьютер.",
    "port": "Стандартный порт приложения: 18443.",
    "cert": "Срок действия тестового сертификата: 365 дней.",
    "101": "Ошибка TEST-101 означает отсутствие сертификата.",
    "202": "Ошибка TEST-202 означает недоступность сервера.",
}
QUESTIONS = [
    ("Какой стандартный порт приложения?", "port"), ("порт", "port"), ("ПОРТ", "port"),
    ("Какие порты используются?", "port"), ("Какой номер порта приложения?", "port"),
    ("Какой срок действия тестового сертификата?", "cert"), ("Как долго действует сертификат?", "cert"),
    ("Сколько оперативной памяти необходимо?", "ram"), ("Сколько свободного места требуется?", "disk"),
    ("Как установить приложение?", "setup"), ("Для чего используется setup-test.exe?", "setup"),
    ("Нужно ли перезагружать компьютер после установки?", "reboot"), ("Ошибка TEST-101.", "101"),
    ("Что означает TEST-202?", "202"), ("18443.", "port"), ("365.", "cert"), ("Сколько стоит лицензия?", None),
]


def measure(handler, budget):
    start = perf_counter()
    keys = {doc: handler.extract_keywords(body, budget) for doc, body in DOCUMENTS.items()}
    indexing = perf_counter() - start
    cases = []
    latency = []
    for query, gold in QUESTIONS:
        start = perf_counter()
        terms = handler.extract_keywords(query)
        scores = {doc: len(terms & words) for doc, words in keys.items() if terms & words}
        # Dify counts distinct matching terms. Stable ID breaks ties in this report only.
        ranking = sorted(scores, key=lambda doc: (-scores[doc], doc))
        latency.append(perf_counter() - start)
        cases.append(dict(query=query, expected=gold, keys=sorted(terms), ranked=ranking[:4],
                          scores=scores, top_tie=sum(s == max(scores.values()) for s in scores.values()) > 1))
    hits = [c["expected"] in c["ranked"] for c in cases[:-1]]
    returned = sum(len(c["ranked"]) for c in cases)
    return dict(recall_at_4=sum(hits)/16, precision_returned=sum(hits)/returned if returned else 0,
                top1=sum(c["ranked"][:1] == [c["expected"]] for c in cases[:-1])/16,
                irrelevant_returned=returned-sum(hits), price_empty=not cases[-1]["ranked"],
                index_ms=round(indexing*1000,3), median_query_ms=round(median(latency)*1000,3), cases=cases)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--export-corpus", type=Path, help="New directory for eight synthetic UTF-8 files")
    args = parser.parse_args()
    if args.export_corpus:
        args.export_corpus.mkdir(parents=True, exist_ok=False)
        for doc, body in DOCUMENTS.items():
            (args.export_corpus / f"{doc}.txt").write_text(body, encoding="utf-8")
    sha = subprocess.check_output(["git","-C",args.upstream,"rev-parse","HEAD"],text=True).strip()
    if sha != PIN:
        parser.error("Use pinned Dify checkout")
    sys.path.insert(0,str(args.upstream.resolve()/"api"))
    from core.rag.datasource.keyword.jieba.jieba_keyword_table_handler import JiebaKeywordTableHandler as Stock
    runs = {}
    for mode in ("A","B","C","lemmas","C+"):
        if mode == "A":
            handler = Stock()
        elif mode == "C+":
            handler = JiebaKeywordTableHandler(mode="C", aliases="установить=установка")
        else:
            handler = JiebaKeywordTableHandler(mode=mode, aliases="")
        for budget in (2, 5, 10, None):
            runs[f"{mode}/{budget}"] = measure(handler, budget)
    args.output.write_text(json.dumps(dict(product="RAG Test Product",version="1.0", upstream=sha,
        python=sys.version.split()[0],generation="not_run", document_keys=list(DOCUMENTS),runs=runs),
        ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
