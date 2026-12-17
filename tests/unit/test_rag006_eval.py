import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import rag006_eval as ev


class ProtocolTests(unittest.TestCase):
    def test_def_002(self):
        rows = [{"logical_id":"Chunk-05"}, {"logical_id":"Chunk-04"}]
        m = ev.retrieval_metrics(["Chunk-04"], rows)
        self.assertEqual(list(m.values()), [0, 1, .5, 1/3, .5, 1])

    def test_duplicate_empty_and_abstention(self):
        m = ev.retrieval_metrics(["a","b"], [{"logical_id":"a"}]*3)
        self.assertEqual(m["recall"], .5)
        self.assertEqual(m["precision"], 1/3)
        self.assertIsNone(ev.retrieval_metrics(["a"], [])["precision_returned"])
        self.assertEqual(ev.retrieval_metrics([], []), {})

    def test_protocol(self):
        cases = ev.read(ev.CASES)
        self.assertEqual((len(cases),len({c["id"] for c in cases}),sum(not c["targets"] for c in cases)),(37,37,7))
        ev.integrity()

    def test_def_011_and_012(self):
        m=ev.retrieval_metrics(["Chunk-03"],[{"logical_id":"Chunk-01"}])
        self.assertEqual(m["hit3"],0)
        case=next(c for c in ev.read(ev.CASES) if c['id']=='IND-020')
        row=ev.base_row(case,dict(commit='abc',config_id='cfg',mode='live',part='e2e',profile='C+'),'example')
        row.update(answer="Стандартный порт 18443. Порт 443 не используется.",e2e='REVIEW_REQUIRED')
        self.assertIsNone(ev.summary([row])['PASS_rate'])
        review=dict(run_id='example',answer_sha256=ev.sha(row['answer'].encode()),e2e='PARTIAL',
                    generation='REVIEW_REQUIRED',refused=False,claims=[
                    dict(text='Стандартный порт 18443',supported=True),dict(text='443 не используется',supported=False)])
        ev.apply_reviews([row],{row['id']:review})
        self.assertEqual(ev.summary([row])['unsupported_claims'],.5)
        self.assertEqual(ev.summary([row])['PARTIAL_rate'],1)
        with self.assertRaises(ValueError):
            ev.apply_reviews([row],{row['id']:dict(review,e2e='PASS')})

    def test_incomplete_replay_and_refusal(self):
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/"run"
            cfg=Path(tmp)/"report"
            ev.main(["run","--profile","A1","--mode","offline","--part","e2e","--out",str(out)])
            obs=out/"observations.jsonl"
            lines=obs.read_text(encoding="utf-8").splitlines()
            obs.write_text(lines[0]+"\n",encoding="utf-8")
            ev.main(["report","--input",str(obs),"--out",str(cfg)])
            s=json.loads((cfg/"summary.json").read_text())
            self.assertEqual((s["all"]["planned"],s["all"]["NOT_RUN"],s["all"]["graded"]),(37,37,0))

    def test_advisory_checks_do_not_pass_wrong_unit_or_extra_claim(self):
        cases={c["id"]:c for c in ev.read(ev.CASES)}
        flags=ev.answer_checks(cases["IND-006"],"8 ГБ ОЗУ и 25 МБ")
        self.assertEqual(flags["expected_markers"],{"8 ГБ":True,"25 ГБ":False})
        flags=ev.answer_checks(cases["IND-020"],"Стандартный порт 18443. Порт 443 не используется.")
        self.assertTrue(flags["possible_unsupported_negative"])
        self.assertTrue(flags["review_required"])
