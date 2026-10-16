# -*- coding: utf-8 -*-
"""录音格式嗅探：看文件头、逐条复刻服务器那一个函数（2026-09-27 第二轮 S7 / P8b）。

服务器收导入的录音只看前 16 个字节（`server/audio_files.py::sniff_container`），认不出回 400。
电脑上用同一条判据先嗅一遍，认不出的当场拦下、不白传一趟。最后一条用例在开发机上把服务器那个函数
读进来（只读、不 import 进包、不写字节码），对着同一批样本逐组比；别的机器上没有服务器源码就跳过。
"""

from __future__ import annotations

import types
from pathlib import Path

import pytest

from bll.brain import audio_sniff
from bll.brain.audio_sniff import sniff_container, sniff_file

SERVER_AUDIO_FILES = Path("D:/明之言明言大脑（销售用app）/server/audio_files.py")

_WAV = b"RIFF\x24\x08\x00\x00WAVEfmt "
_M4A = b"\x00\x00\x00\x20ftypM4A \x00\x00\x00\x00"
_3GP = b"\x00\x00\x00\x18ftyp3gp4\x00\x00\x00\x00"
_OGG = b"OggS\x00\x02\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
_FLAC = b"fLaC\x00\x00\x00\x22\x10\x00\x10\x00\x00\x00\x00\x00"
_AMR = b"#!AMR\n\x3c\x48\xf5\x5f\x00\x00\x00\x00\x00\x00"
_AMR_WB = b"#!AMR-WB\n\x04\x10\x20\x00\x00\x00\x00"
_WMA = b"\x30\x26\xb2\x75\x8e\x66\xcf\x11\xa6\xd9\x00\xaa\x00\x62\xce\x6c"
_ID3 = b"ID3\x04\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
_ADTS = b"\xff\xf1\x50\x80\x00\x1f\xfc\x00\x00\x00\x00\x00\x00\x00\x00\x00"
_ADTS_MPEG2 = b"\xff\xf9\x50\x80\x00\x1f\xfc\x00\x00\x00\x00\x00\x00\x00\x00\x00"
_MP3_FRAME = b"\xff\xfb\x90\x64\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
_MP3_FRAME_MPEG2 = b"\xff\xf3\x48\xc4\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


@pytest.mark.parametrize(("head", "want"), [
    (_WAV, "wav"),
    (_M4A, "m4a"),
    (_3GP, "m4a"),                 # 安卓的通话录音：服务器按 ftyp 认成 m4a 照收，后缀清单会把它挡在外面
    (_OGG, "ogg"),
    (_FLAC, "flac"),
    (_AMR, "amr"),
    (_AMR_WB, "amr"),              # "#!AMR-WB" 也是 amr
    (_WMA, "wma"),
    (_ID3, "mp3"),
    (_ADTS, "aac"),                # ADTS 必须先于 mp3 帧同步判：它也满足 11 位同步
    (_ADTS_MPEG2, "aac"),
    (_MP3_FRAME, "mp3"),
    (_MP3_FRAME_MPEG2, "mp3"),
])
def test_each_magic_number(head, want) -> None:
    assert sniff_container(head) == want
    assert want in audio_sniff.KNOWN_CONTAINERS


def test_ftyp_is_looked_for_at_offset_4_not_0() -> None:
    assert sniff_container(b"ftypM4A \x00\x00\x00\x00\x00\x00\x00\x00") is None
    assert sniff_container(b"\x00\x00\x00\x1cftypisom") == "m4a"


@pytest.mark.parametrize("head", [
    b"",
    b"\xff",                        # 只有一个字节：不许越界
    b"RIFF\x00\x00\x00\x00WAV",     # 15 字节以内、WAVE 没写全
    b"RIFF\x00\x00\x00\x00AVI LIST",
    "这是一段文字，不是录音".encode("utf-8"),
    b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0",
    b"PK\x03\x04\x14\x00\x06\x00\x08\x00\x00\x00!\x00",
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01",   # JPEG：0xFF 之后不是同步字
])
def test_what_the_server_would_refuse_is_none(head) -> None:
    assert sniff_container(head) is None


def test_a_wav_header_cut_short_still_sniffs_if_wave_is_there() -> None:
    assert sniff_container(_WAV[:12]) == "wav"
    assert sniff_container(_WAV[:11]) is None


def test_non_bytes_is_none() -> None:
    assert sniff_container(None) is None          # type: ignore[arg-type]
    assert sniff_container("RIFF....WAVE") is None  # type: ignore[arg-type]
    assert sniff_container(bytearray(_WAV)) == "wav"


def test_sniff_file_reads_only_the_head_and_never_raises(tmp_path) -> None:
    wav = tmp_path / "录音 9月.dat"                 # 后缀不对照样认：判据是文件头
    wav.write_bytes(_WAV + b"\x00" * 1000)
    assert sniff_file(wav) == "wav"
    txt = tmp_path / "伪装.mp3"
    txt.write_text("不是录音", encoding="utf-8")
    assert sniff_file(txt) is None                  # 后缀是 mp3 也不放行
    assert sniff_file(tmp_path / "不存在.wav") is None
    assert sniff_file(tmp_path) is None             # 目录打不开也不抛


def test_texts_match_the_server_and_are_plain() -> None:
    # 2026-10-15 界面上不留提醒：只说认不出来（服务器原话的前半句），「请导出为 wav 或 mp3 后再导入」那半句删了
    assert audio_sniff.UNKNOWN_FORMAT_MSG == "这个录音格式认不出来"
    assert "请" not in audio_sniff.UNKNOWN_FORMAT_MSG
    assert audio_sniff.SNIFF_BYTES == 16
    assert audio_sniff.FILE_FILTER.split(";;")[1] == "所有文件 (*)"
    assert "*.3gp" in audio_sniff.FILE_FILTER and "*.wav" in audio_sniff.FILE_FILTER


def _server_sniff():
    """把服务器那个函数读进来：按源码 exec 进一个空模块（不 import 服务器的包、不在那边写 __pycache__）。"""
    if not SERVER_AUDIO_FILES.is_file():
        pytest.skip("这台机器上没有明言大脑服务器源码，跳过逐组比对")
    source = SERVER_AUDIO_FILES.read_text(encoding="utf-8")
    module = types.ModuleType("server_audio_files_readonly")
    module.__file__ = str(SERVER_AUDIO_FILES)
    exec(compile(source, str(SERVER_AUDIO_FILES), "exec"), module.__dict__)  # noqa: S102 - 只读的参照源码
    return module


def test_same_verdict_as_the_server_function() -> None:
    """20 组样本，电脑版与服务器的判定逐组相同（含容器清单与认不出那句话）。"""
    server = _server_sniff()
    samples = [_WAV, _M4A, _3GP, _OGG, _FLAC, _AMR, _AMR_WB, _WMA, _ID3, _ADTS, _ADTS_MPEG2,
               _MP3_FRAME, _MP3_FRAME_MPEG2, b"", b"\xff", _WAV[:11], b"\xff\xd8\xff\xe0JFIF",
               b"PK\x03\x04", "文字".encode("utf-8"), b"\xff\xe2\x00\x00"]
    assert len(samples) == 20
    for head in samples:
        assert sniff_container(head) == server.sniff_container(head), head
    assert tuple(server.KNOWN_CONTAINERS) == audio_sniff.KNOWN_CONTAINERS
    meetings = SERVER_AUDIO_FILES.parent / "routers" / "meetings.py"
    if meetings.is_file():
        assert audio_sniff.UNKNOWN_FORMAT_MSG in meetings.read_text(encoding="utf-8")
