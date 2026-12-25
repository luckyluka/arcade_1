import numpy as np


def _hash(seed: int, x: int, y: int) -> np.uint32:
    h = np.uint32(seed & 0xFFFFFFFF)
    h ^= np.uint32((x * 374761393) & 0xFFFFFFFF)
    h ^= np.uint32((y * 668265263) & 0xFFFFFFFF)
    h = np.bitwise_xor(h, np.right_shift(h, np.uint32(13)))
    h = np.multiply(h, np.uint32(1274126177), dtype=np.uint32)
    h = np.bitwise_xor(h, np.right_shift(h, np.uint32(16)))
    return h


def lattice(seed: int, width: int, height: int, scale: float,
            periodic_y: bool = False, period_y: int | None = None) -> np.ndarray:
    if scale <= 0:
        raise ValueError("noise scale must be positive")
    if periodic_y:
        per = period_y if period_y else height
        gy = max(2, int(round(per / scale)))
        effective_y_scale = per / gy
    else:
        gy = int(np.ceil(height / scale)) + 2
        effective_y_scale = scale
    gx = int(np.ceil(width / scale)) + 2
    values = np.empty((gy, gx), dtype=np.float32)
    for y in range(gy):
        for x in range(gx):
            h = int(_hash(seed, x, y))
            values[y, x] = ((h & 0xFFFF) / 65535.0) * 2.0 - 1.0

    yy, xx = np.mgrid[0:height, 0:width]
    fx = xx / scale
    fy = yy / effective_y_scale
    x0 = np.floor(fx).astype(np.int32)
    y0 = np.floor(fy).astype(np.int32)
    tx = fx - x0
    ty = fy - y0
    tx = tx * tx * (3.0 - 2.0 * tx)
    ty = ty * ty * (3.0 - 2.0 * ty)

    def sample(dx: int, dy: int) -> np.ndarray:
        sx = (x0 + dx) % gx
        sy = y0 + dy
        if periodic_y:
            sy = sy % gy
        else:
            sy = np.clip(sy, 0, gy - 1)
        return values[sy, sx]

    a = sample(0, 0)
    b = sample(1, 0)
    c = sample(0, 1)
    d = sample(1, 1)
    top = a + (b - a) * tx
    bottom = c + (d - c) * tx
    return top + (bottom - top) * ty


def fbm(seed: int, shape: tuple[int, int], octaves: int = 5,
        persistence: float = 0.5, scale: float = 64.0,
        periodic_y: bool = False, period_y: int | None = None) -> np.ndarray:
    height, width = shape
    result = np.zeros((height, width), dtype=np.float32)
    amplitude = 1.0
    total = 0.0
    for octave in range(octaves):
        result += lattice(
            seed + octave * 1009,
            width,
            height,
            scale / (2.0 ** octave),
            periodic_y=periodic_y,
            period_y=period_y,
        ) * amplitude
        total += amplitude
        amplitude *= persistence
    result /= total
    return np.clip((result + 1.0) * 0.5, 0.0, 1.0)


def ridged(seed: int, shape: tuple[int, int], octaves: int = 5,
           persistence: float = 0.5, scale: float = 64.0,
           periodic_y: bool = False) -> np.ndarray:
    raw = fbm(seed, shape, octaves, persistence, scale, periodic_y)
    ridges = 1.0 - np.abs(raw * 2.0 - 1.0)
    return np.clip(ridges * ridges, 0.0, 1.0)
