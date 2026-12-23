"""Project-shared text resources. Attribution is not authenticated identity."""

from datetime import datetime, timedelta
import json
import re
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .ir import SourceView, _Record
from .sparql import _hash, _json

# Leave five minutes for the single-process cleanup loop, without a 24-hour grace period.
TEMPORARY_LIFETIME = timedelta(hours=23, minutes=55)
MAX_RESOURCES = 128
MAX_RESOURCE_BYTES = 2 * 1024 * 1024
MAX_TEMPORARY_CONTEXTS = 512
MAX_DELETION_AUDITS = 4096


class ReferenceError(ValueError):
    pass


class Reference(_Record):
    resource_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    version: Literal[1]


class Contribution(_Record):
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["documentation", "reference", "note", "skill"]
    contributor: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=65536)
    view: SourceView
    profile_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    provenance: str = Field(min_length=1, max_length=1000)


class Resource(Contribution):
    id: str
    created_at: str
    digest: str
    version: Literal[1] = 1
    status: Literal["active", "inactive", "superseded"] = "active"
    review: Literal["contributed", "reviewed", "disputed"] = "contributed"
    skill_active: bool = False
    superseded_by: str | None = None
    history: tuple[dict, ...] = ()
    retained: bool = False
    expires_at: str | None = None


class Support(_Record):
    resource_id: str
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    locator: str = Field(pattern=r"^chars:[0-9]+:[0-9]+$")


def sections(content):
    """Immutable version plus character offsets makes repeated headings unambiguous."""
    starts = sorted({0, *[m.start() for m in re.finditer(r"(?m)^#{1,6} .+$", content)]})
    for start, end in zip(starts, starts[1:] + [len(content)]):
        if content[start:end].strip():
            yield start, end


def inspect(store, identifier):
    raw = store._read("resources", identifier)
    if raw.get("deleted"):
        raise ReferenceError(f"Document {identifier} expired and its content was deleted.")
    resource = Resource.model_validate_json(_json(raw))
    if not resource.retained and resource.expires_at is None:
        resource = resource.model_copy(update={"expires_at": (datetime.fromisoformat(resource.created_at) + TEMPORARY_LIFETIME).isoformat()})
    if resource.id != identifier or _hash(resource.content) != resource.digest:
        raise ValueError("Resource content/identity mismatch")
    if expired(resource, store.now()):
        raise ReferenceError(f"Document {identifier} expired at {resource.expires_at}.")
    return resource


def registered(store):
    items = []
    for row in store._db.execute("SELECT id FROM resources ORDER BY rowid").fetchall():
        try:
            items.append(inspect(store, row[0]))
        except ReferenceError:
            pass
    return tuple(items)


def expired(resource, now):
    return not resource.retained and resource.expires_at is not None and now >= datetime.fromisoformat(resource.expires_at)


def register(store, contribution):
    item = Contribution.model_validate(contribution)
    if not all(value.strip() for value in (item.title, item.contributor, item.content, item.provenance)):
        raise ValueError("Empty contribution field")
    if len(item.content.encode("utf-8")) > 65536:
        raise ValueError("Text import exceeds 65536 bytes")
    now = store.now()
    resource = Resource(**item.model_dump(exclude={"view"}), view=item.view, id=uuid4().hex,
                        created_at=now.isoformat(), digest=_hash(item.content), expires_at=(now + TEMPORARY_LIFETIME).isoformat())
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        records = [raw for (raw,) in store._db.execute("SELECT document FROM resources") if not json.loads(raw).get("deleted")]
        if len(records) >= MAX_RESOURCES or sum(len(raw.encode()) for raw in records) + len(resource.model_dump_json().encode()) > MAX_RESOURCE_BYTES:
            raise ValueError("Document storage limit reached (128 resources / 2 MiB). Wait for cleanup or contact the operator.")
        store._write(resource.id, resource.model_dump(mode="json"), insert=True, table="resources", commit=False)
    return resource


def applicable(resource, view, profile, now=None):
    return (resource.status == "active" and resource.view == view
            and resource.profile_sha256 in (None, profile) and (now is None or not expired(resource, now)))


def support_valid(store, supports, view, profile):
    try:
        for support in supports:
            resource = inspect(store, support.resource_id)
            start, end = map(int, support.locator.split(":")[1:])
            if (not applicable(resource, view, profile, store.now()) or resource.review != "reviewed"
                    or resource.digest != support.digest or not 0 <= start < end <= len(resource.content)):
                return False
        return True
    except (KeyError, ValueError):
        return False


