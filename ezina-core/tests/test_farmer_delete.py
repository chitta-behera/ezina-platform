"""Testing only: `python -m app.cli delete-farmer` deletes a farmer and everything about them, so the number can
register again. Off unless CORE_ALLOW_FARMER_DELETE=true; the phone number must be typed to confirm."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from app import cli
from app.matching.models import Match, MatchEvent, MatchTrigger
from ezina_domain.models import (
    ConversationSession,
    CropRegistration,
    CropRegistrationHistory,
    Farmer,
    FarmerMatchNotification,
    FarmerOrganization,
    IdentityDocument,
    Media,
    Message,
    ReviewActionLog,
    ReviewNotification,
)
from tests.test_matching import approved_match, job_match_sweep, world  # noqa: F401  (fixture)
from tests.test_ops_review import identity_file, jpeg, media_file

PHONE = "+254711000001"  # the world fixture's farmer
ALL = [Farmer, FarmerOrganization, CropRegistration, CropRegistrationHistory, Media, IdentityDocument, ReviewActionLog,
       ReviewNotification, Match, MatchEvent, FarmerMatchNotification, MatchTrigger, ConversationSession, Message]


async def count(env, model) -> int:
    async with env.c.db.sessionmaker() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


async def full_farmer(env, fid, cid) -> dict:
    """Give the farmer one of everything: organisation, crop history, uploads, ID files, a decision, a match sent to
    them, a conversation and messages; returns the storage keys."""
    from tests.test_matching import active_request
    await active_request(env)
    await approved_match(env)  # Ops approve (match events, triggers processed)
    await job_match_sweep(env.c)  # the farmer's WhatsApp notification
    upload = await media_file(env, "crop", cid, jpeg())
    cert = await media_file(env, "farmer", fid, b"%PDF-1.4 test", purpose="org_certificate")
    selfie = await identity_file(env, fid)
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(FarmerOrganization(farmer_id=fid, org_name="Njoro Growers", legal_structure="cooperative"))
        s.add(CropRegistrationHistory(crop_registration_id=cid, version=1, change_type="submit", data_json={}, changed_by="farmer"))
        s.add(ReviewActionLog(entity_type="farmer", entity_id=fid, action="approve", ops_user_id="ops"))
        s.add(ReviewNotification(entity_type="crop", entity_id=cid, action="approve", status="sent", attempts=1))
        s.add(MatchTrigger(entity_type="crop", entity_id=cid, reason="crop_approved"))
        s.add(ConversationSession(phone=PHONE, farmer_id=fid, answers={}))
        s.add(Message(wa_id=PHONE, farmer_id=fid, direction="INBOUND", type="text", content={"text": "hi"}))
        s.add(Message(wa_id=PHONE, direction="OUTBOUND", type="text", content={}))
    async with env.c.db.sessionmaker() as s:
        keys = {"media": [(await s.get(Media, i)).storage_key for i in (upload, cert)],
                "identity": [(await s.get(IdentityDocument, selfie)).storage_key]}
    return keys


async def other_farmer(env) -> uuid.UUID:
    from tests.test_matching import crop, farmer
    fid = await farmer(env, wa_id="+254722000002", name="Someone Else")
    await crop(env, fid)
    async with env.c.db.sessionmaker() as s, s.begin():
        s.add(ConversationSession(phone="+254722000002", farmer_id=fid, answers={}))
        s.add(Message(wa_id="+254722000002", farmer_id=fid, direction="INBOUND", type="text", content={}))
    return fid


async def test_the_command_deletes_everything_about_one_farmer(world):  # noqa: F811
    env, fid, cid = world
    env.c.settings.core_allow_farmer_delete = True
    keys = await full_farmer(env, fid, cid)
    keep = await other_farmer(env)
    before = {m.__tablename__: await count(env, m) for m in ALL}
    assert await cli.run_delete_farmer(env.c, "254 711 000 001", yes=True) == 0
    after = {m.__tablename__: await count(env, m) for m in ALL}
    # left: the other farmer's rows, and the buyer request's own review action and matching trigger
    assert after == {**{t: 0 for t in before}, "farmers": 1, "crop_registrations": 1, "conversation_sessions": 1,
                     "messages": 1, "review_actions": 1, "match_triggers": 1}
    async with env.c.db.sessionmaker() as s:
        assert (await s.execute(select(ReviewActionLog.entity_type))).scalars().all() == ["buying_request"]
        assert (await s.execute(select(MatchTrigger.entity_type))).scalars().all() == ["request"]
        assert (await s.get(Farmer, keep)) is not None
    for key in keys["media"]:
        with pytest.raises(Exception):
            await env.c.media.get(key)
    for key in keys["identity"]:
        with pytest.raises(Exception):
            await env.c.identity.get(key)


def test_the_command_is_wired():
    with pytest.raises(SystemExit):
        cli.main(["delete-farmer", "--help"])


async def test_the_command_deletes_by_phone_and_asks_to_confirm(world, capsys):  # noqa: F811
    env, fid, cid = world
    assert await cli.run_delete_farmer(env.c, PHONE, yes=True) == 2  # off
    assert "CORE_ALLOW_FARMER_DELETE=true" in capsys.readouterr().err
    env.c.settings.core_allow_farmer_delete = True
    assert await cli.run_delete_farmer(env.c, "+254 711 000 001", yes=False, ask=lambda _: "+254799999999") == 1
    out = capsys.readouterr().out
    assert "Wanjiru Kamau, +254711000001" in out and "Crops: 1" in out and "Not confirmed" in out
    assert await count(env, Farmer) == 1
    assert await cli.run_delete_farmer(env.c, PHONE, yes=False, ask=lambda _: "254711000001") == 0
    assert "can register again" in capsys.readouterr().out
    assert await count(env, Farmer) == 0 and await count(env, CropRegistration) == 0
    assert await cli.run_delete_farmer(env.c, PHONE, yes=True) == 1
    assert "nothing to delete" in capsys.readouterr().out


async def test_a_number_that_only_started_registering_can_be_cleared(world, capsys):  # noqa: F811
    env, *_ = world
    env.c.settings.core_allow_farmer_delete = True
    async with env.c.db.sessionmaker() as s, s.begin():  # before consent there is no farmer, only the conversation
        s.add(ConversationSession(phone="+254733000003", answers={"name": "X"}))
        s.add(Message(wa_id="+254733000003", direction="INBOUND", type="text", content={}))
    assert await cli.run_delete_farmer(env.c, "+254733000003", yes=True) == 0
    assert "(not registered yet)" in capsys.readouterr().out
    async with env.c.db.sessionmaker() as s:
        assert (await s.execute(select(ConversationSession).where(ConversationSession.phone == "+254733000003"))).first() is None
        assert (await s.execute(select(Message).where(Message.wa_id == "+254733000003"))).first() is None
