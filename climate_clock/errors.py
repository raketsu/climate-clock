"""统一异常类型，便于 CLI 与网页层分别处理。"""


class ClimateClockError(Exception):
    """项目内所有可预期错误的基类。"""


class ConfigError(ClimateClockError):
    """配置或参数不合法。"""


class ApiError(ClimateClockError):
    """接口返回错误（4xx、业务错误、非法 JSON）。"""


class NetworkError(ClimateClockError):
    """网络层错误（超时、DNS、连接失败），可重试。"""


class LocationNotFound(ClimateClockError):
    """地理编码没有匹配结果。"""


class DataUnavailable(ClimateClockError):
    """接口成功但缺少可用的日值数据。"""
