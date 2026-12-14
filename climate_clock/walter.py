"""Walter-Lieth 气候图约定：坐标换算与干湿季指标。"""

from .models import ClimateNormals, WalterMetrics

# 100mm 以内 1℃ 对应 2mm；超过 100mm 后压缩为 1℃ 对应 10mm
WET_LIMIT_MM = 100.0
DRY_THRESHOLD_FACTOR = 2.0


def precip_to_tcoord(precip):
    """把降水量换算到温度轴坐标，用于 1℃:2mm 的耦合刻度。"""
    if precip is None:
        return None
    if precip <= WET_LIMIT_MM:
        return precip / 2.0
    return WET_LIMIT_MM / 2.0 + (precip - WET_LIMIT_MM) / 10.0


def tcoord_to_precip(tcoord):
    """温度轴坐标反算降水刻度，用于右侧坐标轴标签。"""
    if tcoord <= WET_LIMIT_MM / 2.0:
        return tcoord * 2.0
    return WET_LIMIT_MM + (tcoord - WET_LIMIT_MM / 2.0) * 10.0


def metrics(normals: ClimateNormals) -> WalterMetrics:
    """按 Gaussen 准则 P < 2T 划分干旱月/湿润月，并标记霜期。"""
    dry, wet, frost = [], [], []
    for month in normals.months:
        if month.tmean is None or month.precip is None:
            continue
        if month.precip < DRY_THRESHOLD_FACTOR * month.tmean:
            dry.append(month.month)
        else:
            wet.append(month.month)
        if month.tmean < 0:
            frost.append(month.month)

    if not dry:
        regime = "全年湿润（perhumid）"
    elif len(dry) >= 6:
        regime = "干旱（arid）"
    elif len(dry) >= 3:
        regime = "半干旱（semi-arid）"
    else:
        regime = "季节性干旱（seasonally dry）"

    return WalterMetrics(
        dry_months=tuple(dry),
        wet_months=tuple(wet),
        frost_months=tuple(frost),
        regime=regime,
    )
