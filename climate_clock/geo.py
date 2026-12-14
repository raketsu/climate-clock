"""球面几何工具：大圆距离、方位角、坐标格式化（纯标准库）。"""

import math

EARTH_RADIUS_KM = 6371.0088

# 中国气象 16 方位名（从正北起顺时针，每 22.5° 一档）
BEARING_LABELS = (
    "北", "北东北", "东北", "东东北", "东", "东东南", "东南", "南东南",
    "南", "南西南", "西南", "西西南", "西", "西西北", "西北", "北西北",
)


def haversine_km(lat1, lon1, lat2, lon2):
    """两点间大圆距离（km）。"""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    a = (math.sin(d_phi / 2) ** 2
         + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1, lon1, lat2, lon2):
    """起点指向终点的初始方位角，0–360（0=正北，顺时针）。"""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_lambda = math.radians(lon2 - lon1)
    y = math.sin(d_lambda) * math.cos(phi2)
    x = (math.cos(phi1) * math.sin(phi2)
         - math.sin(phi1) * math.cos(phi2) * math.cos(d_lambda))
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def bearing_label(degrees):
    """方位角 -> 16 方位中文名。"""
    index = int((degrees % 360.0) / 22.5 + 0.5) % 16
    return BEARING_LABELS[index]


def format_coord(latitude, longitude, digits=4):
    """29.1236°N, 121.3734°E"""
    lat = f"{abs(latitude):.{digits}f}°{'N' if latitude >= 0 else 'S'}"
    lon = f"{abs(longitude):.{digits}f}°{'E' if longitude >= 0 else 'W'}"
    return f"{lat}, {lon}"


def describe_offset(distance_km, label):
    """把距离与方位拼成展示文本，如 ``4.2 km（东南）``。"""
    if distance_km < 0.5:
        return "同一点位"
    if distance_km < 10:
        dist = f"{distance_km:.1f} km"
    else:
        dist = f"{distance_km:.0f} km"
    return f"{dist}（{label}）" if label else dist
