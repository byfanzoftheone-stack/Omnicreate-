def process_input(payload):
    style = payload.get("style", "")

    if not isinstance(style, str):
        return None, "Style must be a string"

    style = style.strip()

    if not style:
        return None, "Style is required"

    return {"style": style}, None
