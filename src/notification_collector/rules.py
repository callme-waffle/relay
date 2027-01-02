import json
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .connections import applied as activation_url
from .connections import fingerprint, impacts
from .database import connect, lock_configuration, now
from .notifications import FIELDS
from .retention import session
from .rule_engine import FIELDS as RULE_FIELDS
from .rule_engine import execute
from .rule_policy import ACTIONS, ERRORS, STATUS, process

router = APIRouter(prefix="/rules")
CURRENT = """SELECT r.*,v.definition,v.created_at FROM rules r JOIN rule_versions v
             ON (v.rule_id,v.version)=(r.id,r.version)"""
CONFLICT = "다른 화면에서 규칙이 변경됐습니다. 목록에서 다시 열어 주세요."


def render(request, template, status=200, **data):
    return request.app.state.pages.TemplateResponse(
        request,
        template,
        {"fields": {k: FIELDS[k] for k in RULE_FIELDS}, "actions": ACTIONS, **data},
        status_code=status,
    )


def connections_by_rule(db):
    links = {}
    for row in db.execute("""
        SELECT rule_id,id,name,active,'/tools' AS path FROM query_tools
        UNION ALL
        SELECT rule_id,id,name,active,'/targets' FROM delivery_targets
        ORDER BY rule_id,path,id
    """):
        links.setdefault(row["rule_id"], []).append(row)
    return links


def unpack(row):
    return {**dict(row), "rule": json.loads(row["definition"])}


@router.get("")
def index(request: Request, applied: int = 0, revision: int = 0):
    with connect(request.app.state.db) as db:
        items = [unpack(r) for r in db.execute(CURRENT + " ORDER BY r.id DESC")]
        connections = connections_by_rule(db)
        batches = db.execute("SELECT * FROM reprocess_batches ORDER BY id DESC LIMIT 30").fetchall()
    prompt = next(
        (i for i in items if i["id"] == applied and i["active"] and i["revision"] == revision), None
    )
    return render(
        request, "rules.html", items=items, prompt=prompt, batches=batches, connections=connections
    )


@router.get("/{rid}/versions")
def versions(request: Request, rid: int):
    with connect(request.app.state.db) as db:
        items = [
            unpack(r)
            for r in db.execute(
                "SELECT * FROM rule_versions WHERE rule_id=? ORDER BY version DESC", (rid,)
            )
        ]
    if not items:
        raise HTTPException(404)
    return render(request, "rule_versions.html", items=items, rid=rid)


def editor(request, rule, rid=0, revision=0, active=False, **data):
    with connect(request.app.state.db) as db:
        connections = connections_by_rule(db).get(rid, []) if rid else []
        recent = db.execute("""SELECT id,stored_at,substr(json_extract(payload,'$.app'),1,24) app,
        substr(coalesce(nullif(json_extract(payload,'$.title'),''),json_extract(payload,'$.body')),1,40) title
        FROM notifications ORDER BY stored_at DESC,id DESC LIMIT 30""").fetchall()
    return render(
        request,
        "rule_form.html",
        recent=recent,
        connections=connections,
        statuses=STATUS,
        errors=ERRORS,
        rule=rule,
        rid=rid,
        revision=revision,
        active=active,
        **data,
    )


@router.get("/new")
def new(request: Request):
    return editor(
        request,
        {
            "name": "",
            "when": {"field": "title"},
            "extract": {"field": "body", "required": []},
            "on_failure": "record",
        },
    )


