"""Validated, persisted desktop query policy."""

DEFAULTS = {
    "limit_rows": True,
    "rows": 1000,
    "limit_disk": True,
    "disk_mib": 512,
    "ram_enabled": False,
    "ram_percent": 80,
    "timeout": 30,
    "disk_timeout": 600,
    "max_transitions": 500,
}


def validate_settings(values):
    if not isinstance(values, dict):
        raise ValueError("La configuracion de consultas debe ser un objeto.")
    result = {key: values.get(key, default) for key, default in DEFAULTS.items()}
    for key in ("limit_rows", "limit_disk", "ram_enabled"):
        if type(result[key]) is not bool:
            raise ValueError(f"Configuracion no valida: {key} debe ser booleano.")
    for key, low, high in (
        ("rows", 1, 2_000_000_000), ("disk_mib", 16, 1_048_576),
        ("ram_percent", 10, 95), ("timeout", 1, 86400), ("disk_timeout", 30, 86400),
        ("max_transitions", 10, 2000),
    ):
        if type(result[key]) is not int or not low <= result[key] <= high:
            raise ValueError(f"Configuracion no valida: {key} requiere {low}-{high}.")
    return result
