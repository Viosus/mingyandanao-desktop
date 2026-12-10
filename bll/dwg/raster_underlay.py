"""把手写原图作光栅底图嵌进 DXF，供人在 CAD 里描线（格式页的 DXF 出口之一）。

拍板口径（2026-08-28）：**手绘线条自动矢量化成 CAD 图做不到**，不向用户承诺。
能做的是把原图铺在 DXF 里当参照底图——人在 CAD 里照着描，比对着手机照片画快得多。

演变（2026-09-08）：用户放宽为「当然不用百分百准确」并选了效果优先路线，于是另起
`bll/dwg/sketch_vector.py` 做 best-effort 自动描线（OpenCV 抽直线段），产物是**参考稿**，
同一份 DXF 里仍带本模块这种原图底图层给人对着改。本模块保持原样，作为不装/不信任自动描线时的出口。

ezdxf 的 IMAGE 机制（2026-08-30 实测跑通）：`add_image_def`（登记图片文件）+
`msp.add_image`（放进模型空间），写出的 DXF 含 IMAGEDEF / ACAD_IMAGE_DICT /
ACAD_IMAGE_VARS 三件套。**DXF 里存的是图片路径引用不是像素**——图片文件
必须跟 DXF 放在一起（本模块会把它复制过去），换机器要整个文件夹一起拷。
"""

from __future__ import annotations

import shutil
from pathlib import Path

from bll import errtext


def write_underlay_dxf(image_path: str | Path, out_path: str | Path, *,
                       note: str = "") -> tuple[str, str]:
    """生成「原图打底」的 DXF。返回 (文件路径, 中文说明)；失败路径为空串。

    图片按 1 像素 = 1 个图形单位铺在原点；CAD 里人自己缩放到真实尺寸
    （手写单没有比例尺，**这里不猜比例**，铁律 3）。
    """
    src = Path(str(image_path))
    out = Path(str(out_path))
    if not src.is_file():
        return "", f"找不到原图:{src}"

    try:
        from PIL import Image

        with Image.open(src) as im:
            w_px, h_px = im.size
    except ImportError:
        # 2026-09-13 审计修：原先这里 `except Exception: w_px, h_px = 2000, 1500`，
        # 注释说「给个占位画幅」——那是**编数**（铁律 3），而且这个函数上面三行刚写着
        # 「这里不猜比例」。后果不是报错是**假成功**：IMAGEDEF 与 IMAGE 都按那个假画幅写，
        # CAD 里底图与描线层对不上，而返回的说明还是「已生成」。
        # pillow 不在 requirements.txt 里，所以这条分支在真实部署里是可达的。
        return "", "没有安装 pillow，读不出图片尺寸，出不了带底图的 DXF。"
    except Exception:  # noqa: BLE001 - 不是图片/已损坏：如实说，别拿假尺寸糊过去
        return "", f"读不出这张图的尺寸（不是图片或已损坏）:{src.name}"

    try:
        import ezdxf
    except ImportError:
        return "", "没有安装 ezdxf，出不了 DXF。"

    out.parent.mkdir(parents=True, exist_ok=True)
    # 图片复制到 DXF 旁边（DXF 里存的是引用，分开放 CAD 打开就是空框）
    img_copy = out.with_name(out.stem + src.suffix)
    try:
        if img_copy.resolve() != src.resolve():
            shutil.copy2(src, img_copy)
    except OSError as exc:
        return "", f"底图复制不过去:{errtext.said(exc)}"

    doc = ezdxf.new("R2010", setup=True)
    msp = doc.modelspace()
    image_def = doc.add_image_def(filename=img_copy.name,
                                  size_in_pixel=(w_px, h_px))
    msp.add_image(image_def=image_def, insert=(0, 0),
                  size_in_units=(w_px, h_px), rotation=0)
    # 描线用的空图层，人打开就能直接画
    if "描线" not in doc.layers:
        doc.layers.add("描线", color=1)
    if note:
        doc.header["$PROJECTNAME"] = note[:120]

    try:
        doc.saveas(str(out))
    except OSError as exc:
        return "", f"DXF 写不出去:{errtext.said(exc)}"
    # 2026-09-28 铁律 12：只说做成了什么（底图怎么挂、建了哪一层、没有比例尺）；原先接的
    # 「在 CAD 里打开后照着底图画」「请先量一段已知尺寸把图缩放到位」两句下一步删了
    return str(out), (
        f"已生成打底 DXF:{out.name}（底图 {img_copy.name} 在同一个文件夹里，DXF 按文件名引用它；"
        "另建了一个空的「描线」图层）。图上没有比例尺。")
