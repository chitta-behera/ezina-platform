"""Deterministic (templated) farmer-facing messages, English only at launch.

Every question is one message and shows only its own answer options: buttons when they fit (WhatsApp allows 3),
otherwise a list (10 rows); optional steps add Skip. There are no Back / Cancel buttons on questions: the only Cancel
button is on the Review step (Submit / Edit / Cancel). Typing *back*, *cancel* or *menu* still works everywhere, but
the questions don't mention it.
"""
from __future__ import annotations

from datetime import date

from ezina_domain import countries
from app.enums import FarmerStatus, IdentityStatus, Step
from app.schemas.conversation import Button, CropDraft, Draft, ListRow, Reply
from app.workflows import crop_catalog, crop_flow, farmer_flow, identity_flow, units
from app.workflows import validators as v

CONSENT_TEXT_VERSION = "2026-12-v1"

# ids of interactive replies (Python handles all of them deterministically)
BTN_CONSENT_YES, BTN_CONSENT_NO = "consent_yes", "consent_no"
BTN_BACK, BTN_SKIP, BTN_CANCEL = "nav_back", "nav_skip", "nav_cancel"
BTN_SUBMIT, BTN_EDIT = "review_submit", "review_edit"
BTN_CANCEL_YES, BTN_CANCEL_NO = "cancel_yes", "cancel_no"
BTN_RESUME_CONTINUE, BTN_RESUME_RESTART = "resume_continue", "resume_restart"
BTN_YES, BTN_NO = "confirm_yes", "confirm_no"
EDIT_PREFIX, BTN_EDIT_DONE = "edit_", "edit_done"
CHOICE_PREFIX = "opt_"  # farmer type / legal structure / units
MONTH_PREFIX = "month_"  # month_2026-03
CROP_PREFIX = "crop_"  # crop_maize (a crop match)
BTN_VARIETY_UNKNOWN = "variety_unknown"
# menu and crops
BTN_MENU_REGISTER_CROP, BTN_MENU_MY_CROPS, BTN_MENU_HELP, BTN_MENU = "menu_register_crop", "menu_my_crops", "menu_help", "menu"
CROP_VIEW_PREFIX, CROPS_PAGE_PREFIX = "cropview_", "croppage_"
CROP_EDIT_PREFIX, CROP_DELETE_PREFIX = "cropedit_", "cropdel_"
CROP_DELETE_YES_PREFIX, BTN_CROP_DELETE_NO = "cropdelyes_", "cropdel_no"
BTN_FARMER_UPDATE, BTN_REAPPLY = "farmer_update", "farmer_reapply"
# identity (kept from the earlier flow)
BTN_NAME_CHANGE, BTN_ID_REUPLOAD = "name_change", "id_reupload"  # name check: mismatch choices
MATCH_YES_PREFIX, MATCH_NO_PREFIX = "match_yes_", "match_no_"  # + match id: answers to a buyer match
BTN_SELFIE_NEW = "selfie_new"  # face check mismatch: [Take a new selfie] (the other choice is BTN_ID_REUPLOAD)
IDTYPE_PREFIX, IDTYPE_NONE = "idtype_", "idtype_none"

# ------------------------------------------------------------------ builder
def ask(
    body: str,
    *,
    choices: list[tuple[str, str, str | None]] | None = None,
    skip: bool = False,
    list_label: str = "Choose",
) -> Reply:
    """One question with only its own answer options (+ Skip on optional steps): buttons when they fit, else a list."""
    options = (choices or []) + ([(BTN_SKIP, "Skip", None)] if skip else [])
    if not options:
        return Reply(body)
    if len(options) <= 3:
        return Reply(body, buttons=[Button(i, t) for i, t, _ in options])
    rows = [ListRow(i, t[:24], d) for i, t, d in options][:10]
    return Reply(body, list_rows=rows, list_button_label=list_label)


def _opt(options: list[tuple[str, str, str | None]]) -> list[tuple[str, str, str | None]]:
    return [(f"{CHOICE_PREFIX}{c}", t, d) for c, t, d in options]


