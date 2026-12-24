from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import math

import yaml


class ConfigError(ValueError):
    pass


_MISSING = object()


@dataclass
class Region:
    len: float
    kind: str
    colors: list[int] = field(default_factory=list)
    cloud: list[int] | None = None
    sky: list[int] | None = None
    density: float | None = None
    ridges: int | None = None
    snow: bool = False
    coverage_alpha: bool = False
    river_width: float = 0.06
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Layer:
    name: str
    kind: str
    width: int
    height: int
    format: str
    palette_bank: int
    regions: list[Region]
    quantize: dict[str, Any] = field(default_factory=dict)
    speed: float = 1.0
    x_offset: int = 0
    master_scale: int = 1
    alpha: int | None = None
    overlay: bool = False
    prompts: dict[str, str] = field(default_factory=dict)
    projection: str = "topdown"
    sd: bool = True


@dataclass
class Stage:
    name: str
    title: str
    seed: int
    style: str
    negative: str
    palette: list[str]
    layers: list[Layer]
    reserved_banks: list[int] | None = None


def _require_mapping(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a mapping")
    return value


def _require_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where} must be an integer")
    return value


def load_stage(path: str | Path) -> Stage:
    path = Path(path)
    try:
        with path.open("r", encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"{path}: cannot read: {exc}") from exc

    data = _require_mapping(raw, str(path))
    required = ("name", "title", "seed", "style", "negative", "palette", "layers")
    missing = [key for key in required if key not in data]
    if missing:
        raise ConfigError(f"{path}: missing required field(s): {', '.join(missing)}")

    if not isinstance(data["name"], str) or not data["name"]:
        raise ConfigError("name must be a non-empty string")
    if not isinstance(data["title"], str) or not data["title"]:
        raise ConfigError("title must be a non-empty string")
    seed = _require_int(data["seed"], "seed")
    if not isinstance(data["style"], str):
        raise ConfigError("style must be a string")
    if not isinstance(data["negative"], str):
        raise ConfigError("negative must be a string")
    if not isinstance(data["palette"], list) or not all(isinstance(v, str) for v in data["palette"]):
        raise ConfigError("palette must be a list of strings")

    raw_layers = data["layers"]
    if not isinstance(raw_layers, list):
        raise ConfigError("layers must be a list")
    if len(raw_layers) > 4:
        raise ConfigError(f"max 4 layers, found {len(raw_layers)}")

    layers: list[Layer] = []
    names: set[str] = set()
    for i, raw_layer in enumerate(raw_layers):
        where = f"layers[{i}]"
        item = _require_mapping(raw_layer, where)
        name = item.get("name")
        if not isinstance(name, str) or not name:
            raise ConfigError(f"{where}.name must be a non-empty string")
        if name in names:
            raise ConfigError(f"duplicate layer name: {name}")
        names.add(name)

        kind = item.get("kind")
        if kind not in ("scroll", "loop"):
            raise ConfigError(f"{where}.kind must be scroll or loop")
        format = item.get("format")
        if format not in ("indexed8", "rgba32"):
            raise ConfigError(f"{where}.format must be indexed8 or rgba32")

        width = _require_int(item.get("width"), f"{where}.width")
        height = _require_int(item.get("height"), f"{where}.height")
        if kind == "scroll":
            if width < 1 or width > 4096:
                raise ConfigError(f"{where}.width must be between 1 and 4096 for scroll")
            if height < 1 or height > 65535:
                raise ConfigError(f"{where}.height must be between 1 and 65535 for scroll")
        else:
            if width < 1:
                raise ConfigError(f"{where}.width must be set for loop")
            if height not in (540, 1080):
                raise ConfigError(f"{where}.height must be 540 or 1080 for loop")

        palette_bank = _require_int(item.get("palette_bank", 0), f"{where}.palette_bank")
        if not 0 <= palette_bank <= 15:
            raise ConfigError(f"{where}.palette_bank must be between 0 and 15")

        raw_regions = item.get("regions")
        if not isinstance(raw_regions, list) or not raw_regions:
            raise ConfigError(f"{where}.regions must be a non-empty list")
        regions: list[Region] = []
        region_len_total = 0.0
        allowed_region_kinds = {"clouds", "mountains", "valley", "city"}
        known_region_keys = {
            "len", "kind", "colors", "cloud", "sky", "density", "ridges",
            "snow", "coverage_alpha", "river_width"
        }
        for j, raw_region in enumerate(raw_regions):
            rwhere = f"{where}.regions[{j}]"
            region = _require_mapping(raw_region, rwhere)
            if "len" not in region or "kind" not in region:
                raise ConfigError(f"{rwhere} requires len and kind")
            region_len = region["len"]
            if isinstance(region_len, bool) or not isinstance(region_len, (int, float)):
                raise ConfigError(f"{rwhere}.len must be a number")
            region_len = float(region_len)
            if not math.isfinite(region_len) or region_len <= 0:
                raise ConfigError(f"{rwhere}.len must be positive")
            region_len_total += region_len

            region_kind = region["kind"]
            if region_kind not in allowed_region_kinds:
                raise ConfigError(
                    f"{rwhere}.kind must be one of {', '.join(sorted(allowed_region_kinds))}"
                )
            colors = region.get("colors", [])
            if not isinstance(colors, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in colors):
                raise ConfigError(f"{rwhere}.colors must be a list of integers")
            cloud = region.get("cloud", None)
            if cloud is not None and (
                not isinstance(cloud, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in cloud)
            ):
                raise ConfigError(f"{rwhere}.cloud must be a list of integers")
            sky = region.get("sky", None)
            if sky is not None and (
                not isinstance(sky, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in sky)
            ):
                raise ConfigError(f"{rwhere}.sky must be a list of integers")

            density = region.get("density")
            if density is not None and (
                isinstance(density, bool) or not isinstance(density, (int, float))
            ):
                raise ConfigError(f"{rwhere}.density must be a number")
            ridges = region.get("ridges")
            if ridges is not None:
                ridges = _require_int(ridges, f"{rwhere}.ridges")
            snow = region.get("snow", False)
            if not isinstance(snow, bool):
                raise ConfigError(f"{rwhere}.snow must be a boolean")
            coverage_alpha = region.get("coverage_alpha", False)
            if not isinstance(coverage_alpha, bool):
                raise ConfigError(f"{rwhere}.coverage_alpha must be a boolean")
            river_width = region.get("river_width", 0.06)
            if isinstance(river_width, bool) or not isinstance(river_width, (int, float)):
                raise ConfigError(f"{rwhere}.river_width must be a number")
            river_width = float(river_width)
            if not math.isfinite(river_width) or not 0.0 < river_width <= 1.0:
                raise ConfigError(f"{rwhere}.river_width must be in (0, 1]")

            regions.append(Region(
                len=region_len,
                kind=region_kind,
                colors=[int(v) for v in colors],
                cloud=[int(v) for v in cloud] if cloud is not None else None,
                sky=[int(v) for v in sky] if sky is not None else None,
                density=float(density) if density is not None else None,
                ridges=ridges,
                snow=snow,
                coverage_alpha=coverage_alpha,
                river_width=river_width,
                extra={k: v for k, v in region.items() if k not in known_region_keys},
            ))

        if not math.isclose(region_len_total, 1.0, rel_tol=0.0, abs_tol=1e-6):
            raise ConfigError(
                f"{where}.regions len values sum to {region_len_total:.6g}, expected 1.0"
            )

        quantize = item.get("quantize", {})
        quantize = _require_mapping(quantize, f"{where}.quantize")
        speed = item.get("speed", 1.0)
        if isinstance(speed, bool) or not isinstance(speed, (int, float)):
            raise ConfigError(f"{where}.speed must be a number")
        x_offset_raw = item.get("x_offset", _MISSING)
        if x_offset_raw is _MISSING:
            if kind == "scroll":
                x_offset = (width - 960) // 2
            else:
                x_offset = 0
        else:
            x_offset = _require_int(x_offset_raw, f"{where}.x_offset")
        master_scale = _require_int(item.get("master_scale", 1), f"{where}.master_scale")
        if master_scale < 1:
            raise ConfigError(f"{where}.master_scale must be at least 1")
        alpha = item.get("alpha")
        if alpha is not None:
            alpha = _require_int(alpha, f"{where}.alpha")
            if not 0 <= alpha <= 255:
                raise ConfigError(f"{where}.alpha must be between 0 and 255")
        overlay = item.get("overlay", False)
        if not isinstance(overlay, bool):
            raise ConfigError(f"{where}.overlay must be a boolean")
        prompts = item.get("prompts", {})
        prompts = _require_mapping(prompts, f"{where}.prompts")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in prompts.items()):
            raise ConfigError(f"{where}.prompts keys and values must be strings")

        projection = item.get("projection", "topdown")
        if not isinstance(projection, str) or projection not in ("topdown", "oblique"):
            raise ConfigError(f"{where}.projection must be 'topdown' or 'oblique'")
        sd = item.get("sd", True)
        if not isinstance(sd, bool):
            raise ConfigError(f"{where}.sd must be a boolean")

        layers.append(Layer(
            name=name,
            kind=kind,
            width=width,
            height=height,
            format=format,
            palette_bank=palette_bank,
            regions=regions,
            quantize=dict(quantize),
            speed=float(speed),
            x_offset=x_offset,
            master_scale=master_scale,
            alpha=alpha,
            overlay=overlay,
            prompts=dict(prompts),
            projection=projection,
            sd=sd,
        ))

    reserved_raw = data.get("reserved_banks")
    reserved_banks: list[int] | None = None
    if reserved_raw is not None:
        if not isinstance(reserved_raw, list) or not all(
            isinstance(v, int) and not isinstance(v, bool) for v in reserved_raw
        ):
            raise ConfigError("reserved_banks must be a list of integers")
        if any(not 0 <= v <= 15 for v in reserved_raw):
            raise ConfigError("reserved_banks entries must be between 0 and 15")
        reserved_banks = [int(v) for v in reserved_raw]

    return Stage(
        name=data["name"],
        title=data["title"],
        seed=seed,
        style=data["style"],
        negative=data["negative"],
        palette=data["palette"],
        layers=layers,
        reserved_banks=reserved_banks,
    )
