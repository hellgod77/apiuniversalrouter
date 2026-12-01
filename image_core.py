"""Locked provider-independent image geometry for the Tank image router.

PIL supplies source orientation only. A client-supplied width/height rectangle
is an absolute output boundary; aspect fitting must never grow beyond either
edge or the client's longest edge.
"""

from __future__ import annotations

import math
import re
from typing import Optional, Tuple


CORE_GEOMETRY_VERSION = "v1.6-ratio-edge-cap"
CLIENT_EDGE_HEADROOM_NUMERATOR = 15
CLIENT_EDGE_HEADROOM_DENOMINATOR = 16

STANDARD_ASPECT_RATIOS = (
    "1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3",
    "5:4", "4:5", "21:9", "9:21", "16:10", "10:16", "2:1", "1:2",
)


def _ratio_pair(value: object) -> Optional[Tuple[int, int]]:
    match = re.fullmatch(r"\s*(\d+)\s*:\s*(\d+)\s*", str(value or ""))
    if not match:
        return None
    width = int(match.group(1))
    height = int(match.group(2))
    if width <= 0 or height <= 0:
        return None
    common = math.gcd(width, height)
    return width // common, height // common


def _ratio_float(value: object) -> Optional[float]:
    pair = _ratio_pair(value)
    if not pair:
        return None
    return float(pair[0]) / float(pair[1])


def nearest_standard_aspect_ratio(width: float, height: float) -> str:
    ratio = float(width) / max(1.0, float(height))
    return min(
        STANDARD_ASPECT_RATIOS,
        key=lambda candidate: abs(ratio - (_ratio_float(candidate) or 1.0))
        / max(_ratio_float(candidate) or 1.0, 0.0001),
    )


def target_aspect_code_from_source(width: float, height: float) -> str:
    """Classify source aspect without using source pixels as output size."""
    return nearest_standard_aspect_ratio(width, height)


def effective_long_edge_limit(
    client_width: float,
    client_height: float,
    aspect_ratio: Optional[str] = None,
    *,
    hard_edge_lock: bool = False,
) -> float:
    # Reserve one sixteenth of the client edge as model/provider headroom while
    # maintaining exact common aspect ratios (16384 square, 9:16 -> 8640x15360).
    client_edge = max(float(client_width), float(client_height))
    return max(1.0, math.floor(
        client_edge * CLIENT_EDGE_HEADROOM_NUMERATOR / CLIENT_EDGE_HEADROOM_DENOMINATOR
    ))


def fit_exact_ratio_to_limits(
    area: float,
    aspect_ratio: str,
    long_edge_limit: Optional[float] = None,
    max_width: Optional[float] = None,
    max_height: Optional[float] = None,
) -> Tuple[int, int]:
    pair = _ratio_pair(aspect_ratio) or (1, 1)
    aspect_width, aspect_height = pair
    scale = max(
        1,
        int(math.floor(math.sqrt(float(area) / float(aspect_width * aspect_height)))),
    )
    if long_edge_limit:
        scale = min(
            scale,
            max(1, int(math.floor(float(long_edge_limit) / float(max(pair))))),
        )
    if max_width:
        scale = min(
            scale,
            max(1, int(math.floor(float(max_width) / float(aspect_width)))),
        )
    if max_height:
        scale = min(
            scale,
            max(1, int(math.floor(float(max_height) / float(aspect_height)))),
        )
    while scale > 1:
        final_width = aspect_width * scale
        final_height = aspect_height * scale
        if (
            final_width * final_height <= area
            and (not long_edge_limit or max(final_width, final_height) <= long_edge_limit)
            and (not max_width or final_width <= max_width)
            and (not max_height or final_height <= max_height)
            and final_width % 2 == 0
            and final_height % 2 == 0
        ):
            return int(final_width), int(final_height)
        scale -= 1
    return max(1, aspect_width * scale), max(1, aspect_height * scale)


def fit_ratio_to_area(area: float, aspect_ratio: str) -> Tuple[int, int]:
    return fit_exact_ratio_to_limits(area, aspect_ratio)


