from enum import StrEnum


class FarmerStatus(StrEnum):
    """farmers.status: one status for the farmer registration and its Ops review."""
    IN_PROGRESS = "in_progress"
    PENDING_REVIEW = "pending_review"
    NEEDS_INFO = "needs_info"
    APPROVED = "approved"
    REJECTED = "rejected"


class CropStatus(StrEnum):
    """crop_registrations.status"""
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    NEEDS_INFO = "needs_info"
    APPROVED = "approved"
    REJECTED = "rejected"


class FarmerType(StrEnum):
    INDIVIDUAL = "individual"
    GROUP = "group"
    COOPERATIVE = "cooperative"  # Agricultural cooperative / FPO
    COMMERCIAL = "commercial"  # Commercial farm / agribusiness
    OTHER = "other"


class ReviewEntity(StrEnum):
    FARMER = "farmer"
    CROP = "crop"
    BUYING_REQUEST = "buying_request"  # reviewed in ezina-core (buyer buying requests)


class ReviewAction(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"
    REQUEST_INFO = "request_info"


class ChangeType(StrEnum):
    """crop_registration_history.change_type"""
    SUBMIT = "submit"
    EDIT = "edit"
    DELETE = "delete"


class MediaOwner(StrEnum):
    FARMER = "farmer"
    CROP = "crop"


class MediaPurpose(StrEnum):
    """media.purpose. ID documents and selfies are kept in identity_documents (private storage), not here."""
    CROP_PHOTO = "crop_photo"
    ORG_CERTIFICATE = "org_certificate"


class Flow(StrEnum):
    """conversation_sessions.current_flow"""
    FARMER_REGISTRATION = "farmer_registration"
    FARMER_UPDATE = "farmer_update"  # needs_info fields, or re-applying after a rejection
    CROP_REGISTRATION = "crop_registration"
    CROP_EDIT = "crop_edit"


class Step(StrEnum):
    """conversation_sessions.current_step"""
    # farmer registration
    CONSENT = "CONSENT"
    NAME = "NAME"
    FARMER_TYPE = "FARMER_TYPE"
    FARMER_TYPE_OTHER = "FARMER_TYPE_OTHER"
    ADDRESS = "ADDRESS"  # the farmer's address: typed text or a location pin (farmers.address_*)
    ORG_NAME = "ORG_NAME"
    LEGAL_STRUCTURE = "LEGAL_STRUCTURE"
    REG_NUMBER = "REG_NUMBER"
    MEMBER_COUNT = "MEMBER_COUNT"
    APPLICANT_ROLE = "APPLICANT_ROLE"
    ORG_CERTIFICATE = "ORG_CERTIFICATE"
    COLLECT_ID_DOCUMENT = "COLLECT_ID_DOCUMENT"
    COLLECT_SELFIE = "COLLECT_SELFIE"
    REVIEW = "REVIEW"
    # crop registration
    CROP_NAME = "CROP_NAME"
    CROP_PICK = "CROP_PICK"
    FARM_LOCATION = "FARM_LOCATION"
    AREA_VALUE = "AREA_VALUE"
    AREA_UNIT = "AREA_UNIT"
    VARIETY = "VARIETY"
    PLANTING_MONTH = "PLANTING_MONTH"
    HARVEST_MONTH = "HARVEST_MONTH"
    QTY_VALUE = "QTY_VALUE"
    QTY_UNIT = "QTY_UNIT"
    KG_PER_BAG = "KG_PER_BAG"
    SALE_QTY = "SALE_QTY"
    CROP_PHOTOS = "CROP_PHOTOS"
    CROP_REVIEW = "CROP_REVIEW"


class Intent(StrEnum):
    """What Claude reports for free text at the main menu (the only place Claude is used)."""
    GREETING = "GREETING"
    REGISTER_CROP = "REGISTER_CROP"
    VIEW_CROPS = "VIEW_CROPS"
    CHECK_STATUS = "CHECK_STATUS"
    REQUEST_HUMAN_SUPPORT = "REQUEST_HUMAN_SUPPORT"
    OPT_OUT = "OPT_OUT"
    GENERAL_QUESTION = "GENERAL_QUESTION"
    UNKNOWN = "UNKNOWN"


class IdentityStatus(StrEnum):
    """farmers.id_document_status / farmers.selfie_status"""
    NOT_PROVIDED = "NOT_PROVIDED"
    RECEIVED = "RECEIVED"
    NEEDS_HELP = "NEEDS_HELP"  # too many failed attempts, or no usable ID: operations follow-up
    DEFERRED = "DEFERRED"  # farmer skipped the step


class IdentityKind(StrEnum):
    ID_FRONT = "ID_FRONT"
    ID_BACK = "ID_BACK"
    SELFIE = "SELFIE"


class IdentityDocStatus(StrEnum):
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"


class NameCheckStatus(StrEnum):
    """identity_documents.name_check_status: advisory input for the operations team, never a verification."""
    PENDING = "PENDING"
    MATCHED = "MATCHED"
    PARTIAL = "PARTIAL"
    MISMATCH = "MISMATCH"
    NOT_FOUND = "NOT_FOUND"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class FaceCheckStatus(StrEnum):
    """identity_documents.face_check_status (SELFIE rows): advisory input for the operations team, never a verification."""
    PENDING_ID = "PENDING_ID"  # no accepted ID front yet: runs when one is accepted
    MATCHED = "MATCHED"
    MISMATCH = "MISMATCH"
    NO_FACE_ID = "NO_FACE_ID"
    NO_FACE_SELFIE = "NO_FACE_SELFIE"
    LIVENESS_FAILED = "LIVENESS_FAILED"
    ERROR = "ERROR"
    SKIPPED = "SKIPPED"


class Direction(StrEnum):
    INBOUND = "INBOUND"
    OUTBOUND = "OUTBOUND"


class ProcessingStatus(StrEnum):
    RECEIVED = "received"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class DeliveryStatus(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"
