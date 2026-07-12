from __future__ import annotations

import os
import tempfile
from io import BytesIO
from typing import Any, Dict, List

from app.schemas.captcha import CaptchaSolveRequest, CaptchaSolveResponse

from ..registry import CaptchaStrategyError
from ..utils import load_image_bytes
from .base import CaptchaStrategyBase


class PaddleOCRStrategy(CaptchaStrategyBase):
    """基于 PaddleOCR 的通用文字识别。"""

    def __init__(self, **options: Any) -> None:
        strategy_id = options.pop("strategy_id")
        name = options.pop("name", None)
        description = options.pop("description", None)
        supported_types = options.pop("supported_types", None)
        super().__init__(
            strategy_id=strategy_id,
            name=name,
            description=description,
            supported_types=supported_types,
        )
        self._options: Dict[str, Any] = options or {}
        self._ocr = None

    async def _init(self) -> None:
        try:
            from paddleocr import PaddleOCR  # type: ignore

            self._ocr = PaddleOCR(**self._options)
        except Exception as exc:  # pragma: no cover - 环境相关
            raise CaptchaStrategyError(
                f"PaddleOCR 初始化失败：{exc}。请确认已安装 paddleocr 与 paddlepaddle，"
                "并使用兼容的 numpy/opencv 版本；首次运行还需要联网下载模型文件。"
            ) from exc

    async def solve(self, req: CaptchaSolveRequest) -> CaptchaSolveResponse:
        if not self._ocr:
            raise CaptchaStrategyError("策略尚未初始化")
        image_bytes = await load_image_bytes(req)
        if not image_bytes:
            return CaptchaSolveResponse(
                success=False,
                used_strategy=self.id,
                error="empty_image",
            )

        # 若配置 use_angle_cls=true，则这里必须传 cls=True；否则会被强制关闭角度分类，影响识别率。
        enable_cls = bool(self._options.get("use_angle_cls", False))

        def try_decode_image(raw: bytes):
            """优先用 OpenCV 从内存解码为 ndarray，避免 onefile 场景下偶发的文件读写/路径问题。"""
            try:
                import cv2  # type: ignore
                import numpy as np  # type: ignore

                arr = np.frombuffer(raw, dtype=np.uint8)
                img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                return img
            except Exception:
                return None

        def build_variants(raw: bytes) -> List[bytes]:
            """生成多份图片变体：原图 + 轻量预处理（放大/灰度/对比度），提升小验证码识别率。"""
            variants: List[bytes] = [raw]
            try:
                from PIL import Image, ImageOps  # type: ignore

                img = Image.open(BytesIO(raw))
                img.load()
                img = img.convert("RGB")

                # 小图常见于验证码：先放大到更适合检测/识别的尺寸。
                target_w, target_h = 320, 96
                scale = max(1, int(max(target_w / max(1, img.width), target_h / max(1, img.height))))
                if scale > 1 and scale <= 6:
                    img = img.resize((img.width * scale, img.height * scale), Image.BICUBIC)

                gray = ImageOps.grayscale(img)
                gray = ImageOps.autocontrast(gray)

                buf = BytesIO()
                gray.convert("RGB").save(buf, format="PNG")
                variants.append(buf.getvalue())

                inv = ImageOps.invert(gray)
                inv = ImageOps.autocontrast(inv)
                buf = BytesIO()
                inv.convert("RGB").save(buf, format="PNG")
                variants.append(buf.getvalue())
            except Exception:
                # 预处理失败不影响主流程
                pass
            return variants

        def _is_seq(value: object) -> bool:
            return isinstance(value, (list, tuple))

        def _extract_text_from_block(block: object) -> str | None:
            """
            兼容不同版本 PaddleOCR 返回结构：
            - det=True: [box, (text, score)] 或 (box, (text, score))
            - det=False: (text, score) / [text, score]
            """
            if not _is_seq(block):
                return None
            blk = block  # type: ignore[assignment]
            if len(blk) < 2:
                return None

            # det=False：第一项直接是文本
            if isinstance(blk[0], str) and blk[0].strip():
                return blk[0]

            meta = blk[1]
            if not _is_seq(meta) or len(meta) < 1:
                return None
            text = meta[0]
            if isinstance(text, str) and text.strip():
                return text
            return None

        def extract_texts(results: object) -> List[str]:
            texts: List[str] = []
            if not _is_seq(results):
                return texts

            seq = list(results)  # type: ignore[arg-type]
            if not seq:
                return texts

            # 常见：results = [ [block, block, ...] ]（单张图片）
            if len(seq) == 1 and _is_seq(seq[0]) and _extract_text_from_block(seq[0]) is None:
                seq = list(seq[0])  # type: ignore[arg-type]

            for block in seq:
                text = _extract_text_from_block(block)
                if text:
                    texts.append(text)
            return texts

        # 多轮尝试：det+rec -> 预处理 -> rec-only（验证码图往往已裁剪好，det 可能失败）
        texts: List[str] = []
        variants = build_variants(image_bytes)
        for variant in variants:
            img = try_decode_image(variant)
            if img is not None:
                results = self._ocr.ocr(img, cls=enable_cls)
            else:
                with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:
                    tmp.write(variant)
                    tmp_path = tmp.name
                try:
                    results = self._ocr.ocr(tmp_path, cls=enable_cls)
                finally:
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
            texts = extract_texts(results)
            if texts:
                break
        # 若所有变体都无法解码，返回更可读的错误（避免抛出 NoneType.shape）
        if not texts and all(try_decode_image(v) is None for v in variants):
            return CaptchaSolveResponse(
                success=False,
                used_strategy=self.id,
                error="invalid_image",
            )

        if not texts:
            for variant in variants:
                img = try_decode_image(variant)
                if img is not None:
                    try:
                        results = self._ocr.ocr(img, det=False, rec=True, cls=enable_cls)
                    except TypeError:
                        continue
                else:
                    with tempfile.NamedTemporaryFile(delete=False, suffix=".png") as tmp:
                        tmp.write(variant)
                        tmp_path = tmp.name
                    try:
                        try:
                            results = self._ocr.ocr(tmp_path, det=False, rec=True, cls=enable_cls)
                        except TypeError:
                            continue
                    finally:
                        try:
                            os.remove(tmp_path)
                        except OSError:
                            pass
                texts = extract_texts(results)
                if texts:
                    break

        if not texts:
            return CaptchaSolveResponse(
                success=False,
                used_strategy=self.id,
                error="unrecognized",
            )

        merged = "".join(texts)
        return CaptchaSolveResponse(
            success=True,
            used_strategy=self.id,
            result_text=merged,
        )
