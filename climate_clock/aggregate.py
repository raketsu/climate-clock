"""日值 -> 月气候态聚合（单次遍历，零依赖）。"""

from collections import defaultdict

from .models import ClimateNormals, DailySeries, MonthNormal


def _mean(values):
    return sum(values) / len(values) if values else None


def _round(value, digits):
    return round(value, digits) if value is not None else None


def monthly_normals(series, start_year=None, end_year=None, min_month_ratio=0.0,
                    drop_from=None, min_temp_ratio=None, min_precip_ratio=None,
                    min_extreme_ratio=0.0, only_years=None):
    """把 DailySeries 聚合为 12 个月气候态。

    气温：优先用日平均气温 TAVG -> 月平均 -> 各年同月平均；当天没有 TAVG
    才退回 (tmax+tmin)/2。TAVG 是台站直接统计的日均值，跨年份口径一致；
    而中国站的 TMAX/TMIN 往往只从 2020 年前后才有，混着用会把两段数据
    接出一条台阶。
    降水：逐年同月总量 -> 各年同月平均（避免缺测天数差异）。

    ``min_month_ratio`` > 0 时，某个“年-月”有效日不足该比例就整月丢弃。
    实测站常有整段缺测，若不丢弃会把该月降水总量算低；格点数据缺测极少，
    默认 0 表示不启用。

    气温与降水分开判定（``min_temp_ratio`` / ``min_precip_ratio`` 缺省继承
    ``min_month_ratio``）：GHCN 的中国站常出现“降水天天有、最高/最低温只有
    一部分日子”的情况，用同一个比例会把整月一起否掉。

    ``drop_from=(年, 月)`` 时，该年月及之后的“年-月”一律丢弃。用于默认统计
    到“今年”的场景：当年最后一个月往往只过了几天，把它当整月平均会把该月
    气温拉偏、降水总量算低。

    ``min_extreme_ratio`` 控制月均最高/最低温的可信度：只有最高、最低温都
    有值的日子占比达到该比例才输出这两个数。北京这类站整月只有两三天两端
    齐全，平均出来的“月均最高温”纯属噪声，宁可不显示。

    ``only_years`` 给定时只用这些年份参与统计。实测站常在时段中途停测或缺
    若干年，此时先由 ``complete_years`` 挑出“12 个月都完整”的年份，再让气候
    态只由这些年份构成，避免用半截年份去拉平均。
    """
    temp_ratio = min_month_ratio if min_temp_ratio is None else min_temp_ratio
    prcp_ratio = min_month_ratio if min_precip_ratio is None else min_precip_ratio

    bucket = defaultdict(lambda: {"temps": [], "tmax": [], "tmin": [], "prcp": 0.0,
                                  "has_prcp": False, "temp_valid": 0,
                                  "prcp_valid": 0, "extreme_valid": 0})
    expected = defaultdict(int)
    missing_days = 0

    for index, date in enumerate(series.dates):
        try:
            year, month = int(date[:4]), int(date[5:7])
        except (ValueError, IndexError):
            missing_days += 1
            continue
        if not 1 <= month <= 12:
            missing_days += 1
            continue

        expected[(year, month)] += 1

        t_hi = series.tmax[index] if index < len(series.tmax) else None
        t_lo = series.tmin[index] if index < len(series.tmin) else None
        t_avg = series.tavg[index] if index < len(series.tavg) else None
        prcp = series.precip[index] if index < len(series.precip) else None

        item = bucket[(year, month)]
        # 月均温优先用日平均气温 TAVG；没有 TAVG 才退到最高/最低温的平均
        has_temp = t_avg is not None or (t_hi is not None and t_lo is not None)
        if not has_temp or prcp is None:
            missing_days += 1
        if t_avg is not None:
            item["temps"].append(float(t_avg))
            item["temp_valid"] += 1
        elif t_hi is not None and t_lo is not None:
            item["temps"].append((float(t_hi) + float(t_lo)) / 2.0)
            item["temp_valid"] += 1
        # 月均最高/最低温只在这两端都有值的日子上平均，不用 TAVG 冒充
        if t_hi is not None and t_lo is not None:
            item["tmax"].append(float(t_hi))
            item["tmin"].append(float(t_lo))
            item["extreme_valid"] += 1

        if prcp is None:
            continue
        item["prcp"] += float(prcp)
        item["has_prcp"] = True
        item["prcp_valid"] += 1

    month_t = defaultdict(list)
    month_tmax = defaultdict(list)
    month_tmin = defaultdict(list)
    month_p = defaultdict(list)

    for (year, month), item in bucket.items():
        if drop_from is not None and (year, month) >= tuple(drop_from):
            continue
        if only_years is not None and year not in only_years:
            continue
        need = expected[(year, month)]
        if item["temp_valid"] < need * temp_ratio:
            continue
        if item["prcp_valid"] < need * prcp_ratio:
            continue
        if item["temps"]:
            month_t[month].append(_mean(item["temps"]))
        if item["extreme_valid"] >= need * min_extreme_ratio and item["tmax"]:
            month_tmax[month].append(_mean(item["tmax"]))
            month_tmin[month].append(_mean(item["tmin"]))
        if item["has_prcp"]:
            month_p[month].append(item["prcp"])

    months = []
    for month in range(1, 13):
        months.append(
            MonthNormal(
                month=month,
                tmean=_round(_mean(month_t[month]), 2),
                tmax=_round(_mean(month_tmax[month]), 2),
                tmin=_round(_mean(month_tmin[month]), 2),
                precip=_round(_mean(month_p[month]), 1),
            )
        )

    years = sorted({int(d[:4]) for d in series.dates if len(d) >= 4 and d[:4].isdigit()})
    start_year = start_year or (years[0] if years else 0)
    end_year = end_year or (years[-1] if years else 0)

    valid_t = [m.tmean for m in months if m.tmean is not None]
    valid_p = [m.precip for m in months if m.precip is not None]

    return ClimateNormals(
        months=tuple(months),
        start_year=start_year,
        end_year=end_year,
        missing_days=missing_days,
        annual_mean_temp=_round(_mean(valid_t), 2),
        annual_precip=_round(sum(valid_p), 1) if valid_p else None,
    )


