"""统一结果对象：所有方案都必须产出「原图像素坐标系」的 SVG + 性能信息。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ExtractionResult(BaseModel):
    method: str
    image_id: str
    style: str
    width: int
    height: int
    # 两图层任务：body = 工件本体，annotation = 标注（尺寸 / 文字 / 中心线）
    svg_body: str | None = None
    svg_annotation: str | None = None
    # 兼容 / 完整图纸：body ∪ annotation
    svg: str | None = None
    raw_output: str | None = Field(default=None, description="模型原始输出（调试用）")
    error: str | None = None
    # 性能（秒）；end_to_end = 预处理 + 推理；inference 只含模型 / 算法本身
    preprocess_s: float | None = None
    inference_s: float | None = None
    end_to_end_s: float | None = None
    ttft_s: float | None = Field(default=None, description="首 token 延迟（流式服务）")
    tokens_in: int | None = None
    tokens_out: int | None = None
    tokens_per_s: float | None = None
    vram_peak_gb: float | None = None
    params_b: float | None = None
    extra: dict = Field(default_factory=dict)
