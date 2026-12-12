"""运行时基础数据与业务常量。负责人：C（后端 / 数据结构）。

``CAMPUSES`` 是正式运行和调研 CSV 校验都需要的基础数据。演示窗口、菜品和
评价位于 :mod:`campus_eats.model.demo_seed`，只供参考实现、局部正式实现与
测试使用。
"""
from .demo_seed import DISHES as DEMO_DISHES
from .demo_seed import REVIEWS as DEMO_REVIEWS
from .demo_seed import VENUES as DEMO_VENUES
from .entities import Campus

TZ_OFFSET_HOURS = 8                 # 统计 / 评价限流使用的时区（北京时间）
DEFAULT_RECENT_DAYS = 7             # “最近吃过”默认跳过 7 天
RATING_MIN = 1
RATING_MAX = 5
REVIEW_MAX_COMMENT = 200
REVIEW_MAX_AUTHOR = 20
VOTE_CODE_LENGTH = 6
VOTE_MIN_OPTIONS = 2
VOTE_MAX_OPTIONS = 8
VOTE_MIN_DURATION_MS = 60_000                # 1 分钟
VOTE_MAX_DURATION_MS = 7 * 24 * 60 * 60_000  # 7 天

# ------------------------------------------------------------------ 校区

CAMPUSES: tuple[Campus, ...] = (
    Campus("ms", "马房山校区", ("马区", "东院", "西院", "鉴湖")),
    Campus("nh", "南湖校区", ("南湖", "南湖东门")),
)

# 向后兼容现有参考实现、局部正式实现和测试。正式 ``--real all`` 应只传
# ``CAMPUSES``，不传以下演示夹具；新代码可直接从 ``demo_seed`` 导入。
VENUES = DEMO_VENUES
DISHES = DEMO_DISHES
REVIEWS = DEMO_REVIEWS
