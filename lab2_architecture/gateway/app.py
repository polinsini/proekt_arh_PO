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
LAB2_URL = os.getenv("LAB2_URL", "http://lab2:8002")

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

@app.get('/api/lab2/room-capacity')
async def lab2(
    semester: int = Query(
        ge=1,
        le=12,
        description="Семестр по учебному плану",
        examples=[6]
    ),
    year: int = Query(
        ge=1,
        le=6,
        description="Год обучения студентов (курс)",
        examples=[4]
    ),
    course: str | None = Query(
        None,
        max_length=20,
        description="Код курса, например 09.ПАС. Необязателен: без него отчёт по всем курсам этого семестра и года",
        examples=["09.ПАС"]
    ),
    _user=Depends(require_token)
):
    params = {'semester': semester, 'year': year}
    if course:
        params['course'] = course
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            r = await client.get(LAB2_URL + '/report', params=params, headers={'X-Internal-Token':INTERNAL_TOKEN})
            return_data = r.json()
            if r.status_code >= 400:
                raise HTTPException(r.status_code, return_data.get('detail', return_data))
            return return_data
    except (httpx.RequestError, ValueError):
        raise HTTPException(502, 'Lab2 service unavailable')
