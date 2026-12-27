"""Native text endpoints that share a single saved model."""
TEXT_ENDPOINTS = {"chat": "chat/completions", "responses": "responses", "completions": "completions"}


def native_text_apis(profile):
    capability = profile.get("capability")
    if capability not in TEXT_ENDPOINTS:
        return []
    controls = profile.get("query_controls") or {}
    declared = controls.get("native_text_apis")
    if not isinstance(declared,list):
        return [capability]
    return list(dict.fromkeys([capability,*[item for item in declared if isinstance(item,str) and item in TEXT_ENDPOINTS]]))


def for_requested_api(profile, capability):
    """Keep explicit upstream path overrides and old text translations."""
    if not profile or capability not in native_text_apis(profile) or profile.get("endpoint_path"):
        return profile
    return {**profile,"capability":capability}


def model_vision(row):
    modalities = row.get("input_modalities")
    architecture = row.get("architecture") or {}
    if modalities is None and isinstance(architecture,dict):
        modalities = architecture.get("input_modalities")
    if isinstance(modalities,str):
        modalities = modalities.lower().replace(","," ").split()
    if isinstance(modalities,list) and modalities:
        return "image" in modalities or "images" in modalities
    for key in ("vision","supports_vision","image_input"):
        if isinstance(row.get(key),bool):
            return row[key]
        declared = row.get("capabilities")
        if isinstance(declared,dict) and isinstance(declared.get(key),bool):
            return declared[key]
    if row.get("pipeline_tag") == "image-text-to-text" or row.get("type") == "image-text-to-text":
        return True
    if isinstance(row.get("capabilities"),list) and "vision" in row["capabilities"]:
        return True
    return None


def group_import(routes):
    """Combine native text selections and leave modality-specific routes intact."""
    bundles = {}
    grouped = []
    for route in routes:
        if not isinstance(route,dict):
            raise ValueError("Each route must describe a model capability.")
        cap = str(route.get("capability") or "").strip().lower()
        if cap not in TEXT_ENDPOINTS:
            grouped.append(route)
            continue
        group = (str(route.get("public_id") or "").strip().casefold(),str(route.get("provider_model") or "").strip())
        if group not in bundles:
            bundles[group] = {**route,"native_text_apis":[]}
            grouped.append(bundles[group])
        row = bundles[group]
        if cap not in row["native_text_apis"]:
            row["native_text_apis"].append(cap)
        if cap == "chat":
            row["capability"] = cap
    return grouped
