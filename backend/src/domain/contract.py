"""Input contract for 档案柜吸湿工况归类."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-archive-humidity'
TITLE = '档案柜吸湿工况归类'
METHOD = '高斯混合软聚类'
TEAM = '南埠城市档案养护间'
WORKFLOW = '根据同一湿度扰动后的吸湿和回落耗时分出缓冲行为，用概率表达工况交界。'
DOWNSTREAM = '给换干燥剂小组输出分量中心和低置信试片。'
RESOURCE = 'humidity-cycles'
SAMPLE_FILE = 'drawer-k09-buffer.csv'
MIN_ROWS = 35


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    rise_delta: float = Field(ge=0, le=35)
    decay_hours: float = Field(ge=0, le=100)
    temp_c: float = Field(ge=5, le=40)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    components: int = Field(2, ge=2, le=5)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
