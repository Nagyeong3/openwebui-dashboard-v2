from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field

from .cache import NotReadyError
from .organization import MappingError
from .organization_edit import MappingConflict, assign, mapping_options


class Assignment(BaseModel):
    userId: str = Field(min_length=1, max_length=512)
    rowKey: str = Field(min_length=1, max_length=12)
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")


def attach(app, settings, cache, authorized):
    def account(user_id):
        # Read roster only: loading all historical messages is unnecessary here.
        if not cache.status()["ready"]:
            raise NotReadyError("사용자 명부를 먼저 업데이트하세요.")
        with cache.connect() as db:
            row = db.execute("SELECT id,name,email FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "OpenWebUI 명부에서 사용자를 찾을 수 없습니다.")
        return dict(row)

    def failure(error):
        if isinstance(error, NotReadyError):
            return HTTPException(503, str(error))
        if isinstance(error, MappingConflict):
            return HTTPException(409, str(error))
        if isinstance(error, OSError):
            return HTTPException(422, "조직 CSV를 저장할 수 없습니다. 파일 경로·권한과 엑셀 열림 상태를 확인하세요.")
        return HTTPException(422, str(error))

    @app.get('/api/dashboard/v2/organization/mapping', dependencies=[Depends(authorized)])
    def options(userId: str):
        try:
            user = account(userId)
            return {"user": user, **mapping_options(settings.org_csv)}
        except (MappingError, NotReadyError, OSError) as error:
            raise failure(error) from None

    @app.post('/api/dashboard/v2/organization/mapping', dependencies=[Depends(authorized)])
    def save(body: Assignment):
        try:
            account(body.userId)
            return assign(settings.org_csv, body.userId, body.rowKey, body.revision)
        except (MappingError, NotReadyError, OSError) as error:
            raise failure(error) from None
