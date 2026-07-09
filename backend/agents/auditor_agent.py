def validate_output(output):
    if not isinstance(output, dict):
        return False, "Output must be a JSON object"

    required = ["track_id", "status", "style", "audio_url", "cost", "monetized"]

    for key in required:
        if key not in output:
            return False, f"Missing {key}"

    if output["status"] != "completed":
        return False, "Status must be completed"

    for key in ["track_id", "style", "audio_url"]:
        if not isinstance(output[key], str) or not output[key].strip():
            return False, f"{key} must be a non-empty string"

    cost = output["cost"]
    # bool is a subclass of int in Python, so reject it before numeric validation.
    if isinstance(cost, bool):
        return False, "cost must be a non-negative number"

    if not isinstance(cost, (int, float)) or cost < 0:
        return False, "cost must be a non-negative number"

    if not isinstance(output["monetized"], bool):
        return False, "monetized must be a boolean"

    return True, None
