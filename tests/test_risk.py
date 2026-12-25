"""AI integration tests use isolated, freshly seeded SQLite databases."""
import json
import math
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import core, risk, auth
from app.main import app


class RiskTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.old=core.DB
        self.old_auth=auth.DATA
        auth.DATA=Path(self.temp.name)/"identity"
        core.DB=Path(self.temp.name)/"risk.db"
        core.init()

    def tearDown(self):
        core.DB=self.old
        auth.DATA=self.old_auth
        self.temp.cleanup()

    def test_model_and_exact_explanations(self):
        r=risk.predict(1200000,1250000,25000,0,True)
        logit=r["intercept"]+sum(f["log_odds_contribution"] for f in r["factors"])
        self.assertAlmostEqual(r["probability"],1/(1+math.exp(-logit)))
        self.assertEqual(r["decision"],"blocked")
        self.assertEqual(risk.MODEL["metrics"]["test_samples"],6000)
        self.assertEqual(risk.MODEL["metrics"]["training_samples"],18000)

    def test_low_risk_posts_and_replays_immutable_assessment(self):
        r,replay=core.transfer("A100","A200",2500,"low")
        self.assertFalse(replay); self.assertEqual(r["decision"],"approved")
        with patch("app.core.assess",side_effect=RuntimeError("Should never re-score")):
            again,replay=core.transfer("A100","A200",2500,"low")
        self.assertTrue(replay); self.assertEqual(r["assessment_id"],again["assessment_id"])
        self.assertEqual(r["risk"],again["risk"])
        d=core.snapshot()
        self.assertEqual(d["accounts"][0]["balance"],247500)
        self.assertEqual(len(d["ledger"]),2)
        self.assertEqual(len(d["events"]),1)
        self.assertEqual(d["risk_counts"]["approved"],1)
        self.assertTrue(d["metrics"]["balanced"])

    def test_review_block_no_money_or_events(self):
        before=core.snapshot()
        review,_=core.transfer("A100","A300",180000,"review")
        block,_=core.transfer("A400","A300",1200000,"block")
        self.assertEqual(review["decision"],"review")
        self.assertEqual(block["decision"],"blocked")
        self.assertIsNone(review["id"]); self.assertIsNone(block["id"])
        after=core.snapshot()
        for key in ["accounts","transfers","ledger","events","metrics"]:
            self.assertEqual(before[key],after[key])
        self.assertEqual(after["risk_counts"],{"approved":0,"review":1,"blocked":1})

    def test_concurrent_block_replay_and_conflict(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(lambda _:core.transfer("A400","A300",1200000,"block"),range(12)))
        self.assertEqual(len({r[0]["assessment_id"] for r in results}),1)
        self.assertEqual(sum(not r[1] for r in results),1)
        self.assertEqual(core.snapshot()["risk_counts"]["blocked"],1)
        self.assertEqual(core.snapshot()["metrics"]["payments"],0)
        with self.assertRaises(core.Conflict): core.transfer("A400","A300",100,"block")

    def test_preview_read_only_and_server_history(self):
        r=core.preview("A100","A200",2500)
        self.assertEqual(r["features"]["new_recipient"],1)
        self.assertEqual(core.snapshot()["risk_assessments"],[])
        core.transfer("A100","A200",2500,"a")
        r=core.preview("A100","A200",2500)
        self.assertEqual(r["features"]["new_recipient"],0)
        self.assertEqual(r["features"]["recent_transfers"],1)
        self.assertEqual(r["typical_amount_cents"],2500)

    def test_model_failure_rolls_back(self):
        before=core.snapshot()
        with patch("app.core.risk.predict",side_effect=RuntimeError("Model unavailable")):
            with self.assertRaises(RuntimeError): core.transfer("A100","A200",100,"fail")
        self.assertEqual(core.snapshot(),before)

    def test_legacy_transfer_compatibility(self):
        # Mimic a transfer stored by the original PayFlow version before any AI audits.
        t,_=core.transfer("A100","A200",100,"legacy")
        with core.transaction() as c: c.execute("DROP TABLE risk_assessments")
        core.init()
        r,replay=core.transfer("A100","A200",100,"legacy")
        self.assertTrue(replay); self.assertEqual(r["id"],t["id"])
        self.assertIsNone(r["risk"])
        self.assertEqual(core.snapshot()["metrics"]["payments"],1)

    def test_api_decisions_and_preview_auth(self):
        p={"source":"A400","destination":"A300","amount_cents":1200000}
        with TestClient(app) as client:
            self.assertEqual(client.post("/api/risk/preview",json=p).status_code,401)
            reg=client.post("/api/auth/register",json={"username":"owner","password":"testing-password-123"})
            self.assertEqual(reg.status_code,201)
            headers={"X-CSRF-Token":reg.json()["csrf"]}
            r=client.post("/api/risk/preview",headers=headers,json=p)
            self.assertEqual(r.status_code,200); self.assertEqual(r.json()["decision"],"blocked")
            r=client.post("/api/transfers",headers={**headers,"Idempotency-Key":"block"},json=p)
            self.assertEqual(r.status_code,200); self.assertIsNone(r.json()["transfer_id"])
            self.assertEqual(r.json()["decision"],"blocked")
            p={"source":"A100","destination":"A300","amount_cents":180000}
            r=client.post("/api/transfers",headers={**headers,"Idempotency-Key":"review"},json=p)
            self.assertEqual(r.status_code,202); self.assertEqual(r.json()["decision"],"review")
            d=client.get("/api/dashboard",headers=headers).json()
            self.assertEqual(d["metrics"]["payments"],0)
            self.assertEqual(d["risk_counts"]["review"],1)
            self.assertEqual(client.get("/api/risk/model",headers=headers).json()["algorithm"],"Logistic regression")
            self.assertEqual(client.post("/api/risk/preview",headers=headers,json={**p,"amount_cents":-1}).status_code,422)

    def test_risk_audit_atomic_with_ledger(self):
        # Inject a database error after attempted ledger/outbox insert.
        before=core.snapshot()
        with core.transaction() as c:
            c.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON risk_assessments BEGIN SELECT RAISE(ABORT, 'test audit error'); END;")
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            core.transfer("A100","A200",2500,"bad")
        self.assertEqual(core.snapshot(),before)