# ------------------------------------------------------------------ welcome / consent
WELCOME = "Welcome to Ezina! 🌱 We connect farmers with buyers looking for produce. Registering is free."
# Said once, in the welcome: the questions themselves still show no Back / Cancel buttons
TYPED_NAV_HINT = "You can type BACK at any time to go to the previous question, or CANCEL to stop."


def consent_reply() -> Reply:
    return Reply(
        body=(
            f"{WELCOME}\n\n"
            "To register, we'll save your name, farmer type and address. You can also share a photo of your ID "
            "and a selfie so our team can verify you; these are kept private and used only for verification. "
            "Once you're approved, you can register your crops so buyers can find them.\n\n"
            f"{TYPED_NAV_HINT}\n\nDo you agree?"
        ),
        buttons=[Button(BTN_CONSENT_YES, "Yes, I agree"), Button(BTN_CONSENT_NO, "No")],
    )


CONSENT_DECLINED = "No problem. We haven't saved any of your details. Message us any time if you change your mind."


# ------------------------------------------------------------------ farmer registration questions
def _org_word(d: Draft) -> str:
    return {"group": "group", "cooperative": "cooperative"}.get(d.farmer_type or "", "organization")


def address_question(country: str | None) -> str:
    p = countries.farmer_profile(country)
    return f"What is your address? Please type your {p.address_parts}. For example: _{p.address_example}_"


ADDRESS_QUESTION = address_question("KE")  # Kenya's (and the fallback's) wording


def farmer_step_reply(step: Step, d: Draft) -> Reply:
    s = step
    if s == Step.NAME:
        return ask("What is your full name?")
    if s == Step.FARMER_TYPE:
        return ask("What type of farmer are you?", choices=_opt(farmer_flow.type_options(d)), list_label="Farmer type")
    if s == Step.FARMER_TYPE_OTHER:
        return ask("Please describe what type of farmer you are, in a few words.")
    if s == Step.ADDRESS:
        return ask(address_question(d.country))
    if s == Step.ORG_NAME:
        return ask(f"What is the name of your {_org_word(d)}?")
    if s == Step.LEGAL_STRUCTURE:
        return ask(f"What is the legal structure of your {_org_word(d)}?", choices=_opt(farmer_flow.legal_options(d)),
                   list_label="Legal structure")
    if s == Step.REG_NUMBER:
        hint = countries.farmer_profile(d.country).registration_hint
        return ask(f"What is {hint} of your {_org_word(d)}? If it isn't registered or you don't have the number, "
                   "tap Skip.", skip=True)
    if s == Step.MEMBER_COUNT:
        return ask(f"How many members does your {_org_word(d)} have? Please type a number, for example *25*.")
    if s == Step.APPLICANT_ROLE:
        return ask(f"What is your role in the {_org_word(d)}? For example: _Chairperson_, _Secretary_, _Manager_.")
    if s == Step.ORG_CERTIFICATE:
        return ask("Please send a photo or PDF of the registration certificate: tap 📎 (Attach) → Camera, Gallery "
                   "or Document. You can also skip this.", skip=True)
    if s == Step.COLLECT_ID_DOCUMENT:
        return id_prompt(d)
    if s == Step.COLLECT_SELFIE:
        return selfie_prompt(d)
    return farmer_review_reply(d)


# ------------------------------------------------------------------ identity (ID document + selfie)
ID_RECEIVED = "Thank you, your ID has been received ✅."
NAME_CHECK_HOLD = "Thank you! Checking your ID, this takes a few seconds…"
ID_SEND_PHOTO = "Please send a clear photo of your ID: tap 📎 (Attach) → Camera or Gallery. A PDF also works."
ID_TOO_SMALL = (
    "That photo of the ID is too small to read. Please take the photo in good light, with the whole card filling the "
    "screen. You can also send it as a Document for better quality."
)
NAME_NOT_READ = "Thank you, your ID has been received ✅. The Ezina team will check the details on it."
NAME_CHECK_GIVE_UP = "Thank you. The Ezina team will review your ID and contact you if anything more is needed."
NAME_ASK = "Please type your full name exactly as it is written on your ID."
NAME_INVALID = "Sorry, that doesn't look like a name. Please type your full name exactly as it is written on your ID."


