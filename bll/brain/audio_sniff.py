# -*- coding: utf-8 -*-
"""要上传的录音是什么格式：看文件头前 16 个字节，不看后缀（2026-09-27 第二轮 S7 / P8b）。

为什么要在电脑上先嗅一次
------------------------
明言大脑服务器收导入的录音时**只看文件头**（`server/audio_files.py::sniff_container`，
那边第 80～105 行），后缀与 Content-Type 一概不认；认不出就回 400
「这个录音格式认不出来，请导出为 wav 或 mp3 后再导入」，而且是**整个文件传完之后**才说——
一个 150 MB 的文件白传一趟。电脑上先用同一条判据嗅一遍，认不出的当场拦下，一次请求都不发。

口径（别改松，也别改严）
------------------------
- **逐条复刻服务器那个函数，顺序不许变**：ADTS 的 AAC 同步字也满足 MP3 帧同步的判定，
  必须先按 layer 位认出 AAC、再判 MP3（服务器自己就是这么修过来的）；
  `tests/test_brain_audio_sniff.py` 在开发机上把两边对着同一批样本逐组比过。
- **不看后缀**：Android 的通话录音常是 `.3gp` / `.3ga`（文件头是 `ftyp`，服务器认成 m4a 照收），
  按后缀清单拦就把服务器收的文件挡在外面；反过来改了后缀的垃圾文件按后缀放行，只会在服务器那头 400。
  所以选文件窗的过滤器第二项是「所有文件」。
- **不转码**：认不出的格式一律请人自己导出成 wav 或 mp3，本仓不为此加一个音频库。
- 认不出时那句话取服务器 `_UNKNOWN_CONTAINER_ZH` 的**前半句**（「这个录音格式认不出来」，逐字是它的开头）：
  同一件事两处两种说法，人会以为是两个问题。2026-10-15 用户「检查所有页面上的提醒文字，全删」——
  后半句「请导出为 wav 或 mp3 后再导入」是下一步，电脑这边不说了（服务器那头回的原话照旧透传）。

零依赖（只用标准库），3.8 可用。
"""

from __future__ import annotations

from typing import Any, Optional

#: 嗅探要读的字节数（服务器也读 16 个）
SNIFF_BYTES = 16

#: 服务器认得出的容器（`audio_files.KNOWN_CONTAINERS`，顺序同那边）
KNOWN_CONTAINERS = ("wav", "m4a", "mp3", "aac", "amr", "ogg", "flac", "wma")

#: 认不出时的那句话：服务器 `routers/meetings.py::_UNKNOWN_CONTAINER_ZH` 的前半句（后半句是下一步，2026-10-15 删）
UNKNOWN_FORMAT_MSG = "这个录音格式认不出来"

#: 选文件窗的过滤器：第一项列常见的录音后缀（方便挑），第二项「所有文件」——真正的判据是文件头，
#: 后缀不对的也可以选进来（上传前照样嗅一次）
FILE_FILTER = ("录音文件 (*.wav *.mp3 *.m4a *.mp4 *.mov *.3gp *.aac *.amr *.ogg *.opus *.flac *.wma)"
               ";;所有文件 (*)")


def sniff_container(head: bytes) -> Optional[str]:
    """文件头（前 16 字节够用）→ 容器名（`KNOWN_CONTAINERS` 之一）；认不出 → None。

    逐条照抄服务器 `audio_files.sniff_container`，**顺序有讲究**：
    RIFF..WAVE → wav；第 4～8 字节 ftyp → m4a（m4a / mp4 / mov / 3gp 同一个盒）；OggS → ogg；
    fLaC → flac；#!AMR → amr（含 #!AMR-WB）；ASF GUID 前 4 字节 → wma；ID3 → mp3；
    0xFF 且 layer 位为 00 → aac（ADTS）；0xFF 且 11 位帧同步 → mp3；其余 None。
    """
    if not isinstance(head, (bytes, bytearray)):
        return None
    head = bytes(head)
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[4:8] == b"ftyp":
        return "m4a"
    if head[:4] == b"OggS":
        return "ogg"
    if head[:4] == b"fLaC":
        return "flac"
    if head[:5] == b"#!AMR":
        return "amr"
    if head[:4] == b"\x30\x26\xb2\x75":
        return "wma"
    if head[:3] == b"ID3":
        return "mp3"
    if len(head) > 1 and head[0] == 0xFF and (head[1] & 0xF6) == 0xF0:
        return "aac"
    if len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0:
        return "mp3"
    return None


def sniff_file(path: Any) -> Optional[str]:
    """读文件前 16 字节再嗅；文件打不开、读不了 → None（调用方据此说「认不出」或先报别的原因）。"""
    try:
        with open(str(path), "rb") as fh:
            head = fh.read(SNIFF_BYTES)
    except OSError:
        return None
    return sniff_container(head)
