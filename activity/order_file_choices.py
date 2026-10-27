"""「从这一单的文件里选」：核对页与整理页那两扇挑文件的窗共用的那一半。

2026-10-26 挪进 `bll/store/order_file_choices.py`（网页版核对页同一份，判据与留档都在那儿），这里转引同几个名字。
"""

from bll.store.order_file_choices import (WHERE_CACHED, WHERE_CLOUD, WHERE_NOT_UPLOADED,  # noqa: F401
                                          choice_label, list_order_files, where_of)