def name_mismatch_reply(given_name: str | None) -> Reply:
    """The name on the ID does not match what the farmer gave. Shows only the name the farmer gave, never the ID's."""
    who = f" ({given_name})" if given_name else ""
    return Reply(
        body=f"The name on your ID doesn't match the name you gave us{who}. Please choose an option:",
        buttons=[Button(BTN_NAME_CHANGE, "Change my name"), Button(BTN_ID_REUPLOAD, "Upload another ID")],
    )


# The identity step's texts, by key and language ("en" is the fallback). Country and ID names are never written here:
# they come from ezina_domain/config/countries.yaml (`id_documents`), so a new country needs no change in this file.
ID_TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "id.upload": "Now, to verify you, please send a clear photo of the *{side}* of your {id_name}.",
        "id.how": "Tap 📎 (Attach) → Camera or Gallery (a PDF also works: 📎 → Document). Lay it flat in good "
                  "light, with all 4 corners showing.",
        "id.mask": "Before you take the photo, please *cover the first 8 digits* of the number.",
        "id.private": "It is kept private and used only for verification. Please don't type the ID number.",
        "id.optional": "This step is optional: you can tap Skip.",
        "id.choose": "Now, to verify you, which ID will you send? It is kept private and used only for "
                     "verification.",
        "id.choose_first": "First, please choose which ID you want to send.",
    },
}


def id_text(key: str, lang: str | None = None, **values: str) -> str:
    table = ID_TEXTS.get((lang or "en").lower()) or ID_TEXTS["en"]
    return (table.get(key) or ID_TEXTS["en"][key]).format(**values)


def id_prompt(draft: Draft) -> Reply:
    """The ID step, from the farmer's country's ID list (countries.yaml). Several IDs: "which ID will you send?" (a
    list) first, then the photo request naming only the chosen ID (and only its tips: the Aadhaar masking tip for the
    Aadhaar). One ID (or a country without a list: a government-issued photo ID): the photo request directly.
    Never asks for a number."""
    if draft.name_awaiting:
        return Reply(NAME_ASK)
    if draft.name_choice_pending:
        return name_mismatch_reply(draft.full_name)
    types = identity_flow.id_types(draft.id_country)
    if not draft.id_type:  # several IDs: choose one first
        rows = [ListRow(f"{IDTYPE_PREFIX}{t.code}", t.short[:24]) for t in types]
        rows.append(ListRow(IDTYPE_NONE, "I don't have any", "I don't have any of these"))
        rows.append(ListRow(BTN_SKIP, "Skip"))
        return Reply(body=id_text("id.choose"), list_rows=rows[:10], list_button_label="Choose ID")
    t = identity_flow.find_type(draft.id_country, draft.id_type)
    side = "back" if draft.id_front_doc else "front"
    lines = [id_text("id.upload", side=side, id_name=t.name if t else "ID")]
    if t and t.mask and side == "front":
        lines.append(id_text("id.mask"))
    lines += [id_text("id.how"), id_text("id.private"), id_text("id.optional")]
    return ask("\n".join(lines), skip=True)


SELFIE_RECEIVED = "Thank you, your selfie has been received ✅."
FACE_CHECK_HOLD = "Thank you! Checking your selfie, this takes a few seconds…"
FACE_CHECK_PENDING = (
    "We couldn't finish the automatic photo check right now. Your selfie is saved, and the Ezina team will complete "
    "the check. You don't need to do anything."
)
SELFIE_TIPS = (
    "Tips for the new selfie: face the light, no cap or sunglasses, keep your face fully in the frame, and look "
    "the way you do on your ID if you can."
)
FACE_NEW_SELFIE = (
    "I couldn't see your face clearly in that selfie. Please take a new selfie now with your front camera, "
    "with your face clearly visible."
)
FACE_ID_UNCLEAR = (
    "The photo on your ID isn't clear enough for me. Please send a clearer photo of the front of your ID."
)
FACE_CHECK_GIVE_UP = "Thank you. The Ezina team will review your photos and contact you if anything more is needed."

# One specific tip for the retry message, chosen from the selfie quality warnings (first match in this order wins).
# The farmer is never told a score or a threshold.
_FACE_TIPS = (
    ("eyes_closed", "Keep your eyes open and look at the camera."),
    ("sunglasses", "Please take off your sunglasses."),
    ("selfie_dark", "Face the light so your face is not in the shadow."),
    ("selfie_blurry", "Hold the phone steady so the photo is sharp."),
    ("multiple_faces_selfie", "Make sure only your face is in the photo."),
)