def manage(store, identifier, *, action, operator, reason, replacement=None):
    """Trusted local CLI only: filesystem access is the boundary, names are audit labels."""
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        return _manage(store, identifier, action, operator, reason, replacement)


def _manage(store, identifier, action, operator, reason, replacement):
    resource = inspect(store, identifier)
    if not operator.strip() or not reason.strip() or len(operator) > 200 or len(reason) > 1000:
        raise ValueError("Operator and bounded reason required")
    updates = {}
    if action == "retain":
        updates.update(retained=True, expires_at=None)
    elif action == "release-retention":
        updates.update(retained=False, expires_at=(datetime.fromisoformat(resource.created_at) + TEMPORARY_LIFETIME).isoformat())
    elif action in ("review", "dispute", "unreview"):
        updates.update(review={"review": "reviewed", "dispute": "disputed", "unreview": "contributed"}[action], skill_active=False)
    elif action == "activate-skill":
        if resource.kind != "skill" or resource.review != "reviewed" or resource.status != "active":
            raise ValueError("Only an active reviewed skill can be activated")
        updates["skill_active"] = True
    elif action == "deactivate":
        updates.update(status="inactive", skill_active=False)
    elif action == "supersede":
        successor = inspect(store, replacement)
        if successor.id == resource.id or successor.status != "active" or successor.view != resource.view:
            raise ValueError("Replacement must be another active resource in the same view")
        updates.update(status="superseded", superseded_by=successor.id, skill_active=False)
    else:
        raise ValueError("Unknown document control")
    event = {"action": action, "operator": operator, "reason": reason,
             "at": store.now().isoformat(), "replacement": replacement}
    updated = resource.model_copy(update={**updates, "history": (*resource.history, event)})
    store._write(identifier, updated.model_dump(mode="json"), table="resources", commit=False)
    return updated


def validate_references(store, references, view, profile):
    if len(references) > 4 or len({item.resource_id for item in references}) != len(references):
        raise ReferenceError("Attach at most four distinct documents.")
    resources = []
    for reference in references:
        try:
            resource = inspect(store, reference.resource_id)
        except KeyError:
            raise ReferenceError(f"Document {reference.resource_id} is missing; no replacement was selected.") from None
        if resource.digest != reference.digest or resource.version != reference.version:
            raise ReferenceError(f"Document {reference.resource_id} version/digest does not match. Reattach its current version.")
        if not applicable(resource, view, profile, store.now()):
            raise ReferenceError(f"Document {reference.resource_id} is inactive or inapplicable to this source/profile.")
        resources.append(resource)
    return resources


def retrieve(store, terms, view, profile, *, max_bytes=6000, max_excerpts=4, references=(), diagnostics=None):
    """Deterministic lexical ranking; limits include all excerpt metadata/JSON overhead."""
    if type(terms) is not str or len(terms) > 2000 or not 2 <= max_bytes <= 6000 or not 0 <= max_excerpts <= 4:
        raise ValueError("Invalid retrieval bounds")
    words = set(re.findall(r"[\w:/.-]+", terms.casefold())) - {"which", "what", "have", "with", "the", "and", "for", "are"}
    explicit = validate_references(store, references, view, profile)
    priorities = {resource.id: index for index, resource in enumerate(explicit)}
    ranked = []
    for resource in registered(store):
        if not applicable(resource, view, profile, store.now()):
            continue
        for start, end in sections(resource.content):
            section = resource.content[start:end].casefold()
            hits = [section.find(word) for word in sorted(words) if word in section]
            active_skill = resource.kind == "skill" and resource.skill_active and resource.review == "reviewed"
            if hits or resource.id in priorities or active_skill:
                ranked.append((priorities.get(resource.id, 4 if active_skill else 5), -len(hits), resource.id, start, end, min(hits) if hits else 0, resource))
    excerpts = []
    included = set()
    exclusions = {}
    for _, _, _, start, end, hit, resource in sorted(ranked):
        if resource.id in included:
            continue
        left = start + max(0, hit - 200)
        text = resource.content[left:min(end, left + 1000)]
        while text and len(text.encode()) > 1200:
            text = text[:-1]
        excerpt = {"resource_id": resource.id, "title": resource.title, "kind": resource.kind,
                   "contributor": resource.contributor, "created_at": resource.created_at,
                   "digest": resource.digest, "version": resource.version, "review": resource.review,
                   "skill_active": resource.skill_active,
                   "retained": resource.retained, "expires_at": resource.expires_at,
                   "view": resource.view.model_dump(), "profile_sha256": resource.profile_sha256,
                   "provenance": resource.provenance, "locator": f"chars:{left}:{left + len(text)}",
                   "section_locator": f"chars:{start}:{end}", "text": text, "excerpt_digest": _hash(text)}
        if len(_json([*excerpts, excerpt]).encode()) <= max_bytes and len(excerpts) < max_excerpts:
            excerpts.append(excerpt)
            included.add(resource.id)
        else:
            exclusions[resource.id] = "excerpt_limit" if len(excerpts) >= max_excerpts else "context_budget"
    if diagnostics is not None:
        candidates = {item[2] for item in ranked}
        excluded = sorted(candidates - included)
        diagnostics.update(candidate_count=len(candidates), selected_count=len(included), max_bytes=max_bytes,
                           excluded_count=len(excluded), excluded_by_budget=sum(exclusions[identifier] == "context_budget" for identifier in excluded),
                           excluded=[{"resource_id": identifier, "reason": exclusions[identifier]}
                                                                   for identifier in excluded[:8]])
    for reference in references:
        if reference.resource_id not in included:
            raise ReferenceError(f"Document {reference.resource_id} cannot fit the bounded context. Attach fewer documents or a shorter resource.")
    return excerpts


