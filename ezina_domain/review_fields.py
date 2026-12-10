"""The field groups Ops can ask a farmer or a crop to update (request_info), with their labels.

Used by ezina-core (validates review decisions, shows the choices in the console) and ezina-connect (asks the farmer
again for exactly these groups; `farmer_flow.GROUPS` / `crop_flow.GROUPS` map each key to its conversation steps and
must have the same keys — a test checks it)."""

FARMER_FIELD_LABELS: dict[str, str] = {
    "name": "Name",
    "farmer_type": "Farmer type",
    "address": "Address",
    "organization": "Organization details",
    "id_document": "ID document",
    "selfie": "Selfie",
}

CROP_FIELD_LABELS: dict[str, str] = {
    "crop": "Crop",
    "location": "Farm location",
    "area": "Area planted",
    "variety": "Variety",
    "planting": "Planting month",
    "harvest": "Harvest month",
    "quantity": "Expected quantity",
    "sale": "Quantity for sale",
    "photos": "Photos",
}