def face_tip(warnings: list[str] | None) -> str | None:
    have = set(warnings or [])
    return next((tip for code, tip in _FACE_TIPS if code in have), None)


def face_mismatch_reply(tip: str | None = None) -> Reply:
    """The selfie does not seem to match the photo on the ID. No score, no accusation; two buttons."""
    extra = f"\n\n{tip}" if tip else ""
    return Reply(
        body=f"Your selfie doesn't seem to match the photo on your ID. Please choose an option:\n\n{SELFIE_TIPS}{extra}",
        buttons=[Button(BTN_SELFIE_NEW, "Take a new selfie"), Button(BTN_ID_REUPLOAD, "Upload another ID")],
    )


def selfie_prompt(draft: Draft) -> Reply:
    if draft.face_choice_pending:
        return face_mismatch_reply()
    challenge = f" and {identity_flow.challenge_text(draft.selfie_challenge)}" if draft.selfie_challenge else ""
    return ask(
        "Please send a *new selfie*: tap 📎 (Attach) → Camera and take it now with your front camera"
        f"{challenge}. Show your face clearly (no sunglasses or cap). It is kept private and used only for "
        "verification. This step is optional: you can tap Skip.",
        skip=True,
    )


ID_NUMBER_REFUSED = "For your safety please don't type ID numbers. I only need a photo of your ID."
REG_NUMBER_REDACTED = (
    "For safety, numbers with 8 or more digits are removed from messages. If your registration number is that long, "
    "please tap Skip: the Ezina team will read it from the certificate."
)
SELFIE_NOT_FILE = "For the selfie I need a live photo from your front camera, not a file."
ID_DEFERRED = "No problem, you can skip this."
ID_NEEDS_HELP = "Thank you. That is okay, someone from the Ezina team will help you with this step."
SELFIE_NEW_CHALLENGE = "That took a little long, so here is a new challenge."


# ------------------------------------------------------------------ farmer review
def _identity_line(status: IdentityStatus) -> str:
    return {
        IdentityStatus.RECEIVED: "received ✅",
        IdentityStatus.DEFERRED: "skipped",
        IdentityStatus.NEEDS_HELP: "the Ezina team will help",
        IdentityStatus.NOT_PROVIDED: "not sent",
    }[status]


def farmer_summary_lines(d: Draft) -> list[str]:
    ftype = farmer_flow.option_label(farmer_flow.type_options(d), d.farmer_type)
    if d.farmer_type == "other" and d.farmer_type_other:
        ftype = f"Other ({d.farmer_type_other})"
    lines = [
        f"*Name:* {d.full_name}",
        f"*Farmer type:* {ftype}",
        f"*Address:* {address_label(d)}",
    ]
    if farmer_flow.is_org(d):
        lines += [
            f"*Organization:* {d.org_name}",
            f"*Legal structure:* {farmer_flow.option_label(farmer_flow.legal_options(d), d.legal_structure)}",
            f"*Registration number:* {d.registration_number or 'not given'}",
            f"*Members:* {d.member_count}",
            f"*Your role:* {d.applicant_role}",
            f"*Certificate:* {'received ✅' if d.org_certificate_media else 'not sent'}",
        ]
    lines += [
        f"*ID document:* {_identity_line(identity_flow.id_status(d))}",
        f"*Selfie:* {_identity_line(identity_flow.selfie_status(d))}",
    ]
    return lines


def address_label(d: Draft) -> str:
    if d.address_text:
        return d.address_text + (" (location pin shared)" if d.address_lat is not None else "")
    return "location pin shared ✅" if d.address_lat is not None else "not given"


def farmer_review_reply(d: Draft) -> Reply:
    body = "\n".join(["Please check your details:", "", *farmer_summary_lines(d), "", "Is everything correct?"])
    return Reply(body, buttons=[Button(BTN_SUBMIT, "Submit"), Button(BTN_EDIT, "Edit"), Button(BTN_CANCEL, "Cancel")])


