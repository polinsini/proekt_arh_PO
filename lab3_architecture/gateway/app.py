import os
import secrets
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

app = FastAPI(title="University API Gateway", version="1.0")
security = HTTPBearer(
    scheme_name="JWT",
    description="Введите JWT-токен, полученный через /auth/login",
    auto_error=False
)
SECRET = os.environ["JWT_SECRET"]
INTERNAL_TOKEN = os.environ["INTERNAL_TOKEN"]
LAB3_URL = os.getenv("LAB3_URL", "http://lab3:8003")

class Credentials(BaseModel):
    username: str
    password: str

@app.get('/health')
def health():
    return {'status': 'ok'}

@app.post('/auth/login')
def login(creds: Credentials):
    if not (secrets.compare_digest(creds.username, os.getenv('DEMO_USER','student'))
            and secrets.compare_digest(creds.password, os.environ['DEMO_PASSWORD'])):
        raise HTTPException(401, 'Invalid credentials')
    now = datetime.now(timezone.utc)
    token = jwt.encode({'sub': creds.username, 'iat': now, 'exp': now + timedelta(hours=1)}, SECRET, algorithm='HS256')
    return {'access_token': token, 'token_type':'bearer', 'expires_in':3600}

def require_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(security)
):
    if credentials is None:
        raise HTTPException(401, "Bearer token required")

    try:
        return jwt.decode(
            credentials.credentials,
            SECRET,
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]}
        )
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired JWT")

@app.get('/api/lab3/lecture-hours')
async def lab3(
    group: str = Query(
        min_length=1,
        max_length=20,
        description="Номер группы учащихся, например ИКБО-01-22",
        examples=["ИКБО-01-22"]
    ),
    tag: str = Query(
        default="специальная дисциплина",
        min_length=1,
        max_length=50,
        description="Тег лекций для отчёта (по заданию — специальная дисциплина кафедры)",
        examples=["специальная дисциплина"]
    ),
    _user=Depends(require_token)
):
    params = {'group': group, 'tag': tag}
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            r = await client.get(LAB3_URL + '/report', params=params, headers={'X-Internal-Token':INTERNAL_TOKEN})
            return_data = r.json()
            if r.status_code >= 400:
                raise HTTPException(r.status_code, return_data.get('detail', return_data))
            return return_data
    except (httpx.RequestError, ValueError):
        raise HTTPException(502, 'Lab3 service unavailable')
