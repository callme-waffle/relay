import json
import re
import secrets
from typing import Annotated

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .auth import digest
from .connections import rule_options, split, valid_fields
from .database import INTEGRITY_ERRORS, connect, lock_configuration, now

router = APIRouter(prefix="/tools")


def page(request, edit=0, token=None):
    with connect(request.app.state.db) as db:
        tools = [
            {
                **dict(t),
                "fields": ", ".join(json.loads(t["fields"])),
                "grants": [
                    r[0]
                    for r in db.execute(
                        "SELECT credential FROM tool_permissions WHERE tool=?", (t["id"],)
                    )
                ],
            }
            for t in db.execute("SELECT * FROM query_tools ORDER BY id")
        ]
        keys = db.execute(
            "SELECT id,name FROM query_credentials WHERE digest IS NOT NULL"
        ).fetchall()
        history = db.execute("SELECT * FROM query_history ORDER BY id DESC LIMIT 100").fetchall()
        rules = rule_options(db)
    return request.app.state.pages.TemplateResponse(
        request,
        "tools.html",
        {
            "items": tools,
            "history": history,
            "rules": rules,
            "keys": keys,
            "token": token,
            "item": next((t for t in tools if t["id"] == edit), {}),
        },
    )


@router.get("")
def show(request: Request, edit: int = 0):
    return page(request, edit)


@router.post("/keys")
def issue(request: Request, name: str = Form(...)):
    if not name.strip():
        raise HTTPException(400, "이름을 입력해 주세요.")
    token = secrets.token_urlsafe(32)
    with connect(request.app.state.db, write=True) as db:
        lock_configuration(db)
        db.execute(
            "INSERT INTO query_credentials(name,digest,created_at) VALUES(?,?,?)",
            (name.strip(), digest(token), now()),
        )
    return page(request, token=token)


@router.post("/keys/{kid}/revoke")
def revoke(request: Request, kid: int):
    with connect(request.app.state.db, write=True) as db:
        lock_configuration(db)
        db.execute("UPDATE query_credentials SET digest=NULL WHERE id=?", (kid,))
        db.execute("DELETE FROM tool_permissions WHERE credential=?", (kid,))
    return RedirectResponse("/tools", 303)


@router.post("/save")
def save(
    request: Request,
    rid: int = Form(...),
    name: str = Form(...),
    description: str = Form(...),
    fields: str = Form(...),
    days: int = Form(30, ge=1, le=365000),
    max_rows: int = Form(50, ge=1, le=10000),
    filter_field: str = Form(""),
    filter_value: str = Form(""),
    active: bool = Form(False),
    edit: int = Form(0),
    revision: int = Form(0),
    grants: Annotated[list[int], Form()] = (),
):
    cols = split(fields)
    if (
        not re.fullmatch("[a-zA-Z0-9_-]{1,64}", name)
        or not description.strip()
        or bool(filter_field) != bool(filter_value)
    ):
        raise HTTPException(400, "도구 이름, 설명과 조건을 확인해 주세요.")
    with connect(request.app.state.db, write=True) as db:
        lock_configuration(db)
        if not cols or not valid_fields(db, rid, cols + ([filter_field] if filter_field else [])):
            raise HTTPException(400, "규칙에 있는 추출 이름만 지정하세요.")
        if set(grants) - {
            r[0] for r in db.execute("SELECT id FROM query_credentials WHERE digest IS NOT NULL")
        }:
            raise HTTPException(409, "폐기된 권한입니다.")
        args = (
            rid,
            name,
            description,
            json.dumps(cols),
            filter_field,
            filter_value,
            days,
            max_rows,
            int(active),
        )
        try:
            if edit:
                if not db.execute(
                    """UPDATE query_tools SET rule_id=?,name=?,description=?,fields=?,filter_field=?,
                    filter_value=?,days=?,max_rows=?,active=?,revision=revision+1 WHERE id=? AND revision=?""",
                    (*args, edit, revision),
                ).rowcount:
                    raise HTTPException(409, "도구가 변경되었습니다.")
                db.execute("DELETE FROM tool_permissions WHERE tool=?", (edit,))
            else:
                edit = db.execute(
                    "INSERT INTO query_tools(rule_id,name,description,fields,filter_field,filter_value,days,max_rows,active) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",
                    args,
                ).fetchone()[0]
        except INTEGRITY_ERRORS:
            raise HTTPException(409, "도구 이름이 중복됩니다.") from None
        db.executemany("INSERT INTO tool_permissions VALUES(?,?)", [(edit, k) for k in set(grants)])
    return RedirectResponse("/tools", 303)