def edit_list_reply(groups: list[str], labels: dict[str, str]) -> Reply:
    rows = [ListRow(f"{EDIT_PREFIX}{g}", labels[g][:24]) for g in groups][:9]
    rows.append(ListRow(BTN_EDIT_DONE, "Back to summary"))
    return Reply("What would you like to change?", list_rows=rows, list_button_label="Fields")


FARMER_SUBMITTED = (
    "Thank you! Your farmer registration has been submitted ✅. The Ezina team will review it and message you "
    "here. Once it's approved, you can register your crops."
)
FARMER_RESUBMITTED = "Thank you! Your updated details have been sent to the Ezina team for review ✅."


def cancel_confirm_reply(what: str) -> Reply:
    text = {
        "farmer": "Cancel this registration? Your answers will be deleted.",
        "update": "Cancel this update? Your changes will not be saved.",
        "crop": "Cancel this crop registration? Your answers will be deleted.",
        "crop_edit": "Cancel these changes to the crop? Your changes will not be saved.",
    }[what]
    return Reply(text, buttons=[Button(BTN_CANCEL_YES, "Yes, cancel"), Button(BTN_CANCEL_NO, "No, go back")])


FARMER_CANCELLED = "Your registration has been cancelled and your answers deleted. You can start again any time by sending *Hi*."
MENU_NOT_YET = "The menu is available once your registration has been approved."
UPDATE_CANCELLED = "Okay, your changes were not saved."
CROP_CANCELLED = "Okay, this crop was not registered."
CROP_EDIT_CANCELLED = "Okay, your changes were not saved."


def resume_reply() -> Reply:
    return Reply(
        "Welcome back! Your registration isn't finished yet. Would you like to continue where you left off, or start over?",
        buttons=[Button(BTN_RESUME_CONTINUE, "Continue"), Button(BTN_RESUME_RESTART, "Start over")],
    )


FIRST_QUESTION = "This is the first question."
NOT_UNDERSTOOD = "Sorry, I didn't understand that."
CHOOSE_OPTION = "Please choose one of the options below."
CANT_SKIP = "This question can't be skipped."
WRONG_TYPE = "Sorry, I can't use that here."


# ------------------------------------------------------------------ status replies
UNDER_REVIEW = (
    "Thank you! Your farmer registration is under review by the Ezina team. We'll message you here as soon as it's "
    "done. You can register your crops once it's approved."
)


def needs_info_reply(note: str | None, groups: list[str]) -> Reply:
    what = ", ".join(farmer_flow.GROUP_LABELS.get(g, g) for g in groups) or "your details"
    note_line = f"\n\n_{note}_" if note else ""
    return Reply(
        f"The Ezina team needs a little more information about your registration.{note_line}\n\n"
        f"Please update: *{what}*.",
        buttons=[Button(BTN_FARMER_UPDATE, "Update details")],
    )


def rejected_reply(reason: str | None) -> Reply:
    why = f"\n\nReason: _{reason}_" if reason else ""
    return Reply(
        f"Sorry, your farmer registration was not approved.{why}\n\nYou can check your details, change them and apply again.",
        buttons=[Button(BTN_REAPPLY, "Re-apply")],
    )


# ------------------------------------------------------------------ main menu
def menu_reply(prefix: str | None = None, *, another: bool = False) -> Reply:
    body = "What would you like to do?"
    if prefix:
        body = f"{prefix}\n\n{body}"
    register = "Register another" if another else "Register a crop"
    return Reply(body, buttons=[Button(BTN_MENU_REGISTER_CROP, register), Button(BTN_MENU_MY_CROPS, "My crops"),
                                Button(BTN_MENU_HELP, "Help")])


HELP = (
    "Here's how Ezina works:\n"
    "• *Register a crop*: tell us about a crop you grow (one registration per crop). Ezina reviews it before buyers "
    "can see it.\n"
    "• *My crops*: see your crops and their status, edit or delete one.\n"
    "• While answering, you can type *back* to change the previous answer or *cancel* to stop.\n"
    "• Type *stop* to stop receiving messages."
)
CROPS_BLOCKED = "You can register crops once your farmer registration has been approved by the Ezina team."
CROP_LOCKED = "This crop is part of an active order, so it can't be changed here. Please contact Ezina for help."
CROP_NOT_FOUND = "I couldn't find that crop. Here are your crops:"
NO_CROPS = "You haven't registered any crops yet."