@router.get("/{rid}/edit")
def edit(request: Request, rid: int):
    with connect(request.app.state.db) as db:
        row = db.execute(CURRENT + " WHERE r.id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404)
    return editor(request, json.loads(row["definition"]), rid, row["revision"], row["active"])


def definition(
    name: str = Form(""),
    app: str = Form(""),
    sender: str = Form(""),
    field: str = Form(""),
    pattern: str = Form(""),
    extract_field: str = Form(""),
    extract_pattern: str = Form(""),
    required: str = Form(""),
    on_failure: str = Form(""),
):
    when = {"field": field, "pattern": pattern}
    if app.strip():
        when["app"] = app
    if sender.strip():
        when["sender"] = sender
    return {
        "name": name.strip(),
        "when": when,
        "extract": {
            "field": extract_field,
            "pattern": extract_pattern,
            "required": [k.strip() for k in required.split(",") if k.strip()],
        },
        "on_failure": on_failure,
    }


@router.post("/preview")
def preview(
    request: Request,
    rule: Annotated[dict, Depends(definition)],
    rid: int = Form(0),
    revision: int = Form(0),
    active: bool = Form(False),
    recent_id: str = Form(""),
    original_id: str = Form(""),
):
    target = original_id.strip() or recent_id
    args = (request, rule, rid, revision, active)
    if not target.isdecimal() or len(target) > 19 or int(target) > 2**63 - 1:
        return editor(*args, error="시험할 원본을 선택해 주세요.", status=400)
    with connect(request.app.state.db) as db:
        row = db.execute("SELECT payload FROM notifications WHERE id=?", (int(target),)).fetchone()
    if not row:
        return editor(*args, error="보관 중인 원본을 찾을 수 없습니다.", status=404)
    if rule["on_failure"] not in ACTIONS:
        return editor(*args, error="실패 동작을 선택해 주세요.", status=400)
    result = process(rule, json.loads(row[0]), source="test")
    # A cleanup can remove the original while the isolated rule process runs.
    with connect(request.app.state.db) as db:
        if not db.execute("SELECT 1 FROM notifications WHERE id=?", (int(target),)).fetchone():
            return editor(*args, error="시험 중 원본이 삭제됐습니다.", status=404)
    return editor(*args, result=result, target=int(target), original_id=original_id)


@router.post("/save")
def save(
    request: Request,
    rule: Annotated[dict, Depends(definition)],
    rid: int = Form(0, ge=0),
    revision: int = Form(0),
    active: bool = Form(False),
    review: bool = Form(False),
    ticket: str = Form(""),
):
    result = execute(rule)
    error = ERRORS.get(result.get("error"))
    if not rule["name"] or rule["on_failure"] not in ACTIONS:
        error = "규칙 이름과 실패 동작을 확인해 주세요."
    if error:
        return editor(request, rule, rid, revision, active, error=error, status=400)
    with connect(request.app.state.db, write=True) as db:
        lock_configuration(db)
        previous = db.execute(
            CURRENT + " WHERE r.id=? AND r.revision=?", (rid, revision)
        ).fetchone()
        if rid and not previous:
            raise HTTPException(409, CONFLICT)
        links = impacts(db, rid, result["names"])
        key = fingerprint(rid, revision, rule, active, links)
        if ticket:
            if not db.execute(
                "DELETE FROM rule_reviews WHERE session=? AND token=? AND fingerprint=?",
                (session(request), ticket, key),
            ).rowcount:
                raise HTTPException(409, CONFLICT)
        elif review or links:
            token = secrets.token_urlsafe()
            db.execute("INSERT INTO rule_reviews VALUES(?,?,?)", (token, session(request), key))
            return render(
                request,
                "rule_review.html",
                links=links,
                rule=rule,
                rid=rid,
                revision=revision,
                active=active,
                ticket=token,
                previous=unpack(previous)["rule"] if previous else None,
                names=result["names"],
            )
        for link in links:
            if link["missing"] and link["active"]:
                db.execute(
                    f"UPDATE {link['table']} SET active=0,revision=revision+1 WHERE id=?",
                    (link["id"],),
                )
        if rid:
            row = db.execute(
                """UPDATE rules SET version=version+1,revision=revision+1,active=?
                        WHERE id=? AND revision=? RETURNING version""",
                (int(active), rid, revision),
            ).fetchone()
            if not row:
                raise HTTPException(409, CONFLICT)
            version = row[0]
        else:
            rid = db.execute(
                "INSERT INTO rules(version,active) VALUES(1,?) RETURNING id", (int(active),)
            ).fetchone()[0]
            version = 1
        db.execute(
            "INSERT INTO rule_versions VALUES(?,?,?,?)",
            (rid, version, json.dumps(rule, ensure_ascii=False), now()),
        )
        return RedirectResponse(activation_url(db, rid), 303)


@router.post("/{rid}/toggle")
def toggle(request: Request, rid: int, revision: int = Form(...)):
    with connect(request.app.state.db, write=True) as db:
        lock_configuration(db)
        if not db.execute(
            "UPDATE rules SET active=1-active,revision=revision+1 WHERE id=? AND revision=?",
            (rid, revision),
        ).rowcount:
            raise HTTPException(409, CONFLICT)
        return RedirectResponse(activation_url(db, rid), 303)
