"""PayFlow AI: cookie-authenticated, workspace-scoped payment simulation."""
import os
import hmac
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit
from fastapi import FastAPI, Header, HTTPException, Depends, Response, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field, StrictInt
from . import core, auth

PUBLIC_ORIGIN=os.getenv("PAYFLOW_PUBLIC_ORIGIN","").rstrip("/")
SECURE_COOKIE=os.getenv("PAYFLOW_SECURE_COOKIE","0")=="1"
if PUBLIC_ORIGIN:
    url=urlsplit(PUBLIC_ORIGIN)
    if url.scheme!="https" or not url.hostname or url.path or url.query or url.fragment or not SECURE_COOKIE:
        raise RuntimeError("Public mode requires an HTTPS origin and PAYFLOW_SECURE_COOKIE=1")
    HOSTS=[url.hostname,"localhost","127.0.0.1"]
else:
    HOSTS=["localhost","127.0.0.1","testserver"]

@asynccontextmanager
async def lifespan(app):
    auth.init()
    yield

app=FastAPI(title="PayFlow AI | Secure payments and risk API",version="3.0.0",lifespan=lifespan,
            docs_url=None if PUBLIC_ORIGIN else "/docs",redoc_url=None,openapi_url=None if PUBLIC_ORIGIN else "/openapi.json")
app.add_middleware(TrustedHostMiddleware,allowed_hosts=HOSTS)

@app.middleware("http")
async def response_headers(request, call_next):
    try: size=int(request.headers.get("content-length","0"))
    except ValueError: size=100000
    if size>65536:
        return JSONResponse({"detail":"Request too large"},status_code=413)
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
    if request.url.path=="/docs" and not PUBLIC_ORIGIN:
        response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; img-src 'self' data: https:; frame-ancestors 'none'"
    else:
        response.headers["Content-Security-Policy"]="default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    if request.url.path.startswith("/api/") or request.url.path=="/":
        response.headers["Cache-Control"]="no-store"
    if PUBLIC_ORIGIN:
        response.headers["Strict-Transport-Security"]="max-age=31536000"
    return response

@app.exception_handler(auth.AuthError)
async def auth_error(request, exc):
    return JSONResponse({"detail":str(exc)},status_code=exc.status)
@app.exception_handler(core.Conflict)
async def conflict(request,exc):
    return JSONResponse({"detail":str(exc)},status_code=409)
@app.exception_handler(core.Invalid)
async def invalid(request,exc):
    return JSONResponse({"detail":str(exc)},status_code=400)
@app.exception_handler(core.NotFound)
async def notfound(request,exc):
    return JSONResponse({"detail":str(exc)},status_code=404)
@app.exception_handler(RequestValidationError)
async def validation(request,exc):
    return JSONResponse({"detail":"Invalid request. Check the required fields and values."},status_code=422)

def origin(request):
    supplied=request.headers.get("origin")
    expected=PUBLIC_ORIGIN or f"{request.url.scheme}://{request.url.netloc}"
    if supplied and supplied!=expected: raise HTTPException(403,"Cross-origin request denied.")

def client_ip(request):
    return request.client.host if request.client else "unknown"

def current(request:Request):
    user=auth.session(request.cookies.get(auth.COOKIE))
    if not user: raise HTTPException(401,"Sign in to continue.")
    if request.method not in ("GET","HEAD","OPTIONS"):
        origin(request)
        if not hmac.compare_digest(request.headers.get("X-CSRF-Token",""),user["csrf"]):
            raise HTTPException(403,"Invalid CSRF token. Refresh and sign in again.")
    return user

def owner(user=Depends(current)):
    if user["role"]!="owner": raise HTTPException(403,"Owner permission required.")
    return user

def reviewer(user=Depends(current)):
    if user["role"]!="reviewer": raise HTTPException(403,"Reviewer permission required.")
    return user

def scope(user):
    return core.use_db(auth.workspace_path(user["workspace"]))

class Credentials(BaseModel):
    username:str=Field(min_length=3,max_length=32)
    password:str=Field(min_length=1,max_length=128)
class Registration(Credentials):
    invite:str|None=Field(default=None,max_length=128)
class Payment(BaseModel):
    source:str=Field(max_length=32)
    destination:str=Field(max_length=32)
    amount_cents:StrictInt=Field(gt=0,le=100000000)
class ReviewAction(BaseModel):
    action:Literal["approved","rejected","cancelled"]