# ------------------------------------------------------------------ crop registration questions
def _crop_name(c: CropDraft) -> str:
    return crop_catalog.display_name(c.crop_id) if c.crop_id else "the crop"


def _month_rows(start: date, n: int) -> list[tuple[str, str, str | None]]:
    out = []
    for i in range(n):
        m = v.add_months(start, i)
        out.append((f"{MONTH_PREFIX}{m.isoformat()[:7]}", m.strftime("%B %Y"), None))
    return out


def crop_step_reply(step: Step, c: CropDraft, *, today: date) -> Reply:
    s, name = step, _crop_name(c)
    if s == Step.CROP_NAME:
        return ask("Which crop do you want to register? Please type its name, for example: _maize_, _beans_ or "
                   "_avocado_.")
    if s == Step.CROP_PICK:
        choices = [(f"{CROP_PREFIX}{cid}", crop_catalog.display_name(cid)[:20], None) for cid in c.crop_candidates]
        return Reply("Which crop do you mean? Tap one, or type the name again.",
                     buttons=[Button(i, t) for i, t, _ in choices[:3]])
    if s == Step.FARM_LOCATION:
        return ask(f"If you are at the {name} field now, please share its location: tap 📎 (Attach) → Location → "
                   "*Send your current location*. Or tap Skip.", skip=True)
    if s == Step.AREA_VALUE:
        return ask(f"How much land is planted with {name}? Please type a number, for example *2.5*.")
    if s == Step.AREA_UNIT:
        return ask(f"Is that {units.fmt_number(c.area_value)} acres or hectares?",
                   choices=_opt(crop_flow.AREA_OPTIONS))
    if s == Step.VARIETY:
        return ask(f"Which variety of {name} is it? Type the name, or tap *Don't know*.",
                   choices=[(BTN_VARIETY_UNKNOWN, "Don't know", None)], skip=True)
    if s == Step.PLANTING_MONTH:
        start = v.add_months(v.month_start(today), -6)
        return ask(f"In which month was the {name} planted (or will it be planted)? Choose a month, or type it, "
                   "for example *Mar 2026*.", choices=_month_rows(start, 8), list_label="Months")
    if s == Step.HARVEST_MONTH:
        start = max(c.planting_month or v.month_start(today), v.month_start(today))
        return ask(f"In which month do you expect to harvest the {name}? Choose a month, or type it, for example "
                   "*Aug 2027*.", choices=_month_rows(start, 8), list_label="Months")
    if s == Step.QTY_VALUE:
        return ask(f"How much {name} do you expect to harvest? Please type a number, for example *500*. You can add "
                   "the unit, for example *20 bags*.")
    if s == Step.QTY_UNIT:
        return ask(f"Is that {units.fmt_number(c.qty_value)} kg, bags or tonnes?",
                   choices=_opt(crop_flow.QTY_OPTIONS))
    if s == Step.KG_PER_BAG:
        p = countries.farmer_profile(c.country)
        quick = [(str(p.bag_kg_button), f"{p.bag_kg_button} kg", None)] if p.bag_kg_button else None
        return ask(f"How many kg does one bag hold? For example *{p.bag_kg_example}*."
                   + (" Tap the button, or type another number." if quick else ""),
                   choices=_opt(quick) if quick else None)
    if s == Step.SALE_QTY:
        unit = units.QTY_LABEL.get(c.qty_unit or "", "")
        return ask(f"How much of it will be available for sale, in {unit}? Please type a number (at most "
                   f"{units.fmt_number(c.qty_value)}), or *all*.")
    if s == Step.CROP_PHOTOS:
        n, need = len(c.photo_ids), crop_flow.PHOTOS_REQUIRED
        if n:  # some received: say so and ask only for the rest (never the full request again)
            more = need - n
            return ask(f"Photo {n} of {need} received 📷. Please send {more} more photo{'s' if more != 1 else ''} "
                       f"of the {name}.")
        return ask(f"Please send *{need} photos* of the {name} in the field: tap 📎 (Attach) → Camera or Gallery. "
                   "You can pick both at once.")
    return crop_review_reply(c)


