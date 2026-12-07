"""Simulated Dify transport: no external socket, lab credential or model."""
import io
import json
import os
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"scripts"))
import rag006_eval as ev
import rag006_lab as lab


@contextmanager
def response(value):
    yield io.BytesIO(json.dumps(value).encode())


class LabTests(unittest.TestCase):
    def setUp(self):
        self.cfg=lab.read(ev.CONFIG)
        self.seg=[]
        for i,s in enumerate(lab.read(ev.FIXTURE)["segments"],1):
            self.seg.append(dict(id=f"00000000-0000-4000-8000-{i:012}", position=i,
                                 content=s["content"],document_id=self.cfg["document_id"],
                                 status="completed",enabled=True,keywords=["тест"]))

    def test_only_exact_origin(self):
        with patch.object(lab,"build_opener") as opener:
            for origin in [lab.LAB+"/",lab.LAB+"@outside.invalid","http://127.0.0.1:8080","http://localhost:8081"]:
                with self.assertRaises(ValueError):
                    lab.call(dict(self.cfg,base_url=origin),"info")
            opener.assert_not_called()
        self.assertIsNone(lab.NoRedirect().redirect_request(None,None,None,None,None,None))

    @patch.dict(os.environ,{"DIFY_KNOWLEDGE_API_KEY":"synthetic-only-secret"})
    @patch.object(lab,"build_opener")
    def test_export_and_errors(self,opener):
        http=opener.return_value.open
        http.side_effect=[response(dict(data=self.seg[::-1],total=5,page=1,has_more=True)),
                          response(dict(data=[],total=5,page=2,has_more=False))]
        snap=lab.export(self.cfg)
        self.assertEqual(snap["segments"][0]["position"],1)
        for failure in [401,403,429,503]:
            http.side_effect=HTTPError(lab.LAB,failure,"unused",{},None)
            with self.assertRaisesRegex(ValueError,str(failure)):
                lab.call(self.cfg,"info")
        http.side_effect=TimeoutError()
        with self.assertRaisesRegex(ValueError,"timeout"):
            lab.call(self.cfg,"info")
        http.side_effect=[response(dict(answer="synthetic-only-secret"))]
        with self.assertRaises(ValueError):
            lab.call(self.cfg,"info")

    def test_chat_and_rank_provenance(self):
        segments=[dict(s,uuid=s["id"],logical_id=f"Chunk-{s['position']:02}") for s in self.seg]
        items=[{"segment":self.seg[4]}, {"segment":self.seg[3],"score":.175}]
        out=ev.ranked(items,segments,self.cfg)
        self.assertEqual([(r["rank"],r["position"],r["score"]) for r in out],[(1,5,None),(2,4,.175)])
        case=next(c for c in lab.read(ev.CASES) if c["id"]=="IND-020")
        row=ev.base_row(case,dict(commit="abc",config_id="test",mode="mock",part="e2e",profile="A1"),"x")
        with patch.object(lab,"call",return_value=dict(answer="18443; 443 не используется")) as req:
            ev.observe(row,self.cfg,ev.factory("A1",None),segments,{},"live","e2e")
            self.assertEqual(req.call_args.args[2]["conversation_id"],"")
        self.assertIsNone(row["ranking"])
        self.assertEqual(row["e2e"],"REVIEW_REQUIRED")

    def test_wrong_document_and_foreign_resource(self):
        rows=[dict(s,logical_id=f"Chunk-{i:02}",uuid=s["id"],sha256=lab.sha(s["content"].encode()))
              for i,s in enumerate(self.seg,1)]
        snap=dict(origin="dify_export",dataset_id=self.cfg["dataset_id"],document_id=self.cfg["document_id"],segments=rows)
        lab.verify_snapshot(snap)
        rows[0]["status"]="indexing"
        with self.assertRaises(ValueError):
            lab.verify_snapshot(snap)
        with self.assertRaises(ValueError):
            ev.ranked([{"segment":dict(self.seg[0],document_id=self.seg[0]["id"])}],rows,self.cfg)