def issue(request,response,user):
    auth.logout(request.cookies.get(auth.COOKIE))
    raw,csrf=auth.create_session(user)
    response.set_cookie(auth.COOKIE,raw,max_age=auth.SESSION_SECONDS,httponly=True,
                        secure=SECURE_COOKIE,samesite="strict",path="/")
    return {"username":user["username"],"role":user["role"],"csrf":csrf}

@app.get("/health")
def health(): return {"status":"ok"}

@app.post("/api/auth/register",status_code=201)
def register(body:Registration,request:Request,response:Response):
    origin(request)
    auth.throttle("register:"+client_ip(request),12,3600)
    return issue(request,response,auth.register(body.username,body.password,body.invite))

@app.post("/api/auth/login")
def login(body:Credentials,request:Request,response:Response):
    origin(request)
    auth.throttle("login-ip:"+client_ip(request),60,600)
    auth.throttle("login-user:"+body.username.lower(),10,600)
    return issue(request,response,auth.login(body.username,body.password))

@app.get("/api/auth/session")
def session(user=Depends(current)):
    return {k:user[k] for k in ("username","role","csrf")}

@app.post("/api/auth/logout")
def logout(request:Request,response:Response,user=Depends(current)):
    auth.logout(request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE,path="/",secure=SECURE_COOKIE,httponly=True,samesite="strict")
    return {"status":"signed out"}

@app.post("/api/workspace/invite")
def invite(user=Depends(owner)):
    auth.throttle("invite:"+user["id"],20,3600)
    return {"invite":auth.invite_reviewer(user),"expires_in_seconds":auth.INVITE_SECONDS}

@app.get("/api/workspace/members")
def members(user=Depends(owner)): return auth.members(user)

@app.post("/api/workspace/members/{member_id}/revoke")
def revoke(member_id:str,user=Depends(owner)):
    auth.revoke_reviewer(user,member_id)
    return {"status":"revoked"}

@app.get("/api/dashboard")
def dashboard(user=Depends(current)):
    with scope(user): return {**core.snapshot(),"demo_actions":not PUBLIC_ORIGIN and os.getenv("ENABLE_DEMO_ACTIONS","1")=="1"}

def payment_result(t,replayed):
    return {"transfer_id":t["id"],"replayed":replayed,"decision":t["decision"],
            "risk":t["risk"],"assessment_id":t["assessment_id"],"resolution":t.get("resolution")}

@app.post("/api/transfers")
def create(body:Payment,response:Response,idempotency_key:str=Header(min_length=1,max_length=128),user=Depends(owner)):
    auth.throttle("transfer:"+user["id"],60,60)
    with scope(user): t,replayed=core.transfer(body.source,body.destination,body.amount_cents,idempotency_key)
    response.status_code=200 if replayed or t["decision"]=="blocked" else 202 if t["decision"]=="review" else 201
    return payment_result(t,replayed)

@app.post("/api/risk/preview")
def preview(body:Payment,user=Depends(owner)):
    auth.throttle("preview:"+user["id"],120,60)
    with scope(user): return core.preview(body.source,body.destination,body.amount_cents)

@app.get("/api/risk/model")
def model(user=Depends(current)): return core.risk.model_info()

@app.post("/api/reviews/{assessment_id}/resolve")
def resolve(assessment_id:str,body:ReviewAction,user=Depends(current)):
    if body.action=="cancelled":
        if user["role"]!="owner": raise HTTPException(403,"Only owner can cancel.")
    elif user["role"]!="reviewer":
        raise HTTPException(403,"An independent reviewer must approve or reject.")
    auth.throttle("review:"+user["id"],60,60)
    with scope(user): t,replayed=core.resolve_review(assessment_id,body.action,user["username"])
    return payment_result(t,replayed)

@app.post("/api/events/{event_id}/replay")
def replay(event_id:str,user=Depends(owner)):
    with scope(user): core.replay(event_id)
    return {"status":"queued"}

@app.post("/api/demo/worker")
def run_worker(fail:bool=False,user=Depends(owner)):
    if PUBLIC_ORIGIN or os.getenv("ENABLE_DEMO_ACTIONS","1")!="1": raise HTTPException(403,"Demo actions disabled")
    with scope(user): return {"processed":core.deliver_one(fail)}

app.mount("/",StaticFiles(directory=Path(__file__).resolve().parents[1]/"web",html=True),name="web")