def crop_summary_lines(c: CropDraft) -> list[str]:
    unit = units.QTY_LABEL.get(c.qty_unit or "", "")
    if c.variety_unknown:
        variety = "Don't know"
    elif c.variety_text:
        variety = c.variety_text
    else:
        variety = "not given"
    qty = f"{units.fmt_number(c.qty_value)} {unit}"
    if c.qty_unit == "bag" and c.kg_per_bag:
        qty += f" of {units.fmt_number(c.kg_per_bag)} kg"
    return [
        f"*Crop:* {_crop_name(c)}",
        f"*Farm location:* {'shared ✅' if c.has_location else 'not shared'}",
        f"*Area planted:* {units.fmt_number(c.area_value)} {units.AREA_LABEL.get(c.area_unit or '', '')}",
        f"*Variety:* {variety}",
        f"*Planting month:* {v.month_label(c.planting_month)}",
        f"*Expected harvest:* {v.month_label(c.harvest_month)}",
        f"*Expected quantity:* {qty}",
        f"*For sale:* {units.fmt_number(c.sale_value)} {unit}",
        f"*Photos:* {len(c.photo_ids)} received" if c.photo_ids else "*Photos:* kept",
    ]


def crop_review_reply(c: CropDraft) -> Reply:
    body = "\n".join(["Please check the crop details:", "", *crop_summary_lines(c), "", "Is everything correct?"])
    return Reply(body, buttons=[Button(BTN_SUBMIT, "Submit"), Button(BTN_EDIT, "Edit"), Button(BTN_CANCEL, "Cancel")])


def planting_warning_reply(month: date) -> Reply:
    return Reply(
        f"{month.strftime('%B %Y')} is more than 2 years ago. Is that right?",
        buttons=[Button(BTN_YES, "Yes, that's right"), Button(BTN_NO, "No, change it")],
    )


NO_CROP_MATCH = "Sorry, I couldn't find that crop in our list. Please check the spelling and type it again."


def crop_submitted(name: str) -> str:
    return f"Thank you! Your {name} registration has been submitted ✅. Ezina will review the crop and let you know."


def crop_edit_saved(name: str, back_to_review: bool) -> str:
    extra = " Ezina will review the crop again before buyers can see it." if back_to_review else ""
    return f"Your changes to {name} have been saved ✅.{extra}"


# ------------------------------------------------------------------ my crops
STATUS_LABEL = {
    "draft": "Draft",
    "pending_review": "Pending review",
    "needs_info": "Needs info",
    "approved": "Approved ✅",
    "rejected": "Not approved",
}


def crop_row_description(area_ha: float, harvest: date, status: str) -> str:
    return f"{units.fmt_number(round(area_ha, 2))} ha · Harvest {v.month_label(harvest)} · {STATUS_LABEL.get(status, status)}"


def crop_detail_body(crop, *, editable: bool) -> str:
    """Details of a stored crop registration (a CropRegistration row)."""
    c = CropDraft(
        crop_id=crop.crop_id, latitude=crop.latitude, longitude=crop.longitude, area_value=crop.area_value,
        area_unit=crop.area_unit, variety_text=crop.variety_other_text, variety_unknown=crop.variety_unknown,
        planting_month=crop.planting_month, harvest_month=crop.expected_harvest_month, qty_value=crop.expected_qty_value,
        qty_unit=crop.expected_qty_unit, kg_per_bag=crop.kg_per_bag, sale_value=crop.sale_qty_value,
    )
    lines = crop_summary_lines(c)[:-1]
    lines.append(f"*Status:* {STATUS_LABEL.get(crop.status, crop.status)}")
    if crop.status in ("needs_info", "rejected") and crop.review_note:
        lines.append(f"*Note from Ezina:* _{crop.review_note}_")
    if not editable:
        lines += ["", CROP_LOCKED]
    return "\n".join(lines)


def delete_confirm_reply(crop_id, name: str) -> Reply:
    return Reply(
        f"Are you sure you want to delete your {name} registration? Buyers will no longer see it.",
        buttons=[Button(f"{CROP_DELETE_YES_PREFIX}{crop_id}", "Yes, delete"), Button(BTN_CROP_DELETE_NO, "No")],
    )


