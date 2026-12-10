LibreDWG 读图通道（随「明言大脑电脑版」Win7 版一起安装）
================================================================

这个目录里的程序不是明之言写的，是自由软件，按它们自己的许可证随本程序一起发：

  dwg2dxf.exe、libredwg-0.dll
      GNU LibreDWG 0.14.8612（Windows 64 位构建，原样未改）
      许可证：GNU 通用公共许可证第 3 版或更高版本（GPLv3+），全文见 COPYING
      源码：source/libredwg-0.14.8612.tar.xz
      主页：https://www.gnu.org/software/libredwg/

  libiconv-2.dll
      GNU libiconv 1.18（LibreDWG 那份 Windows 构建自带，原样未改）
      许可证：GNU 宽通用公共许可证第 2.1 版（LGPL-2.1），全文见 COPYING.LIB
      源码：source/libiconv-1.18.tar.gz
      主页：https://www.gnu.org/software/libiconv/

  probe.dwg
      设置页「CAD 通道」里「测试转换」读的一张小测试图纸（明之言自己画的）。

「明言大脑电脑版」只是按命令行调用 dwg2dxf.exe 把 DWG 图纸转成 DXF 再读，
不与它们链接、也没有修改它们。你可以按各自的许可证自由使用、复制、修改和再分发它们。

The programs in this directory are free software distributed with this
application under their own licenses, unmodified:
  - GNU LibreDWG 0.14.8612 (dwg2dxf.exe, libredwg-0.dll): GPLv3 or later, see COPYING;
    corresponding source: source/libredwg-0.14.8612.tar.xz
  - GNU libiconv 1.18 (libiconv-2.dll): LGPL-2.1, see COPYING.LIB;
    corresponding source: source/libiconv-1.18.tar.gz
The application only runs dwg2dxf.exe as a separate program and exchanges files with it.