def record_retrieval(store, run_id, terms, view, profile, *, max_bytes=6000, references=(), diagnostics=None):
    excerpts = retrieve(store, terms, view, profile, max_bytes=max_bytes, references=references, diagnostics=diagnostics)
    temporary = {resource.id for resource in registered(store) if not resource.retained}
    if any(excerpt["resource_id"] in temporary for excerpt in excerpts):
        count = sum(any(excerpt["resource_id"] in temporary and "text" in excerpt for excerpt in json.loads(raw)["excerpts"])
                    for (raw,) in store._db.execute("SELECT document FROM retrievals"))
        if count >= MAX_TEMPORARY_CONTEXTS:
            raise ReferenceError("Temporary document context storage is full (512 runs). Wait for expiration or contact the operator.")
    store._write(run_id, {"id": run_id, "terms": terms, "view": view.model_dump(),
                         "profile_sha256": profile, "method": "lexical-sections-v1",
                         "created_at": store.now().isoformat(), "excerpts": excerpts},
                 insert=True, table="retrievals")
    return excerpts


def support_text_available(store, excerpt):
    if "text" not in excerpt:
        return False
    try:
        resource = inspect(store, excerpt["resource_id"])
        return resource.digest == excerpt["digest"]
    except (KeyError, ValueError):
        return False


def cleanup(store):
    """Delete content and copied excerpts; retain only bounded non-content tombstones."""
    removed, affected = set(), set()
    with store._db:
        store._db.execute("BEGIN IMMEDIATE")
        now = store.now()
        for identifier, raw in store._db.execute("SELECT id, document FROM resources").fetchall():
            record = json.loads(raw)
            if record.get("deleted"):
                removed.add(identifier)
                continue
            deadline = record.get("expires_at") or (datetime.fromisoformat(record["created_at"]) + TEMPORARY_LIFETIME).isoformat()
            if not record.get("retained", False) and now >= datetime.fromisoformat(deadline):
                tombstone = {"id": identifier, "digest": record["digest"], "version": record.get("version", 1),
                             "expires_at": deadline, "deleted_at": now.isoformat(), "deleted": True, "event": "temporary-expiration"}
                store._write(identifier, tombstone, table="resources", commit=False)
                removed.add(identifier)
        live = {resource.id for resource in registered(store)}
        for identifier, raw in store._db.execute("SELECT id, document FROM retrievals").fetchall():
            record = json.loads(raw)
            removed.update(item["resource_id"] for item in record["excerpts"] if item["resource_id"] not in live)
            if any(excerpt["resource_id"] in removed and "text" in excerpt for excerpt in record["excerpts"]):
                record["terms"] = None
                record["excerpts"] = [{"resource_id": item["resource_id"], "digest": item["digest"],
                                        "version": item.get("version", 1), "content_deleted": True}
                                       if item["resource_id"] in removed else item for item in record["excerpts"]]
                store._write(identifier, record, table="retrievals", commit=False)
                affected.add(identifier)
        audits = [identifier for identifier, raw in store._db.execute("SELECT id, document FROM resources ORDER BY rowid")
                  if json.loads(raw).get("deleted")]
        store._db.executemany("DELETE FROM resources WHERE id=?", [(identifier,) for identifier in audits[:-MAX_DELETION_AUDITS]])
    return removed, affected
