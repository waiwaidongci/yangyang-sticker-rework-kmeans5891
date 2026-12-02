"""Input contract for 公益导视贴纸残胶复擦分组."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-sticker-rework-kmeans'
TITLE = '公益导视贴纸残胶复擦分组'
METHOD = 'K-means 聚类'
TEAM = '栖溪周末公益活动联络站的六人撤展班，负责回收活动导视牌'
WORKFLOW = '拆掉可移除指示贴后，撤展员抽测微区残胶覆盖、散点和棉布拖滞。按最黏读数派工会遗漏大块薄残胶和细碎斑，整张牌反复复擦又占用交接时间。'
DOWNSTREAM = '向复擦工位发布按残留画像分组的微区工单，按可用工位数先覆盖不同板面和代表性工况。'
RESOURCE = 'wayfinding-adhesive-coupons'
SAMPLE_FILE = 'qixi-wayfinding-rework-Q23.csv'
MIN_ROWS = 35


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    board: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    position: int = Field(ge=1, le=200)
    residue_area_pct: float = Field(ge=0, le=100)
    speck_count: int = Field(ge=0, le=100)
    cloth_drag_n: float = Field(ge=0.01, le=15)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    cluster_count: int = Field(3, ge=2, le=6)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
