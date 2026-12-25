"""Security, isolation, reviewer permissions and lifecycle integration tests."""
import tempfile
import unittest
import concurrent.futures
import time
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import auth, core, worker
from app.main import app

PWD="unique-demo-password-789"

class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.old=auth.DATA
        auth.DATA=Path(self.tmp.name)
        auth.init()
        self.a=TestClient(app)
        self.b=TestClient(app)
        self.a.__enter__();self.b.__enter__()
    def tearDown(self):
        self.b.__exit__(None,None,None);self.a.__exit__(None,None,None)
        auth.DATA=self.old
        self.tmp.cleanup()

    def register(self,client,name,invite=None):
        data={"username":name,"password":PWD}
        if invite: data["invite"]=invite
        r=client.post("/api/auth/register",json=data)
        self.assertEqual(r.status_code,201,r.text)
        return {"X-CSRF-Token":r.json()["csrf"]}
    def transfer(self,client,h,amount=2500,source="A100",destination="A200",key="a"):
        return client.post("/api/transfers",headers={**h,"Idempotency-Key":key},
                           json={"source":source,"destination":destination,"amount_cents":amount})
    def review(self,client,h,key="review"):
        r=self.transfer(client,h,180000,"A100","A300",key)
        self.assertEqual(r.status_code,202,r.text)
        return r.json()["assessment_id"]
    def reviewer(self,owner,oh,client,name="reviewer"):
        r=owner.post("/api/workspace/invite",headers=oh)
        self.assertEqual(r.status_code,200)
        return self.register(client,name,r.json()["invite"])
    def resolve(self,client,h,aid,action):
        return client.post(f"/api/reviews/{aid}/resolve",headers=h,json={"action":action})

    def test_no_public_demo_key_and_password_hash_cookie(self):
        self.assertEqual(self.a.get("/api/dashboard",headers={"X-API-Key":"local-demo-key"}).status_code,401)
        r=self.a.post("/api/auth/register",json={"username":"alice","password":PWD})
        self.assertEqual(r.status_code,201)
        self.assertIn("HttpOnly",r.headers["set-cookie"])
        self.assertIn("SameSite=strict",r.headers["set-cookie"])
        raw=self.a.cookies.get(auth.COOKIE)
        c=auth.connect()
        try:
            stored=c.execute("SELECT password_hash FROM users").fetchone()[0]
            token_hash=c.execute("SELECT token_hash FROM sessions").fetchone()[0]
        finally:c.close()
        self.assertNotIn(PWD,stored);self.assertTrue(stored.startswith("scrypt-v1$"))
        self.assertEqual(token_hash,auth.digest(raw));self.assertNotEqual(token_hash,raw)
        self.assertEqual(self.a.get("/api/dashboard").status_code,200)

    def test_login_logout_and_session_rotation(self):
        h=self.register(self.a,"alice")
        original=self.a.cookies.get(auth.COOKIE)
        self.assertEqual(self.a.post("/api/auth/logout",headers=h).status_code,200)
        self.b.cookies.set(auth.COOKIE,original)
        self.assertEqual(self.b.get("/api/auth/session").status_code,401)
        bad=self.a.post("/api/auth/login",json={"username":"alice","password":"wrong"})
        self.assertEqual(bad.status_code,401)
        r=self.a.post("/api/auth/login",json={"username":"ALICE","password":PWD})
        self.assertEqual(r.status_code,200)
        self.assertNotEqual(self.a.cookies.get(auth.COOKIE),original)

    def test_csrf_and_origin_and_host(self):
        h=self.register(self.a,"alice")
        p={"source":"A100","destination":"A200","amount_cents":2500}
        self.assertEqual(self.a.post("/api/transfers",headers={"Idempotency-Key":"x"},json=p).status_code,403)
        self.assertEqual(self.a.post("/api/transfers",headers={**h,"Idempotency-Key":"y","Origin":"https://foreign.invalid"},json=p).status_code,403)
        self.assertEqual(self.b.post("/api/auth/register",headers={"Origin":"https://foreign.invalid"},json={"username":"badtest","password":PWD}).status_code,403)
        self.assertEqual(self.a.get("/",headers={"Host":"evil.invalid"}).status_code,400)
        self.assertEqual(self.a.get("/api/dashboard").json()["metrics"]["payments"],0)

    def test_tenant_isolation_same_key_and_foreign_review(self):
        ah=self.register(self.a,"alice")
        bh=self.register(self.b,"bob")
        aid=self.review(self.a,ah,key="alice-review")
        self.assertEqual(self.transfer(self.a,ah).status_code,201)
        self.assertEqual(self.b.get("/api/dashboard").json()["metrics"]["payments"],0)
        self.assertEqual(self.transfer(self.b,bh).status_code,201)
        self.assertEqual(self.a.get("/api/dashboard").json()["metrics"]["payments"],1)
        self.assertEqual(self.resolve(self.b,bh,aid,"cancelled").status_code,404)
        self.assertEqual(self.b.get("/api/dashboard").json()["open_reviews"],0)

    def test_owner_cannot_approve_and_reviewer_cannot_transfer(self):
        ah=self.register(self.a,"alice")
        aid=self.review(self.a,ah)
        self.assertEqual(self.resolve(self.a,ah,aid,"approved").status_code,403)
        bh=self.reviewer(self.a,ah,self.b)
        self.assertEqual(self.b.get("/api/dashboard").json()["open_reviews"],1)
        self.assertEqual(self.transfer(self.b,bh).status_code,403)
        self.assertEqual(self.b.post("/api/workspace/invite",headers=bh).status_code,403)
        self.assertEqual(self.resolve(self.b,bh,aid,"cancelled").status_code,403)
        self.assertEqual(self.resolve(self.b,bh,aid,"approved").status_code,200)
        d=self.a.get("/api/dashboard").json()
        self.assertEqual(d["open_reviews"],0);self.assertEqual(d["metrics"]["payments"],1)
        self.assertEqual(d["accounts"][0]["balance"],70000)
        self.assertTrue(d["metrics"]["balanced"])
        self.assertEqual(d["risk_assessments"][0]["resolution"],"approved")
        self.assertEqual(d["risk_assessments"][0]["actor"],"reviewer")

    def test_review_replay_no_duplicate_and_original_request_replay(self):
        ah=self.register(self.a,"alice")
        bh=self.reviewer(self.a,ah,self.b)
        aid=self.review(self.a,ah)
        self.assertEqual(self.resolve(self.b,bh,aid,"approved").status_code,200)
        r=self.resolve(self.b,bh,aid,"approved")
        self.assertTrue(r.json()["replayed"])
        self.assertEqual(self.resolve(self.b,bh,aid,"rejected").status_code,409)
        retry=self.transfer(self.a,ah,180000,"A100","A300","review")
        self.assertTrue(retry.json()["replayed"])
        self.assertIsNotNone(retry.json()["transfer_id"])
        self.assertEqual(self.a.get("/api/dashboard").json()["metrics"]["payments"],1)

    def test_review_rechecks_balance_and_high_risk(self):
        ah=self.register(self.a,"alice")
        bh=self.reviewer(self.a,ah,self.b)
        aid=self.review(self.a,ah)
        # Risk changed after the original assessment. Policy must not be bypassed.
        with patch("app.core.assess",return_value={"decision":"blocked"}):
            self.assertEqual(self.resolve(self.b,bh,aid,"approved").status_code,409)
        self.assertEqual(self.a.get("/api/dashboard").json()["metrics"]["payments"],0)
        self.assertEqual(self.transfer(self.a,ah,100000,key="other").status_code,201)
        self.assertEqual(self.resolve(self.b,bh,aid,"approved").status_code,409)
        d=self.a.get("/api/dashboard").json()
        self.assertEqual(d["metrics"]["payments"],1);self.assertEqual(d["open_reviews"],1)
        self.assertEqual(self.resolve(self.b,bh,aid,"rejected").status_code,200)

    def test_reject_cancel_and_block_cannot_release(self):
        ah=self.register(self.a,"alice")
        bh=self.reviewer(self.a,ah,self.b)
        first=self.review(self.a,ah,"first")
        self.assertEqual(self.resolve(self.b,bh,first,"rejected").status_code,200)
        second=self.review(self.a,ah,"second")
        self.assertEqual(self.resolve(self.a,ah,second,"cancelled").status_code,200)
        blocked=self.transfer(self.a,ah,1200000,"A400","A300","blocked").json()["assessment_id"]
        self.assertEqual(self.resolve(self.b,bh,blocked,"approved").status_code,409)
        d=self.a.get("/api/dashboard").json()
        self.assertEqual(d["open_reviews"],0);self.assertEqual(d["metrics"]["payments"],0)
        self.assertEqual(d["ledger"],[]);self.assertEqual(d["events"],[])

    def test_invite_one_time_revoke_and_role_isolation(self):
        ah=self.register(self.a,"alice")
        inv=self.a.post("/api/workspace/invite",headers=ah).json()["invite"]
        bh=self.register(self.b,"reviewer",inv)
        with TestClient(app) as third:
            r=third.post("/api/auth/register",json={"username":"other","password":PWD,"invite":inv})
            self.assertEqual(r.status_code,400)
        member=next(m for m in self.a.get("/api/workspace/members").json() if m["role"]=="reviewer")
        self.assertEqual(self.a.post(f"/api/workspace/members/{member['id']}/revoke",headers=ah).status_code,200)
        self.assertEqual(self.b.get("/api/dashboard").status_code,401)
        r=self.b.post("/api/auth/login",json={"username":"reviewer","password":PWD})
        self.assertEqual(r.status_code,401)

    def test_rate_limit_and_expired_session(self):
        auth.throttle("test",1,60)
        with self.assertRaises(auth.AuthError) as cm: auth.throttle("test",1,60)
        self.assertEqual(cm.exception.status,429)
        self.register(self.a,"alice")
        with auth.transaction() as c: c.execute("UPDATE sessions SET expires=?",(time.time()-1,))
        self.assertEqual(self.a.get("/api/dashboard").status_code,401)

    def test_worker_scopes_all_workspaces(self):
        ah=self.register(self.a,"alice")
        bh=self.register(self.b,"bob")
        self.assertEqual(self.transfer(self.a,ah).status_code,201);self.assertEqual(self.transfer(self.b,bh).status_code,201)
        self.assertTrue(worker.cycle())
        self.assertEqual(self.a.get("/api/dashboard").json()["metrics"]["delivered"],1)
        self.assertEqual(self.b.get("/api/dashboard").json()["metrics"]["delivered"],1)

    def test_concurrent_review_resolution_exactly_once(self):
        ah=self.register(self.a,"alice")
        aid=self.review(self.a,ah)
        session=auth.session(self.a.cookies.get(auth.COOKIE))
        path=auth.workspace_path(session["workspace"])
        # The database write boundary, exercised independently of HTTP thread scheduling.
        def approve(_):
            with core.use_db(path): return core.resolve_review(aid,"approved","reviewer")
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            results=list(pool.map(approve,range(10)))
        self.assertEqual(sum(not replay for _,replay in results),1)
        self.assertEqual(len({r["id"] for r,_ in results}),1)
        self.assertEqual(self.a.get("/api/dashboard").json()["metrics"]["payments"],1)
