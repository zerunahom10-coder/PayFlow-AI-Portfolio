import tempfile, unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from app import core, auth
from app.main import app
from fastapi.testclient import TestClient
class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=core.DB
        self.old_auth=auth.DATA
        auth.DATA=Path(self.tmp.name)/"identity"
        core.DB=Path(self.tmp.name)/"test.db"
        core.init()
    def tearDown(self):
        core.DB=self.old
        auth.DATA=self.old_auth
        self.tmp.cleanup()
    def test_idempotency(self):
        a,_=core.transfer("A100","A200",1000,"key")
        b,replay=core.transfer("A100","A200",1000,"key")
        self.assertEqual(a['id'],b['id']); self.assertTrue(replay)
        with self.assertRaises(core.Conflict): core.transfer("A100","A200",2000,"key")
        self.assertEqual(core.snapshot()['metrics']['payments'],1)
    def test_concurrent_overdraft(self):
        def work(i):
            try: core.transfer("A100","A200",100000,str(i)); return True
            except core.Conflict: return False
        with ThreadPoolExecutor(max_workers=8) as pool: results=list(pool.map(work,range(12)))
        self.assertEqual(sum(results),2)
        self.assertTrue(core.snapshot()['metrics']['balanced'])
        self.assertEqual(core.snapshot()['accounts'][0]['balance'],50000)
    def test_concurrent_same_key(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            ids=list(pool.map(lambda _:core.transfer("A100","A200",123,"same")[0]['id'],range(12)))
        self.assertEqual(len(set(ids)),1)
        self.assertEqual(core.snapshot()['metrics']['payments'],1)
    def test_invalid_and_atomic(self):
        with self.assertRaises(core.Invalid): core.transfer("A100","A100",50,"a")
        with self.assertRaises(core.Conflict): core.transfer("A100","A200",9999999,"b")
        self.assertEqual(core.snapshot()['metrics']['payments'],0)
        self.assertTrue(core.snapshot()['metrics']['balanced'])
    def test_outbox_retry_dead_replay(self):
        core.transfer("A100","A200",42,"key")
        for i in range(5):
            self.assertTrue(core.deliver_one(True))
            with core.transaction() as c: c.execute("UPDATE outbox SET next_attempt=0")
        e=core.snapshot()['events'][0]
        self.assertEqual(e['state'],'dead')
        core.replay(e['id'])
        self.assertTrue(core.deliver_one())
        self.assertFalse(core.deliver_one())
        self.assertEqual(core.snapshot()['metrics']['delivered'],1)
    def test_api_auth_and_validation(self):
        with TestClient(app) as client:
            self.assertEqual(client.get('/api/dashboard').status_code,401)
            reg=client.post('/api/auth/register',json={'username':'owner','password':'testing-password-123'})
            self.assertEqual(reg.status_code,201)
            h={'X-CSRF-Token':reg.json()['csrf'],'Idempotency-Key':'abc'}
            self.assertEqual(client.post('/api/transfers',headers=h,json={'source':'A100','destination':'A200','amount_cents':1.5}).status_code,422)
            self.assertEqual(client.post('/api/transfers',headers=h,json={'source':'A100','destination':'A200','amount_cents':100}).status_code,201)
            self.assertEqual(client.post('/api/transfers',headers=h,json={'source':'A100','destination':'A200','amount_cents':100}).status_code,200)
            self.assertEqual(client.get('/').status_code,200)
