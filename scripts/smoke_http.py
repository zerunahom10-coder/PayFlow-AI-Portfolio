"""Exercise a running PayFlow instance with three independent HTTP clients.
Intended exclusively for fresh/local/CI test instances with fictional data.
Run: python scripts/smoke_http.py --url http://127.0.0.1:8002
Creates three disposable users and simulated transfers.
"""
import argparse
import time
import uuid
import httpx

def wait_ready(c):
    for _ in range(90):
        try:
            if c.get("/health").status_code==200: return
        except httpx.TransportError: pass
        time.sleep(1)
    raise AssertionError("API not healthy after 90 seconds")

def register(c,username,invite=None):
    data={"username":username,"password":"unique-generated-test-"+uuid.uuid4().hex}
    if invite: data["invite"]=invite
    r=c.post("/api/auth/register",json=data)
    assert r.status_code==201,r.text
    return {"X-CSRF-Token":r.json()["csrf"]}

def run(base_url):
    suffix=uuid.uuid4().hex[:10]
    with httpx.Client(base_url=base_url,trust_env=False,timeout=8) as owner,          httpx.Client(base_url=base_url,trust_env=False,timeout=8) as reviewer,          httpx.Client(base_url=base_url,trust_env=False,timeout=8) as outsider:
        wait_ready(owner)
        for url in ["/","/app.js","/style.css"]:
            assert owner.get(url).status_code==200,url
        assert owner.get("/api/dashboard").status_code==401
        oh=register(owner,"owner-"+suffix)
        xh=register(outsider,"outside-"+suffix)
        assert owner.get("/api/auth/session").json()["role"]=="owner"
        inv=owner.post("/api/workspace/invite",headers=oh).json()["invite"]
        rh=register(reviewer,"review-"+suffix,inv)
        for src,dst,amt,key,decision,status in [
            ("A400","A300",1200000,"extreme","blocked",200),
            ("A100","A300",180000,"large","review",202),
            ("A400","A200",2500,"routine","approved",201),
        ]:
            data={"source":src,"destination":dst,"amount_cents":amt}
            assert owner.post("/api/risk/preview",headers=oh,json=data).json()["decision"]==decision
            r=owner.post("/api/transfers",headers={**oh,"Idempotency-Key":key},json=data)
            assert r.status_code==status and r.json()["decision"]==decision,r.text
            replay=owner.post("/api/transfers",headers={**oh,"Idempotency-Key":key},json=data)
            assert replay.json()["replayed"]
            if decision=="review": review_id=r.json()["assessment_id"]
        assert outsider.get("/api/dashboard").json()["metrics"]["payments"]==0
        path=f"/api/reviews/{review_id}/resolve"
        assert owner.post(path,headers=oh,json={"action":"approved"}).status_code==403
        assert outsider.post(path,headers=xh,json={"action":"cancelled"}).status_code==404
        r=reviewer.post(path,headers=rh,json={"action":"approved"})
        assert r.status_code==200 and r.json()["resolution"]["resolution"]=="approved",r.text
        assert reviewer.post(path,headers=rh,json={"action":"approved"}).json()["replayed"]
        for _ in range(50):
            d=owner.get("/api/dashboard").json()
            if d["metrics"]["delivered"]==2: break
            time.sleep(.2)
        assert d["metrics"]["payments"]==2 and d["metrics"]["delivered"]==2 and d["metrics"]["balanced"]
        assert d["open_reviews"]==0 and len(d["ledger"])==4
        assert outsider.get("/api/dashboard").json()["metrics"]["payments"]==0
        assert owner.post("/api/auth/logout",headers=oh).status_code==200
        assert owner.get("/api/dashboard").status_code==401
        print("Live HTTP smoke: authentication, assets, separate workspace, model, block, review, independent approval, idempotency, ledger, worker delivery and logout passed.")
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--url",default="http://127.0.0.1:8002")
    run(p.parse_args().url)
