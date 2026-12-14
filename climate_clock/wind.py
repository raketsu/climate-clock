"""风向统计：日主导风向 -> 16 扇区 × 5 档风速。"""

from .models import WIND_SECTOR_LABELS, WindStats

# 风速分档上界（m/s）：<3 / 3–6 / 6–9 / 9–12 / >12
SPEED_BINS = (3.0, 6.0, 9.0, 12.0)
SPEED_LABELS = ("<3", "3–6", "6–9", "9–12", ">12")

SECTOR_WIDTH = 22.5
N_SECTORS = 16


def sector_index(degrees):
    """风向角 -> 扇区序号（0=北，顺时针）。"""
    return int((degrees % 360.0) / SECTOR_WIDTH + 0.5) % N_SECTORS


def speed_bin(speed):
    """风速 -> 分档序号（0..4）。"""
    for index, upper in enumerate(SPEED_BINS):
        if speed < upper:
            return index
    return len(SPEED_BINS)


def wind_stats(series):
    """由日值序列生成风向统计；无风数据时返回 None。"""
    if series is None or not getattr(series, "has_wind", False):
        return None
    if not series.wind_speed:
        return None

    counts = [[0] * len(SPEED_LABELS) for _ in range(N_SECTORS)]
    speeds = []
    for direction, speed in zip(series.wind_dir, series.wind_speed):
        if direction is None or speed is None:
            continue
        counts[sector_index(direction)][speed_bin(speed)] += 1
        speeds.append(float(speed))

    total = sum(sum(row) for row in counts)
    if total == 0:
        return None

    sectors = tuple(sum(row) for row in counts)
    dominant = max(range(N_SECTORS), key=lambda index: sectors[index])
    return WindStats(
        sectors=sectors,
        speeds=tuple(tuple(row) for row in counts),
        bins=SPEED_BINS,
        mean_speed=round(sum(speeds) / len(speeds), 1),
        n_days=total,
        dominant_sector=dominant,
    )


def sector_label(index):
    return WIND_SECTOR_LABELS[index % N_SECTORS]
