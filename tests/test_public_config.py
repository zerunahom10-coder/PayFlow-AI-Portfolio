"""Verify app's public-origin security settings independently of Docker/TLS."""
import os, subprocess, sys, tempfile, unittest

class PublicConfigTests(unittest.TestCase):
    def test_public_cookie_origin_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            env={**os.environ,"PAYFLOW_DATA":tmp,"PAYFLOW_PUBLIC_ORIGIN":"https://payflow.example","PAYFLOW_SECURE_COOKIE":"1"}
            script="""
from app.main import app
from fastapi.testclient import TestClient
with TestClient(app,base_url='https://payflow.example') as c:
    body={'username':'publictest','password':'temporary-test-password'}
    r=c.post('/api/auth/register',json=body,headers={'Origin':'https://untrusted.invalid'})
    assert r.status_code==403
    r=c.post('/api/auth/register',json=body,headers={'Origin':'https://payflow.example'})
    assert r.status_code==201,r.text
    assert 'Secure' in r.headers['set-cookie'] and 'HttpOnly' in r.headers['set-cookie']
    h={'X-CSRF-Token':r.json()['csrf']}
    d=c.get('/api/dashboard').json()
    assert d['demo_actions'] is False
    assert c.post('/api/demo/worker',headers=h).status_code==403
    assert c.get('/docs').status_code==404
    assert c.get('/').headers['strict-transport-security']=='max-age=31536000'
"""
            p=subprocess.run([sys.executable,"-c",script],env=env,capture_output=True,text=True)
            self.assertEqual(p.returncode,0,p.stdout+p.stderr)

    def test_insecure_public_config_fails_startup(self):
        env={**os.environ,"PAYFLOW_PUBLIC_ORIGIN":"https://payflow.example","PAYFLOW_SECURE_COOKIE":"0"}
        p=subprocess.run([sys.executable,"-c","import app.main"],env=env,capture_output=True,text=True)
        self.assertNotEqual(p.returncode,0)
        self.assertIn("Public mode requires",p.stderr)
