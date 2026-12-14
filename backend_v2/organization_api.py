import asyncio
import sqlite3
from collections import Counter

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from .cache import NotReadyError
from .organization import MappingError, enrich, normalized
from .organization_edit import MappingConflict, assign, mapping_options

READ_TIMEOUT_SECONDS = 10


class Assignment(BaseModel):
    userId: str = Field(min_length=1, max_length=512)
    rowKey: str = Field(min_length=1, max_length=12)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def attach(app, settings, cache, authorized):
    async def bounded_read(read):
        try:
            return await asyncio.wait_for(asyncio.to_thread(read), timeout=READ_TIMEOUT_SECONDS)
        except TimeoutError:
            raise HTTPException(504, "조직 명부 조회가 10초를 초과했습니다. ORG_USER_CSV_PATH의 파일·네트워크 경로와 사용자 DB 상태를 확인하세요.") from None
        except (MappingError, NotReadyError, OSError, sqlite3.OperationalError) as error:
            raise failure(error) from None

    def account(user_id):
        # Read roster only: loading all historical messages is unnecessary here.
        with cache.connect(timeout=2) as db:
            db.execute("BEGIN")
            if db.execute("SELECT 1 FROM meta WHERE key='last_success'").fetchone() is None:
                raise NotReadyError("사용자 명부를 먼저 업데이트하세요.")
            row = db.execute("SELECT id,name,email FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "OpenWebUI 명부에서 사용자를 찾을 수 없습니다.")
        return dict(row)

    def failure(error):
        if isinstance(error, NotReadyError):
            return HTTPException(503, str(error))
        if isinstance(error, MappingConflict):
            return HTTPException(409, str(error))
        if isinstance(error, sqlite3.OperationalError):
            return HTTPException(503, "사용자 캐시를 조회할 수 없습니다. 업데이트 진행 상태와 DB 잠금을 확인하고 다시 시도하세요.")
        if isinstance(error, OSError):
            return HTTPException(422, "조직 CSV를 저장할 수 없습니다. 파일 경로·권한과 엑셀 열림 상태를 확인하세요.")
        return HTTPException(422, str(error))

    @app.get('/api/dashboard/v2/organization/mapping', dependencies=[Depends(authorized)])
    async def options(userId: str):
        def read():
            user = account(userId)
            return {"user": user, **mapping_options(settings.org_csv)}
        # Read-only: an OS file read may finish after timeout, but cannot save changes.
        return await bounded_read(read)

    @app.get('/api/dashboard/v2/organization/users', dependencies=[Depends(authorized)])
    async def queue():
        def read():
            with cache.connect(timeout=2) as db:
                db.execute("BEGIN")
                if db.execute("SELECT 1 FROM meta WHERE key='last_success'").fetchone() is None:
                    raise NotReadyError("사용자 명부를 먼저 업데이트하세요.")
                users = [dict(row) for row in db.execute("SELECT id,name,email FROM users ORDER BY name,id")]
            records = mapping_options(settings.org_csv)["records"]
            api_names = Counter(normalized(u['name']) for u in users)
            csv_names = Counter(normalized(r['name']) for r in records)
            results = []
            for user in enrich(users, records):
                name = normalized(user['name'])
                duplicate = bool(name) and (api_names[name] > 1 or csv_names[name] > 1)
                if duplicate or user['mapping'] != '매핑 완료':
                    results.append({**user, 'duplicateName': duplicate})
            return {'users': results,
                    'duplicateUsers': sum(u['duplicateName'] for u in results),
                    'unmappedUsers': sum(u['mapping'] != '매핑 완료' for u in results)}
        return await bounded_read(read)

    @app.post('/api/dashboard/v2/organization/mapping', dependencies=[Depends(authorized)])
    def save(body: Assignment):
        try:
            account(body.userId)
            return assign(settings.org_csv, body.userId, body.rowKey, body.revision)
        except (MappingError, NotReadyError, OSError, sqlite3.OperationalError) as error:
            raise failure(error) from None