def complete_years(series, min_month_ratio=0.9, min_temp_ratio=None,
                   min_precip_ratio=None, drop_from=None):
    """挑出“整年 12 个月都有完整记录”的年份，升序返回。

    口径与 ``monthly_normals`` / ``month_year_counts`` 完全一致：某个月的气温
    有效日与降水有效日都达到比例要求，该月才算完整；被 ``drop_from`` 整月剔除
    的月份（当年当前月）不计入“应到月份”，否则今年永远成不了完整年。

    实测站常在时段中途停测、或整段年份缺测。只要剩下的完整年份够用，站点
    仍然可用，缺的那几年由 ``StationRecord.missing_text`` 写进说明。
    """
    temp_ratio = min_month_ratio if min_temp_ratio is None else min_temp_ratio
    prcp_ratio = min_month_ratio if min_precip_ratio is None else min_precip_ratio

    expected = defaultdict(int)
    temp_valid = defaultdict(int)
    prcp_valid = defaultdict(int)

    for index, date in enumerate(series.dates):
        try:
            year, month = int(date[:4]), int(date[5:7])
        except (ValueError, IndexError):
            continue
        if not 1 <= month <= 12:
            continue
        expected[(year, month)] += 1
        t_hi = series.tmax[index] if index < len(series.tmax) else None
        t_lo = series.tmin[index] if index < len(series.tmin) else None
        t_avg = series.tavg[index] if index < len(series.tavg) else None
        if (t_hi is not None and t_lo is not None) or t_avg is not None:
            temp_valid[(year, month)] += 1
        if index < len(series.precip) and series.precip[index] is not None:
            prcp_valid[(year, month)] += 1

    def month_ok(year, month):
        need = expected[(year, month)]
        if need <= 0:
            return False
        return (temp_valid[(year, month)] >= need * temp_ratio
                and prcp_valid[(year, month)] >= need * prcp_ratio)

    years = sorted({year for (year, _month) in expected})
    result = []
    for year in years:
        needed_months = [month for month in range(1, 13)
                         if drop_from is None or (year, month) < tuple(drop_from)]
        if needed_months and all(month_ok(year, month) for month in needed_months):
            result.append(year)
    return tuple(result)


def month_year_counts(series, min_month_ratio=0.9, min_temp_ratio=None,
                      min_precip_ratio=None):
    """每个月有几个“年”的观测是完整的（用于判断实测站可信度）。

    口径与 ``monthly_normals`` 一致：气温与降水分开算，只报 TAVG 的日子
    也算有效气温。返回长度 12 的元组，元素是该月可用的年份数。
    """
    temp_ratio = min_month_ratio if min_temp_ratio is None else min_temp_ratio
    prcp_ratio = min_month_ratio if min_precip_ratio is None else min_precip_ratio

    expected = defaultdict(int)
    temp_valid = defaultdict(int)
    prcp_valid = defaultdict(int)

    for index, date in enumerate(series.dates):
        try:
            year, month = int(date[:4]), int(date[5:7])
        except (ValueError, IndexError):
            continue
        if not 1 <= month <= 12:
            continue
        expected[(year, month)] += 1
        t_hi = series.tmax[index] if index < len(series.tmax) else None
        t_lo = series.tmin[index] if index < len(series.tmin) else None
        t_avg = series.tavg[index] if index < len(series.tavg) else None
        if (t_hi is not None and t_lo is not None) or t_avg is not None:
            temp_valid[(year, month)] += 1
        if index < len(series.precip) and series.precip[index] is not None:
            prcp_valid[(year, month)] += 1

    counts = []
    for month in range(1, 13):
        total = sum(
            1
            for (year, m) in expected
            if m == month
            and temp_valid[(year, m)] >= expected[(year, m)] * temp_ratio
            and prcp_valid[(year, m)] >= expected[(year, m)] * prcp_ratio
        )
        counts.append(total)
    return tuple(counts)
