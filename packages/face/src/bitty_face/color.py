RGB = tuple[int, int, int]


def mix(a: RGB, b: RGB, t: float) -> RGB:
    """The color a share `t` (clamped to 0 to 1) of the way from `a` to `b`."""
    t = min(max(t, 0.0), 1.0)
    return tuple(round(ca + (cb - ca) * t) for ca, cb in zip(a, b))
