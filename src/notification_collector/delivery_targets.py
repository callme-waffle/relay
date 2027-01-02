import json
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .connections import rule_options, split, valid_fields
from .database import INTEGRITY_ERRORS, connect, lock_configuration
from .rule_engine import FIELDS

router = APIRouter(prefix="/targets")


def endpoint(url):
    if not url.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError
    parts = urlsplit(url)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.port == 0
        or "?" in url
        or "#" in url
        or "\\" in url
        or not re.fullmatch("[A-Za-z0-9.-]+", parts.hostname)
    ):
        raise ValueError
    return parts


def screen(request, edit=0, draft=None, preview=None):
    with connect(request.app.state.db) as db:
        items = [
            {
                **dict(t),
                "fields": ", ".join(json.loads(t["fields"])),
                "originals": ", ".join(json.loads(t["originals"])),
            }
            for t in db.execute("SELECT * FROM delivery_targets ORDER BY id")
        ]
        rules = rule_options(db)
    return request.app.state.pages.TemplateResponse(
        request,
        "targets.html",
        {
            "items": items,
            "rules": rules,
            "preview": preview,
            "available": FIELDS,
            "item": draft or next((t for t in items if t["id"] == edit), {}),
        },
    )


@router.get("")
def show(request: Request, edit: int = 0):
    return screen(request, edit)


@router.post("/save")
def save(
    request: Request,
    rid: int = Form(...),
    name: str = Form(...),
    url: str = Form(...),
    method: str = Form(...),
    fields: str = Form(...),
    secret: str = Form(""),
    originals: str = Form(""),
    allow: bool = Form(False),
    active: bool = Form(False),
    edit: int = Form(0),
    revision: int = Form(0),
    preview: bool = Form(False),
):
    try:
        endpoint(url)
    except ValueError:
        raise HTTPException(
            400, "인증 정보와 질의 문자열이 없는 HTTPS 주소를 입력하세요."
        ) from None
    cols, raw = split(fields), split(originals)
    if (
        method not in ("POST", "PUT")
        or not name.strip()
        or bool(raw) != allow
        or set(raw) - set(FIELDS)
        or (secret and not re.fullmatch("[a-z][a-z0-9_-]{0,63}", secret))
    ):
        raise HTTPException(400, "전송 방식, 인증 파일 이름과 원본 허용 항목을 확인하세요.")
    with connect(request.app.state.db, write=not preview) as db:
        if not preview:
            lock_configuration(db)
        if not valid_fields(db, rid, cols):
            raise HTTPException(400, "규칙에 정의한 추출 항목을 선택하세요.")
        if not preview:
            args = (
                rid,
                name.strip(),
                json.dumps(cols),
                url,
                method,
                secret,
                json.dumps(raw),
                int(active),
            )
            try:
                if edit:
                    if not db.execute(
                        """UPDATE delivery_targets SET rule_id=?,name=?,fields=?,url=?,method=?,
                       secret=?,originals=?,active=?,revision=revision+1 WHERE id=? AND revision=?""",
                        (*args, edit, revision),
                    ).rowcount:
                        raise HTTPException(409, "다른 화면에서 연결이 변경됐습니다.")
                else:
                    db.execute(
                        "INSERT INTO delivery_targets(rule_id,name,fields,url,method,secret,originals,active) VALUES(?,?,?,?,?,?,?,?)",
                        args,
                    )
            except INTEGRITY_ERRORS:
                raise HTTPException(409, "수신처 이름이 중복됩니다.") from None
            return RedirectResponse("/targets", 303)
    draft = {
        "id": edit,
        "revision": revision,
        "rule_id": rid,
        "name": name,
        "url": url,
        "method": method,
        "secret": secret,
        "fields": fields,
        "originals": originals,
        "active": active,
    }
    sample = [{k: "가상 추출값" for k in cols}]
    if raw:
        sample.append({k: "가상 원본" for k in raw})
    return screen(request, draft=draft, preview=[json.dumps(s, ensure_ascii=False) for s in sample])
