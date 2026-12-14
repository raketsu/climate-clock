"""测试共享工具：构造日值序列、气候态与临时配置。"""

from pathlib import Path

from climate_clock.config import Settings
from climate_clock.models import ClimateNormals, DailySeries, MonthNormal


def make_series(years=(2020, 2021), precip_base=10.0, tmax=10.0, tmin=0.0,
                days_per_month=1, month_values=None):
    """构造每日一条记录的 DailySeries。

    month_values 可传入 {month: (tmax, tmin, precip)} 覆盖个别月份。
    """
    dates, tmaxes, tmins, precips = [], [], [], []
    for year in range(years[0], years[1] + 1):
        for month in range(1, 13):
            for day in range(1, days_per_month + 1):
                if month_values and month in month_values:
                    hi, lo, pr = month_values[month]
                else:
                    hi, lo, pr = tmax, tmin, precip_base * month
                dates.append(f"{year}-{month:02d}-{day:02d}")
                tmaxes.append(hi)
                tmins.append(lo)
                precips.append(pr)
    return DailySeries(
        dates=tuple(dates),
        tmax=tuple(tmaxes),
        tmin=tuple(tmins),
        precip=tuple(precips),
        elevation=47.0,
        timezone="Asia/Shanghai",
    )


def make_normals(months=None, start=2020, end=2021):
    """不经过聚合，直接构造 ClimateNormals 供绘图测试。"""
    if months is None:
        months = [
            MonthNormal(month=m, tmean=-5 + m * 2.0, tmax=-2 + m * 2.0,
                        tmin=-8 + m * 2.0, precip=5.0 * m)
            for m in range(1, 13)
        ]
    temps = [m.tmean for m in months if m.tmean is not None]
    precips = [m.precip for m in months if m.precip is not None]
    return ClimateNormals(
        months=tuple(months),
        start_year=start,
        end_year=end,
        missing_days=0,
        annual_mean_temp=round(sum(temps) / len(temps), 2) if temps else None,
        annual_precip=round(sum(precips), 1) if precips else None,
    )


def temp_settings(tmpdir, **overrides):
    return Settings(cache_dir=Path(tmpdir), retries=0, backoff=0.0).with_overrides(**overrides)