def crop_deleted(name: str) -> str:
    return f"Your {name} registration has been deleted."


# ------------------------------------------------------------------ Ops decisions (notifications)
def farmer_decision_text(status: FarmerStatus, note: str | None, groups: list[str] | None = None) -> str:
    if status == FarmerStatus.APPROVED:
        return "Good news! Your Ezina farmer registration has been approved ✅. You can now register your crops."
    if status == FarmerStatus.REJECTED:
        return "Sorry, your Ezina farmer registration was not approved." + (f"\n\nReason: _{note}_" if note else "")
    what = ", ".join(farmer_flow.GROUP_LABELS.get(g, g) for g in groups or []) or "your details"
    return ("The Ezina team needs a little more information about your registration."
            + (f"\n\n_{note}_" if note else "") + f"\n\nPlease update: *{what}*.")


def crop_decision_text(status: str, crop_name: str, note: str | None, groups: list[str] | None = None) -> str:
    if status == "approved":
        return f"Good news! Your {crop_name} registration has been approved ✅."
    if status == "rejected":
        return f"Sorry, your {crop_name} registration was not approved." + (f"\n\nReason: _{note}_" if note else "")
    what = ", ".join(crop_flow.GROUP_LABELS.get(g, g) for g in groups or []) or "the details"
    return (f"The Ezina team needs a little more information about your {crop_name} registration."
            + (f"\n\n_{note}_" if note else "") + f"\n\nPlease update: *{what}*.")


# ------------------------------------------------------------------ misc
UNSUPPORTED_MEDIA = "Sorry, I can't read that kind of message. Please answer with text or the buttons."
OPTED_OUT = "You have been unsubscribed and won't receive more messages from Ezina. Send START any time to rejoin."
OPTED_IN = "Welcome back! You'll receive messages from Ezina again."
HANDOFF = "I'm passing you to a member of the Ezina team. They will contact you here soon."
RATE_LIMITED = "You are sending messages very quickly. Please wait a moment and try again."
GENERIC_ERROR = "Sorry, something went wrong on our side. Please send your message again in a moment."
FALLBACK_AI_DOWN = "Sorry, I didn't catch that."


# ================================================================== buyer matches (texts; sent by review_notifier)
def match_found_text(p: dict) -> str:
    lines = [f"Good news! A verified buyer is looking for {p.get('crop_variety') or p.get('crop')}.", ""]
    for label, key in (("Buyer", "buyer"), ("Type", "buyer_type"), ("Wants", "quantity"), ("Grade", "grade"),
                       ("Price", "price"), ("Delivery", "delivery"), ("How", "fulfilment"),
                       ("Buyer's area", "district"), ("Payment", "payment_terms"), ("Your crop", "your_crop")):
        v = p.get(key)
        if v and v != "-":
            lines.append(f"{label}: {v}")
    lines += ["", "Are you interested? Your phone number is shared with the buyer only if you both say yes."]
    return "\n".join(lines)


def match_connected_text(p: dict) -> str:
    company = p.get("company")
    who = f"{p.get('buyer_name')} ({company})" if company and company != "-" else p.get("buyer_name")
    lines = [f"You're connected! {who} wants to buy your {p.get('crop')}.", ""]
    if p.get("phone") and p["phone"] != "-":
        lines.append(f"Phone: {p['phone']}")
    if p.get("email") and p["email"] != "-":
        lines.append(f"Email: {p['email']}")
    lines += ["", "Please contact the buyer to agree the details."]
    return "\n".join(lines)


MATCH_INTERESTED = ("Thank you! We have told the buyer you are interested. When the buyer confirms, the Ezina team "
                    "will connect you.")
MATCH_BOTH_INTERESTED = "Great news: the buyer is interested too. The Ezina team will share contact details shortly."
MATCH_NOT_INTERESTED = "Thank you, we won't share your details with this buyer. We will tell you about other buyers."
MATCH_ALREADY_ANSWERED = "We already have your answer for this buyer. Thank you!"
MATCH_CLOSED = "Sorry, this buyer request is no longer available."
MATCH_TRY_LATER = "Sorry, we could not record your answer just now. Please tap the button again in a few minutes."
