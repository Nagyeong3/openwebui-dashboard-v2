"""Explicit roster-to-CSV assignment; preserve organization fields and unknown columns."""

import csv
import hashlib
import io
import os
from pathlib import Path
import tempfile

from .organization import ALIASES, MappingError, parse_org


class MappingConflict(MappingError):
    pass


def document(path):
    if path is None:
        raise MappingError("조직 CSV가 설정되지 않았습니다. ORG_USER_CSV_PATH를 확인하세요.")
    path = Path(path).resolve()
    raw = path.read_bytes()
    parse_org(raw)  # Validate exactly these bytes; do not read the CSV twice.
    for encoding in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise MappingError("조직 CSV 인코딩을 확인하세요.")
    # Preserve UTF-8 without BOM as well as CP949 and UTF-8 with BOM.
    if encoding == "utf-8-sig" and not raw.startswith(b"\xef\xbb\xbf"):
        encoding = "utf-8"
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    fields = reader.fieldnames or []
    rows = list(reader)
    columns = {key: next((h for h in fields if h.strip() in aliases), None)
               for key, aliases in ALIASES.items()}
    revision = hashlib.sha256(raw).hexdigest()
    return path, raw, encoding, fields, rows, columns, revision


def mapping_options(path):
    _, _, _, _, rows, columns, revision = document(path)
    records = []
    for index, row in enumerate(rows):
        item = {key: (row.get(column, "") or "").strip() if column else ""
                for key, column in columns.items()}
        if item["name"] or item["id"]:
            records.append({"key": str(index), **item})
    return {"revision": revision, "records": records}


def assign(path, user_id, row_key, revision):
    if path is None:
        raise MappingError("조직 CSV가 설정되지 않았습니다. ORG_USER_CSV_PATH를 확인하세요.")
    path = Path(path).resolve()
    lock = path.with_name(path.name + ".mapping.lock")
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise MappingConflict("다른 조직 매핑 저장이 진행 중입니다. 잠시 후 다시 시도하세요.") from None
    os.close(fd)
    temporary = None
    try:
        _, raw, encoding, fields, rows, columns, current = document(path)
        if current != revision:
            raise MappingConflict("CSV가 변경되었습니다. 명부를 새로 불러온 후 다시 지정하세요.")
        if not row_key.isdecimal() or str(int(row_key)) != row_key:
            raise MappingError("선택한 명부 행이 올바르지 않습니다.")
        index = int(row_key)
        if index >= len(rows):
            raise MappingError("선택한 명부 행을 찾을 수 없습니다.")
        id_column = columns["id"]
        existing = (rows[index].get(id_column, "") or "").strip() if id_column else ""
        if existing and existing != user_id:
            raise MappingConflict("다른 사용자 ID에 연결된 행입니다. 기존 연결을 확인하세요.")
        if not any((rows[index].get(columns[key], "") or "").strip() for key in ("name", "id") if columns[key]):
            raise MappingError("빈 명부 행에는 연결할 수 없습니다.")
        if not id_column:
            id_column = "사용자 ID"
            fields.append(id_column)
        # Move this account's explicit binding, never take another account's row.
        for row in rows:
            if (row.get(id_column, "") or "").strip() == user_id:
                row[id_column] = ""
        rows[index][id_column] = user_id
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=fields,
                                lineterminator="\r\n" if b"\r\n" in raw else "\n")
        writer.writeheader()
        writer.writerows(rows)
        try:
            updated = output.getvalue().encode(encoding)
        except UnicodeEncodeError:
            updated = output.getvalue().encode("utf-8-sig")
        # Unique backup of the exact pre-edit bytes, before atomic replacement.
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".backup-", suffix=".bak", delete=False) as backup:
            backup.write(raw)
            backup.flush()
            os.fsync(backup.fileno())
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False) as target:
            temporary = Path(target.name)
            target.write(updated)
            target.flush()
            os.fsync(target.fileno())
        os.chmod(temporary, path.stat().st_mode & 0o777)
        if path.read_bytes() != raw:
            raise MappingConflict("저장 중 CSV가 변경되었습니다. 다시 불러오세요.")
        os.replace(temporary, path)
        temporary = None
        return {"ok": True}
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)
