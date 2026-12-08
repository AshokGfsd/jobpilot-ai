"""Browser OAuth 2.1 authorization for explicitly supported MCP providers.

Uses RFC 9728/8414 discovery, public-client DCR or CIMD, PKCE and a single-use
state bound to the initiating browser. No account passwords or write tools.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import timedelta, timezone
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from .auth import current_user, _origin_tuple
from .db import get_db, SessionLocal
from .models import User
from .operations import OAuthConnection, Provider, utcnow

router = APIRouter()
# Only vendor-controlled origins. Unknown third-party issuers require explicit review.
OAUTH = {
    "Youth4work": ("https://mcp.youth4work.com/mcp", "youth4work.com"),
    "Himalayas": ("https://mcp.himalayas.app/mcp", "himalayas.app"),
    "Headcount Labs": ("https://api.headcountlabs.com/mcp", "headcountlabs.com"),
    "TheirStack": ("https://api.theirstack.com/mcp", "theirstack.com"),
}
PENDING_TTL = 900
MAX_JSON = 256 * 1024


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def vault():
    # Dedicated key derived with domain separation from existing private installation secret.
    key = os.getenv("MCP_OAUTH_VAULT_KEY") or os.getenv("JWT_SECRET") or ""
    if len(key.encode()) < 32:
        raise ValueError("OAuth vault requires a private installation key")
    derived = hmac.new(key.encode(), b"jobpilot:mcp-oauth:v1", hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(derived))


def seal(data, uid, name):
    return vault().encrypt(json.dumps({"owner":uid,"provider":name,"data":data}).encode()).decode()


def unseal(value, uid, name):
    try:
        record = json.loads(vault().decrypt(value.encode()))
        if record["owner"] != uid or record["provider"] != name:
            raise ValueError()
        return record["data"]
    except (InvalidToken, ValueError, TypeError, KeyError):
        raise ValueError("Saved OAuth connection cannot be decrypted; reconnect") from None


def public_origin():
    value = os.getenv("JOBPILOT_PUBLIC_ORIGIN","").strip()
    parsed = _origin_tuple(value)
    if not parsed or parsed[0] != "https":
        raise ValueError("Configure JobPilot's trusted public HTTPS origin before connecting")
    return value


def callback_url(name):
    return public_origin() + "/api/oauth/callback/" + name.replace(" ","%20")


def cookie_name(name):
    return "jp_oauth_" + digest(name)[:12]


def vendor_url(name, value):
    if not isinstance(value,str) or not value or len(value)>2048 or any(c.isspace() for c in value):
        raise ValueError("Invalid provider OAuth endpoint")
    try:
        p = urlsplit(value)
        host = p.hostname or ""
        domain = OAUTH[name][1]
        if (p.scheme != "https" or p.port not in (None,443) or p.username is not None or p.password is not None
                or p.fragment or p.query or "\\" in value or not (host == domain or host.endswith("."+domain))):
            raise ValueError()
    except ValueError:
        raise ValueError("OAuth endpoint outside the approved provider domains") from None
    return value


def read_json(client, method, url, **kwargs):
    with client.stream(method,url,follow_redirects=False,**kwargs) as response:
        if response.status_code in (404,405,410) and method == "GET":
            return None
        if not 200 <= response.status_code < 300:
            raise ValueError(f"Provider OAuth {method} rejected (HTTP {response.status_code})")
        raw = bytearray()
        for chunk in response.iter_bytes(chunk_size=16384):
            raw.extend(chunk)
            if len(raw)>MAX_JSON:
                raise ValueError("Provider OAuth response too large")
    try:
        result = json.loads(raw)
    except ValueError:
        raise ValueError("Provider OAuth returned invalid metadata") from None
    if not isinstance(result,dict) or result.get("error"):
        raise ValueError("Provider OAuth response rejected")
    return result


def discovery(name, client):
    endpoint = OAUTH[name][0]
    p = urlsplit(endpoint)
    root = p.scheme+"://"+p.netloc
    resource = None
    for path in ("/.well-known/oauth-protected-resource"+p.path,"/.well-known/oauth-protected-resource"):
        resource = read_json(client,"GET",root+path)
        if resource is not None:
            break
    if not resource:
        raise ValueError("Provider OAuth resource metadata is unavailable")
    resource_url = vendor_url(name,resource.get("resource"))
    rp = urlsplit(resource_url)
    if rp.netloc != p.netloc or not (rp.path.rstrip("/") == p.path.rstrip("/") or p.path.startswith(rp.path.rstrip("/")+"/")):
        raise ValueError("OAuth resource does not match the selected MCP server")
    issuers = resource.get("authorization_servers")
    if not isinstance(issuers,list) or not issuers:
        raise ValueError("Provider has no advertised authorization server")
    issuer = vendor_url(name,issuers[0])
    ip = urlsplit(issuer)
    origin = ip.scheme+"://"+ip.netloc
    suffix = ip.path.rstrip("/")
    metadata = None
    for url in (origin+"/.well-known/oauth-authorization-server"+suffix,
                origin+"/.well-known/openid-configuration"+suffix,
                issuer.rstrip("/")+"/.well-known/openid-configuration"):
        metadata = read_json(client,"GET",url)
        if metadata is not None:
            break
    if not metadata or vendor_url(name,metadata.get("issuer")).rstrip("/") != issuer.rstrip("/"):
        raise ValueError("Provider OAuth issuer metadata does not match")
    if "S256" not in metadata.get("code_challenge_methods_supported",[]):
        raise ValueError("Provider must advertise PKCE S256")
    if "authorization_code" not in metadata.get("grant_types_supported",["authorization_code"]):
        raise ValueError("Provider does not advertise authorization code grant")
    if "code" not in metadata.get("response_types_supported",["code"]):
        raise ValueError("Provider does not advertise code response")
    # Never request known write scopes. Headcount documents jobs:read explicitly.
    supported = resource.get("scopes_supported") or metadata.get("scopes_supported") or []
    if not isinstance(supported,list):
        raise ValueError("Invalid OAuth scope metadata")
    scope = "jobs:read" if name == "Headcount Labs" else next((s for s in ("jobs:read","jobs.read","read:jobs","mcp:read","mcp","read") if s in supported),"")
    config = {"resource":resource_url,"issuer":issuer,"authorization_endpoint":vendor_url(name,metadata.get("authorization_endpoint")),
              "token_endpoint":vendor_url(name,metadata.get("token_endpoint")),"scope":scope,
              "registration_endpoint":None,"cimd":metadata.get("client_id_metadata_document_supported") is True}
    if metadata.get("registration_endpoint"):
        config["registration_endpoint"] = vendor_url(name,metadata["registration_endpoint"])
    return config


def client_metadata(name):
    return {"client_name":"JobPilot AI","redirect_uris":[callback_url(name)],
            "grant_types":["authorization_code","refresh_token"],"response_types":["code"],
            "token_endpoint_auth_method":"none"}


def begin_authorization(name, client):
    config = discovery(name,client)
    metadata = client_metadata(name)
    if config["scope"]:
        metadata["scope"] = config["scope"]
    # Prefer HTTPS client metadata for browser-hosted clients. Himalayas only
    # documents DCR with loopback redirect URIs, not remote workspace callbacks.
    if config["cimd"]:
        client_id = public_origin()+"/api/oauth/client/"+name.replace(" ","%20")
    elif name == "Himalayas":
        raise ValueError("Himalayas did not advertise HTTPS client metadata support; public job search remains available")
    elif config["registration_endpoint"]:
        registered = read_json(client,"POST",config["registration_endpoint"],json=metadata)
        client_id = registered.get("client_id")
        if registered.get("token_endpoint_auth_method","none") != "none" or registered.get("client_secret"):
            raise ValueError("Provider registration requires unsupported confidential-client credentials")
    else:
        raise ValueError("Provider does not advertise automatic client registration or client metadata documents")
    if not isinstance(client_id,str) or not client_id or len(client_id)>2048:
        raise ValueError("Invalid registered OAuth client identity")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    params = {"response_type":"code","client_id":client_id,"redirect_uri":callback_url(name),"state":state,
              "code_challenge":challenge,"code_challenge_method":"S256","resource":config["resource"]}
    if config["scope"]:
        params["scope"] = config["scope"]
    return config["authorization_endpoint"]+"?"+urlencode(params), state, {**config,"client_id":client_id,
        "redirect_uri":callback_url(name),"verifier":verifier}


def token_result(payload, previous=None):
    previous = previous or {}
    token = payload.get("access_token")
    if not isinstance(token,str) or not token or len(token)>32768 or any(c.isspace() for c in token) or str(payload.get("token_type","")).lower()!="bearer":
        raise ValueError("Provider did not issue a usable bearer token")
    expiry = payload.get("expires_in")
    if expiry is not None and (isinstance(expiry,bool) or not isinstance(expiry,(int,float)) or not 0<expiry<=31536000):
        raise ValueError("Invalid OAuth token lifetime")
    refresh = payload.get("refresh_token",previous.get("refresh_token"))
    if refresh is not None and (not isinstance(refresh,str) or not refresh or len(refresh)>32768 or any(c.isspace() for c in refresh)):
        raise ValueError("Invalid OAuth refresh token")
    return {"access_token":token,"refresh_token":refresh,"expires_at":time.time()+expiry if expiry is not None else None}


def oauth_row(db,uid,name,lock=False):
    stmt = select(OAuthConnection).where(OAuthConnection.user_id==uid,OAuthConnection.provider==name)
    return db.scalar(stmt.with_for_update().execution_options(populate_existing=True) if lock else stmt)


def account_state(db,uid,name):
    if name not in OAUTH:
        return None
    row = oauth_row(db,uid,name)
    if row is None:
        return "not_connected"
    if row.status in {"pending","exchanging"} and (row.expires_at is None or row.expires_at.replace(tzinfo=timezone.utc)<=utcnow()):
        return "expired"
    return row.status


def has_account(db,uid,name):
    return name in OAUTH and account_state(db,uid,name)=="authorized"


def ready():
    try:
        public_origin()
        vault()
        return True
    except ValueError:
        return False


@router.get("/oauth/client/{name}")
def public_client_metadata(name:str):
    if name not in OAUTH or not ready():
        raise HTTPException(404,"Unknown OAuth client")
    return {"client_id":public_origin()+"/api/oauth/client/"+name.replace(" ","%20"),**client_metadata(name)}


@router.post("/oauth/{name}/start")
def start(name:str,response:Response,user=Depends(current_user),db=Depends(get_db)):
    if name not in OAUTH:
        raise HTTPException(409,"Official browser OAuth is not supported for this source")
    if not ready():
        raise HTTPException(409,"Configure trusted HTTPS origin before browser login")
    # Lock in the same order as discovery/disconnect; never touch a different user's vault.
    db.execute(select(User.id).where(User.id==user.id).with_for_update())
    try:
        with httpx.Client(timeout=10,trust_env=False) as client:
            url,state,data = begin_authorization(name,client)
    except httpx.HTTPError:
        raise HTTPException(502,"Provider OAuth network or TLS request failed. Try again or use public discovery where available.") from None
    except ValueError as exc:
        # These errors are generated locally, not provider response bodies, URLs or secrets.
        raise HTTPException(502,"OAuth setup: "+str(exc)[:220]) from None
    browser = secrets.token_urlsafe(32)
    row = oauth_row(db,user.id,name,True)
    if row is None:
        row = OAuthConnection(user_id=user.id,provider=name)
        db.add(row)
    # A new authorization replaces the previous local grant; no silent fallback.
    data.update(browser_hash=digest(browser),session_version=user.session_version)
    row.status,row.encrypted_data,row.state_hash,row.expires_at = "pending",seal(data,user.id,name),digest(state),utcnow()+timedelta(seconds=PENDING_TTL)
    db.commit()
    response.set_cookie(cookie_name(name),browser,httponly=True,secure=True,samesite="lax",max_age=PENDING_TTL,
                        path="/api/oauth/callback/")
    return {"authorization_url":url}


def finish_response(outcome,name):
    response = RedirectResponse("/providers?oauth="+outcome,status_code=303)
    response.delete_cookie(cookie_name(name),path="/api/oauth/callback/",secure=True,httponly=True,samesite="lax")
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["Cache-Control"]="no-store"
    return response


@router.get("/oauth/callback/{name}")
def callback(name:str,request:Request,state:str="",code:str="",error:str="",db=Depends(get_db)):
    if name not in OAUTH or not 20<=len(state)<=256 or len(code)>4096:
        raise HTTPException(400,"Invalid authorization callback")
    state_hash = digest(state)
    candidate = db.scalar(select(OAuthConnection).where(OAuthConnection.provider==name,OAuthConnection.state_hash==state_hash))
    if candidate is None:
        raise HTTPException(400,"Authorization expired or already used")
    user = db.scalar(select(User).where(User.id==candidate.user_id).with_for_update())
    row = oauth_row(db,candidate.user_id,name,True)
    if (not user or not row or row.status!="pending" or row.state_hash!=state_hash or not row.expires_at
            or row.expires_at.replace(tzinfo=timezone.utc)<=utcnow()):
        raise HTTPException(400,"Authorization expired or already used")
    try:
        data = unseal(row.encrypted_data,user.id,name)
    except ValueError:
        raise HTTPException(400,"Authorization state is invalid") from None
    cookie = request.cookies.get(cookie_name(name),"")
    if (not cookie or not hmac.compare_digest(digest(cookie),data.get("browser_hash",""))
            or data.get("session_version")!=user.session_version):
        raise HTTPException(400,"Authorization did not originate in this browser session")
    # Consume state before remote token exchange, preserving one-time use on failure.
    uid = user.id
    exchange_id=secrets.token_urlsafe(32)
    row.state_hash,row.expires_at,row.status,row.encrypted_data = None,utcnow()+timedelta(seconds=120),"exchanging",seal({"exchange_id":exchange_id},uid,name)
    db.commit()
    if error or not code:
        outcome = "denied"
        tokens = None
    else:
        try:
            with httpx.Client(timeout=15,trust_env=False) as client:
                payload = read_json(client,"POST",vendor_url(name,data["token_endpoint"]),data={
                    "grant_type":"authorization_code","code":code,"client_id":data["client_id"],
                    "redirect_uri":data["redirect_uri"],"code_verifier":data["verifier"],"resource":data["resource"]})
            tokens = token_result(payload)
            outcome = "connected"
        except (httpx.HTTPError,ValueError,TypeError,KeyError):
            outcome,tokens = "failed",None
    # Do not resurrect a disconnected/newer flow or a session logged out during exchange.
    db.expire_all()
    user = db.scalar(select(User).where(User.id==uid).with_for_update().execution_options(populate_existing=True))
    row = oauth_row(db,uid,name,True)
    if not row or row.status!="exchanging" or not user or user.session_version!=data["session_version"]:
        return finish_response("cancelled",name)
    try:
        if unseal(row.encrypted_data,uid,name).get("exchange_id") != exchange_id:
            return finish_response("cancelled",name)
    except ValueError:
        return finish_response("cancelled",name)
    row.expires_at = None
    if tokens is None:
        row.status,row.encrypted_data="error",""
        db.commit()
        return finish_response(outcome,name)
    saved = {k:data[k] for k in ("resource","issuer","client_id","token_endpoint","scope")}
    row.status,row.encrypted_data = "authorized",seal({**saved,**tokens},uid,name)
    provider = db.scalar(select(Provider).where(Provider.user_id==uid,Provider.name==name))
    if provider is None:
        provider = Provider(user_id=uid,name=name,board="profile")
        db.add(provider)
    provider.board,provider.last_sync,provider.error = "profile",None,None
    from .automation import ensure_rule, Rules, queue
    rule = ensure_rule(db,uid)
    cfg = Rules(**rule.rules)
    cfg.providers = list(dict.fromkeys([*cfg.providers,name]))
    if rule.state=="stopped":
        cfg.actions=["discovery"]
        cfg.mode="approval"
        rule.state="running"
        rule.next_run=utcnow()+timedelta(hours=cfg.interval_hours)
    elif "discovery" not in cfg.actions:
        cfg.actions=[*cfg.actions,"discovery"]
    rule.rules=cfg.model_dump()
    if rule.state=="running":
        queue(db,uid,"discovery")
    db.commit()
    return finish_response(outcome,name)


def account_connection(uid,name):
    """Refresh rotating tokens in their own committed transaction before MCP search."""
    if name not in OAUTH:
        return None
    failure = None
    result = None
    with SessionLocal.begin() as db:
        row = oauth_row(db,uid,name,True)
        if row is None:
            return None
        if row.status!="authorized":
            raise ValueError("Account authorization incomplete or expired; reconnect")
        try:
            data = unseal(row.encrypted_data,uid,name)
            expiry = data.get("expires_at")
            if expiry is not None and expiry<=time.time()+60:
                if not data.get("refresh_token"):
                    raise ValueError("OAuth session expired; reconnect")
                with httpx.Client(timeout=15,trust_env=False) as client:
                    payload = read_json(client,"POST",vendor_url(name,data["token_endpoint"]),data={
                        "grant_type":"refresh_token","refresh_token":data["refresh_token"],
                        "client_id":data["client_id"],"resource":data["resource"]})
                data.update(token_result(payload,data))
                row.encrypted_data=seal(data,uid,name)
            result=(OAUTH[name][0],{"Authorization":"Bearer "+data["access_token"]})
        except (ValueError,httpx.HTTPError,KeyError,TypeError):
            # A rotating refresh may have succeeded remotely even if response was lost.
            # Do not repeatedly reuse a possibly spent token.
            row.status,row.encrypted_data="expired",""
            failure="Account authorization expired or refresh unverified; reconnect"
    if failure:
        raise ValueError(failure)
    return result


def expire_account(uid,name,authorization):
    """Only invalidate the exact token rejected by a resource server."""
    with SessionLocal.begin() as db:
        row=oauth_row(db,uid,name,True)
        if row is not None and row.status=="authorized":
            try:
                data=unseal(row.encrypted_data,uid,name)
                if hmac.compare_digest("Bearer "+data["access_token"],authorization):
                    row.status,row.encrypted_data="expired",""
            except (KeyError,ValueError):
                row.status,row.encrypted_data="expired",""


def forget_account(db,uid,name):
    if name in OAUTH:
        row=oauth_row(db,uid,name,True)
        if row is not None:
            db.delete(row)