def fit_float_ratio_to_area(area: float, ratio_value: float) -> Tuple[int, int]:
    ratio_value = max(0.0001, float(ratio_value))
    final_height = math.sqrt(float(area) / ratio_value)
    final_width = final_height * ratio_value
    width = max(1, int(round(final_width)))
    height = max(1, int(round(final_height)))
    while width * height > area and width > 1 and height > 1:
        scale = math.sqrt(float(area) / float(width * height)) * 0.999999
        width = max(1, int(math.floor(float(width) * scale)))
        height = max(1, int(math.floor(float(height) * scale)))
    return width, height


def fit_ratio_to_client_max(
    area: float,
    aspect_ratio: str,
    ratio_value: float,
    client_width: float,
    client_height: float,
    exact_ratio_pair: bool,
    *,
    hard_edge_lock: bool = True,
) -> Tuple[int, int]:
    if hard_edge_lock:
        return fit_exact_ratio_to_limits(
            area,
            aspect_ratio,
            long_edge_limit=effective_long_edge_limit(client_width, client_height),
            max_width=float(client_width),
            max_height=float(client_height),
        )
    # edge_lock=0 opts into the legacy pixel-area-budget behavior.
    # Reserve 1/16 linear headroom in that compatibility mode.
    budget_area = float(area) * (
        CLIENT_EDGE_HEADROOM_NUMERATOR / CLIENT_EDGE_HEADROOM_DENOMINATOR
    ) ** 2
    if exact_ratio_pair:
        return fit_exact_ratio_to_limits(budget_area, aspect_ratio)
    return fit_float_ratio_to_area(budget_area, ratio_value)


def mp_override_pixel_budget(value: object) -> float:
    # Share the documented 1K/2K/4K shorthand parser with sizeset controls.
    edge = float(size_tier_edge(value))
    return edge * edge


def size_tier_edge(value: object) -> int:
    """Convert 1/1K/2/2K/4/4K-style provider tiers to square-budget edges."""
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid image size tiers")
    if isinstance(value, (int, float)):
        tier = float(value)
    else:
        text = str(value or "").strip().lower().replace(" ", "")
        match = re.fullmatch(r"(\d+(?:\.\d+)?)k?", text)
        if not match:
            raise ValueError(
                "sizeset value must contain a numeric tier such as 1, 1K, 2K, or 4K"
            )
        tier = float(match.group(1))
    if tier <= 0:
        raise ValueError("sizeset tier must be greater than zero")
    return max(1, int(round(tier * 1024.0)))


def validate_locked_geometry_contract() -> None:
    aspect_cases = (
        ((1536, 2048), "3:4"),
        ((1080, 1533), "2:3"),
        ((2048, 1536), "4:3"),
        ((1008, 1792), "9:16"),
        ((2048, 2048), "1:1"),
    )
    for dimensions, expected in aspect_cases:
        actual = target_aspect_code_from_source(*dimensions)
        if actual != expected:
            raise RuntimeError(
                f"Locked image aspect failed: source={dimensions} expected={expected} actual={actual}"
            )

    for edge, expected in (
        (1024, (540, 960)),
        (4096, (2160, 3840)),
        (8192, (4320, 7680)),
        (16384, (8640, 15360)),
    ):
        actual = fit_ratio_to_client_max(
            float(edge * edge),
            "9:16",
            9.0 / 16.0,
            edge,
            edge,
            True,
            hard_edge_lock=True,
        )
        if actual != expected:
            raise RuntimeError(
                f"Locked image canvas failed: client={edge}x{edge} expected={expected} actual={actual}"
            )

    for aspect_ratio, expected in (
        ("3:4", (2880, 3840)),
        ("2:3", (2560, 3840)),
        ("16:9", (3840, 2160)),
        ("9:16", (2160, 3840)),
    ):
        actual = fit_ratio_to_client_max(
            float(4096 * 4096),
            aspect_ratio,
            _ratio_float(aspect_ratio) or 1.0,
            4096,
            4096,
            True,
        )
        if actual != expected:
            raise RuntimeError(
                f"Locked standard canvas failed: aspect={aspect_ratio} expected={expected} actual={actual}"
            )

    locked = fit_ratio_to_client_max(
        float(4096 * 4096),
        "9:16",
        9.0 / 16.0,
        4096,
        4096,
        True,
        hard_edge_lock=True,
    )
    if locked != (2160, 3840):
        raise RuntimeError(
            f"Locked hard-edge canvas failed: expected=(2160, 3840) actual={locked}"
        )


validate_locked_geometry_contract()
