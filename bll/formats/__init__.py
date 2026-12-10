"""「格式」阶段的转换能力（用户反馈第 11 条）。

「核对界面之前应该有个"格式"界面，专门用于手写图转 pdf/dwg，手写信息转
word/excel/pdf」。链路：

    手写料单照片/扫描件 → 识别（bll/parsers/scan_material.py，qwen-vl）
        → 确定性自检（bll/parsers/scan_selfcheck.py，七类硬约束）
        → 逐格人工核对（activity/format_activity.py）
        → 导出 Excel / Word / PDF / DXF（exporters.py）

**如实交代边界**（拍板留档 2026-08-28）：手绘线条自动矢量化成 CAD 图做不到。
能做的是「校对后的数据 → 标准 DXF 编号图」与「原图作光栅底图嵌进 DXF 供人描」
（bll/dwg/raster_underlay.py）。识别质量按 CLAUDE.md 的实测结论处理：
恒 needs_review，**永远没有「AI 识别直接入库」的路径**。
"""
